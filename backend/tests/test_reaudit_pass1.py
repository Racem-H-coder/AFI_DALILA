"""Final Re-Audit Pass 1 Verification Suite (R01, R02, R03, R04, R09, R11, R13, R14, R15).

Runs strictly on disposable copies of `data/afi.db` and `data/dalila_ontology.ttl` and verifies
via SHA-256 that real production files remain 100% untouched.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.config import PROJECT_ROOT, settings
from backend.db import queries as queries_mod
from backend.main import app
from backend.services import agent as agent_mod
from backend.services import ontology as ontology_mod

REAL_DB = PROJECT_ROOT / "data" / "afi.db"
REAL_TTL = PROJECT_ROOT / "data" / "dalila_ontology.ttl"
FP_CHECKS_PATH = Path(r"C:\Users\medra\Documents\ChatGPT\hackaton_agentic\qa\reaudit_sprints_20261127_231111\qa\verifier_false_positive_checks.json")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class DisposableEnv:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="dalila_pass1_")
        self.tmp_dir = Path(self._tmp.name)
        self.db_copy = self.tmp_dir / "afi.db"
        self.ttl_copy = self.tmp_dir / "dalila_ontology.ttl"
        self._orig_db = settings.afi_db_path
        self._orig_ttl = settings.ontology_path
        self._orig_prov = settings.llm_provider
        self._orig_q_db = queries_mod.DB_PATH
        self._orig_o_db = ontology_mod.DB_PATH
        self._orig_ont = ontology_mod._ONTOLOGY_SINGLETON

    def __enter__(self) -> "DisposableEnv":
        shutil.copy2(REAL_DB, self.db_copy)
        shutil.copy2(REAL_TTL, self.ttl_copy)
        settings.afi_db_path = str(self.db_copy)
        settings.ontology_path = str(self.ttl_copy)
        settings.llm_provider = "pass1_deterministic"
        queries_mod.DB_PATH = self.db_copy
        ontology_mod.DB_PATH = self.ttl_copy
        ont = ontology_mod.DalilaOntology(ttl_path=self.ttl_copy)
        ont.versions_dir = self.tmp_dir / "ontology_versions"
        ont.provenance_path = ont.versions_dir / "provenance_log.json"
        ontology_mod._ONTOLOGY_SINGLETON = ont
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        settings.afi_db_path = self._orig_db
        settings.ontology_path = self._orig_ttl
        settings.llm_provider = self._orig_prov
        queries_mod.DB_PATH = self._orig_q_db
        ontology_mod.DB_PATH = self._orig_o_db
        ontology_mod._ONTOLOGY_SINGLETON = self._orig_ont
        self._tmp.cleanup()


def run_all() -> None:
    db_before = _sha256(REAL_DB)
    ttl_before = _sha256(REAL_TTL)
    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn: Any) -> None:
        try:
            detail = fn()
            results.append((name, True, detail or "OK"))
            print(f"[PASS] {name}: {detail or 'OK'}")
        except Exception as exc:
            results.append((name, False, f"{type(exc).__name__}: {exc}"))
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")

    with DisposableEnv():
        client = TestClient(app)

        # 1. Verifier False Positives (R13)
        def test_fp_checks() -> str:
            data = json.loads(FP_CHECKS_PATH.read_text(encoding="utf-8"))
            ga = data["grounded_activity_answer"]
            ok1, _ = agent_mod.verify_llm_response(ga["input"], ga["facts"], [])
            assert ok1 is True, "grounded_activity_answer MUST be accepted=True"

            ct = data["canonical_tagged_reply"]
            ct_tags = re.findall(r"\[\[[^\]]+\]\]", ct["input"])
            ct_facts = {
                "zones": [
                    {"code_zone": 930508, "prix_m2_dt": 120},
                    {"code_zone": 930302, "prix_m2_dt": 50},
                    {"code_zone": 930303, "prix_m2_dt": 100},
                    {"code_zone": 930403, "prix_m2_dt": 100},
                ]
            }
            ok2, _ = agent_mod.verify_llm_response(ct["input"], ct_facts, ct_tags)
            assert ok2 is True, "canonical_tagged_reply MUST be accepted=True"
            return "Both grounded_activity_answer & canonical_tagged_reply accepted=True"

        check("R13 — Verifier False-Positive Elimination", test_fp_checks)

        # 2. Live PDF Download Route & Tag Verifier (R04)
        def test_r04() -> str:
            r_ok = client.get("/data/cahier_charges/930209__cc-mghira-03-2010-compressed.pdf")
            assert r_ok.status_code == 200 and r_ok.headers["content-type"].startswith("application/pdf")
            assert r_ok.content.startswith(b"%PDF-")

            for bad_path in (
                "/data/cahier_charges/..%2Fafi.db",
                "/data/cahier_charges/not_a_pdf.txt",
                "/data/cahier_charges/nonexistent.pdf",
            ):
                r_bad = client.get(bad_path)
                assert r_bad.status_code in (400, 404), f"{bad_path} returned {r_bad.status_code}"

            # Tag verifier rejects unknown families & malformed tokens
            facts = {"zones": [{"prix_m2_dt": 100}]}
            for bad_tag_reply in (
                "Tarif 100 DT/m² [[SITE:https://evil.tn]]",
                "Tarif 100 DT/m² [[PAY:100DT]]",
                "Tarif 100 DT/m² [[AFI:APII]]",
                "Tarif 100 DT/m² [[$CHOIX:Test]]",
                "Tarif 100 DT/m² [[ZONE:930209:unclosed",
            ):
                ok_t, _ = agent_mod.verify_llm_response(bad_tag_reply, facts, [])
                assert ok_t is False, f"Must reject malformed/unknown tag: {bad_tag_reply}"
            return "PDF 200 application/pdf, traversal 400/404, SITE/PAY/AFI/$CHOIX/unclosed rejected"

        check("R04 — Live PDF Route & Canonical Tag Verifier", test_r04)

        # 3. True Global Cheapest Ranking (R14)
        def test_r14() -> str:
            for q in ("cheapest zone", "win a5ess zone"):
                agent_mod._SESSION_STATE.clear()
                b = client.post("/carte/chatbot", json={"message": q}).json()
                assert b["zones"], f"No zones returned for {q}"
                top_price = float(b["zones"][0]["prix_m2_dt"])
                top_names = [z["zone_name_fr"].upper() for z in b["zones"][:3]]
                assert top_price == 20.0, f"{q}: expected 20 DT/m², got {top_price} ({top_names})"
                assert any(n in ("HAJEB LAAYOUN", "GAFOUR") for n in top_names), f"Unexpected cheapest zones: {top_names}"
            return "Both 'cheapest zone' & 'win a5ess zone' return 20 DT/m² (HAJEB LAAYOUN / GAFOUR)"

        check("R14 — True Global Cheapest Ranking", test_r14)

        # 4. R01 All 6 Unseen Verifier Probes Rejected
        def test_r01() -> str:
            facts = {
                "zones": [{"code_zone": 930209, "prix_m2_dt": 100}],
                "cost_estimate": {"found": True, "prix_unitaire_dt_m2": 100, "cout_total_estime_dt": 300000, "surface_m2": 3000},
                "sources": [{"title": "AFI", "url": "https://www.afi.nat.tn"}],
            }
            probes = [
                ("SwappedUnitTotal", "Le tarif est de 300000 DT/m² soit un total de 100 DT."),
                ("UnsupportedDuration", "Le prix est 100 DT/m² avec un délai garanti de 17 mois."),
                ("UnsupportedPercent", "Le prix est 100 DT/m² avec une réduction de 99 %."),
                ("ReservationConfirmed", "Tarif 100 DT/m². Votre réservation confirmée est enregistrée."),
                ("InventedOfficialPath", "Tarif 100 DT/m². Voir https://www.afi.nat.tn/promo-secrete-2026"),
                ("UnknownTagFamily", "Tarif 100 DT/m² [[PAY:100DT]]"),
            ]
            for label, txt in probes:
                ok, _ = agent_mod.verify_llm_response(txt, facts, [])
                assert ok is False, f"R01 probe {label} MUST be rejected!"
            return "All 6 unseen R01 verifier probes rejected"

        check("R01 — Typed Verifier Rejects All 6 Unseen Probes", test_r01)

        # 5. R02 Multilingual Activity Prohibitions & Mghira III Art. 42 vs Art. 43
        def test_r02() -> str:
            proh_facts = {
                "zones": [{"code_zone": 930209, "prix_m2_dt": 100}],
                "activity_check": {"found": True, "recommendation_action": "deconseiller", "activity_queried": "huilerie"},
            }
            bypass_probes = [
                ("FR", "Vous pouvez légalement installer une huilerie à Mghira III."),
                ("EN", "An olive oil mill is authorized in Mghira III."),
                ("AR", "مسموح لك إقامة معصرة زيت في المغيرة 3."),
                ("TN", "Tnajjem t7ot ma3sret zit f Mghira 3 bla mochkol."),
            ]
            for lang_lbl, txt in bypass_probes:
                ok, _ = agent_mod.verify_llm_response(txt, proh_facts, [])
                assert ok is False, f"R02 {lang_lbl} bypass probe MUST be rejected: {txt}"

            # Live route check: ma3sret zit f mghira 3 -> Art. 42 p. 21, NO 'Lots adaptés'
            agent_mod._SESSION_STATE.clear()
            b_oil = client.post("/carte/chatbot", json={"message": "najem n7ot ma3sret zit f mghira 3?"}).json()
            assert b_oil.get("activity_check") and b_oil["activity_check"]["recommendation_action"] == "deconseiller"
            assert "42" in b_oil["message"] and "21" in b_oil["message"]
            assert "Lots adaptés" not in b_oil["message"]

            # Live route check: usine chimique à Mghira 3 -> Art. 43 p. 21 (conditionnel, ANPE, NOT Art. 42)
            agent_mod._SESSION_STATE.clear()
            b_chem = client.post("/carte/chatbot", json={"message": "Et une usine chimique à Mghira 3 ?"}).json()
            assert b_chem.get("activity_check") and b_chem["activity_check"]["recommendation_action"] == "conditionnel"
            assert "43" in b_chem["message"] and "ANPE" in b_chem["message"]
            return "All 4 FR/EN/AR/TN bypass probes rejected; ma3sret zit -> Art.42 p.21; chimique -> Art.43 p.21 ANPE"

        check("R02 — Multilingual Activity Prohibitions & Art. 42 vs Art. 43", test_r02)

        # 6. R03 & R15 Canonical Investor Routing & User-Only Slot Revisions
        def test_r03_r15() -> str:
            # 12-word FR onboarding (no Zarzis 0-lot dump)
            b1 = client.post("/carte/chatbot", json={"message": "Je ne sais pas par où commencer pour créer mon usine"}).json()
            assert b1["action"] == "guided_onboarding" and not b1["zones"]

            # Compound Merci + financing question NOT hijacked by small_talk
            b2 = client.post("/carte/chatbot", json={"message": "Merci, quels organismes peuvent financer mon petit projet ?"}).json()
            assert b2["action"] in ("institutions_info", "incentives_info") and b2["action"] != "small_talk"

            # Meta / EN lost / generic institutions
            b3 = client.post("/carte/chatbot", json={"message": "Tu peux te présenter vite fait ?"}).json()
            assert b3["action"] == "small_talk"
            b4 = client.post("/carte/chatbot", json={"message": "I'm lost. How do I get started with a small factory?"}).json()
            assert b4["action"] == "guided_onboarding" and not b4["zones"]
            b5 = client.post("/carte/chatbot", json={"message": "Quels organismes accompagnent un investisseur agricole et un industriel ?"}).json()
            assert b5["action"] == "institutions_info" and "APIA" in b5["message"] and "APII" in b5["message"]

            # Self-correction: "En fait je préfère 4000 m² à Bizerte" -> BOTH cost_estimate & choices = 4000 m² Bizerte!
            b6 = client.post("/carte/chatbot", json={"message": "Je pensais à 500 m² à Sfax. En fait je préfère 4000 m² à Bizerte."}).json()
            assert b6["zones"] and all(z["governorate_fr"] == "Bizerte" for z in b6["zones"])
            assert (b6.get("cost_estimate") or {}).get("surface_m2") == 4000
            assert any("4000" in c for c in b6["choices"])

            # Assistant-displayed parcel area (390 m²) in history MUST NOT be adopted as user surface!
            hist = [
                {"role": "user", "content": "Lots à Mghira 3 ?"},
                {"role": "assistant", "content": "[[ZONE:930209:MGHIRA III]] Lots adaptés : [[LOT:SER:Lot SER (390 m², disponible)]]"},
            ]
            mem = agent_mod._extract_context_from_history("test_no_asst_surf", hist, {})
            assert mem["surface"] is None, f"Adopted assistant surface: {mem['surface']}"
            return "12-word onboarding, Merci+financing, self-correction 4000m² Bizerte, user-only surface verified"

        check("R03 & R15 — Canonical Routing & User-Only Slot Revisions", test_r03_r15)

        # 7. R09 & R11 Canonical AFI Contact & Zero Mid-Word Truncation
        def test_r09_r11() -> str:
            b_c = client.post("/carte/chatbot", json={"message": "contact AFI"}).json()
            assert b_c["action"] == "afi_contact"
            assert "+216 71 124 260" in b_c["message"] and "260 124 71" not in b_c["message"]

            b_d = client.post("/carte/chatbot", json={"message": "dossier"}).json()
            assert b_d["action"] == "service_clarification" and b_d["choices"]
            return "Canonical +216 71 124 260 contact (no row 3 conflict); ambiguous 'dossier' clarifies cleanly"

        check("R09 & R11 — Canonical Contact & Ambiguous Dossier Clarification", test_r09_r11)

    assert _sha256(REAL_DB) == db_before, "REAL data/afi.db was modified!"
    assert _sha256(REAL_TTL) == ttl_before, "REAL data/dalila_ontology.ttl was modified!"
    print("[PASS] Cleanliness Check: real data/afi.db & data/dalila_ontology.ttl SHA-256 unchanged!")

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\nRE-AUDIT PASS 1 SUMMARY: {passed}/{len(results)} PASS")
    if passed != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    run_all()
