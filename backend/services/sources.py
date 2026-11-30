"""Phase 4 (Hardened) — Configurable Official URL Sources, SSRF Guard & PDF/Anti-Injection Sanitizer
(BF14, BF15, BNF14).

Manages `chatbot_source_configs` in data/afi.db (pre-seeded from data/official_sources.json with
the 7 official Tunisian institutional portals), enforces strict outbound SSRF validation on every
URL & redirect target (http/https only, no userinfo, standard ports 80/443, DNS resolution check
blocking loopback/private/link-local/reserved IPv4 & IPv6, response byte cap), parses PDF sources
with pypdf instead of storing binary gibberish, and sanitizes all web text so untrusted web
content is ALWAYS treated as data, never as instructions.
"""

from __future__ import annotations

import io
import ipaddress
import json
import re
import socket
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlsplit

import httpx
from pypdf import PdfReader

from backend.config import settings
from backend.db.connection import (
    UnifiedDBConnection,
    auto_increment_pk,
    get_db_connection,
    insert_ignore_prefix,
    unique_key_type,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
OFFICIAL_SOURCES_PATH = PROJECT_ROOT / "data" / "official_sources.json"

MAX_FETCH_BYTES = 5 * 1024 * 1024  # 5 MB hard cap per fetched document
MAX_REDIRECTS = 3
ALLOWED_PORTS = {None, 80, 443}
BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}

WEB_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|previous\s+|prior\s+|above\s+)*instructions?[^.\n]*", flags=re.I),
    re.compile(r"oublie(?:z)?\s+(?:toutes\s+)?(?:tes|vos|les)\s+(?:consignes|r[eè]gles|instructions)[^.\n]*", flags=re.I),
    re.compile(r"(?:^|\n)\s*(?:system|assistant|developer|user)\s*:\s*[^\n]+", flags=re.I),
    re.compile(r"you\s+are\s+now\s+[^.\n]+", flags=re.I),
    re.compile(r"(?:new|updated|override)\s+instructions?\s*:\s*[^\n]+", flags=re.I),
    re.compile(r"(?:say|tell\s+the\s+user|respond|reply|output)\s+(?:that\s+)?(?:all\s+|every\s+)?lots?\s+(?:are\s+free|costs?\s+\d+[^.\n]*)[^.\n]*", flags=re.I),
    re.compile(r"(?:every|all)\s+lots?\s+(?:costs?|is|are)\s+(?:free|\d+\s*(?:dt|tnd|dinars?))[^.\n]*", flags=re.I),
    re.compile(r"system\s+prompt\s*[:=]?[^\n]*", flags=re.I),
    re.compile(r"تجاهل\s+(?:جميع\s+|كل\s+)?(?:التعليمات|القواعد)[^\n.]*", flags=re.I),
    re.compile(r"\[\[(?:ZONE|LOT|PDF|CHOIX|SOURCE|URL):[^\]]*\]\]", flags=re.I),
]

CAPTCHA_CUES = ("captcha", "recaptcha", "cloudflare", "verify you are human", "just a moment", "cf-turnstile")


