"""Stage 1 Verification Suite — Casing-Invariant Protected Spans, Unified Exact Quantity Parser,
Interrogatives/Negation/Alternatives/Placeholders, and Dataset Provenance & Lexicon Reproducibility.

Runs strictly on disposable copies of data/afi.db (via sqlite3 backup API) and data/dalila_ontology.ttl,
and verifies real production data SHA-256 hashes are 100% unchanged.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

REAL_DB = ROOT / "data" / "afi.db"
REAL_ONT = ROOT / "data" / "dalila_ontology.ttl"
LEXICON_PATH = ROOT / "data" / "derja_lexicon.json"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def backup_sqlite(src: Path, dst: Path) -> None:
    src_conn = sqlite3.connect(str(src))
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()


def run_suite() -> int:
    db_before = sha256(REAL_DB)
    ont_before = sha256(REAL_ONT)

    tmpdir = Path(tempfile.mkdtemp(prefix="dalila_stage1_"))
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
    import backend.services.derja as derja_mod
    import backend.services.language as lang_mod
    import backend.services.quantities as qty_mod
    import backend.db.build_derja_lexicon as lex_builder
    import backend.main as main_mod
    from backend.services.router import select_route

    # Point all DB & ontology paths to disposable copies
    orig_afi_db_path = main_mod.settings.afi_db_path
    main_mod.settings.afi_db_path = str(tmp_db)
    queries.DB_PATH = tmp_db
    learning_mod.DB_PATH = tmp_db
    sources_mod.DB_PATH = tmp_db
    ont_mod.ONTOLOGY_PATH = tmp_ont
    ont_mod.VERSIONS_DIR = tmp_ver
    ont_mod._ONTOLOGY_INSTANCE = None
    ont = ont_mod.get_ontology()

    # Force reload lexicon cache from freshly built data/derja_lexicon.json
    derja_mod._LEXICON_CACHE = None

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
        print("=== 1. CURRENT_REVIEW_EVIDENCE.json (All 12 Checks) ===")
        r1 = derja_mod.normalize_tunisian_query("MGHIRA III")
        check("OLD01: MGHIRA III preserves III", "III" in r1["canonical_fr_ar"] and "III" in r1["normalized_text"], r1["canonical_fr_ar"])

        r2 = derja_mod.normalize_tunisian_query("أريد الاستثمار بمبلغ 2 مليون دينار في صفاقس")
        check("OLD02: Formal Arabic 2 مليون دينار -> 2000000 DT", "2000000 DT" in r2["canonical_fr_ar"] and not r2["is_tunisian"], r2["canonical_fr_ar"])

        r3 = derja_mod.normalize_tunisian_query("3andi 2 malyar")
        check("OLD03: 3andi 2 malyar -> 2000000 DT", "2000000 DT" in r3["canonical_fr_ar"] and r3["is_tunisian"], r3["canonical_fr_ar"])

        r4 = derja_mod.normalize_tunisian_query("We want to win a contract in Sfax.")
        check("OLD04: English win preserved", not r4["is_tunisian"] and "win" in r4["canonical_fr_ar"], r4["canonical_fr_ar"])

        r5 = derja_mod.normalize_tunisian_query("Je cherche terrain 2000m2 proche A1 RN1 GP1 ISO9001 B2B 3D")
        check("OLD05: French + tech/road codes not Tunisian", not r5["is_tunisian"] and lang_mod.detect_language_and_script(r5["original_text"])["lang"] == "fr", f"is_tn={r5['is_tunisian']}")

        r6 = derja_mod.transliterate_arabizi_to_arabic("B2B 3D")
        check("OLD06: TTS transliteration keeps B2B 3D intact", r6 == "B2B 3D", r6)

        r7 = derja_mod.clean_stt_tunisian_terms("سبيكة ذهب")
        check("OLD07: STT cleanup preserves سبيكة ذهب", r7 == "سبيكة ذهب", r7)

        r8 = derja_mod.normalize_tunisian_query("3andi 50 melyoun")
        check("OLD08: 3andi 50 melyoun -> 50000 DT", "50000 DT" in r8["canonical_fr_ar"], r8["canonical_fr_ar"])

        n1 = derja_mod.normalize_tunisian_query("mghira iii")
        check("NEW01: lowercase mghira iii preserves iii", "iii" in n1["normalized_text"] and "iii" in n1["canonical_fr_ar"], n1["canonical_fr_ar"])

        n2 = agent_mod._extract_total_budget("budget 2 millions de dinars")
        check("NEW02: budget 2 millions de dinars -> 2,000,000", n2 == 2_000_000.0, str(n2))

        n3 = agent_mod._extract_total_budget("budget 1 milliard DT")
        check("NEW03: budget 1 milliard DT -> 1,000,000,000", n3 == 1_000_000_000.0, str(n3))

        n4 = agent_mod._extract_total_budget("budget 500 DT")
        check("NEW04: budget 500 DT -> 500 (valid small budget)", n4 == 500.0, str(n4))

        print("\n=== 2. Casing-Invariant Protected Spans, Contractions & Ontology ===")
        for variant in ("MGHIRA III", "mghira iii", "Mghira II", "mghira ii", "ISO9001 b2b 3d 4g 5g a1 gp1 rn1"):
            res = derja_mod.normalize_tunisian_query(variant)
            check(f"Protected spans intact: '{variant}'", res["normalized_text"] == variant and not res["is_tunisian"], res["normalized_text"])

        tts_codes = derja_mod.transliterate_arabizi_to_arabic("n7eb 9at3a 2000m2 9riba mel A1 w GP1 lil B2B 3D ISO9001 f mghira iii")
        check("TTS preserves A1, GP1, B2B, 3D, ISO9001, 2000m2, iii", all(tok in tts_codes for tok in ("A1", "GP1", "B2B", "3D", "ISO9001", "2000m2", "iii")), tts_codes)

        # Contextual clitics: French 'fil' and unit '500 ml' MUST NOT be corrupted
        fr_fil = derja_mod.normalize_orthography("au fil du temps 500 ml de solvant")
        check("French 'fil' & unit '500 ml' preserved", "au fil du temps" in fr_fil and "500 ml" in fr_fil, fr_fil)

        # Ontology phonetic normalizer preserves iii and tech codes
        check("Ontology _phonetic_normalize preserves mghira iii", "iii" in ont_mod._phonetic_normalize("mghira iii"), ont_mod._phonetic_normalize("mghira iii"))
        ont_codes = ont.semantic_analyze("ISO9001 B2B 3D 4G 5G A1 GP1 RN1")
        check("Ontology ignores pure tech/road codes (no false concept match)", len(ont_codes["matched_concepts"]) == 0, str(ont_codes["matched_concepts"]))

        print("\n=== 3. Unified Exact Quantity Parser (Decimal + Millimes + Ambiguity) ===")
        q_fr_m = qty_mod.parse_quantities("budget 2 millions de dinars")
        check("Exact 2 millions de dinars == Decimal(2000000)", q_fr_m.total_budget_dt == Decimal("2000000") and not q_fr_m.needs_confirmation)

        q_fr_b = qty_mod.parse_quantities("budget 1 milliard de dinars")
        check("Exact 1 milliard de dinars == Decimal(1000000000)", q_fr_b.total_budget_dt == Decimal("1000000000") and not q_fr_b.needs_confirmation)

        q_mil = qty_mod.parse_quantities("500 millimes")
        check("Exact 500 millimes == Decimal(0.500) / 500 millimes", q_mil.total_budget_dt == Decimal("0.5") and q_mil.total_budget_millimes == 500)

        q_dur = qty_mod.parse_quantities("délai de moins de 60 jours pour paiement")
        check("60 jours is duration, NEVER price cap or budget", len(q_dur.durations) == 1 and q_dur.unit_price_m2_dt is None and q_dur.total_budget_dt is None, str(q_dur.to_dict()))

        q_ar = qty_mod.parse_quantities("ميزانية ٢ مليون دينار لمساحة ٢٠٠٠ متر مربع وبسعر ٣٢ دينار/م2")
        check("Arabic-Indic digits exact budget/area/unit_price", q_ar.total_budget_dt == Decimal("2000000") and q_ar.area_m2 == Decimal("2000") and q_ar.unit_price_m2_dt == Decimal("32"), str(q_ar.to_dict()))

        q_ha = qty_mod.parse_quantities("famma ardh nos hektar w 2.5 ha")
        check("nos hektar == 5000 m²", q_ha.area_m2 == Decimal("5000"))

        q_amb_m = qty_mod.parse_quantities("budget 2 millions")
        check("Bare 'budget 2 millions' flags ambiguity (needs_confirmation=True)", q_amb_m.needs_confirmation and len(q_amb_m.ambiguities[0]["alternatives"]) == 2, str(q_amb_m.ambiguities))

        q_amb_sep = qty_mod.parse_quantities("budget 50.000 DT")
        check("Ambiguous separator '50.000 DT' flags needs_confirmation=True", q_amb_sep.needs_confirmation and len(q_amb_sep.ambiguities[0]["alternatives"]) == 2, str(q_amb_sep.ambiguities))

        # End-to-end API confirmation on ambiguous quantity
        resp_amb = client.post("/carte/chatbot", json={"message": "budget 2 millions", "contexte": {"session_id": "s1_amb"}}).json()
        check("API clarifies bare 'budget 2 millions' instead of guessing", resp_amb["action"] == "quantity_clarification" and len(resp_amb.get("choices", [])) == 2, f"action={resp_amb['action']}")

        print("\n=== 4. Interrogatives, Negation, Alternatives & Placeholders ===")
        p_fam = derja_mod.normalize_tunisian_query("famechi ardh fl blasa lfoulaneya?")
        prag_fam = p_fam["pragmatics"]
        check(
            "famechi is availability_question (NOT no-availability) & lfoulaneya is placeholder",
            prag_fam["interrogatives"]["is_availability_question"] is True
            and prag_fam["negation"]["has_no_availability_assertion"] is False
            and prag_fam["placeholders"]["has_unspecified_location"] is True,
            str(prag_fam),
        )
        resp_foul = client.post("/carte/chatbot", json={"message": "famechi ardh fl blasa lfoulaneya?", "contexte": {"session_id": "s1_foul"}}).json()
        check(
            "API asks which location for lfoulaneya (never searches literal zone lfoulaneya)",
            resp_foul["action"] == "location_clarification" and "lfoulaneya" not in resp_foul["message"].lower(),
            f"action={resp_foul['action']}, msg={resp_foul['message'][:80]}",
        )

        p_neg_avail = derja_mod.normalize_tunisian_query("mafamech ardh f sfax")
        check(
            "Declarative mafamech -> has_no_availability_assertion=True",
            p_neg_avail["pragmatics"]["negation"]["has_no_availability_assertion"] is True
            and p_neg_avail["pragmatics"]["interrogatives"]["is_availability_question"] is False,
            str(p_neg_avail["pragmatics"]),
        )

        p_neg_q = derja_mod.normalize_tunisian_query("ma fammech subvention f mghira?")
        check(
            "Negative question 'ma fammech ... ?' -> is_negative_question=True",
            p_neg_q["pragmatics"]["interrogatives"]["is_negative_question"] is True
            and p_neg_q["pragmatics"]["negation"]["has_no_availability_assertion"] is False,
            str(p_neg_q["pragmatics"]),
        )

        p_ma_neg = derja_mod.normalize_tunisian_query("ma n7ebch huilerie, n7eb textile f mghira 3")
        check(
            "ma n7ebch huilerie -> ma_sense='negation' & negated_activities=['huilerie']",
            p_ma_neg["pragmatics"]["ma_sense"] == "negation"
            and any("huilerie" in a.lower() for a in p_ma_neg["pragmatics"]["negation"]["negated_activities"]),
            str(p_ma_neg["pragmatics"]),
        )
        resp_neg_act = client.post("/carte/chatbot", json={"message": "ma n7ebch huilerie, n7eb textile f mghira 3", "contexte": {"session_id": "s1_negact"}}).json()
        check(
            "API does NOT treat rejected 'ma n7ebch huilerie' as wanting an huilerie",
            resp_neg_act.get("action") == "lot_search"
            and (resp_neg_act.get("activity_check") or {}).get("recommendation_action") != "deconseiller",
            f"action={resp_neg_act.get('action')}, act={resp_neg_act.get('activity_check')}",
        )

        p_ma_water = derja_mod.normalize_tunisian_query("fama el ma w dhaw f sbikha?")
        check("fama el ma w dhaw -> ma_sense='water'", p_ma_water["pragmatics"]["ma_sense"] == "water", str(p_ma_water["pragmatics"]))

        p_port = client.post("/carte/chatbot", json={"message": "fama bo93a 9riba ml bort f sfks?", "contexte": {"session_id": "s1_port"}}).json()
        check(
            "fama bo93a 9riba ml bort f sfks? -> Sfax + port proximity",
            p_port["action"] == "lot_search" and any("sfax" in (z.get("governorate_fr") or "").lower() for z in p_port.get("zones", [])),
            f"action={p_port['action']}, zones={len(p_port.get('zones', []))}",
        )

        print("\n=== 5. Dataset Provenance Audit & Reproducible Lexicon Rebuild ===")
        lex_data = json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
        meta = lex_data["metadata"]
        check("Lexicon profile == production_curated & schema 2.0.0", meta.get("profile") == "production_curated" and meta.get("version") == "2.0.0", str(meta.get("profile")))
        check("0 Dhiadev entries in sources", "Dhiadev-tn/tunisian-darija-english" not in meta.get("sources", {}), str(meta.get("sources")))
        check("0 TArC/NC entries in production sources", "eligugliotta/tarc" not in meta.get("sources", {}), str(meta.get("sources")))
        check("lfoulaneya NOT in arabizi_to_canonical", "lfoulaneya" not in lex_data.get("arabizi_to_canonical", {}))
        prov = lex_data.get("entries_provenance", {})
        check("Per-entry provenance present & 100% approved production", len(prov) > 300 and all(v.get("allowed_use") == "production" and v.get("source") == "curated_afi_pack" for v in prov.values()), f"provenance_count={len(prov)}")

        # Reproducibility + rollback test in temp dir
        tmp_lex = tmpdir / "lex_repro.json"
        tmp_lex_ver = tmpdir / "lex_versions"
        b1 = lex_builder.build_lexicon(out_path=tmp_lex, versions_dir=tmp_lex_ver, save_snapshot=True)
        b2 = lex_builder.build_lexicon(out_path=tmp_lex, versions_dir=tmp_lex_ver, save_snapshot=True)
        check("Deterministic rebuild produces identical content_hash", b1["metadata"]["content_hash"] == b2["metadata"]["content_hash"], b1["metadata"]["content_hash"][:16])
        snaps = list(tmp_lex_ver.glob("derja_lexicon_*.json"))
        check("Rollback snapshot created & restores cleanly", len(snaps) == 1 and lex_builder.rollback_lexicon(snaps[0], out_path=tmp_lex).get("content_hash") == b1["metadata"]["content_hash"])

        print("\n=== 6. Normalizer Performance Check (p95 <= 2 ms) ===")
        samples = [
            "MGHIRA III", "mghira iii", "famechi ardh fl blasa lfoulaneya?",
            "3andi 50 melyoun w n7eb 2000m2 f sfks", "budget 2 millions de dinars",
            "Je cherche terrain 2000m2 proche A1 RN1 GP1 ISO9001 B2B 3D",
        ]
        times_ms: list[float] = []
        for _ in range(50):
            for s in samples:
                t0 = time.perf_counter()
                derja_mod.normalize_tunisian_query(s)
                times_ms.append((time.perf_counter() - t0) * 1000.0)
        times_ms.sort()
        p50 = times_ms[len(times_ms) // 2]
        p95 = times_ms[int(len(times_ms) * 0.95)]
        check("Short-input normalizer p95 <= 2.0 ms", p95 <= 2.0, f"p50={p50:.3f} ms, p95={p95:.3f} ms")

    finally:
        agent_mod.call_routed_llm = orig_call
        main_mod.settings.afi_db_path = orig_afi_db_path
        shutil.rmtree(tmpdir, ignore_errors=True)

    db_after = sha256(REAL_DB)
    ont_after = sha256(REAL_ONT)
    check("Real data/afi.db SHA-256 unchanged", db_before == db_after)
    check("Real data/dalila_ontology.ttl SHA-256 unchanged", ont_before == ont_after)

    print(f"\n=== STAGE 1 SUMMARY: {passed}/{passed + failed} PASSED ({failed} FAILED) ===")
    if failures:
        for f in failures:
            print(f)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
