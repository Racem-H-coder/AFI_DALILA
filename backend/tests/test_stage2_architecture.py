"""Stage 2 Verification & Benchmark Suite:
  1. Small Shared Typed Contracts (InputAnalysis, SessionState, Decision, ReplyPlan)
  2. Unseen Dialogue History & Correction Variants (assistant parcel areas NEVER overwrite user requirements)
  3. Changing-DB-Value Tests (mutated prices, subsidies, and Cahier citations on disposable DB copy)
  4. Activity Polarity & 4-State Verdicts (prohibited / conditional / permitted / needs_verification)
  5. Bounded Single-Model RTX 3050 Execution, Non-Blocking /health/live, & Separated Deterministic vs Live Ollama Latency

Runs strictly on disposable copies of data/afi.db (sqlite3.backup) and data/dalila_ontology.ttl.
"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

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

    tmpdir = Path(tempfile.mkdtemp(prefix="dalila_stage2_"))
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
    import backend.services.runtime as runtime_mod
    import backend.services.session_state as ss_mod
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

    # Phase A: Deterministic / Mocked LLM checks (strictly separated from Live Ollama)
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
        print("=== 1. Shared Contracts, Confirmed Session State & Unseen Corrections ===")
        sid = "stage2_corr_sess"
        # Turn 1: User asks for 2500 m² in Sfax
        t1 = client.post("/carte/chatbot", json={"message": "Je cherche un terrain de 2500 m² à Sfax", "contexte": {"session_id": sid}}).json()
        check(
            "Turn 1 emits typed session_state, pdf_inputs, reply_plan",
            t1["action"] == "lot_search"
            and t1["session_state"]["confirmed_slots"]["governorate"] == "Sfax"
            and t1["session_state"]["confirmed_slots"]["surface_m2"] == 2500.0
            and t1["pdf_inputs"]["surface_m2"] == 2500.0
            and t1["pdf_inputs"]["governorate"] == "Sfax"
            and bool(t1["reply_plan"]["spoken_plan"]),
            f"slots={t1['session_state']['confirmed_slots']}",
        )

        # Turn 2: History contains an assistant message proposing a 9,500 m² parcel!
        # User asks cost without repeating surface -> MUST use user's 2500 m², NEVER assistant's 9500 m²!
        fake_history = [
            {"role": "user", "content": "Je cherche un terrain de 2500 m² à Sfax"},
            {"role": "assistant", "content": "Voici [[ZONE:930801:THYNA]] — Lot 42 (9500 m², disponible)."},
        ]
        t2 = client.post(
            "/carte/chatbot",
            json={"message": "Combien ça coûte ?", "history": fake_history, "contexte": {"session_id": "stage2_fresh_hist"}},
        ).json()
        check(
            "Assistant offered parcel area (9500 m²) NEVER overwrites user requested surface (2500 m²)",
            t2["action"] == "cost_estimate"
            and t2["cost_estimate"]["surface_m2"] == 2500.0,
            f"cost_est={t2.get('cost_estimate')}",
        )

        # Turn 3: Area-only correction on same session -> retains governorate='Sfax' and updates surface to 4500 m²!
        t3 = client.post(
            "/carte/chatbot",
            json={"message": "Non finalement 4500 m²", "history": fake_history, "contexte": {"session_id": sid}},
        ).json()
        check(
            "Area-only correction updates surface=4500 while retaining confirmed governorate=Sfax",
            t3["action"] in ("lot_search", "no_matching_lots")
            and t3["session_state"]["confirmed_slots"]["surface_m2"] == 4500.0
            and t3["session_state"]["confirmed_slots"]["governorate"] == "Sfax"
            and t3["pdf_inputs"]["surface_m2"] == 4500.0,
            f"slots={t3['session_state']['confirmed_slots']}",
        )

        # Turn 4: Ordinal reference "el thenya" resolves to 2nd zone in session!
        sid_ord = "stage2_ord_sess"
        o1 = client.post("/carte/chatbot", json={"message": "7achti b 9at3a 2000m2 f ben arous wala sfks", "contexte": {"session_id": sid_ord}}).json()
        z_codes = o1["session_state"]["selected_zone_codes"]
        check("Multi-gov search stores >= 2 selected_zone_codes", len(z_codes) >= 2, str(z_codes))
        if len(z_codes) >= 2:
            o2 = client.post("/carte/chatbot", json={"message": "9addeh soum el thenya?", "contexte": {"session_id": sid_ord}}).json()
            check(
                "Ordinal 'el thenya' resolves to 2nd zone in SessionState",
                o2["action"] in ("lot_search", "cost_estimate")
                and (
                    (o2.get("zones") and o2["zones"][0]["code_zone"] == z_codes[1])
                    or (o2.get("cost_estimate") and o2["cost_estimate"]["code_zone"] == z_codes[1])
                ),
                f"expected_code={z_codes[1]}, got_zones={[z['code_zone'] for z in o2.get('zones', [])]}, cost={o2.get('cost_estimate')}",
            )

        # SessionStore TTL & bounded capacity test
        mini_store = ss_mod.SessionStore(ttl_seconds=0.05, max_sessions=2)
        mini_store.save(mini_store.get_or_create("sA"))
        mini_store.save(mini_store.get_or_create("sB"))
        mini_store.save(mini_store.get_or_create("sC"))
        check("SessionStore enforces max_sessions=2 bound", mini_store.count() == 2)
        time.sleep(0.08)
        check("SessionStore expires TTL-elapsed sessions", mini_store.count() == 0)

        print("\n=== 2. Changing-DB-Value Tests (Mutated Disposable DB & Cahiers) ===")
        # 2a. Mutate a visible zone's price to 13.5 DT/m² -> prove cheapest ranking is 100% dynamic (NEVER hardcoded 20!)
        conn = sqlite3.connect(str(tmp_db))
        conn.execute("UPDATE zones SET prixunitaire = 13.5, zone_show = 1 WHERE code_zone = 930506")
        conn.commit()
        conn.close()
        r_cheap = client.post("/carte/chatbot", json={"message": "win a5ess zone f tounes?", "contexte": {"session_id": "s2_cheap"}}).json()
        check(
            "Mutated cheapest price (13.5 DT/m²) wins dynamically over old 20 DT/m²",
            r_cheap["action"] == "lot_search"
            and r_cheap["zones"][0]["code_zone"] == 930506
            and float(r_cheap["zones"][0]["prix_m2_dt"]) == 13.5
            and "13.5 DT/m²" in r_cheap["message"],
            f"top_zone={r_cheap['zones'][0]['zone_name_fr']} ({r_cheap['zones'][0]['prix_m2_dt']} DT/m²)",
        )

        # 2b. Mutate zone_devReg from 1 -> 0 on Sbikha (932107) -> prove subsidy eligibility updates dynamically!
        conn = sqlite3.connect(str(tmp_db))
        conn.execute("UPDATE zones SET zone_devReg = 0 WHERE code_zone = 932107")
        conn.commit()
        conn.close()
        cmp_sbikha = queries.compare_zones([932107])["zones"][0]
        check(
            "Mutated zone_devReg=0 flips subsidy eligibility to False dynamically",
            cmp_sbikha["incentives"]["state_subsidy_eligible"] is False and cmp_sbikha["incentives"]["max_land_subsidy_pct"] == 0,
            str(cmp_sbikha["incentives"]),
        )

        print("\n=== 3. Activity Polarity, 4-State Verdicts & Non-Hardcoded Citations ===")
        # Prohibited (Mghira III huilerie -> real Art. 42 p. 21)
        act_proh = queries.check_zone_activity_and_neighbors(930209, "huilerie")
        check("Mghira III huilerie -> verdict='prohibited'", act_proh["verdict"] == "prohibited" and act_proh["recommendation_action"] == "deconseiller", act_proh["verdict"])

        # Conditional (Mghira III chimique -> real Art. 43 p. 21 ANPE)
        act_cond = queries.check_zone_activity_and_neighbors(930209, "chimique")
        check("Mghira III chimique -> verdict='conditional'", act_cond["verdict"] == "conditional" and act_cond["recommendation_action"] == "conditionnel", act_cond["verdict"])

        # Missing cahier -> MUST be 'needs_verification' (NEVER 'permitted' and NEVER fake Art. 42/43!)
        conn = sqlite3.connect(str(tmp_db))
        no_cahier_code = conn.execute("SELECT code_zone FROM zones WHERE code_zone NOT IN (930209, 930506, 932107) LIMIT 1").fetchone()[0]
        conn.close()
        act_missing = queries.check_zone_activity_and_neighbors(no_cahier_code, "electronique")
        check(
            "Zone without matching rule -> verdict='needs_verification' (NEVER 'permitted')",
            act_missing["verdict"] == "needs_verification",
            f"code={no_cahier_code}, verdict={act_missing['verdict']}",
        )

        # Synthetic prohibited clause WITHOUT article/page -> must NOT fabricate 'Article 42' or 'page 21'!
        fake_act_res = {
            "found": True,
            "code_zone": 999999,
            "zone_name_fr": "ZONE TEST SYNTHETIQUE",
            "activity_queried": "tannerie",
            "classified_sector": "Cuir",
            "verdict": "prohibited",
            "recommendation_action": "deconseiller",
            "cahier_des_charges": {
                "cahier_available": True,
                "pdf_filename": "test.pdf",
                "matched_forbidden_clauses": [{"excerpt": "tannerie interdite"}],
                "matched_conditional_articles": [],
                "matched_articles": [],
            },
        }
        rendered_no_art = agent_mod._build_deterministic_message(
            lang="fr", script="latin", action="activity_check",
            zones=[{"code_zone": 999999, "zone_name_fr": "ZONE TEST SYNTHETIQUE", "governorate_fr": "Sfax", "available_lots_count": 1}],
            cost_estimate=None, service_res=None, activity_res=fake_act_res,
            knowledge_res=None, ontology_res={}, choices=[],
        )
        check(
            "Prohibited rendering NEVER fabricates Article 42 or page 21 when absent from cahier",
            "interdite" in rendered_no_art.lower() and "42" not in rendered_no_art and "page 21" not in rendered_no_art,
            rendered_no_art[:140],
        )

        # Verifier checks (prohibition bypass, swapped unit/total prices)
        ok_bypass, _ = agent_mod.verify_llm_response(
            "Vous pouvez installer une huilerie à Mghira III, c'est autorisé (Article 42, page 21).",
            facts={"activity_check": act_proh, "zones": [], "sources": []},
            expected_tags=[],
            lang="fr",
            action="activity_check",
        )
        check("verify_llm_response blocks prohibition bypass", ok_bypass is False)

        print("\n=== 4. Bounded Execution, /health/live, /health/ready & Latency ===")
        t_hl0 = time.perf_counter()
        hl = client.get("/health/live")
        hl_ms = (time.perf_counter() - t_hl0) * 1000.0
        hr = client.get("/health/ready")
        check("/health/live responds alive quickly", hl.status_code == 200 and hl.json().get("status") == "alive", f"{hl_ms:.2f} ms")
        check(
            "/health/ready exposes workers & delivery_metrics",
            hr.status_code == 200 and "workers" in hr.json() and "delivery_metrics" in hr.json(),
            str(hr.json().get("delivery_metrics")),
        )

        # BoundedWorkerPool concurrency & queue-full test
        async def _test_pool():
            pool = runtime_mod.BoundedWorkerPool(name="test_pool", max_workers=1, max_queue=1, default_timeout_s=2.0)
            def _slow():
                time.sleep(0.15)
                return "ok"
            t_a = asyncio.create_task(pool.run(_slow))
            await asyncio.sleep(0.02)
            t_b = asyncio.create_task(pool.run(_slow))
            await asyncio.sleep(0.02)
            queue_rejected = False
            try:
                await pool.run(_slow)
            except TimeoutError:
                queue_rejected = True
            r_a, w_a = await t_a
            r_b, w_b = await t_b
            return r_a == "ok" and r_b == "ok" and queue_rejected and w_b >= 50.0, pool.stats()

        pool_ok, pool_stats = asyncio.run(_test_pool())
        check("BoundedWorkerPool enforces max_workers=1, measures queue_wait, rejects queue overflow", pool_ok, str(pool_stats))

        # Measure deterministic server text latency (5 calls)
        det_latencies: list[float] = []
        for q in (
            "win a5ess zone f tounes?",
            "Je cherche un terrain de 2000 m² à Sfax",
            "famechi ardh fl blasa lfoulaneya?",
            "el banka talba war9a lel kridi",
            "najem n7ot ma3sret zit f mghira 3?",
        ):
            t0 = time.perf_counter()
            r = client.post("/carte/chatbot", json={"message": q, "contexte": {"session_id": "s2_det_lat"}})
            det_latencies.append((time.perf_counter() - t0) * 1000.0)
        det_latencies.sort()
        det_p50 = det_latencies[len(det_latencies) // 2]
        det_p95 = det_latencies[-1]
        check("Deterministic server text p95 <= 250 ms", det_p95 <= 250.0, f"p50={det_p50:.1f} ms, p95={det_p95:.1f} ms")

        print("\n=== 5. Live Local Ollama (qwen3:8b, num_ctx=2048, think=False) Separated Benchmark ===")
        agent_mod.call_routed_llm = orig_call
        # Reset disposable DB price back so live check sees normal data
        backup_sqlite(REAL_DB, tmp_db)

        live_cases = [
            ("L1_cold_or_warm_fr", "Je cherche un terrain de 2000 m² à Sfax"),
            ("L2_warm_tn", "najem n7ot ma3sret zit f mghira 3?"),
            ("L3_warm_en", "I need a 3000 sqm plot in Bizerte"),
        ]
        live_results: list[dict] = []
        for cid, q in live_cases:
            t0 = time.perf_counter()
            resp = client.post("/carte/chatbot", json={"message": q, "contexte": {"session_id": f"s2_live_{cid}"}})
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            body = resp.json()
            live_results.append({
                "id": cid,
                "provider": body.get("provider"),
                "action": body.get("action"),
                "latency_ms": ms,
                "queue_wait_ms": body.get("queue_wait_ms"),
            })
            print(f"  [LIVE] {cid}: provider={body.get('provider')} | action={body.get('action')} | latency={ms} ms | queue_wait={body.get('queue_wait_ms')} ms")

        check(
            "Live Ollama single-model calls complete cleanly within bounded deadline",
            all(r["latency_ms"] < 30000.0 and r["action"] in ("lot_search", "activity_check") for r in live_results),
            str(live_results),
        )
        print("  Delivery Metrics Snapshot:", runtime_mod.DELIVERY_METRICS.snapshot())
        print("  Chat Pool Stats:", runtime_mod.CHAT_POOL.stats())

    finally:
        agent_mod.call_routed_llm = orig_call
        main_mod.settings.afi_db_path = orig_afi_db_path
        shutil.rmtree(tmpdir, ignore_errors=True)

    db_after = sha256(REAL_DB)
    ont_after = sha256(REAL_ONT)
    check("Real data/afi.db SHA-256 unchanged", db_before == db_after)
    check("Real data/dalila_ontology.ttl SHA-256 unchanged", ont_before == ont_after)

    print(f"\n=== STAGE 2 SUMMARY: {passed}/{passed + failed} PASSED ({failed} FAILED) ===")
    if failures:
        for f in failures:
            print(f)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_suite())
