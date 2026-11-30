"""Dalila speech benchmark (STT torture + TTS clarity/latency). Not collected by pytest.

Usage (from the repo root):
    python -m backend.tests.speech_benchmark --label after --out <dir> [--port 8002]

- Starts a throwaway uvicorn (no --reload) on --port whose AFI_DB_PATH / ONTOLOGY_PATH point to
  disposable copies, so data/afi.db and data/dalila_ontology.ttl are never written.
- Synthesizes test clips with edge-tts fully in memory (clean, fast +20 %, noisy), adds silence
  and noise-only clips, and sends them to POST /api/voice/stt over real HTTP.
- Proves BNF8 in-process: transcribe_audio runs with every file-creating API instrumented.
- Measures POST /api/voice/tts: exact spoken text, MP3 validity, client time-to-first-byte,
  server X-First-Audible-Ms, and the cold vs cached path.
"""
from __future__ import annotations

import argparse
import asyncio
import builtins
import io
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave
from pathlib import Path

import edge_tts
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')

# (id, text, edge voice, expected language family, expected entities, trap kind)
CLIPS = [
    ("tn_ariana", "أعطيني أرض في أريانة الصغرى", "ar-TN-ReemNeural", "ar", ["أريانة"], None),
    ("tn_mghira", "نحب قطعة في المغيرة ثلاثة", "ar-TN-ReemNeural", "ar", ["المغيرة"], None),
    ("tn_sbikha", "قداش السوم في السبيخة", "ar-TN-ReemNeural", "ar", ["السبيخة"], None),
    ("cs_textile", "نحب نعمل usine textile في سوسة budget ميتين مليون", "ar-TN-ReemNeural", "ar", ["سوسة", "textile"], None),
    ("cs_lots", "فماش lots disponibles في صفاقس قرب الport", "ar-TN-ReemNeural", "ar", ["صفاقس", "lots"], None),
    ("fr_dalila", "Bonjour Dalila, recommande-moi des lots industriels à Bizerte", "fr-FR-DeniseNeural", "fr", ["Dalila", "lots", "Bizerte"], None),
    ("fr_mghira", "Je cherche un terrain de deux mille mètres carrés à Mghira", "fr-FR-DeniseNeural", "fr", ["Mghira"], None),
    ("en_sfax", "I need an industrial plot of three thousand square meters near Sfax", "en-US-JennyNeural", "en", ["Sfax"], None),
    ("en_monastir", "What is the price per square meter in Monastir?", "en-US-JennyNeural", "en", ["Monastir"], None),
    ("msa_gabes", "أريد قطعة أرض صناعية في قابس", "ar-SA-ZariyahNeural", "ar", ["قابس"], None),
    ("trap_gold", "في الخزانة سبيكة ذهب", "ar-TN-ReemNeural", "ar", ["ذهب"], "gold"),
    ("trap_codes", "Notre usine est certifiée ISO 9001, en B2B, avec impression 3D", "fr-FR-DeniseNeural", "fr", [], "codes"),
]
VARIANTS = ("clean", "fast", "noisy")


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).casefold()


def entity_found(entity: str, text: str) -> bool:
    from backend.services.phonetics import arabic_consonant_skeleton
    if any("؀" <= ch <= "ۿ" for ch in entity):
        target = arabic_consonant_skeleton(entity)
        return any(arabic_consonant_skeleton(tok) == target for tok in text.replace("،", " ").split())
    return _strip_accents(entity) in _strip_accents(text)


async def _tts_bytes(text: str, voice: str, rate: str = "+0%") -> bytes:
    out = bytearray()
    async for chunk in edge_tts.Communicate(text=text, voice=voice, rate=rate).stream():
        if chunk["type"] == "audio":
            out.extend(chunk["data"])
    return bytes(out)