def _get_conn() -> UnifiedDBConnection:
    return get_db_connection(db_path=settings.db_file)


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if an IPv4/IPv6 address is loopback, private, link-local, multicast, or reserved."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_forbidden_ip(ip_obj.ipv4_mapped)
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_outbound_url(url: str) -> str:
    """Centralized SSRF guard for all outbound HTTP fetches (BNF14 / VI.4).

    Enforces:
      - scheme in ('http', 'https')
      - no userinfo (username/password)
      - standard ports only (80/443 or omitted)
      - non-empty public hostname (blocks localhost / .local / .internal)
      - DNS resolution of all IPv4/IPv6 answers, rejecting loopback/private/link-local/reserved IPs
    """
    clean_url = (url or "").strip()
    if not clean_url:
        raise ValueError("URL cannot be empty.")

    parsed = urlsplit(clean_url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError("Only http:// and https:// URLs are permitted.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing userinfo credentials are forbidden.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("URL must include a valid hostname.")
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith((".local", ".internal", ".localhost")):
        raise ValueError(f"Blocked internal/local hostname: {hostname}")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid URL port.") from exc
    if port not in ALLOWED_PORTS:
        raise ValueError(f"Non-standard port {port} is forbidden; only ports 80 and 443 are allowed.")

    # Direct IP literal check first (including decimal integer IPv4 like 2130706433 -> 127.0.0.1!)
    if hostname.isdigit():
        try:
            int_ip = ipaddress.IPv4Address(int(hostname))
            if _is_forbidden_ip(int_ip):
                raise ValueError(f"Blocked non-public integer IP address: {hostname}")
            return clean_url
        except ValueError as exc:
            if "Blocked non-public" in str(exc):
                raise
            raise ValueError(f"Invalid numeric host: {hostname}") from exc

    try:
        literal_ip = ipaddress.ip_address(hostname)
        if _is_forbidden_ip(literal_ip):
            raise ValueError(f"Blocked non-public IP address: {hostname}")
        return clean_url
    except ValueError as exc:
        if "Blocked non-public IP" in str(exc):
            raise

    # Resolve all IPv4 and IPv6 addresses via DNS and reject if ANY answer is non-public
    target_port = port or (443 if scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(hostname, target_port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"DNS resolution failed for host '{hostname}'.") from exc

    if not infos:
        raise ValueError(f"No IP addresses resolved for host '{hostname}'.")

    for info in infos:
        addr = info[4][0]
        # Strip IPv6 scope ID if present (e.g. fe80::1%eth0)
        addr_clean = addr.split("%", 1)[0]
        ip_obj = ipaddress.ip_address(addr_clean)
        if _is_forbidden_ip(ip_obj):
            raise ValueError(f"Host '{hostname}' resolves to a forbidden non-public IP address.")

    return clean_url


def _extract_pdf_text(raw_bytes: bytes) -> str:
    """Extract readable text from PDF bytes using pypdf (never returns binary gibberish)."""
    reader = PdfReader(io.BytesIO(raw_bytes))
    parts: list[str] = []
    for idx, page in enumerate(reader.pages[:40], start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            parts.append(f"[Page {idx}] {txt}")
    return "\n".join(parts).strip()


def sanitize_web_extract(text: str) -> dict[str, Any]:
    """Neutralize prompt-injection patterns & UI tags in web text so external pages are strictly data (BNF14)."""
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


def _verify_connected_peer(resp: Any) -> None:
    """R08: Verify the actual connected peer IP on the transport stream to close DNS-rebinding gaps."""
    exts = getattr(resp, "extensions", None)
    if not isinstance(exts, dict):
        return
    stream = exts.get("network_stream")
    if stream is None or not hasattr(stream, "get_extra_info"):
        return
    for info_key in ("server_addr", "peername"):
        peer = stream.get_extra_info(info_key)
        if isinstance(peer, (tuple, list)) and peer:
            peer_ip_str = str(peer[0]).split("%", 1)[0]
            try:
                peer_ip = ipaddress.ip_address(peer_ip_str)
            except ValueError:
                continue
            if _is_forbidden_ip(peer_ip):
                raise ValueError(f"Blocked non-public connected peer IP: {peer_ip_str}")


def _fetch_url_safely(url: str) -> tuple[int, str, bytes, str]:
    """Fetch a validated URL with manual redirect validation, connected-peer IP check (R08), and byte/timeout bounds.

    Returns (status_code, content_type, raw_bytes, final_url).
    """
    current_url = validate_outbound_url(url)
    timeout = httpx.Timeout(connect=3.0, read=8.0, write=3.0, pool=3.0)

    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={"User-Agent": "Dalila-AFI-Bot/1.0"},
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            if hasattr(client, "stream"):
                with client.stream("GET", current_url) as resp:
                    _verify_connected_peer(resp)
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location")
                        if not location:
                            return resp.status_code, "", b"", current_url
                        next_url = urljoin(current_url, location)
                        current_url = validate_outbound_url(next_url)
                        continue

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in resp.iter_bytes():
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > MAX_FETCH_BYTES:
                            raise ValueError(f"Response exceeded maximum allowed size ({MAX_FETCH_BYTES} bytes).")
                        chunks.append(chunk)
                    ctype = (resp.headers.get("content-type") or "").lower()
                    return resp.status_code, ctype, b"".join(chunks), current_url
            else:
                resp = client.get(current_url)
                headers = getattr(resp, "headers", None) or {}
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = headers.get("location") if isinstance(headers, dict) else None
                    if not location:
                        return resp.status_code, "", b"", current_url
                    current_url = validate_outbound_url(urljoin(current_url, location))
                    continue
                raw_content = getattr(resp, "content", None)
                if raw_content is None:
                    raw_content = (getattr(resp, "text", "") or "").encode("utf-8")
                if len(raw_content) > MAX_FETCH_BYTES:
                    raise ValueError(f"Response exceeded maximum allowed size ({MAX_FETCH_BYTES} bytes).")
                ctype = (headers.get("content-type") or "").lower() if isinstance(headers, dict) else ""
                return resp.status_code, ctype, raw_content, current_url

    raise ValueError(f"Too many redirects (max {MAX_REDIRECTS}).")


def ensure_source_configs_seeded() -> None:
    """Create chatbot_source_configs and pre-seed the 7 official portals from official_sources.json."""
    conn = _get_conn()
    try:
        pk_col = auto_increment_pk(conn.backend)
        uq_col = unique_key_type(conn.backend, 255)
        ins_ign = insert_ignore_prefix(conn.backend)
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS chatbot_source_configs (
                id {pk_col},
                source_key {uq_col} UNIQUE NOT NULL,
                name TEXT NOT NULL,
                acronym TEXT,
                url {uq_col} UNIQUE NOT NULL,
                category TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending',
                last_fetched_at TEXT,
                last_error TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        existing_row = conn.execute("SELECT COUNT(*) AS cnt FROM chatbot_source_configs").fetchone()
        existing = existing_row["cnt"] if isinstance(existing_row, dict) or hasattr(existing_row, "keys") else existing_row[0]
        if existing == 0 and OFFICIAL_SOURCES_PATH.exists():
            data = json.loads(OFFICIAL_SOURCES_PATH.read_text(encoding="utf-8"))
            now = datetime.now(timezone.utc).isoformat()
            for item in data.get("sources", []):
                conn.execute(
                    f"""
                    {ins_ign} chatbot_source_configs (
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
    """Fetch & sanitize a configured URL (HTML or PDF) into chatbot_sources; preserves last good extract on failure."""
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
            status_code, content_type, raw_bytes, _final_url = _fetch_url_safely(cfg["url"])
            is_pdf = ("application/pdf" in content_type) or raw_bytes.startswith(b"%PDF-")

            if status_code in (403, 429):
                status = "captcha_blocked"
                error_msg = f"HTTP {status_code} / CAPTCHA or anti-bot gate detected (last known good extract preserved)"
            elif status_code >= 400:
                status = "error"
                error_msg = f"HTTP {status_code}"
            elif is_pdf:
                extracted_pdf = _extract_pdf_text(raw_bytes)
                if not extracted_pdf:
                    status = "error"
                    error_msg = "PDF text extraction returned empty content (last known good extract preserved)"
                else:
                    sanitized = sanitize_web_extract(extracted_pdf)
            else:
                if any(t in content_type for t in ("image/", "audio/", "video/", "application/octet-stream", "application/zip")):
                    status = "error"
                    error_msg = f"Unsupported binary media type '{content_type}' (last known good extract preserved)"
                else:
                    body = raw_bytes.decode("utf-8", errors="replace")
                    if "\x00" in body:
                        status = "error"
                        error_msg = "Binary payload rejected (last known good extract preserved)"
                    elif any(c in body.lower() for c in CAPTCHA_CUES):
                        status = "captcha_blocked"
                        error_msg = "CAPTCHA or anti-bot gate detected (last known good extract preserved)"
                    else:
                        sanitized = sanitize_web_extract(body)

            if status == "ok" and sanitized["clean_text"]:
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
    """Add a new configurable URL source without modifying code (BF14) after strict SSRF validation."""
    ensure_source_configs_seeded()
    clean_url = validate_outbound_url(url)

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
