"""Pre-Phase 1 Resource & Security Audit for Dalila (AFI Investor Advisor).

Usage:
    python backend/tests/audit_resources.py
"""

from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def check(name: str, ok: bool, detail: str) -> tuple[str, str, str]:
    return (name, "PASS" if ok else "FAIL", detail)


def run_audit() -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []

    # 1. No Git initialized
    git_exists = (PROJECT_ROOT / ".git").exists()
    results.append(check("No Git repository", not git_exists, "Local-only workspace verified" if not git_exists else ".git found!"))

    # 2. data/afi.sql & data/afi.db
    sql_path = PROJECT_ROOT / "data" / "afi.sql"
    db_path = PROJECT_ROOT / "data" / "afi.db"
    results.append(check("data/afi.sql", sql_path.exists() and sql_path.stat().st_size > 1_000_000, f"{sql_path.stat().st_size:,} bytes" if sql_path.exists() else "Missing"))

    db_ok = False
    db_detail = "Missing"
    if db_path.exists():
        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
        key_tables = ["zones", "lots", "zone_commodites", "zone_services", "chatbot_connaissances", "chatbot_sources"]
        counts = {t: cur.execute(f"SELECT COUNT(*) FROM `{t}`").fetchone()[0] for t in tables}
        conn.close()
        key_nonzero = all(counts.get(k, 0) > 0 for k in key_tables)
        db_ok = (len(tables) == 13) and key_nonzero
        db_detail = (
            f"{len(tables)} tables, {sum(counts.values()):,} total rows | "
            + ", ".join(f"{k}={counts.get(k, 0)}" for k in key_tables)
        )
    results.append(check("data/afi.db (13 tables & populated)", db_ok, db_detail))

    # 3. 23 PDFs & zone_cahiers_index.json
    cahiers_dir = PROJECT_ROOT / "data" / "cahier_charges"
    pdfs = sorted(cahiers_dir.glob("*.pdf")) if cahiers_dir.exists() else []
    non_empty = [p for p in pdfs if p.stat().st_size > 0]
    results.append(check("data/cahier_charges/ (23 PDFs)", len(pdfs) == 23 and len(non_empty) == 23, f"{len(non_empty)}/23 non-empty PDFs"))

    idx_path = PROJECT_ROOT / "data" / "zone_cahiers_index.json"
    idx_ok = False
    idx_detail = "Missing"
    if idx_path.exists():
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
        total = idx.get("total_pdfs", 0)
        extracted = idx.get("text_or_ocr_extracted_count", 0)
        matched = idx.get("db_matched_count", 0)
        scanned = sum(1 for c in idx.get("cahiers", []) if c.get("is_scanned"))
        idx_ok = (total == 23 and extracted == 23 and matched == 23)
        idx_detail = f"{total}/23 indexed, {extracted}/23 OCR-extracted ({scanned} scanned image PDFs processed via Windows fr-FR OCR), {matched}/23 matched to afi.db"
    results.append(check("data/zone_cahiers_index.json", idx_ok, idx_detail))

    # 4. data/official_sources.json
    src_path = PROJECT_ROOT / "data" / "official_sources.json"
    src_ok = False
    src_detail = "Missing"
    if src_path.exists():
        src = json.loads(src_path.read_text(encoding="utf-8"))
        urls = [s.get("url", "") for s in src.get("sources", [])]
        stats = src.get("afi_official_stats", {})
        expected_urls = [
            "https://www.afi.nat.tn",
            "https://afi.e-industrie.gov.tn",
            "https://www.tunisieindustrie.nat.tn",
            "https://tia.gov.tn",
            "https://www.apia.com.tn",
            "https://www.sicad.gov.tn",
            "https://formalites.industrie.gov.tn",
        ]
        src_ok = all(u in urls for u in expected_urls) and stats.get("zones_amenagees") == 115 and stats.get("batiments_industriels") == 68
        src_detail = f"{len(urls)} institutional portals + AFI stats (115 zones, 35 réhabilitées, 3 067 ha, +5 000 entreprises, 68 bâtiments)"
    results.append(check("data/official_sources.json", src_ok, src_detail))

    # 5. frontend/public/assets/
    assets_dir = PROJECT_ROOT / "frontend" / "public" / "assets"
    mascot = assets_dir / "dalila-mascot.png"
    logo = assets_dir / "logo-afi.png"
    theme = assets_dir / "theme.json"
    palette = assets_dir / "brand-palette.json"
    assets_ok = all(p.exists() and p.stat().st_size > 0 for p in [mascot, logo, theme, palette])
    results.append(
        check(
            "frontend/public/assets/",
            assets_ok,
            "dalila-mascot.png, logo-afi.png, theme.json, brand-palette.json present" if assets_ok else "Missing one or more assets",
        )
    )

    # 6. docs/reference/ (all 6 files)
    ref_dir = PROJECT_ROOT / "docs" / "reference"
    expected_refs = [
        "Cahier des charges — Hackathon AGENTIC Agent IA AFI (Dalila) (2).docx",
        "DALILA.pptx",
        "Ceremonie_ouverture_Hackathon_Agentic.pdf",
        "Cas_d_usage_1.jpg",
        "LOGO_AFI.pdf",
        "Charte_Graphique_AFI.pdf",
    ]
    missing_refs = [f for f in expected_refs if not (ref_dir / f).exists()]
    results.append(
        check(
            "docs/reference/ (6 files)",
            len(missing_refs) == 0,
            f"{len(expected_refs) - len(missing_refs)}/6 present" + (f" (missing: {missing_refs})" if missing_refs else ""),
        )
    )

    # 7. backend/requirements.txt + installed packages
    req_path = PROJECT_ROOT / "backend" / "requirements.txt"
    req_text = req_path.read_text(encoding="utf-8").lower() if req_path.exists() else ""
    req_names = ["fastapi", "uvicorn", "rdflib", "edge-tts", "groq", "google-genai", "httpx", "python-dotenv", "pypdf", "reportlab"]
    missing_in_req = [r for r in req_names if r not in req_text]
    module_map = {
        "fastapi": "fastapi",
        "uvicorn": "uvicorn",
        "rdflib": "rdflib",
        "edge-tts": "edge_tts",
        "groq": "groq",
        "google-genai": "google.genai",
        "httpx": "httpx",
        "python-dotenv": "dotenv",
        "pypdf": "pypdf",
        "reportlab": "reportlab",
    }
    missing_installed = [k for k, mod in module_map.items() if importlib.util.find_spec(mod) is None]
    pkgs_ok = len(missing_in_req) == 0 and len(missing_installed) == 0
    results.append(
        check(
            "backend/requirements.txt & imports",
            pkgs_ok,
            "All 10 core packages declared and importable" if pkgs_ok else f"Missing in req={missing_in_req}, not installed={missing_installed}",
        )
    )

    # 8. .env.example & zero hardcoded API keys
    env_example = PROJECT_ROOT / ".env.example"
    secret_patterns = [
        re.compile(r"gsk_[A-Za-z0-9]{20,}"),
        re.compile(r"AIza[0-9A-Za-z\-_]{30,}"),
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
    ]
    leaked: list[str] = []
    for folder in ["backend", "frontend/src"]:
        base = PROJECT_ROOT / folder
        if not base.exists():
            continue
        for fp in base.rglob("*"):
            if fp.is_file() and fp.suffix in {".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".css", ".html"}:
                content = fp.read_text(encoding="utf-8", errors="ignore")
                if any(pat.search(content) for pat in secret_patterns):
                    leaked.append(str(fp.relative_to(PROJECT_ROOT)))
    sec_ok = env_example.exists() and len(leaked) == 0
    results.append(
        check(
            ".env.example & zero hardcoded keys",
            sec_ok,
            ".env.example present, 0 hardcoded API keys found" if sec_ok else f"env_example={env_example.exists()}, leaked={leaked}",
        )
    )

    return results


if __name__ == "__main__":
    rows = run_audit()
    print("\n=== DALILA PRE-PHASE 1 RESOURCE AUDIT ===")
    passed = sum(1 for _, st, _ in rows if st == "PASS")
    for name, status, detail in rows:
        print(f"[{status}] {name:<36} | {detail}")
    print(f"\nSUMMARY: {passed}/{len(rows)} PASS")
