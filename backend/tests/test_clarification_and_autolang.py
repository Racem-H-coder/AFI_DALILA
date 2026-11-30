"""Focused Verification for Problem A (Proactive Clarification) & Problem B (True Auto Language/Script Detection).

Runs strictly on disposable copies of data/afi.db (sqlite3.backup) and data/dalila_ontology.ttl,
and verifies real production file SHA-256 hashes remain 100% unchanged.
"""

from __future__ import annotations

import hashlib
import io
import shutil
import sqlite3
import sys
import tempfile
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


def backup_sqlite(src: Path, dst: Path) -> None:
    s = sqlite3.connect(str(src))
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def make_wav_bytes(duration_s: float = 0.5) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(np.zeros(int(duration_s * 16000), dtype=np.int16).tobytes())
    return buf.getvalue()


def run_suite() -> int:
    db_before = sha256(REAL_DB)
    ont_before = sha256(REAL_ONT)

    tmpdir = Path(tempfile.mkdtemp(prefix="dalila_ab_"))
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
    import backend.services.session_state as ss_mod
    import backend.services.voice as voice_mod
    import backend.main as main_mod
    from backend.services.router import select_route

    orig_afi_db_path = main_mod.settings.afi_db_path
    main_mod.settings.afi_db_path = str(tmp_db)
    queries.DB_PATH = tmp_db
    learning_mod.DB_PATH = tmp_db
    sources_mod.DB_PATH = tmp_db
    ont_mod.ONTOLOGY_PATH = tmp_ont
    ont_mod.VERSIONS_DIR = tmp_ver
    ont_mod._ONTOLOGY_INSTANCE = None
    ont_mod.get_ontology()
    ss_mod.get_session_store().clear()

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
        print("=== Problem A & B — Proactive Clarification + Auto Language/Script ===")

        # 1. "nheb ardh" with lang="auto"
        r1 = client.post("/carte/chatbot", json={"message": "nheb ardh", "lang": "auto", "contexte": {"session_id": "ab_1"}}).json()
        check(
            '1. "nheb ardh" -> tn/arabizi, asks wilaya & project/surface, no "no info"',
            r1["detected_lang"] == "tn"
            and r1["script"] == "arabizi"
            and r1["rtl"] is False
            and r1["action"] == "guided_onboarding"
            and "wilaya" in r1["message"].lower()
            and "ma 3andich ma3louma" not in r1["message"].lower()
            and len(r1.get("choices", [])) >= 2,
            f"lang={r1['detected_lang']}/{r1['script']} action={r1['action']} msg={r1['message'][:90]!r}",
        )

        # 1b. "ardh" standalone
        r1b = client.post("/carte/chatbot", json={"message": "ardh", "lang": "auto", "contexte": {"session_id": "ab_1b"}}).json()
        check(
            '1b. "ardh" -> tn/arabizi, asks clarifying question',
            r1b["detected_lang"] == "tn" and r1b["script"] == "arabizi" and r1b["action"] == "guided_onboarding" and "wilaya" in r1b["message"].lower(),
            f"lang={r1b['detected_lang']}/{r1b['script']} action={r1b['action']}",
        )

        # 2. "je cherche un terrain" with lang="auto"
        r2 = client.post("/carte/chatbot", json={"message": "je cherche un terrain", "lang": "auto", "contexte": {"session_id": "ab_2"}}).json()
        check(
            '2. "je cherche un terrain" -> fr/latin, asks gouvernorat/superficie/activité in French',
            r2["detected_lang"] == "fr"
            and r2["script"] == "latin"
            and r2["action"] == "guided_onboarding"
            and "gouvernorat" in r2["message"].lower()
            and "ne dispose pas" not in r2["message"].lower()
            and len(r2.get("choices", [])) >= 2,
            f"lang={r2['detected_lang']}/{r2['script']} msg={r2['message'][:90]!r}",
        )

        # 3. "نحب أرض صناعية" with lang="auto"
        r3 = client.post("/carte/chatbot", json={"message": "نحب أرض صناعية", "lang": "auto", "contexte": {"session_id": "ab_3"}}).json()
        check(
            '3. "نحب أرض صناعية" -> tn/arabic (rtl=True), asks in Tunisian Arabic script',
            r3["detected_lang"] == "tn"
            and r3["script"] == "arabic"
            and r3["rtl"] is True
            and r3["action"] == "guided_onboarding"
            and "ولاية" in r3["message"]
            and "لا تتوفر" not in r3["message"]
            and len(r3.get("choices", [])) >= 2,
            f"lang={r3['detected_lang']}/{r3['script']} rtl={r3['rtl']} msg={r3['message'][:80]!r}",
        )

        # 4. "I need industrial land" with lang="auto"
        r4 = client.post("/carte/chatbot", json={"message": "I need industrial land", "lang": "auto", "contexte": {"session_id": "ab_4"}}).json()
        check(
            '4. "I need industrial land" -> en/latin, asks governorate/area/activity in English',
            r4["detected_lang"] == "en"
            and r4["script"] == "latin"
            and r4["action"] == "guided_onboarding"
            and "governorate" in r4["message"].lower()
            and "do not have" not in r4["message"].lower()
            and len(r4.get("choices", [])) >= 2,
            f"lang={r4['detected_lang']}/{r4['script']} msg={r4['message'][:90]!r}",
        )

        # 5. Multi-turn follow-up: Turn 1 "nheb ardh" -> Turn 2 "sfax" -> keeps tn/arabizi & returns Sfax zones
        mt_sid = "ab_mt_sfax"
        mt1 = client.post("/carte/chatbot", json={"message": "nheb ardh", "lang": "auto", "contexte": {"session_id": mt_sid}}).json()
        mt2 = client.post(
            "/carte/chatbot",
            json={
                "message": "sfax",
                "lang": "auto",
                "history": [
                    {"role": "user", "content": "nheb ardh"},
                    {"role": "assistant", "content": mt1["message"]},
                ],
                "contexte": {"session_id": mt_sid},
            },
        ).json()
        check(
            '5. Multi-turn "nheb ardh" -> "sfax" keeps tn/arabizi & returns grounded Sfax zones',
            mt1["detected_lang"] == "tn"
            and mt1["script"] == "arabizi"
            and mt2["detected_lang"] == "tn"
            and mt2["script"] == "arabizi"
            and mt2["action"] == "lot_search"
            and len(mt2.get("zones", [])) >= 1
            and any("sfax" in (z.get("governorate_fr") or "").lower() for z in mt2["zones"]),
            f"t2_lang={mt2['detected_lang']}/{mt2['script']} action={mt2['action']} zones={len(mt2.get('zones', []))}",
        )

        # 6. Vague / out-of-scope fallback asks clarifying question instead of dead-end "Ma 3andich ma3louma"
        r6 = client.post("/carte/chatbot", json={"message": "blabla chnoua el 7kaya?", "lang": "auto", "contexte": {"session_id": "ab_6"}}).json()
        check(
            "6. Vague Derja fallback asks clarifying question + choices (no dead-end)",
            r6["detected_lang"] == "tn"
            and "ma 3andich ma3louma" not in r6["message"].lower()
            and "?" in r6["message"]
            and len(r6.get("choices", [])) >= 2,
            f"action={r6['action']} msg={r6['message'][:95]!r}",
        )

        # 7. Off-topic personal request still politely redirects while preserving guardrail
        r7 = client.post("/carte/chatbot", json={"message": "Comment renouveler mon passeport ?", "lang": "auto", "contexte": {"session_id": "ab_7"}}).json()
        check(
            "7. Off-topic personal request politely redirects to AFI industrial projects",
            r7["action"] == "out_of_scope" and "afi" in r7["message"].lower() and len(r7.get("choices", [])) >= 2,
            f"msg={r7['message'][:95]!r}",
        )

        # 8. Prohibition guardrail still rock-solid (Mghira III huilerie Art. 42)
        r8 = client.post("/carte/chatbot", json={"message": "najem n7ot ma3sret zit f mghira 3?", "lang": "auto", "contexte": {"session_id": "ab_8"}}).json()
        check(
            "8. Mghira III huilerie prohibition preserved (verdict=prohibited, Art. 42)",
            r8["action"] == "activity_check" and r8.get("activity_verdict") == "prohibited" and "42" in r8["message"],
            f"verdict={r8.get('activity_verdict')}",
        )

        # 9. /api/voice/stt with lang="auto" returns detected_lang, script, and rtl
        orig_get_w = voice_mod.get_whisper_model
        class _FakeWhisperAuto:
            def transcribe(self, audio_np, **kw):
                assert kw.get("language") is None, f"Expected language=None for auto, got {kw.get('language')}"
                return [SimpleNamespace(text="نحب قطعة أرض في صفاقس", avg_logprob=-0.2, no_speech_prob=0.05)], SimpleNamespace(language="ar")
        voice_mod.get_whisper_model = lambda lang_hint=None: (_FakeWhisperAuto(), "fake_auto")
        try:
            r_stt = client.post("/api/voice/stt?lang=auto", content=make_wav_bytes(), headers={"content-type": "audio/wav"}).json()
            check(
                '9. POST /api/voice/stt?lang=auto auto-detects tn/arabic + returns script & rtl',
                r_stt["ok"] is True
                and r_stt["detected_lang"] == "tn"
                and r_stt["script"] == "arabic"
                and r_stt["rtl"] is True,
                str({k: r_stt.get(k) for k in ("ok", "detected_lang", "script", "rtl", "text")}),
            )
        finally:
            voice_mod.get_whisper_model = orig_get_w

    finally:
        agent_mod.call_routed_llm = orig_call
        main_mod.settings.afi_db_path = orig_afi_db_path
        shutil.rmtree(tmpdir, ignore_errors=True)

    db_after = sha256(REAL_DB)
    ont_after = sha256(REAL_ONT)
    check("Real data/afi.db SHA-256 unchanged", db_before == db_after)
    check("Real data/dalila_ontology.ttl SHA-256 unchanged", ont_before == ont_after)

    print(f"\n=== PROBLEM A & B SUMMARY: {passed}/{passed + failed} PASSED ({failed} FAILED) ===")
    if failures:
        for f in failures:
            print(f)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
