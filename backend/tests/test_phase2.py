"""Phase 2 (Hardened) Verification Suite — OWL 2 / RDF Ontology, SPARQL 1.1,
Warm Latency (< 50 ms), Spelling/Arabizi Resilience, 8-Language Coverage,
BNF15 Provenance + Rollback, and Preset SPARQL Endpoints.

Usage:
    python backend/tests/test_phase2.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.ontology import MANDATORY_FAMILIES, build_and_save_ontology, get_ontology


def main() -> None:
    print("=== 1. BUILD & VALIDATE OWL 2 / RDF ONTOLOGY (data/dalila_ontology.ttl) ===")
    summary = build_and_save_ontology()
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    ont = get_ontology()
    val = ont.validate_ontology()
    assert val["valid"] is True, f"Validation failed: {val['errors']}"
    assert val["mandatory_families_verified"] == 9
    print(f"  PASS: Turtle reloaded cleanly ({val['reloaded_triples']} triples, 9/9 families, 0 errors).")

    print("\n=== 2. INDIVIDUAL SPARQL 1.1 QUERIES FOR ALL 9 MANDATORY FAMILIES (BNF19) ===")
    for fam in MANDATORY_FAMILIES:
        q = f"""
        PREFIX afi: <https://afi.nat.tn/ontology/dalila#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT (COUNT(DISTINCT ?x) AS ?cnt) WHERE {{
            ?x rdf:type/rdfs:subClassOf* afi:{fam} .
        }}
        """
        res = ont.run_sparql(q)
        cnt = int(res["rows"][0]["cnt"])
        assert cnt > 0
        print(f"  [OK] SPARQL afi:{fam:<20} -> {cnt:>5} instances")

    print("\n=== 3. 8-LANGUAGE COVERAGE (Lot, Incitation, Commodite, Secteur, ServiceAFI) ===")
    multilingual_checks = [
        ("terrain", "Lot"), ("plot", "Lot"), ("أرض", "Lot"), ("9at3a", "Lot"),
        ("Grundstück", "Lot"), ("arsa", "Lot"),
        ("Industriegebiet", "Lieu"), ("sanayi bölgesi", "Lieu"),
        ("Förderung", "Incitation"), ("teşvik", "Incitation"),
        ("Hafen", "Port"), ("liman", "Port"),
        ("Hypothek", "ServiceHypotheque"), ("ipotek", "ServiceHypotheque"),
    ]
    for term, expected_local in multilingual_checks:
        hits = ont.resolve_term(term)
        found_locals = [h["local_name"] for h in hits]
        assert expected_local in found_locals, f"'{term}' expected {expected_local}, got {found_locals}"
        print(f"  [OK] '{term}' -> {expected_local} (conf={hits[0]['confidence']})")

    print("\n=== 4. SPELLING-RESILIENT & ARABIZI MATCHING (BF17) ===")
    typo_checks = [
        ("gat3a", "Lot"),
        ("sardina", "SecteurPeche"),
        ("hypotek", "ServiceHypotheque"),
        ("sfeks", "Gouv_20"),
    ]
    for typo, expected_local in typo_checks:
        hits = ont.resolve_term(typo)
        found_locals = [h["local_name"] for h in hits]
        assert expected_local in found_locals, f"Typo '{typo}' expected {expected_local}, got {found_locals}"
        top = next(h for h in hits if h["local_name"] == expected_local)
        print(f"  [OK] '{typo}' -> {expected_local} (conf={top['confidence']}, type={top['match_type']})")

    print("\n=== 5. BF20 SEMANTIC REASONING + WARM LATENCY BENCHMARK (< 50 ms) ===")
    # Warm up once, then measure 10 runs
    _ = ont.semantic_analyze("3andi projet sardine")
    t0 = time.perf_counter()
    for sample in ["3andi projet sardine", "عندي مشروع سردين"] * 5:
        analysis = ont.semantic_analyze(sample)
        concepts = [c["local_name"] for c in analysis["matched_concepts"]]
        assert "SecteurPeche" in concepts
        assert "APIA" in analysis["inferred_organisms"]
        assert "Port" in analysis["recommended_commodities"]
    avg_ms = ((time.perf_counter() - t0) / 10.0) * 1000.0
    assert avg_ms < 50.0, f"Warm semantic_analyze too slow: {avg_ms:.2f} ms"
    print(f"  PASS: Warm semantic_analyze avg latency = {avg_ms:.2f} ms (< 50 ms target)!")

    print("\n=== 6. BNF15 PROVENANCE TRACKING + SNAPSHOT + ROLLBACK ===")
    add_rec = ont.add_synonym("Lot", "batima_test_syn", "tn-Latn", provenance="phase2_unit_test")
    assert add_rec["version_id"].startswith("v_")
    assert any(h["local_name"] == "Lot" for h in ont.resolve_term("batima_test_syn"))
    log = ont.get_provenance_log()
    assert any(e["version_id"] == add_rec["version_id"] and e["source"] == "phase2_unit_test" for e in log)
    rb = ont.rollback_version(add_rec["snapshot_before"])
    assert not any(h["local_name"] == "Lot" for h in ont.resolve_term("batima_test_syn"))
    log_after = ont.get_provenance_log()
    rolled_entry = next(e for e in log_after if e["version_id"] == add_rec["version_id"])
    assert rolled_entry["rolled_back"] is True
    print(f"  PASS: Provenance logged ({add_rec['version_id']}) -> rolled back cleanly ({rb['total_triples']} triples).")

    print("\n=== 7. FASTAPI ENDPOINTS + ALL 4 PRESET SPARQL QUERIES ===")
    client = TestClient(app)

    assert client.get("/api/ontology/summary").status_code == 200
    r_exp = client.get("/api/ontology/export")
    assert r_exp.status_code == 200 and "text/turtle" in r_exp.headers["content-type"]
    assert client.post("/api/ontology/sparql", json={"query": "DELETE WHERE { ?s ?p ?o }"}).status_code == 400
    assert client.post("/api/ontology/analyze", json={"text": "3andi projet sardina f sfeks"}).status_code == 200

    r_presets = client.get("/api/ontology/preset-queries")
    assert r_presets.status_code == 200
    presets = r_presets.json()["queries"]
    assert len(presets) == 4
    for pq in presets:
        r_q = client.post("/api/ontology/sparql", json={"query": pq["query"]})
        assert r_q.status_code == 200, f"Preset {pq['id']} failed: {r_q.text}"
        cnt = r_q.json()["count"]
        assert cnt > 0, f"Preset {pq['id']} returned 0 rows"
        print(f"  [OK] Preset '{pq['id']:<28}' -> {cnt:>3} rows")

    print("\nALL HARDENED PHASE 2 TESTS PASSED!")


if __name__ == "__main__":
    main()
