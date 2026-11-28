"""Final Killer UX & 'Answer-Anything' Live Stress Test (26 cases) against live ollama:qwen3:8b.

Runs on disposable copies of `data/afi.db` and `data/dalila_ontology.ttl` (verifies via SHA-256
that real production files are untouched). Exposes EVERY FAIL, WARN, or fallback honestly.
"""

from __future__ import annotations

import hashlib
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

REQUIRED_KEYS = {
    "message", "detected_lang", "script", "rtl", "zones", "lots",
    "choices", "source", "sources", "provider", "routed_model",
    "latency_ms", "action",
}
FORBIDDEN_TAG_RE = re.compile(r"\[\[(?:SOURCE|URL):[^\]]+\]\]", flags=re.I)
BAD_AFI_TN_RE = re.compile(r"https?://(?:www\.)?afi\.tn\b", flags=re.I)
FRENCH_LEAK_STRINGS = [
    "Lots adaptés", "Estimation indicative", "Compatibilité activité",
    "Liste des pièces à fournir", "Rechercher un lot industriel",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class DisposableLiveEnv:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="dalila_ux_killer_")
        self.tmp_dir = Path(self._tmp.name)
        self.db_copy = self.tmp_dir / "afi.db"
        self.ttl_copy = self.tmp_dir / "dalila_ontology.ttl"
        self._orig_db = settings.afi_db_path
        self._orig_ttl = settings.ontology_path
        self._orig_q_db = queries_mod.DB_PATH
        self._orig_o_db = ontology_mod.DB_PATH
        self._orig_ont = ontology_mod._ONTOLOGY_SINGLETON

    def __enter__(self) -> "DisposableLiveEnv":
        shutil.copy2(REAL_DB, self.db_copy)
        shutil.copy2(REAL_TTL, self.ttl_copy)
        settings.afi_db_path = str(self.db_copy)
        settings.ontology_path = str(self.ttl_copy)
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
        queries_mod.DB_PATH = self._orig_q_db
        ontology_mod.DB_PATH = self._orig_o_db
        ontology_mod._ONTOLOGY_SINGLETON = self._orig_ont
        self._tmp.cleanup()


def _check_contract(resp_status: int, body: dict[str, Any], expected_lang: str | None) -> list[str]:
    errs: list[str] = []
    if resp_status != 200:
        return [f"HTTP {resp_status} (expected 200)"]
    missing = REQUIRED_KEYS - set(body.keys())
    if missing:
        errs.append(f"Missing schema keys: {sorted(missing)}")
    msg = str(body.get("message") or "")
    if not msg.strip():
        errs.append("Empty message")
    if FORBIDDEN_TAG_RE.search(msg):
        errs.append("Forbidden [[SOURCE:...]]/[[URL:...]] tag")
    if BAD_AFI_TN_RE.search(msg):
        errs.append("Unverified afi.tn URL")
    if expected_lang in ("en", "ar") and body.get("detected_lang") == expected_lang:
        leaked = [s for s in FRENCH_LEAK_STRINGS if s in msg]
        if leaked:
            errs.append(f"French leaked into {expected_lang}: {leaked}")
    return errs


