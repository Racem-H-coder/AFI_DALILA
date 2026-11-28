"""End-to-end verification of the RTX 3050-friendly Tunisian Derja Text + Speech Pipeline.

Runs strictly on disposable copies of data/afi.db and data/dalila_ontology.ttl (SHA-256 verified).
Tests:
  1. Lexicon integrity (data/derja_lexicon.json < 2 MB) & < 2 ms CPU normalizer speed
  2. 25 diverse Tunisian Derja TEXT queries (Arabizi, Arabic-script Derja, 3-script mix, MSA control)
  3. Live Tunisian Speech Pipeline:
     - Lexicon-backed arabizi_to_arabic() for edge-tts (ar-TN-ReemNeural)
     - Post-STT Tunisian domain cleanup (clean_stt_domain_terms)
     - Live edge-tts (ar-TN-ReemNeural) -> in-memory faster-whisper small (CPU int8) round-trip
"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

REAL_DB = ROOT / "data" / "afi.db"
REAL_ONT = ROOT / "data" / "dalila_ontology.ttl"
LEXICON_PATH = ROOT / "data" / "derja_lexicon.json"


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run_suite() -> int:
    db_before = sha256(REAL_DB)
    ont_before = sha256(REAL_ONT)

    tmpdir = Path(tempfile.mkdtemp(prefix="dalila_derja_test_"))
    tmp_db = tmpdir / "afi.db"
    tmp_ont = tmpdir / "dalila_ontology.ttl"
    tmp_ver = tmpdir / "ontology_versions"
    tmp_ver.mkdir(exist_ok=True)
    shutil.copy2(REAL_DB, tmp_db)
    shutil.copy2(REAL_ONT, tmp_ont)

    import backend.db.queries as queries
    import backend.services.ontology as ont_mod
    import backend.services.learning as learning_mod
    import backend.services.sources as sources_mod
    import backend.services.agent as agent_mod
    import backend.services.derja as derja_mod
    import backend.services.language as lang_mod
    import backend.services.voice as voice_mod
    import backend.main as main_mod

    # Point ALL DB & ontology paths to disposable copies (including settings.afi_db_path!)
    orig_afi_db_path = main_mod.settings.afi_db_path
    main_mod.settings.afi_db_path = str(tmp_db)
    queries.DB_PATH = tmp_db
    learning_mod.DB_PATH = tmp_db
    sources_mod.DB_PATH = tmp_db
    ont_mod.ONTOLOGY_PATH = tmp_ont
    ont_mod.VERSIONS_DIR = tmp_ver
    ont_mod._ONTOLOGY_INSTANCE = None
    ont_mod.get_ontology()

    # Keep text tests deterministic & fast (no LLM wait needed to verify Derja NLU + routing + templates)
    orig_call = agent_mod.call_routed_llm
    from backend.services.router import select_route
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
        print("=== 1. Lexicon & CPU Normalizer Benchmark (< 2 ms) ===")
        check("derja_lexicon.json exists & < 2 MB", LEXICON_PATH.exists() and LEXICON_PATH.stat().st_size < 2 * 1024 * 1024, f"{LEXICON_PATH.stat().st_size / 1024:.1f} KB")
        # Warm load
        derja_mod.normalize_tunisian_query("najem n7ot ma3sret zit f mghira 3?")
        sample_queries = [
            "najem n7ot ma3sret zit f mghira 3?",
            "win a5ess zone f tounes?",
            "7achti b 9at3a 2000m2 f ben arous wala sfks",
            "salam 3andi 50 melyoun w n7eb na3mel projet sghir",
            "شكون يعاونني في التمويل",
            "barchaaaa flous lezem? kifesh na3mel raf3 el yad?",
        ]
        t0 = time.perf_counter()
        iters = 200
        for _ in range(iters):
            for q in sample_queries:
                derja_mod.normalize_tunisian_query(q)
        avg_ms = ((time.perf_counter() - t0) * 1000.0) / (iters * len(sample_queries))
        check("normalize_tunisian_query avg < 2 ms CPU", avg_ms < 2.0, f"{avg_ms:.3f} ms/query")

        # Orthography & phonetic normalization check
        ortho = derja_mod.normalize_orthography("barchaaaa kifesh a5ess ma3sra sfks")
        check("orthography normalizer", "barcha" in ortho and "kifech" in ortho and "ar5es" in ortho and "ma3sret" in ortho and "sfax" in ortho, ortho)

        print("\n=== 2. 25 Diverse Tunisian Derja TEXT Queries ===")
        cases = [
            # (id, message, expected_lang, expected_script, assertion_fn)
            ("D01", "najem n7ot ma3sret zit f mghira 3?", "tn", "arabizi",
             lambda b: b["action"] == "activity_check" and ("42" in b["message"] or "interdit" in b["message"].lower() or "mamnou3" in b["message"].lower()) and "Lots adaptés" not in b["message"]),
            ("D02", "win a5ess zone f tounes?", "tn", "arabizi",
             lambda b: b["action"] == "lot_search" and "20 DT/m²" in b["message"]),
            ("D03", "7achti b 9at3a 2000m2 f ben arous wala sfks", "tn", "arabizi",
             lambda b: b["action"] == "lot_search" and len(b.get("zones", [])) >= 2 and any("sfax" in (z.get("governorate_fr") or "").lower() for z in b["zones"]) and any("ben arous" in (z.get("governorate_fr") or "").lower() for z in b["zones"])),
            ("D04", "salam 3andi 50 melyoun w n7eb na3mel projet sghir", "tn", "arabizi",
             lambda b: b["action"] == "lot_search" and len(b.get("zones", [])) >= 1),
            ("D05", "شكون يعاونني في التمويل", "tn", "arabic",
             lambda b: b["rtl"] is True and b["action"] in ("incentives_info", "institutions_info", "guided_onboarding")),
            ("D06", "وين نلقى شكون يعاوني نبدأ مشروع صغير؟", "tn", "arabic",
             lambda b: b["rtl"] is True and b["action"] in ("guided_onboarding", "incentives_info", "institutions_info", "lot_search")),
            ("D07", "el banka talba war9a lel kridi", "tn", "arabizi",
             lambda b: b["action"] == "service_info" and "50" in b["message"]),
            ("D08", "kifech na3mel raf3 el yad?", "tn", "arabizi",
             lambda b: b["action"] == "service_info" and "50" in b["message"]),
            ("D09", "marhba", "tn", "arabizi",
             lambda b: b["action"] == "small_talk" and "Marhba" in b["message"]),
            ("D10", "chnoua ta3mel enty?", "tn", "arabizi",
             lambda b: b["action"] == "small_talk" and "Dalila" in b["message"]),
            ("D11", "ya3tik essa7a", "tn", "arabizi",
             lambda b: b["action"] == "small_talk" and "Y3aychek" in b["message"]),
            ("D12", "n7eb ma3mel sardina 9rib mel mina f sfeks", "tn", "arabizi",
             lambda b: b["action"] == "lot_search" and any("sfax" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", []))),
            ("D13", "famma ardh nos hektar f benzart?", "tn", "arabizi",
             lambda b: b["action"] in ("lot_search", "no_matching_lots") and ("bizerte" in b["message"].lower() or any("bizerte" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", [])))),
            ("D14", "kifech el mazed el 3alani mta3 l'AFI?", "tn", "arabizi",
             lambda b: b["action"] in ("service_info", "lot_search", "knowledge") and ("ench" in b["message"].lower() or "mazed" in b["message"].lower() or "مزاد" in b["message"])),
            ("D15", "barchaaaa flous lezem? 9addeh soum el mitrou f susa?", "tn", "arabizi",
             lambda b: b["action"] in ("lot_search", "no_matching_lots") and ("sousse" in b["message"].lower() or any("sousse" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", [])))),
            ("D16", "nlawej 3la depot stokaj f 9irwen wala sbe5a", "tn", "arabizi",
             lambda b: b["action"] == "lot_search" and len(b.get("zones", [])) >= 1),
            ("D17", "warsha mta3 5iyata w nsej f slimen", "tn", "arabizi",
             lambda b: b["action"] in ("lot_search", "activity_check", "no_matching_lots") and ("soliman" in b["message"].lower() or "nabeul" in b["message"].lower())),
            ("D18", "chnowa el awra9 lel doussi?", "tn", "arabizi",
             lambda b: b["action"] in ("service_clarification", "service_info", "knowledge") and (len(b.get("choices", [])) >= 1 or "document" in b["message"].lower() or "pièce" in b["message"].lower())),
            ("D19", "3aslema, chnia el min7a mta3 el dawla f tanmiya jihawiya?", "tn", "arabizi",
             lambda b: b["action"] == "incentives_info" and "85" in b["message"]),
            ("D20", "salam bghit نعرف prix mta3 terrain 2500m² f Ben Arous", "tn", "arabizi",
             lambda b: b["action"] == "lot_search" and any("ben arous" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", []))),
            ("D21", "فماش مقاسم صناعية في صفاقس قداش السوم؟", "tn", "arabic",
             lambda b: b["rtl"] is True and b["action"] == "lot_search" and any("sfax" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", []))),
            ("D22", "نحب نعمل معصرة زيت في المغيرة 3", "tn", "arabic",
             lambda b: b["rtl"] is True and b["action"] == "activity_check" and "42" in b["message"]),
            ("D23", "أرخص منطقة صناعية في تونس وين؟", "tn", "arabic",
             lambda b: b["rtl"] is True and b["action"] == "lot_search" and "20" in b["message"]),
            ("D24", "كيفاش نعمل رفع اليد متاع الرهن؟", "tn", "arabic",
             lambda b: b["rtl"] is True and b["action"] == "service_info" and "50" in b["message"]),
            ("D25", "أريد مقسماً صناعياً في سوسة", "ar", "arabic",
             lambda b: b["rtl"] is True and b["detected_lang"] == "ar" and b["action"] in ("lot_search", "no_matching_lots")),
        ]

        for cid, msg, exp_lang, exp_script, fn in cases:
            r = client.post("/carte/chatbot", json={"message": msg, "contexte": {"session_id": f"derja_{cid}"}})
            if r.status_code != 200:
                check(f"{cid}: {msg}", False, f"HTTP {r.status_code}")
                continue
            body = r.json()
            lang_ok = (body.get("detected_lang") == exp_lang and body.get("script") == exp_script)
            beh_ok = bool(fn(body))
            check(
                f"{cid} [{body.get('detected_lang')}/{body.get('script')}|{body.get('action')}] {msg[:44]}",
                lang_ok and beh_ok,
                f"expected={exp_lang}/{exp_script}, got={body.get('detected_lang')}/{body.get('script')}, action={body.get('action')}, zones={len(body.get('zones', []))}",
            )

        print("\n=== 3. Tunisian Speech Pipeline (Lexicon Arabizi->AR + STT Cleanup + Live TTS->STT) ===")
        ar_conv = lang_mod.arabizi_to_arabic("Marhba bik! L9itlek 9at3a 2000 m2 f sfks b 32 DT/m2, w raf3 el yad b 50 DT.")
        check("arabizi_to_arabic uses derja_lexicon", all(w in ar_conv for w in ("مرحبا", "صفاقس", "رفع اليد")), ar_conv)

        stt_fixed = voice_mod.clean_stt_domain_terms("نحب مقسم في س فاكس ولا المقيرة ولا السبيكة باش نعمل ماسرة زيت و رفع اليات")
        check("clean_stt_domain_terms fixes Tunisian Whisper errors", all(w in stt_fixed for w in ("صفاقس", "المغيرة", "السبيخة", "معصرة", "رفع اليد")), stt_fixed)

        # PII scrubbing before TTS
        tts_prep = voice_mod.prepare_tts_text("Contactez Ahmed Ben Ali 22123456: 9at3a f sfks b 32 DT/m2", lang="tn", script="arabizi")
        check("TTS scrubs PII + expands units + converts Arabizi", "22123456" not in tts_prep and "Ahmed Ben Ali" not in tts_prep and "صفاقس" in tts_prep and "دينار للمتر المربع" in tts_prep, tts_prep)

        # Live edge-tts (ar-TN-ReemNeural) -> faster-whisper small (CPU int8) round-trip
        async def _run_tts():
            a1, m1 = await voice_mod.synthesize_speech("Marhba bik, n7eb 9at3a ardh f sfks b soum behi", lang="tn", script="arabizi")
            a2, m2 = await voice_mod.synthesize_speech("قداش سوم المقسم الصناعي في صفاقس والمغيرة؟", lang="tn", script="arabic")
            return (a1, m1), (a2, m2)

        (audio_arabizi, meta_arabizi), (audio_tn_ar, meta_tn_ar) = asyncio.run(_run_tts())
        check("edge-tts ar-TN-ReemNeural (Arabizi input)", bool(audio_arabizi and len(audio_arabizi) > 1000 and meta_arabizi.get("voice") == "ar-TN-ReemNeural"), f"bytes={len(audio_arabizi or b'')}, ms={meta_arabizi.get('latency_ms')}")
        check("edge-tts ar-TN-ReemNeural (TN Arabic input)", bool(audio_tn_ar and len(audio_tn_ar) > 1000 and meta_tn_ar.get("voice") == "ar-TN-ReemNeural"), f"bytes={len(audio_tn_ar or b'')}, ms={meta_tn_ar.get('latency_ms')}")

        if audio_tn_ar:
            # First call warms model; second call measures warm STT latency
            stt1 = voice_mod.transcribe_audio(audio_arabizi, filename="tn_arabizi.mp3", lang_hint="tn")
            stt2 = voice_mod.transcribe_audio(audio_tn_ar, filename="tn_arabic.mp3", lang_hint="tn")
            check("faster-whisper small CPU int8 (Arabizi TTS audio)", bool(stt1.get("ok") and stt1.get("text")), f"text='{stt1.get('text')}', ms={stt1.get('latency_ms')}")
            check("faster-whisper small CPU int8 (TN Arabic TTS audio, warm <= 6s)", bool(stt2.get("ok") and stt2.get("text") and float(stt2.get("latency_ms", 9999)) <= 6000.0), f"text='{stt2.get('text')}', ms={stt2.get('latency_ms')}")

    finally:
        agent_mod.call_routed_llm = orig_call
        main_mod.settings.afi_db_path = orig_afi_db_path
        shutil.rmtree(tmpdir, ignore_errors=True)

    db_after = sha256(REAL_DB)
    ont_after = sha256(REAL_ONT)
    check("Real data/afi.db SHA-256 unchanged", db_before == db_after)
    check("Real data/dalila_ontology.ttl SHA-256 unchanged", ont_before == ont_after)

    print(f"\n=== DERJA PIPELINE SUMMARY: {passed}/{passed + failed} PASSED ({failed} FAILED) ===")
    if failures:
        for f in failures:
            print(f)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