def _wav_bytes(samples: np.ndarray) -> bytes:
    pcm = np.clip(samples, -1.0, 1.0)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((pcm * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def build_clips() -> list[dict]:
    from backend.services.voice import _decode_audio_to_float32_16k
    rng = np.random.default_rng(7)
    clips = []
    for cid, text, voice, fam, ents, trap in CLIPS:
        clean = asyncio.run(_tts_bytes(text, voice))
        fast = asyncio.run(_tts_bytes(text, voice, rate="+20%"))
        pcm = _decode_audio_to_float32_16k(clean)
        rms = float(np.sqrt(np.mean(pcm ** 2))) or 1e-3
        noisy = _wav_bytes(pcm + rng.normal(0, rms / (10 ** (12 / 20)), pcm.size))  # SNR 12 dB
        for variant, data in (("clean", clean), ("fast", fast), ("noisy", noisy)):
            clips.append({"id": f"{cid}:{variant}", "base": cid, "text": text, "family": fam, "entities": ents, "trap": trap, "audio": data,
                          "name": "clip.wav" if variant == "noisy" else "clip.mp3"})
    clips.append({"id": "silence:2s", "base": "silence", "text": "", "family": None, "entities": [], "trap": "silence",
                  "audio": _wav_bytes(np.zeros(32000)), "name": "silence.wav"})
    clips.append({"id": "noise_floor:2s", "base": "noise_floor", "text": "", "family": None, "entities": [], "trap": "silence",
                  "audio": _wav_bytes(rng.normal(0, 0.004, 32000)), "name": "noise.wav"})
    return clips


def _free_port(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def start_server(port: int, data_dir: Path) -> subprocess.Popen:
    if not _free_port(port):
        raise SystemExit(f"Port {port} is busy")
    for name in ("afi.db", "dalila_ontology.ttl"):
        shutil.copy2(ROOT / "data" / name, data_dir / name)
    env = dict(os.environ, AFI_DB_PATH=str(data_dir / "afi.db"), ONTOLOGY_PATH=str(data_dir / "dalila_ontology.ttl"),
               ANALYTICS_DB_PATH=str(data_dir / "insights.db"), PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app_frontend:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 180
    while time.time() < deadline:
        try:
            ready = httpx.get(f"http://127.0.0.1:{port}/health/ready", timeout=2)
            # Wait for the startup Whisper warmup: requests during it are rejected with STT_BUSY by design.
            if ready.status_code in (200, 503) and ready.json().get("asr_warmed"):
                return proc
        except Exception:
            pass
        time.sleep(0.5)
    proc.kill()
    raise SystemExit("Benchmark server did not start")


def stt_http(client: httpx.Client, clip: dict) -> tuple[dict, float]:
    t0 = time.perf_counter()
    r = client.post("/api/voice/stt", files={"audio": (clip["name"], clip["audio"], "application/octet-stream")}, data={"lang": "auto"})
    return r.json(), (time.perf_counter() - t0) * 1000


def _snapshot(dirs: list[Path]) -> set[str]:
    seen = set()
    for d in dirs:
        for dirpath, dirnames, filenames in os.walk(d):
            dirnames[:] = [x for x in dirnames if x not in (".git", "node_modules", "__pycache__", ".pytest_cache", "dist")]
            seen.update(os.path.join(dirpath, f) for f in filenames)
    return seen


def _excluded(path: str, data_dir: Path) -> bool:
    """Files that are not audio: the server's own SQLite journal on its disposable DB copy, and the
    coding assistant's editor scratch area. Anything else new during the STT run is reported."""
    p = os.path.normcase(path)
    return (p.startswith(os.path.normcase(str(data_dir))) or os.path.normcase(os.sep + "claude" + os.sep + "bash-edit-diff") in p
            or os.path.normcase(os.sep + ".git" + os.sep) in p)


def bnf8_in_process(clips: list[dict]) -> dict:
    """Run transcribe_audio with every file-creating API instrumented (BNF8 proof)."""
    from backend.services import voice
    writes: list[str] = []
    real_open, real_mkstemp, real_ntf, real_tf = builtins.open, tempfile.mkstemp, tempfile.NamedTemporaryFile, tempfile.TemporaryFile

    def guard_open(file, mode="r", *a, **k):
        if any(m in mode for m in "wax+"):
            writes.append(f"open({file!s}, {mode})")
        return real_open(file, mode, *a, **k)

    def guard(name, real):
        def inner(*a, **k):
            writes.append(name)
            return real(*a, **k)
        return inner

    builtins.open, tempfile.mkstemp = guard_open, guard("mkstemp", real_mkstemp)
    tempfile.NamedTemporaryFile, tempfile.TemporaryFile = guard("NamedTemporaryFile", real_ntf), guard("TemporaryFile", real_tf)
    try:
        for clip in clips:
            voice.transcribe_audio(clip["audio"], filename=clip["name"], lang_hint="auto")
    finally:
        builtins.open, tempfile.mkstemp, tempfile.NamedTemporaryFile, tempfile.TemporaryFile = real_open, real_mkstemp, real_ntf, real_tf
    return {"clips": len(clips), "file_writes": writes}


TTS_CASES = [
    ("fr", "latin", "**Voici 2 zones** : [[ZONE:930209:MGHIRA III]] — **100 DT/m²**, lots de 2 000 m² à 12 km du port.\n- Usine certifiée ISO9001 en B2B.\n- Détails : https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/ et https://www.afi.nat.tn\nContact : amel@example.invalid, 22 123 456.\n[[CHOIX:Estimer le coût]]"),
    ("en", "latin", "**Two zones found**: [[ZONE:930209:MGHIRA III]] at **100 DT/m²**, plots of 2,000 m², 12 km from the port. ISO9001 certified, B2B and 3D printing ready. See https://www.afi.nat.tn. Contact John Smith at john@example.invalid."),
    ("ar", "arabic", "**وجدت لك منطقتين**: [[ZONE:930209:MGHIRA III]] بسعر **100 DT/m²**، مساحة 2000 m². المزيد على https://www.afi.nat.tn — للتواصل: 22123456."),
    ("tn", "arabic", "لقيتلك [[ZONE:930209:MGHIRA III]] بـ 100 DT/m² و مساحة 2000 m²، شهادة ISO9001. شوف https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/ وكلمني على 22123456."),
    ("tn", "arabizi", "Marhba bik! Fi [[ZONE:930209:MGHIRA III]] el soum 100 DT/m² w el 9at3a 2000 m2. ISO9001 w B2B. Chouf https://www.afi.nat.tn w kallemni 22123456."),
]


def tts_http(client: httpx.Client, lang: str, script: str, text: str) -> dict:
    t0 = time.perf_counter()
    first = None
    body = bytearray()
    with client.stream("POST", "/api/voice/tts", json={"text": text, "lang": lang, "script": script}) as r:
        ctype = r.headers.get("content-type", "")
        for chunk in r.iter_bytes():
            if chunk and first is None:
                first = (time.perf_counter() - t0) * 1000
            body.extend(chunk)
        headers = dict(r.headers)
    total = (time.perf_counter() - t0) * 1000
    data = bytes(body)
    valid_mp3 = "audio" in ctype and len(data) > 0 and (data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0))
    return {"content_type": ctype, "bytes": len(data), "valid_mp3": valid_mp3, "client_ttfb_ms": round(first or total, 1),
            "client_total_ms": round(total, 1), "x_first_audible_ms": headers.get("x-first-audible-ms"), "x_cache": headers.get("x-cache", "n/a")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=8002)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    data_dir = out / f"data_{args.label}"
    data_dir.mkdir(exist_ok=True)

    print(f"[{args.label}] synthesizing clips in memory...", flush=True)
    clips = build_clips()

    from backend.services.voice import prepare_tts_text
    spoken = [{"lang": l, "script": s, "input": t, "spoken": prepare_tts_text(t, lang=l, script=s)} for l, s, t in TTS_CASES]

    server = start_server(args.port, data_dir)
    print(f"[{args.label}] isolated server ready; measuring warm HTTP requests...", flush=True)
    watch = [Path(tempfile.gettempdir()), ROOT]
    try:
        client = httpx.Client(base_url=f"http://127.0.0.1:{args.port}", timeout=60)
        stt_http(client, clips[0])  # warm-up (model load), excluded from latency
        before_files = _snapshot(watch)
        rows = []
        for clip in clips:
            res, ms = stt_http(client, clip)
            text = res.get("text") or ""
            raw = res.get("raw_text") or ""
            unc = res.get("uncertainty") or {}
            fam_ok = None
            if clip["family"]:
                det = res.get("detected_lang")
                fam_ok = (det in ("ar", "tn")) if clip["family"] == "ar" else det == clip["family"]
            ents = {e: entity_found(e, text) for e in clip["entities"]}
            corruption = False
            if clip["trap"] == "gold":
                # Corruption = OUR mapper rewrote the trap (an ASR mishearing of noisy audio is not a corruption).
                corruption = bool(unc.get("phonetic_recoveries")) or any(entity_found(g, text) for g in ("السبيخة", "سبيخة"))
            elif clip["trap"] == "codes":
                corruption = bool(unc.get("phonetic_recoveries"))
            elif clip["trap"] == "silence":
                corruption = bool(res.get("ok")) or bool(text)
            rows.append({"id": clip["id"], "expected": clip["text"], "ok": res.get("ok"), "text": text, "raw_text": raw,
                         "detected_lang": res.get("detected_lang"), "lang_ok": fam_ok, "entities": ents, "false_corruption": corruption,
                         "needs_confirmation": unc.get("needs_confirmation"), "suggested": unc.get("suggested_correction"),
                         "latency_ms": round(ms, 1), "server_latency_ms": res.get("latency_ms"), "passes": res.get("decode_passes"),
                         "error_code": res.get("error_code")})
            print(f"  {clip['id']:<22} {ms:7.0f} ms  lang={res.get('detected_lang')!s:<3} ok={res.get('ok')!s:<5} {text[:70]}", flush=True)
        new_files = sorted(p for p in _snapshot(watch) - before_files if not _excluded(p, data_dir))

        tts_rows = []
        for case, sp in zip(TTS_CASES, spoken):
            cold = tts_http(client, *case)
            warm = tts_http(client, *case)
            tts_rows.append({**sp, "cold": cold, "repeat": warm})
            print(f"  TTS {case[0]}/{case[1]:<7} cold ttfb={cold['client_ttfb_ms']:6.0f} ms total={cold['client_total_ms']:6.0f} | repeat ttfb={warm['client_ttfb_ms']:6.0f} ms cache={warm['x_cache']} mp3={cold['valid_mp3']}", flush=True)
    finally:
        server.terminate()
        server.wait(timeout=20)

    print(f"[{args.label}] BNF8 in-process check...", flush=True)
    bnf8 = bnf8_in_process([c for c in clips if c["id"].endswith(":clean")][:4] + clips[-2:])

    speech_rows = [r for r in rows if r["lang_ok"] is not None]
    lat = sorted(r["latency_ms"] for r in rows)
    ent_total = sum(len(r["entities"]) for r in rows)
    ent_hit = sum(v for r in rows for v in r["entities"].values())
    summary = {
        "label": args.label,
        "clips": len(rows),
        "language_accuracy_pct": round(100 * sum(bool(r["lang_ok"]) for r in speech_rows) / len(speech_rows), 1),
        "entity_recovery_pct": round(100 * ent_hit / ent_total, 1) if ent_total else None,
        "false_corruptions": sum(r["false_corruption"] for r in rows),
        "avg_latency_ms": round(statistics.mean(lat), 1),
        "p95_latency_ms": round(lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))], 1),
        "max_latency_ms": max(lat),
        "silence_rejected": all(not r["ok"] for r in rows if r["id"].startswith(("silence", "noise_floor"))),
        "bnf8_file_writes_in_process": len(bnf8["file_writes"]),
        "bnf8_new_files_during_http_run": new_files,
        "tts_cold_ttfb_ms_avg": round(statistics.mean(t["cold"]["client_ttfb_ms"] for t in tts_rows), 1),
        "tts_repeat_ttfb_ms_avg": round(statistics.mean(t["repeat"]["client_ttfb_ms"] for t in tts_rows), 1),
        "tts_all_valid_mp3": all(t["cold"]["valid_mp3"] and t["repeat"]["valid_mp3"] for t in tts_rows),
    }
    (out / f"speech_bench_{args.label}.json").write_text(json.dumps({"summary": summary, "stt": rows, "tts": tts_rows, "bnf8": bnf8},
                                                                    ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