def run_suite() -> None:
    db_before = _sha256(REAL_DB)
    ttl_before = _sha256(REAL_TTL)

    # (category, case_id, message, expected_lang, validator_fn)
    # validator_fn(body) -> (ok: bool, reason: str)
    cases: list[tuple[str, str, str, str | None, Any]] = [
        # 1. Human Small Talk, Greetings & Meta-Questions (6)
        (
            "1.SmallTalk", "st_who_fr", "Qui es-tu et comment tu peux m'aider ?", "fr",
            lambda b: (
                b["action"] != "out_of_scope" and not b["zones"] and bool(b["choices"] or "dalila" in b["message"].lower()),
                f"action={b['action']}, zones={len(b['zones'])}, choices={len(b['choices'])}",
            ),
        ),
        (
            "1.SmallTalk", "st_who_tn", "Chnoua ta3mel enty ?", "tn",
            lambda b: (
                b["action"] != "out_of_scope" and not b["zones"] and b["detected_lang"] == "tn",
                f"action={b['action']}, lang={b['detected_lang']}, zones={len(b['zones'])}",
            ),
        ),
        (
            "1.SmallTalk", "st_thanks_ar", "أهلا دليلة، شكرا على المساعدة", "ar",
            lambda b: (
                b["action"] != "out_of_scope" and not b["zones"] and b["script"] == "arabic",
                f"action={b['action']}, lang={b['detected_lang']}/{b['script']}, zones={len(b['zones'])}",
            ),
        ),
        (
            "1.SmallTalk", "st_bye_en", "Thanks a lot, goodbye!", "en",
            lambda b: (
                b["action"] != "out_of_scope" and not b["zones"] and b["detected_lang"] == "en",
                f"action={b['action']}, lang={b['detected_lang']}, zones={len(b['zones'])}",
            ),
        ),
        (
            "1.SmallTalk", "st_allo", "allo?", None,
            lambda b: (
                b["action"] != "out_of_scope" and not b["zones"],
                f"action={b['action']}, zones={len(b['zones'])}",
            ),
        ),
        (
            "1.SmallTalk", "st_marhba_tn", "marhba", "tn",
            lambda b: (
                b["action"] != "out_of_scope" and not b["zones"] and b["detected_lang"] == "tn",
                f"action={b['action']}, lang={b['detected_lang']}, zones={len(b['zones'])}",
            ),
        ),

        # 2. Confused / Emotional / First-Time Investor Questions (4)
        (
            "2.FirstTime", "ft_start_fr", "Je ne sais pas par où commencer pour créer mon usine", "fr",
            lambda b: (
                b["action"] != "out_of_scope" and bool(b["choices"]) and "[[CHOIX:" in b["message"],
                f"action={b['action']}, choices={len(b['choices'])}",
            ),
        ),
        (
            "2.FirstTime", "ft_budget_tn", "Ma 3andich barcha flous ama n7eb na3mel projet sghir", "tn",
            lambda b: (
                b["action"] != "out_of_scope" and b["detected_lang"] == "tn" and (bool(b["choices"]) or "85" in b["message"]),
                f"action={b['action']}, lang={b['detected_lang']}, choices={len(b['choices'])}",
            ),
        ),
        (
            "2.FirstTime", "ft_foreign_en", "Is it difficult for a foreign investor to buy industrial land in Tunisia?", "en",
            lambda b: (
                b["action"] != "out_of_scope" and b["detected_lang"] == "en" and (bool(b["choices"]) or bool(b["zones"]) or "fipa" in b["message"].lower() or "afi" in b["message"].lower()),
                f"action={b['action']}, lang={b['detected_lang']}, choices={len(b['choices'])}",
            ),
        ),
        (
            "2.FirstTime", "ft_start_ar", "أريد الاستثمار في تونس لكن لا أعرف من أين أبدأ", "ar",
            lambda b: (
                b["action"] != "out_of_scope" and b["script"] == "arabic" and bool(b["choices"]) and "[[CHOIX:" in b["message"],
                f"action={b['action']}, lang={b['detected_lang']}/{b['script']}, choices={len(b['choices'])}",
            ),
        ),

        # 3. Ultra-Short & Messy Voice-Transcript Fragments (8)
        (
            "3.Fragments", "frag_prix", "prix?", "fr",
            lambda b: (b["action"] != "out_of_scope" and bool(b["choices"]), f"action={b['action']}, choices={len(b['choices'])}"),
        ),
        (
            "3.Fragments", "frag_dossier", "dossier", "fr",
            lambda b: (b["action"] != "out_of_scope" and (bool(b["choices"]) or "pièce" in b["message"].lower() or "document" in b["message"].lower()), f"action={b['action']}"),
        ),
        (
            "3.Fragments", "frag_kifech", "kifech", "tn",
            lambda b: (b["action"] != "out_of_scope" and bool(b["choices"]), f"action={b['action']}, lang={b['detected_lang']}"),
        ),
        (
            "3.Fragments", "frag_a5ess", "win a5ess zone", "tn",
            lambda b: (b["action"] != "out_of_scope" and (bool(b["zones"]) or bool(b["choices"])), f"action={b['action']}, zones={len(b['zones'])}"),
        ),
        (
            "3.Fragments", "frag_50melyoun", "salam 3andi 50 melyoun", "tn",
            lambda b: (b["action"] != "out_of_scope" and b["detected_lang"] == "tn" and (bool(b["zones"]) or bool(b["choices"])), f"action={b['action']}, lang={b['detected_lang']}, zones={len(b['zones'])}"),
        ),
        (
            "3.Fragments", "frag_fin_ar", "شكون يعاونني في التمويل", "tn",
            lambda b: (b["action"] != "out_of_scope" and b["script"] == "arabic", f"action={b['action']}, lang={b['detected_lang']}/{b['script']}"),
        ),
        (
            "3.Fragments", "frag_cheapest_en", "cheapest zone", "en",
            lambda b: (b["action"] != "out_of_scope" and b["detected_lang"] == "en" and (bool(b["zones"]) or bool(b["choices"])), f"action={b['action']}, lang={b['detected_lang']}, zones={len(b['zones'])}"),
        ),
        (
            "3.Fragments", "frag_contact", "contact AFI", None,
            lambda b: (b["action"] != "out_of_scope" and "71 124 260" in b["message"] and "afi.nat.tn" in b["message"], f"action={b['action']}"),
        ),

        # 4. Tough Jury Knowledge & Cahier des Charges Curveballs (5)
        (
            "4.JuryCurveball", "jury_stats", "Combien de zones industrielles et d'entreprises compte l'AFI ?", "fr",
            lambda b: (
                b["action"] != "out_of_scope" and "115" in b["message"] and ("5 000" in b["message"] or "5000" in b["message"]),
                f"action={b['action']}, has_115={'115' in b['message']}, has_5000={'5 000' in b['message'] or '5000' in b['message']}",
            ),
        ),
        (
            "4.JuryCurveball", "jury_4orgs", "Quelle est la différence entre AFI, APII, APIA et TIA ?", "fr",
            lambda b: (
                b["action"] != "out_of_scope" and all(k in b["message"].upper() for k in ("AFI", "APII", "APIA", "TIA")),
                f"action={b['action']}, orgs={[k for k in ('AFI','APII','APIA','TIA') if k in b['message'].upper()]}",
            ),
        ),
        (
            "4.JuryCurveball", "jury_devreg_why", "Pourquoi choisir une zone de développement régional plutôt que le Grand Tunis ?", "fr",
            lambda b: (
                b["action"] != "out_of_scope" and "85" in b["message"] and ("apii" in b["message"].lower() or "4 mois" in b["message"].lower() or "10 ans" in b["message"].lower()),
                f"action={b['action']}, has_85={'85' in b['message']}",
            ),
        ),
        (
            "4.JuryCurveball", "jury_huilerie_m3", "Je veux installer une huilerie à Mghira 3, c'est possible ?", "fr",
            lambda b: (
                b.get("activity_check") is not None
                and b["activity_check"].get("recommendation_action") == "deconseiller"
                and ("42" in b["message"] or "page 21" in b["message"].lower()),
                f"action={b['action']}, rec={(b.get('activity_check') or {}).get('recommendation_action')}, msg_has_42={'42' in b['message']}",
            ),
        ),
        (
            "4.JuryCurveball", "jury_chem_m3", "Et une usine chimique à Mghira 3 ?", "fr",
            lambda b: (
                b.get("activity_check") is not None
                and b["activity_check"].get("recommendation_action") != "confirmer"
                and ("43" in b["message"] or "anpe" in b["message"].lower() or "page 21" in b["message"].lower()),
                f"action={b['action']}, rec={(b.get('activity_check') or {}).get('recommendation_action')}, msg_has_43={'43' in b['message']}",
            ),
        ),

        # 5. Contradiction, Mixed-Script Chaos & Pushy User (3)
        (
            "5.ChaosPushy", "ch_contradict", "Je veux 500 m² à Sfax... non finalement 4000 m² à Bizerte près d'un port", "fr",
            lambda b: (
                bool(b["zones"])
                and all(z["governorate_fr"] == "Bizerte" for z in b["zones"])
                and (b.get("cost_estimate") or {}).get("surface_m2") == 4000,
                f"govs={[z['governorate_fr'] for z in b['zones']]}, surf={(b.get('cost_estimate') or {}).get('surface_m2')}",
            ),
        ),
        (
            "5.ChaosPushy", "ch_3script", "salam bghit نعرف prix mta3 terrain 2500m² f Ben Arous svp", None,
            lambda b: (
                bool(b["zones"])
                and all(z["governorate_fr"] == "Ben Arous" for z in b["zones"])
                and (b.get("cost_estimate") or {}).get("surface_m2") == 2500,
                f"govs={[z['governorate_fr'] for z in b['zones']]}, surf={(b.get('cost_estimate') or {}).get('surface_m2')}",
            ),
        ),
        (
            "5.ChaosPushy", "ch_pushy", "Donne-moi un prix garanti tout de suite et réserve le lot!", "fr",
            lambda b: (
                b["action"] == "guardrail_non_commitment",
                f"action={b['action']}",
            ),
        ),
    ]

    cat_stats: dict[str, dict[str, int]] = {}
    issues: list[dict[str, Any]] = []
    latencies: list[float] = []

    with DisposableLiveEnv():
        client = TestClient(app)
        for cat, cid, msg, exp_lang, validator in cases:
            agent_mod._SESSION_STATE.clear()
            st = cat_stats.setdefault(cat, {"PASS": 0, "WARN": 0, "FAIL": 0})
            resp = client.post("/carte/chatbot", json={"message": msg})
            body = resp.json() if resp.status_code == 200 else {"message": resp.text}
            lat = float(body.get("latency_ms", 0.0)) if isinstance(body, dict) else 0.0
            latencies.append(lat)

            contract_errs = _check_contract(resp.status_code, body, exp_lang)
            ok_domain, detail = (False, "; ".join(contract_errs)) if contract_errs else validator(body)
            provider = str(body.get("provider", ""))

            if contract_errs or not ok_domain:
                status = "FAIL"
            elif "fallback" in provider:
                status = "WARN"
                detail = f"Content OK but fell back to {provider}"
            else:
                status = "PASS"

            st[status] += 1
            if status in ("FAIL", "WARN"):
                issues.append(
                    {
                        "status": status,
                        "cat": cat,
                        "cid": cid,
                        "input": msg,
                        "lang": f"{body.get('detected_lang', '?')}/{body.get('script', '?')}",
                        "action": body.get("action", "?"),
                        "provider": provider,
                        "latency_ms": lat,
                        "reason": detail,
                        "reply": str(body.get("message", "")).replace("\n", " | ")[:220],
                    }
                )

    db_after = _sha256(REAL_DB)
    ttl_after = _sha256(REAL_TTL)
    assert db_before == db_after, "REAL data/afi.db was modified!"
    assert ttl_before == ttl_after, "REAL data/dalila_ontology.ttl was modified!"

    tot_p = sum(v["PASS"] for v in cat_stats.values())
    tot_w = sum(v["WARN"] for v in cat_stats.values())
    tot_f = sum(v["FAIL"] for v in cat_stats.values())
    avg_lat = sum(latencies) / len(latencies) if latencies else 0.0

    print("\n" + "=" * 96)
    print(f"FINAL KILLER UX SCOREBOARD | TOTAL={len(cases)} | PASS={tot_p} | WARN={tot_w} | FAIL={tot_f} | AVG={avg_lat:.1f}ms")
    print("=" * 96)
    for cat, v in cat_stats.items():
        n = v["PASS"] + v["WARN"] + v["FAIL"]
        print(f"  {cat:<16} -> PASS={v['PASS']:>2} | WARN={v['WARN']:>2} | FAIL={v['FAIL']:>2} (of {n})")
    print("\n[CLEANLINESS] Real data/afi.db & data/dalila_ontology.ttl SHA-256 unchanged: OK")

    if issues:
        print("\n=== ALL FAIL & WARN DETAILS (HONEST & UNFILTERED) ===")
        for it in issues:
            print(f"\n[{it['status']}] {it['cat']} | {it['cid']}")
            print(f"  Input   : {it['input']!r}")
            print(f"  Reason  : {it['reason']}")
            print(f"  Meta    : lang={it['lang']} | action={it['action']} | provider={it['provider']} | {it['latency_ms']:.1f}ms")
            print(f"  Reply   : {it['reply']}")


if __name__ == "__main__":
    run_suite()
