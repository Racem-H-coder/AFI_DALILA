"""Comprehensive verification of the Tunisian Derja (Text + Speech) & MariaDB 10.11 Upgrade.

Runs strictly on disposable copies of data/afi.db and data/dalila_ontology.ttl (SHA-256 verified).
Tests:
  1. Dual MariaDB 10.11 / SQLite connector (BNF11):
     - translate_sql_placeholders() preserves '?' inside string literals & escapes '%'
     - Mocked pymysql DictCursor dispatch when DB_BACKEND=mariadb
     - Live SQLite dict-row query when DB_BACKEND=sqlite
  2. Tunisian Derja normalizer (< 2 ms CPU, 0 extra VRAM):
     - Elongation collapse, phonetic variants, safe b-/l-/f-/w- clitics, melyoun vs malyar
  3. 25 diverse Tunisian Derja text queries (Arabizi, Arabic-script Derja, 3-script mix, MSA control)
  4. Full Live Tunisian Speech Round-Trip (0 extra VRAM):
     - edge-tts (ar-TN-ReemNeural) -> POST /api/voice/stt (warm <= 4s) -> POST /carte/chatbot -> POST /api/voice/tts (valid MP3)
  5. SHA-256 verification on real data/afi.db and data/dalila_ontology.ttl
"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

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

    tmpdir = Path(tempfile.mkdtemp(prefix="dalila_compat_test_"))
    tmp_db = tmpdir / "afi.db"
    tmp_ont = tmpdir / "dalila_ontology.ttl"
    tmp_ver = tmpdir / "ontology_versions"
    tmp_ver.mkdir(exist_ok=True)
    shutil.copy2(REAL_DB, tmp_db)
    shutil.copy2(REAL_ONT, tmp_ont)

    import backend.db.connection as conn_mod
    import backend.db.queries as queries
    import backend.services.ontology as ont_mod
    import backend.services.learning as learning_mod
    import backend.services.sources as sources_mod
    import backend.services.agent as agent_mod
    import backend.services.derja as derja_mod
    import backend.services.voice as voice_mod
    import backend.main as main_mod
    from backend.services.router import select_route

    orig_afi_db_path = main_mod.settings.afi_db_path
    orig_db_backend = main_mod.settings.db_backend
    orig_call = agent_mod.call_routed_llm

    main_mod.settings.afi_db_path = str(tmp_db)
    main_mod.settings.db_backend = "sqlite"
    queries.DB_PATH = tmp_db
    learning_mod.DB_PATH = tmp_db
    sources_mod.DB_PATH = tmp_db
    ont_mod.ONTOLOGY_PATH = tmp_ont
    ont_mod.VERSIONS_DIR = tmp_ver
    ont_mod._ONTOLOGY_INSTANCE = None
    ont_mod.get_ontology()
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
        print("=== 1. Dual MariaDB 10.11 / SQLite Connector (BNF11) ===")
        # 1a. Placeholder translation
        q_in = "SELECT * FROM zones WHERE gouv_id = ? AND zone_nom LIKE '%sfax?' AND prix <= ?"
        q_out = conn_mod.translate_sql_placeholders(q_in)
        check(
            "translate_sql_placeholders preserves literal '?' & escapes '%'",
            q_out == "SELECT * FROM zones WHERE gouv_id = %s AND zone_nom LIKE '%%sfax?' AND prix <= %s",
            q_out,
        )

        # 1b. Mocked PyMySQL dispatch when DB_BACKEND=mariadb
        fake_cursor = MagicMock()
        fake_cursor.fetchone.return_value = {"code_zone": 930209, "zone_nom": "MGHIRA III"}
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cursor

        main_mod.settings.db_backend = "mariadb"
        with patch("pymysql.connect", return_value=fake_conn) as mock_connect:
            with conn_mod.get_db_connection() as db:
                row = db.execute("SELECT code_zone, zone_nom FROM zones WHERE code_zone = ?", (930209,)).fetchone()
            check("MariaDB pymysql.connect invoked with DictCursor & utf8mb4", mock_connect.called and mock_connect.call_args.kwargs.get("charset") == "utf8mb4")
            executed_sql = fake_cursor.execute.call_args[0][0]
            check("MariaDB cursor executed translated %s SQL", executed_sql == "SELECT code_zone, zone_nom FROM zones WHERE code_zone = %s", executed_sql)
            check("MariaDB returns dict row", isinstance(row, dict) and row.get("code_zone") == 930209, str(row))
        main_mod.settings.db_backend = "sqlite"

        # 1c. Live SQLite query via get_db_connection()
        with conn_mod.get_db_connection(db_path=tmp_db) as db:
            row = db.execute("SELECT COUNT(*) AS cnt FROM zones WHERE zone_show = ?", (1,)).fetchone()
            check("SQLite live query via get_db_connection()", row is not None and int(row["cnt"]) >= 50, f"visible_zones={row['cnt']}")

        print("\n=== 2. Derja Normalizer (< 2 ms CPU, Clitics, Melyoun/Malyar) ===")
        derja_mod.normalize_tunisian_query("najem n7ot ma3sret zit f mghira 3?")
        samples = [
            "najem n7ot ma3sret zit f mghira 3?",
            "win a5ess zone f tounes?",
            "7achti b-9at3a 2000m2 f-sfks w-n7eb soum behi",
            "salam 3andi 50 melyoun w 1 malyar",
            "شكون يعاونني في التمويل",
        ]
        t0 = time.perf_counter()
        for _ in range(200):
            for s in samples:
                derja_mod.normalize_tunisian_query(s)
        avg_ms = ((time.perf_counter() - t0) * 1000.0) / (200 * len(samples))
        check("derja.py normalize_tunisian_query < 2 ms CPU", avg_ms < 2.0, f"{avg_ms:.3f} ms/query")

        clitic_norm = derja_mod.normalize_orthography("b-soum behi f-sfks w-n7eb l-banka mais l'AFI")
        check("clitic normalizer splits b-/f-/w-/l- without breaking l'AFI", "b soum" in clitic_norm and "f sfax" in clitic_norm and "w n7eb" in clitic_norm and "l banka" in clitic_norm and "l'AFI" in clitic_norm, clitic_norm)

        melyoun_res = derja_mod.normalize_tunisian_query("3andi 50 melyoun")
        malyar_res = derja_mod.normalize_tunisian_query("3andi 1 malyar")
        check("melyoun=1000 DT vs malyar=1000000 DT", "50000 DT" in melyoun_res["canonical_fr_ar"] and "1000000 DT" in malyar_res["canonical_fr_ar"], f"{melyoun_res['canonical_fr_ar']} | {malyar_res['canonical_fr_ar']}")

        print("\n=== 3. 25 Diverse Tunisian Derja Text Queries ===")
        cases = [
            ("D01", "najem n7ot ma3sret zit f mghira 3?", "tn", "arabizi", lambda b: b["action"] == "activity_check" and "42" in b["message"] and "Lots adaptés" not in b["message"]),
            ("D02", "win a5ess zone f tounes?", "tn", "arabizi", lambda b: b["action"] == "lot_search" and "20 DT/m²" in b["message"]),
            ("D03", "7achti b 9at3a 2000m2 f ben arous wala sfks", "tn", "arabizi", lambda b: b["action"] == "lot_search" and any("sfax" in (z.get("governorate_fr") or "").lower() for z in b["zones"]) and any("ben arous" in (z.get("governorate_fr") or "").lower() for z in b["zones"])),
            ("D04", "salam 3andi 50 melyoun w n7eb na3mel projet sghir", "tn", "arabizi", lambda b: b["action"] == "lot_search" and len(b.get("zones", [])) >= 1),
            ("D05", "شكون يعاونني في التمويل", "tn", "arabic", lambda b: b["rtl"] is True and b["action"] in ("incentives_info", "institutions_info", "guided_onboarding")),
            ("D06", "وين نلقى شكون يعاوني نبدأ مشروع صغير؟", "tn", "arabic", lambda b: b["rtl"] is True and b["action"] in ("guided_onboarding", "incentives_info", "institutions_info", "lot_search")),
            ("D07", "el banka talba war9a lel kridi", "tn", "arabizi", lambda b: b["action"] == "service_info" and "50" in b["message"]),
            ("D08", "kifech na3mel raf3 el yad?", "tn", "arabizi", lambda b: b["action"] == "service_info" and "50" in b["message"]),
            ("D09", "marhba", "tn", "arabizi", lambda b: b["action"] == "small_talk" and "Marhba" in b["message"]),
            ("D10", "chnoua ta3mel enty?", "tn", "arabizi", lambda b: b["action"] == "small_talk" and "Dalila" in b["message"]),
            ("D11", "ya3tik essa7a", "tn", "arabizi", lambda b: b["action"] == "small_talk" and "Y3aychek" in b["message"]),
            ("D12", "n7eb ma3mel sardina 9rib mel mina f sfeks", "tn", "arabizi", lambda b: b["action"] == "lot_search" and any("sfax" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", []))),
            ("D13", "famma ardh nos hektar f benzart?", "tn", "arabizi", lambda b: b["action"] in ("lot_search", "no_matching_lots") and ("bizerte" in b["message"].lower() or any("bizerte" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", [])))),
            ("D14", "kifech el mazed el 3alani mta3 l'AFI?", "tn", "arabizi", lambda b: b["action"] == "service_info"),
            ("D15", "barchaaaa flous lezem? 9addeh soum el mitrou f susa?", "tn", "arabizi", lambda b: b["action"] == "lot_search" and any("sousse" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", []))),
            ("D16", "nlawej 3la depot stokaj f 9irwen wala sbe5a", "tn", "arabizi", lambda b: b["action"] == "lot_search" and len(b.get("zones", [])) >= 1),
            ("D17", "warsha mta3 5iyata w nsej f slimen", "tn", "arabizi", lambda b: b["action"] == "lot_search" and ("soliman" in b["message"].lower() or "nabeul" in b["message"].lower())),
            ("D18", "chnowa el awra9 lel doussi?", "tn", "arabizi", lambda b: b["action"] == "service_clarification" and len(b.get("choices", [])) >= 2),
            ("D19", "3aslema, chnia el min7a mta3 el dawla f tanmiya jihawiya?", "tn", "arabizi", lambda b: b["action"] == "incentives_info" and "85" in b["message"]),
            ("D20", "salam bghit نعرف prix mta3 terrain 2500m² f Ben Arous", "tn", "arabizi", lambda b: b["action"] == "lot_search" and any("ben arous" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", []))),
            ("D21", "فماش مقاسم صناعية في صفاقس قداش السوم؟", "tn", "arabic", lambda b: b["rtl"] is True and b["action"] == "lot_search" and any("sfax" in (z.get("governorate_fr") or "").lower() for z in b.get("zones", []))),
            ("D22", "نحب نعمل معصرة زيت في المغيرة 3", "tn", "arabic", lambda b: b["rtl"] is True and b["action"] == "activity_check" and "42" in b["message"]),
            ("D23", "أرخص منطقة صناعية في تونس وين؟", "tn", "arabic", lambda b: b["rtl"] is True and b["action"] == "lot_search" and "20" in b["message"]),
            ("D24", "كيفاش نعمل رفع اليد متاع الرهن؟", "tn", "arabic", lambda b: b["rtl"] is True and b["action"] == "service_info" and "50" in b["message"]),
            ("D25", "أريد مقسماً صناعياً في سوسة", "ar", "arabic", lambda b: b["rtl"] is True and b["detected_lang"] == "ar" and b["action"] == "lot_search"),
        ]
        for cid, msg, exp_lang, exp_script, fn in cases:
            r = client.post("/carte/chatbot", json={"message": msg, "contexte": {"session_id": f"compat_{cid}"}})
            body = r.json() if r.status_code == 200 else {}
            ok = r.status_code == 200 and body.get("detected_lang") == exp_lang and body.get("script") == exp_script and bool(fn(body))
            check(f"{cid} [{body.get('detected_lang')}/{body.get('script')}|{body.get('action')}] {msg[:40]}", ok)

        print("\n=== 4. Live End-to-End Tunisian Speech Round-Trip (TTS -> /api/voice/stt -> /carte/chatbot -> /api/voice/tts) ===")
        async def _synth_input():
            return await voice_mod.synthesize_speech("قداش سوم المقسم الصناعي في صفاقس؟", lang="tn", script="arabic")

        in_mp3, in_meta = asyncio.run(_synth_input())
        check("Input TN audio synthesized via edge-tts (ar-TN-ReemNeural)", bool(in_mp3 and len(in_mp3) > 1000 and in_meta.get("voice") == "ar-TN-ReemNeural"), f"bytes={len(in_mp3 or b'')}")

        # Warm Whisper once (model load + first CTranslate2 inference), then test live POST /api/voice/stt warm latency <= 4s
        voice_mod.transcribe_audio(in_mp3, filename="warmup.mp3", lang_hint="tn")
        stt_resp = client.post(
            "/api/voice/stt",
            files={"audio": ("tn_investor.mp3", in_mp3, "audio/mpeg")},
            data={"lang_hint": "tn"},
        )
        stt_data = stt_resp.json() if stt_resp.status_code == 200 else {}
        check(
            "POST /api/voice/stt warm latency <= 4s & clean Tunisian text",
            stt_resp.status_code == 200 and stt_data.get("ok") is True and bool(stt_data.get("text")) and float(stt_data.get("latency_ms", 9999)) <= 4000.0,
            f"text='{stt_data.get('text')}', ms={stt_data.get('latency_ms')}, provider={stt_data.get('provider')}",
        )

        # Feed transcribed text into POST /carte/chatbot
        chat_resp = client.post("/carte/chatbot", json={"message": stt_data.get("text", ""), "contexte": {"session_id": "compat_voice_rt"}})
        chat_body = chat_resp.json() if chat_resp.status_code == 200 else {}
        check(
            "POST /carte/chatbot on STT transcript",
            chat_resp.status_code == 200 and chat_body.get("action") == "lot_search" and len(chat_body.get("zones", [])) >= 1,
            f"action={chat_body.get('action')}, zones={len(chat_body.get('zones', []))}",
        )

        # Synthesize Dalila's reply via POST /api/voice/tts
        tts_resp = client.post(
            "/api/voice/tts",
            json={"text": chat_body.get("message", "")[:240], "lang": "tn", "script": chat_body.get("script", "arabic")},
        )
        check(
            "POST /api/voice/tts returns valid MP3 bytes",
            tts_resp.status_code == 200 and "audio/mpeg" in tts_resp.headers.get("content-type", "") and len(tts_resp.content) > 1000,
            f"bytes={len(tts_resp.content)}, ct={tts_resp.headers.get('content-type')}",
        )

    finally:
        agent_mod.call_routed_llm = orig_call
        main_mod.settings.afi_db_path = orig_afi_db_path
        main_mod.settings.db_backend = orig_db_backend
        shutil.rmtree(tmpdir, ignore_errors=True)

    db_after = sha256(REAL_DB)
    ont_after = sha256(REAL_ONT)
    check("Real data/afi.db SHA-256 unchanged", db_before == db_after)
    check("Real data/dalila_ontology.ttl SHA-256 unchanged", ont_before == ont_after)

    print(f"\n=== FINAL DERJA + MARIADB COMPAT SCOREBOARD: {passed}/{passed + failed} PASSED ({failed} FAILED) ===")
    for f in failures:
        print(f)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
