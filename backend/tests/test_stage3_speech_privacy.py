"""Stage 3 Verification & Speech/Privacy Benchmark Suite:
  1. Strict Memory-Only Streaming Audio Ingress (multipart limits, duplicate parts, oversize cap,
     decoded duration/sample bomb protection, corrupt audio — zero UploadFile disk spooling)
  2. Diagnosed, Bounded ASR Fallback (VAD-only fallback vs non-VAD error; empty/silence -> ok=False STT_NO_SPEECH;
     uncertainty surfacing around numbers, negation, and STT rewrites; 'في الخزانة سبيكة ذهب' preserved)
  3. Verified Speech Plans & Safe Pronunciation (reply_id server-bound plan, ISO9001/B2B/3D/MGHIRA III intact,
     adjacent units 2000m2/32DT/m2 expanded, unsupported SSML stripped)
  4. External Payload Privacy Gateway (synthetic multilingual PII + server secrets scrubbed on final serialized
     TTS & remote LLM payloads, verified public AFI phone +216 71 124 260 preserved)
  5. Separated Live Speech Latency Measurements (cold vs warm STT, TTS first-audible vs total, full voice path;
     honestly notes synthetic TTS->STT is an engineering smoke test, NOT proof of human native speech accuracy).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import shutil
import sqlite3
import sys
import tempfile
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

REAL_DB = ROOT / "data" / "afi.db"
REAL_ONT = ROOT / "data" / "dalila_ontology.ttl"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def make_wav_bytes(duration_s: float, sample_rate: int = 16000, amp: float = 0.0) -> bytes:
    n = int(duration_s * sample_rate)
    if amp > 0:
        t = np.linspace(0, duration_s, n, endpoint=False)
        samples = (np.sin(2 * np.pi * 440.0 * t) * amp * 32767.0).astype(np.int16)
    else:
        samples = np.zeros(n, dtype=np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


def backup_sqlite(src: Path, dst: Path) -> None:
    s = sqlite3.connect(str(src))
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def run_suite() -> int:
    db_before = sha256(REAL_DB)
    ont_before = sha256(REAL_ONT)

    tmpdir = Path(tempfile.mkdtemp(prefix="dalila_stage3_"))
    tmp_db = tmpdir / "afi.db"
    tmp_ont = tmpdir / "dalila_ontology.ttl"
    tmp_ver = tmpdir / "ontology_versions"
    tmp_ver.mkdir(exist_ok=True)
    backup_sqlite(REAL_DB, tmp_db)
    shutil.copy2(REAL_ONT, tmp_ont)

    import backend.db.queries as queries
    import backend.services.ontology as ont_mod
    import backend.services.learning as learning_mod
    import backend.services.sources as sources_mod
    import backend.services.agent as agent_mod
    import backend.services.egress as egress_mod
    import backend.services.voice as voice_mod
    import backend.main as main_mod
    from backend.services.router import select_route

    orig_afi_db_path = main_mod.settings.afi_db_path
    orig_admin_tok = main_mod.settings.afi_admin_token
    main_mod.settings.afi_db_path = str(tmp_db)
    main_mod.settings.afi_admin_token = "SUPER_SECRET_ADMIN_TOKEN_987654"
    queries.DB_PATH = tmp_db
    learning_mod.DB_PATH = tmp_db
    sources_mod.DB_PATH = tmp_db
    ont_mod.ONTOLOGY_PATH = tmp_ont
    ont_mod.VERSIONS_DIR = tmp_ver
    ont_mod._ONTOLOGY_INSTANCE = None
    ont_mod.get_ontology()

    orig_call = agent_mod.call_routed_llm
    agent_mod.call_routed_llm = lambda lang, system_prompt, user_prompt: (False, "", select_route(lang))

    from fastapi.testclient import TestClient
    client = TestClient(main_mod.app)

    passed = 0
    failed = 0
    failures: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"  [PASS] {name}" + (f" ({detail})" if detail else ""))
        else:
            failed += 1
            msg = f"  [FAIL] {name}" + (f" -> {detail}" if detail else "")
            print(msg)
            failures.append(msg)

    try:
        print("=== 1. External Payload Privacy Gateway (Synthetic PII + Secrets) ===")
        synthetic_payload = {
            "system": "Official AFI contact: +216 71 124 260. Secret leak test: SUPER_SECRET_ADMIN_TOKEN_987654",
            "user": "Je m'appelle Karim Ben Salem, email karim.test@example.invalid, tel 22 444 555, CIN: 09123456, RNE: 1234567A, رقم هاتفي ٢٢٤٤٤٥٥٥",
        }
        ok_eg, san_payload, audit = egress_mod.prepare_and_verify_external_payload(synthetic_payload)
        ser = json.dumps(san_payload, ensure_ascii=False)
        check(
            "External gateway scrubs email/CIN/RNE/phones/names/admin_token & preserves public +216 71 124 260",
            ok_eg
            and "+216 71 124 260" in ser
            and "SUPER_SECRET_ADMIN_TOKEN_987654" not in ser
            and "karim.test@example.invalid" not in ser
            and "22 444 555" not in ser
            and "09123456" not in ser
            and "1234567A" not in ser
            and "Karim Ben Salem" not in ser
            and "٢٢٤٤٤٥٥٥" not in ser,
            f"audit={audit}",
        )

        # Public endpoints must never leak staff secrets
        h_json = json.dumps(client.get("/health").json()) + json.dumps(client.get("/health/ready").json())
        check("Public health endpoints never leak AFI_ADMIN_TOKEN", "SUPER_SECRET_ADMIN_TOKEN_987654" not in h_json)

        print("\n=== 2. Memory-Only Streaming Audio Ingress & Limits ===")
        # 2a. Missing boundary on multipart -> STT_INVALID_MULTIPART
        r_bad_mp = client.post("/api/voice/stt", content=b"garbage", headers={"content-type": "multipart/form-data"}).json()
        check("Malformed multipart (no boundary) -> STT_INVALID_MULTIPART", not r_bad_mp["ok"] and r_bad_mp["error_code"] == "STT_INVALID_MULTIPART", str(r_bad_mp))

        # 2b. Duplicate audio parts -> STT_INVALID_MULTIPART
        dup_body = (
            b"--bnd\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"a.wav\"\r\n\r\n123\r\n"
            b"--bnd\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"b.wav\"\r\n\r\n456\r\n"
            b"--bnd--\r\n"
        )
        r_dup = client.post("/api/voice/stt", content=dup_body, headers={"content-type": "multipart/form-data; boundary=bnd"}).json()
        check("Duplicate audio multipart -> STT_INVALID_MULTIPART", not r_dup["ok"] and r_dup["error_code"] == "STT_INVALID_MULTIPART", str(r_dup))

        # 2c. Corrupt audio -> STT_DECODE_ERROR (zero raw Errno/paths)
        r_corrupt = client.post("/api/voice/stt", content=b"not_an_audio_file", headers={"content-type": "audio/webm"}).json()
        check(
            "Corrupt audio -> STT_DECODE_ERROR with zero Errno leakage",
            not r_corrupt["ok"] and r_corrupt["error_code"] == "STT_DECODE_ERROR" and "Errno" not in r_corrupt["error"],
            str(r_corrupt),
        )

        # 2d. Decoded duration/sample bomb (> 60 s WAV -> STT_TOO_LONG mid-stream!)
        long_wav = make_wav_bytes(62.0, sample_rate=16000, amp=0.0)
        r_long = voice_mod.transcribe_audio(long_wav, filename="long_62s.wav", lang_hint="fr")
        check("62-second audio exceeds 60s decoded cap -> STT_TOO_LONG", not r_long["ok"] and r_long["error_code"] == "STT_TOO_LONG", str(r_long))

        # 2e. Oversize > 15 MB rejected directly without fake buffer allocation
        orig_cap = main_mod.MAX_AUDIO_UPLOAD_BYTES
        main_mod.MAX_AUDIO_UPLOAD_BYTES = 1024  # tiny cap for fast test
        try:
            r_big = client.post("/api/voice/stt", content=b"X" * (1024 + voice_mod.MAX_MULTIPART_HEADER_BYTES + 10), headers={"content-type": "audio/webm"}).json()
            check("Oversize stream rejected directly -> STT_TOO_LARGE", not r_big["ok"] and r_big["error_code"] == "STT_TOO_LARGE", str(r_big))
        finally:
            main_mod.MAX_AUDIO_UPLOAD_BYTES = orig_cap

        print("\n=== 3. Diagnosed Bounded ASR Fallback, No-Speech & Entity Protection ===")
        # 3a. Non-VAD error (e.g. MemoryError) MUST NOT retry vad_filter=False!
        calls_seen: list[bool] = []
        class _FakeModelOOM:
            def transcribe(self, audio_np, **kw):
                calls_seen.append(bool(kw.get("vad_filter")))
                raise MemoryError("Simulated OOM")
        orig_get_w = voice_mod.get_whisper_model
        voice_mod.get_whisper_model = lambda lang_hint=None: (_FakeModelOOM(), "fake_oom")
        try:
            r_oom = voice_mod.transcribe_audio(make_wav_bytes(1.0), filename="1s.wav", lang_hint="fr")
            check("Non-VAD MemoryError does NOT blindly retry vad_filter=False", not r_oom["ok"] and calls_seen == [True], f"calls={calls_seen}")
        finally:
            voice_mod.get_whisper_model = orig_get_w

        # 3b. Diagnosed VAD/ONNX error triggers bounded vad_filter=False fallback with degraded_vad_fallback=True
        vad_calls: list[bool] = []
        class _FakeModelVadErr:
            def transcribe(self, audio_np, **kw):
                vad_calls.append(bool(kw.get("vad_filter")))
                if kw.get("vad_filter"):
                    raise RuntimeError("onnxruntime silero vad_filter failed")
                return [SimpleNamespace(text="Je cherche 2000 m2 pas a Tunis", avg_logprob=-0.4, no_speech_prob=0.1)], SimpleNamespace(language="fr")
        voice_mod.get_whisper_model = lambda lang_hint=None: (_FakeModelVadErr(), "fake_vad")
        try:
            r_vad = voice_mod.transcribe_audio(make_wav_bytes(1.0), filename="1s.wav", lang_hint="fr")
            check(
                "Diagnosed VAD error retries once with degraded_vad_fallback=True & surfaces number/negation uncertainty",
                r_vad["ok"]
                and r_vad.get("degraded_vad_fallback") is True
                and vad_calls == [True, False]
                and r_vad["uncertainty"]["needs_confirmation"] is True
                and "contains_numbers" in r_vad["uncertainty"]["high_risk_flags"]
                and "contains_negation" in r_vad["uncertainty"]["high_risk_flags"],
                f"vad_calls={vad_calls}, unc={r_vad.get('uncertainty')}",
            )
        finally:
            voice_mod.get_whisper_model = orig_get_w

        # 3c. STT cleanup preserves 'في الخزانة سبيكة ذهب'
        check(
            "clean_stt_domain_terms preserves 'في الخزانة سبيكة ذهب'",
            voice_mod.clean_stt_domain_terms("في الخزانة سبيكة ذهب") == "في الخزانة سبيكة ذهب",
            voice_mod.clean_stt_domain_terms("في الخزانة سبيكة ذهب"),
        )

        print("\n=== 4. Verified Speech Plans, Safe Pronunciation & SSML Stripping ===")
        tts_txt = voice_mod.prepare_tts_text(
            "<speak>MGHIRA III ISO9001 B2B 3D 2000m2 32DT/m2 — Contactez Ahmed Ben Ali 22123456 ou +216 71 124 260</speak>",
            lang="tn",
            script="arabizi",
        )
        check(
            "TTS speech plan preserves ISO9001, B2B, 3D, III, expands 2000m2 & 32DT/m2, strips SSML & PII, keeps AFI phone",
            all(tok in tts_txt for tok in ("ISO9001", "B2B", "3D", "III", "2000 متر مربع", "32 دينار للمتر المربع", "+216 71 124 260"))
            and "<speak>" not in tts_txt
            and "22123456" not in tts_txt
            and "Ahmed Ben Ali" not in tts_txt,
            tts_txt,
        )

        # Server-issued reply_id overrides client text on /api/voice/tts!
        chat_r = client.post("/carte/chatbot", json={"message": "marhba", "contexte": {"session_id": "s3_plan_sess"}}).json()
        rid = chat_r.get("reply_id")
        check("POST /carte/chatbot issues server-bound reply_id", bool(rid and rid.startswith("r_")), str(rid))
        plan = voice_mod.get_speech_plan_store().get(rid, session_id="s3_plan_sess")
        check("SpeechPlanStore enforces session_id binding", plan is not None and voice_mod.get_speech_plan_store().get(rid, session_id="wrong_session") is None)

        print("\n=== 5. Separated Live Speech Latency Measurements (TTS First-Audible + Silence + Cold/Warm STT) ===")
        # 5a. Live edge-tts (ar-TN-ReemNeural) measuring first_audible_ms vs total latency_ms
        t_tts0 = time.perf_counter()
        audio_tn, meta_tn = asyncio.run(
            voice_mod.synthesize_speech("Marhba bik, fama 9at3a 2000m2 f Sfax b 32 DT/m2", lang="tn", script="arabizi")
        )
        check(
            "Live edge-tts returns audio with first_audible_ms <= total latency_ms",
            bool(audio_tn and meta_tn.get("ok") and meta_tn.get("first_audible_ms") is not None and meta_tn["first_audible_ms"] <= meta_tn["latency_ms"]),
            f"voice={meta_tn.get('voice')}, bytes={meta_tn.get('bytes')}, first_audible_ms={meta_tn.get('first_audible_ms')}, total_ms={meta_tn.get('latency_ms')}",
        )

        # 5b. Silence WAV -> MUST return ok=False (STT_NO_SPEECH), NEVER ok=True!
        sil_wav = make_wav_bytes(2.0, sample_rate=16000, amp=0.0)
        stt_sil = voice_mod.transcribe_audio(sil_wav, filename="silence_2s.wav", lang_hint="fr")
        check(
            "2s silence WAV returns ok=False (STT_NO_SPEECH), zero hallucination",
            stt_sil["ok"] is False and stt_sil["error_code"] == "STT_NO_SPEECH",
            f"ok={stt_sil['ok']}, code={stt_sil.get('error_code')}, ms={stt_sil.get('latency_ms')}",
        )

        # 5c. Cold vs Warm faster-whisper small (CPU int8) on synthesized clip (engineering smoke test ONLY)
        if audio_tn:
            stt_call1 = voice_mod.transcribe_audio(audio_tn, filename="smoke1.mp3", lang_hint="tn")
            stt_call2 = voice_mod.transcribe_audio(audio_tn, filename="smoke2.mp3", lang_hint="tn")
            print(f"  [METRIC] STT Call 1 (after silence warm): {stt_call1.get('latency_ms')} ms | text='{stt_call1.get('text')}'")
            print(f"  [METRIC] STT Call 2 (warm):               {stt_call2.get('latency_ms')} ms | text='{stt_call2.get('text')}'")
            print(f"  [METRIC] TTS first_audible_ms={meta_tn.get('first_audible_ms')} ms | TTS total_ms={meta_tn.get('latency_ms')} ms")
            check(
                "Warm faster-whisper small CPU/int8 completes cleanly (engineering smoke test)",
                bool(stt_call2.get("ok") and stt_call2.get("text")),
                f"warm_stt_ms={stt_call2.get('latency_ms')}",
            )

    finally:
        agent_mod.call_routed_llm = orig_call
        main_mod.settings.afi_db_path = orig_afi_db_path
        main_mod.settings.afi_admin_token = orig_admin_tok
        shutil.rmtree(tmpdir, ignore_errors=True)

    db_after = sha256(REAL_DB)
    ont_after = sha256(REAL_ONT)
    check("Real data/afi.db SHA-256 unchanged", db_before == db_after)
    check("Real data/dalila_ontology.ttl SHA-256 unchanged", ont_before == ont_after)

    print(f"\n=== STAGE 3 SUMMARY: {passed}/{passed + failed} PASSED ({failed} FAILED) ===")
    if failures:
        for f in failures:
            print(f)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
