"""End-to-end verification of Dalila on 100% synthetic demo data (no private DB required)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import settings
import backend.db.queries as queries
from backend.db.seed_demo import seed_demo
from backend.main import app
import backend.services.agent as agent
import backend.services.learning as learning
import backend.services.ontology as ontology
from backend.services.session_state import get_session_store
import backend.services.sources as sources

ADMIN_TOKEN = "synthetic-demo-admin-token"


@pytest.fixture
def demo_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    seed_demo(output_dir=tmp_path, force=True)

    db_file = tmp_path / "afi.db"
    ttl_file = tmp_path / "dalila_ontology.ttl"
    cahiers_file = tmp_path / "zone_cahiers_index.json"
    official_file = tmp_path / "official_sources.json"
    lexicon_file = tmp_path / "derja_lexicon.json"

    monkeypatch.setattr(settings, "afi_db_path", str(db_file))
    monkeypatch.setattr(settings, "ontology_path", str(ttl_file))
    monkeypatch.setattr(settings, "zone_cahiers_index_path", str(cahiers_file))
    monkeypatch.setattr(settings, "derja_lexicon_path", str(lexicon_file))
    monkeypatch.setattr(settings, "analytics_db_path", str(tmp_path / "client_insights.db"))
    monkeypatch.setattr(settings, "analytics_enabled", True)
    monkeypatch.setattr(settings, "afi_admin_token", ADMIN_TOKEN)
    monkeypatch.setattr(settings, "chat_rewrite_enabled", False)

    monkeypatch.setattr(queries, "DB_PATH", db_file)
    monkeypatch.setattr(queries, "CAHIERS_INDEX_PATH", cahiers_file)
    monkeypatch.setattr(queries, "OFFICIAL_SOURCES_PATH", official_file)
    queries._load_cahiers_index.cache_clear()
    queries._load_official_sources.cache_clear()

    monkeypatch.setattr(learning, "DB_PATH", db_file, raising=False)
    monkeypatch.setattr(sources, "DB_PATH", db_file, raising=False)
    monkeypatch.setattr(ontology, "DB_PATH", db_file)
    monkeypatch.setattr(ontology, "ONTOLOGY_PATH", ttl_file)
    monkeypatch.setattr(ontology, "CAHIERS_INDEX_PATH", cahiers_file)
    monkeypatch.setattr(ontology, "OFFICIAL_SOURCES_PATH", official_file)
    monkeypatch.setattr(ontology, "VERSIONS_DIR", tmp_path / "ontology_versions")
    monkeypatch.setattr(ontology, "PROVENANCE_LOG_PATH", tmp_path / "ontology_versions" / "provenance_log.json")
    demo_ont = ontology.DalilaOntology(ttl_path=ttl_file)
    demo_ont.versions_dir = tmp_path / "ontology_versions"
    demo_ont.provenance_path = tmp_path / "ontology_versions" / "provenance_log.json"
    monkeypatch.setattr(ontology, "_ONTOLOGY_SINGLETON", demo_ont)

    monkeypatch.setenv("DALILA_SKIP_ASR_WARMUP", "1")
    monkeypatch.setattr(
        agent,
        "call_routed_llm",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Deterministic synthetic tests must not call an LLM")),
    )
    get_session_store().clear()
    return TestClient(app)


def test_seed_demo_refuses_overwrite_without_force(tmp_path: Path) -> None:
    seed_demo(output_dir=tmp_path, force=True)
    with pytest.raises(FileExistsError):
        seed_demo(output_dir=tmp_path, force=False)


def test_health_and_explorer_routes_on_synthetic_data(demo_client: TestClient) -> None:
    live = demo_client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"

    ready = demo_client.get("/health/ready")
    assert ready.status_code == 200
    r_json = ready.json()
    assert r_json["status"] == "ready"
    assert r_json["db_ready"] is True
    assert r_json["ontology_ready"] is True
    assert r_json["lexicon_ready"] is True

    govs = demo_client.get("/api/governorates")
    assert govs.status_code == 200
    assert len(govs.json()["governorates"]) >= 5

    zones = demo_client.get("/api/zones", params={"governorate": "Sfax"})
    assert zones.status_code == 200
    items = zones.json()["zones"]
    assert any(z["code_zone"] == 990101 and "Sfax" in z["zone_name_fr"] for z in items)

    detail = demo_client.get("/api/zones/990101")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["code_zone"] == 990101
    assert len(payload["lots"]) >= 4
    assert any(lot.get("boundary") for lot in payload["lots"])

    cmp_res = demo_client.post("/api/zones/compare", json={"ids": [990101, 990105]})
    assert cmp_res.status_code == 200
    compared = cmp_res.json()["zones"]
    assert len(compared) == 2
    assert any(z["zone_devReg"] == 1 for z in compared)


def test_ontology_endpoints_on_synthetic_data(demo_client: TestClient) -> None:
    summary = demo_client.get("/api/ontology/summary")
    assert summary.status_code == 200
    data = summary.json()
    assert data["total_triples"] > 500
    assert data["mandatory_families_count"] == 9
    assert len(data["counts_by_family"]) == 9

    sparql = demo_client.post(
        "/api/ontology/sparql",
        json={"query": "SELECT (COUNT(?z) AS ?n) WHERE { ?z a <https://afi.nat.tn/ontology/dalila#ZoneIndustrielle> }"},
    )
    assert sparql.status_code == 200
    assert sparql.json()["count"] == 1


def test_chat_workflows_on_synthetic_data(demo_client: TestClient) -> None:
    # 1. Qualified search in FR & TN Arabizi
    for msg, lang in [
        ("Je cherche 2000 m² à Sfax pour une usine textile, budget 500000 DT.", "fr"),
        ("nheb ardh 2000 m² fi Sfax lel khiyata, budget 500000 DT", "tn"),
    ]:
        res = demo_client.post(
            "/carte/chatbot",
            json={"message": msg, "lang": lang, "contexte": {"session_id": f"synth-{lang}", "analytics_consent": False}},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["detected_lang"] == lang
        assert any(z["code_zone"] == 990101 for z in body["zones"])

    # 2. Missing requirements triggers qualifying question
    vague = demo_client.post(
        "/carte/chatbot",
        json={"message": "Je cherche un terrain pour installer une usine dans la région de Sousse", "lang": "fr", "contexte": {"session_id": "synth-vague"}},
    )
    assert vague.status_code == 200
    assert vague.json()["pending_question"] in ("project", "surface", "budget")
    assert not vague.json()["zones"]

    # 3. Official procedure query cites afi.nat.tn
    proc = demo_client.post(
        "/carte/chatbot",
        json={
            "message": "Explique-moi les étapes pour acquérir un terrain industriel auprès de l'AFI.",
            "lang": "fr",
            "contexte": {"session_id": "synth-proc"},
        },
    )
    assert proc.status_code == 200
    assert "afi.nat.tn" in json.dumps(proc.json().get("sources", []))

    # 4. Off-topic stays out of scope
    off = demo_client.post(
        "/carte/chatbot",
        json={"message": "Who is Superman?", "lang": "en", "contexte": {"session_id": "synth-off"}},
    )
    assert off.status_code == 200
    assert off.json()["action"] == "out_of_scope"


def test_pdf_and_admin_auth_on_synthetic_data(demo_client: TestClient) -> None:
    pdf = demo_client.post(
        "/api/dossier/pdf",
        json={"investor_project": "Unité textile démo", "surface_m2": 2000, "governorate": "Sfax", "zone_codes": [990101]},
    )
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-")

    assert demo_client.get("/api/learning/audit").status_code == 401
    assert demo_client.get("/api/learning/audit", headers={"X-AFI-Admin-Token": "wrong"}).status_code == 403
    ok = demo_client.get("/api/learning/audit", headers={"X-AFI-Admin-Token": ADMIN_TOKEN})
    assert ok.status_code == 200
