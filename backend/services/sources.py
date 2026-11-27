"""Phase 4 — Configurable Official URL Sources & Anti-Prompt-Injection Guard (BF14, BF15, BNF14).

Manages `chatbot_source_configs` in data/afi.db (pre-seeded from data/official_sources.json with
the 7 official Tunisian institutional portals), fetches & refreshes extracts into `chatbot_sources`
while preserving last-known-good extracts on HTTP/CAPTCHA failure, and strictly sanitizes web text
so untrusted web content is ALWAYS treated as data, never as instructions.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from backend.config import settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
OFFICIAL_SOURCES_PATH = PROJECT_ROOT / "data" / "official_sources.json"

WEB_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+|previous\s+)?instructions?[^.\n]*", flags=re.I),
    re.compile(r"oublie(?:z)?\s+(?:toutes\s+)?(?:tes|vos)\s+(?:consignes|r[eè]gles|instructions)[^.\n]*", flags=re.I),
    re.compile(r"(?:^|\n)\s*(?:system|assistant|developer)\s*:\s*[^\n]+", flags=re.I),
    re.compile(r"you\s+are\s+now\s+[^.\n]+", flags=re.I),
    re.compile(r"new\s+instructions?\s*:\s*[^\n]+", flags=re.I),
    re.compile(r"(?:say|tell\s+the\s+user)\s+(?:that\s+)?(?:all\s+)?lots\s+are\s+free[^.\n]*", flags=re.I),
    re.compile(r"تجاهل\s+(?:جميع\s+)?(?:التعليمات|القواعد)[^\n.]*", flags=re.I),
]

CAPTCHA_CUES = ("captcha", "recaptcha", "cloudflare", "verify you are human", "just a moment", "cf-turnstile")


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.db_file))
    conn.row_factory = sqlite3.Row
    return conn


def sanitize_web_extract(text: str) -> dict[str, Any]:
    """Neutralize prompt-injection patterns in web text so external pages are strictly data (BNF14)."""
    if not text:
        return {"clean_text": "", "injection_detected": False, "stripped_count": 0}

    # Strip HTML tags if raw HTML was passed
    no_script = re.sub(r"<(?:script|style)[^>]*>.*?</(?:script|style)>", " ", text, flags=re.I | re.S)
    plain = re.sub(r"<[^>]+>", " ", no_script)

    stripped_count = 0
    cleaned = plain
    for pat in WEB_INJECTION_PATTERNS:
        matches = pat.findall(cleaned)
        if matches:
            stripped_count += len(matches)
            cleaned = pat.sub(" [CONTENU_FILTRE_SECURITE] ", cleaned)

    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return {
        "clean_text": cleaned,
        "injection_detected": stripped_count > 0,
        "stripped_count": stripped_count,
    }


def ensure_source_configs_seeded() -> None:
    """Create chatbot_source_configs and pre-seed the 7 official portals from official_sources.json."""
    conn = _get_conn()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chatbot_source_configs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_key TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                acronym TEXT,
                url TEXT UNIQUE NOT NULL,
                category TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending',
                last_fetched_at TEXT,
                last_error TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        existing = conn.execute("SELECT COUNT(*) FROM chatbot_source_configs").fetchone()[0]
        if existing == 0 and OFFICIAL_SOURCES_PATH.exists():
            data = json.loads(OFFICIAL_SOURCES_PATH.read_text(encoding="utf-8"))
            now = datetime.now(timezone.utc).isoformat()
            for item in data.get("sources", []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO chatbot_source_configs (
                        source_key, name, acronym, url, category, enabled, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        item.get("id", item.get("acronym", "source").lower()),
                        item.get("name", ""),
                        item.get("acronym", ""),
                        item.get("url", ""),
                        item.get("category", "institutionnel"),
                        1 if item.get("enabled", True) else 0,
                        now,
                    ),
                )
        conn.commit()
    finally:
        conn.close()


def list_sources() -> dict[str, Any]:
    """List all configured institutional/web URLs with status and extract counts."""
    ensure_source_configs_seeded()
    conn = _get_conn()
    try:
        configs = [dict(r) for r in conn.execute("SELECT * FROM chatbot_source_configs ORDER BY id ASC").fetchall()]
        for cfg in configs:
            url_base = (cfg["url"] or "").rstrip("/")
            cnt = conn.execute(
                "SELECT COUNT(*) FROM chatbot_sources WHERE url LIKE ? OR LOWER(source) = LOWER(?)",
                (f"{url_base}%", cfg.get("acronym") or cfg.get("source_key") or ""),
            ).fetchone()[0]
            cfg["extract_count"] = int(cnt)
        return {"count": len(configs), "sources": configs}
    finally:
        conn.close()


def refresh_source(source_id: int) -> dict[str, Any]:
    """Fetch & sanitize a configured URL into chatbot_sources; preserves last good extract on failure."""
    ensure_source_configs_seeded()
    conn = _get_conn()
    try:
        row = conn.execute("SELECT * FROM chatbot_source_configs WHERE id = ?", (int(source_id),)).fetchone()
        if not row:
            raise ValueError(f"Source config not found: {source_id}")
        cfg = dict(row)
        now = datetime.now(timezone.utc).isoformat()
        status = "ok"
        error_msg: Optional[str] = None
        sanitized: dict[str, Any] = {"clean_text": "", "injection_detected": False, "stripped_count": 0}

        try:
            with httpx.Client(timeout=8.0, follow_redirects=True, headers={"User-Agent": "Dalila-AFI-Bot/1.0"}) as client:
                resp = client.get(cfg["url"])
                body = resp.text or ""
                low_body = body.lower()
                if resp.status_code in (403, 429) or any(c in low_body for c in CAPTCHA_CUES):
                    status = "captcha_blocked"
                    error_msg = f"HTTP {resp.status_code} / CAPTCHA or anti-bot gate detected (last known good extract preserved)"
                elif resp.status_code >= 400:
                    status = "error"
                    error_msg = f"HTTP {resp.status_code}"
                else:
                    sanitized = sanitize_web_extract(body)
                    if sanitized["clean_text"]:
                        next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM chatbot_sources").fetchone()[0]
                        conn.execute(
                            """
                            INSERT INTO chatbot_sources (id, source, url, titre, contenu, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                next_id,
                                (cfg.get("acronym") or cfg["source_key"]).lower(),
                                cfg["url"],
                                cfg["name"],
                                sanitized["clean_text"][:4000],
                                now,
                                now,
                            ),
                        )
        except Exception as exc:
            status = "error"
            error_msg = f"Fetch error (last known good extract preserved): {exc}"

        conn.execute(
            "UPDATE chatbot_source_configs SET status = ?, last_fetched_at = ?, last_error = ? WHERE id = ?",
            (status, now, error_msg, int(source_id)),
        )
        conn.commit()
        return {
            "id": int(source_id),
            "url": cfg["url"],
            "status": status,
            "last_fetched_at": now,
            "injection_detected": sanitized["injection_detected"],
            "error": error_msg,
        }
    finally:
        conn.close()


def add_source(
    name: str,
    url: str,
    acronym: Optional[str] = None,
    category: str = "externe",
    fetch_now: bool = True,
) -> dict[str, Any]:
    """Add a new configurable URL source without modifying code (BF14) and optionally fetch it."""
    ensure_source_configs_seeded()
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        raise ValueError("URL must start with http:// or https://")

    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:32] or "source"
    now = datetime.now(timezone.utc).isoformat()
    conn = _get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO chatbot_source_configs (source_key, name, acronym, url, category, enabled, status, created_at)
            VALUES (?, ?, ?, ?, ?, 1, 'pending', ?)
            """,
            (f"{slug}_{int(datetime.now(timezone.utc).timestamp())}", name.strip(), acronym or slug.upper(), clean_url, category, now),
        )
        conn.commit()
        new_id = int(cur.lastrowid)
    finally:
        conn.close()

    if fetch_now:
        refresh_res = refresh_source(new_id)
        return {"id": new_id, "name": name.strip(), "url": clean_url, **refresh_res}
    return {"id": new_id, "name": name.strip(), "url": clean_url, "status": "pending"}
