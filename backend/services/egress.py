"""Single External Payload Privacy Gateway for Dalila (BNF16).

Enforces strict PII & secret scrubbing on the FINAL serialized payload before ANY outbound
network call to external TTS (edge-tts) or remote LLM providers (Groq, Gemini, remote OpenAI-compat).

Policy:
  - Preserves verified public AFI institutional contact (+216 71 124 260) via explicit fact allowlist,
    NEVER via broad proper-noun exceptions.
  - Scrubs emails, RNEs, CINs, international & 8-digit phones/IDs (ASCII & Arabic-Indic digits),
    and FR/EN/AR personal names across every role/field/metadata string.
  - Scrubs any configured server secrets (AFI_ADMIN_TOKEN, GROQ_API_KEY, GEMINI_API_KEY).
  - Validates the final serialized payload with `audit_external_payload()` so zero PII/secrets leak.
"""

from __future__ import annotations

import json
import re
from typing import Any

from backend.config import settings
from backend.services.learning import (
    CIN_LABELED_RE,
    EIGHT_DIGIT_ID_OR_PHONE_RE,
    EMAIL_RE,
    INTL_PHONE_RE,
    RNE_RE,
    anonymize_text,
)

# Verified official public AFI contact numbers preserved via explicit public-fact provenance
# (Use angle-bracketed alphabetic sentinel so neither anonymize_text digits nor NAME_LABELED_RE alters it)
_PUBLIC_AFI_PHONE_TOKEN = "<<<AFIPUBLICTEL>>>"
_PUBLIC_AFI_PHONE_RE = re.compile(r"(?:\+216\s*)?71\s*124\s*260")
_ARABIC_DIGITS_TRANS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _active_server_secrets() -> list[str]:
    secrets: list[str] = []
    for attr in ("afi_admin_token", "groq_api_key", "gemini_api_key"):
        val = (getattr(settings, attr, None) or "").strip()
        if len(val) >= 6:
            secrets.append(val)
    return secrets


def sanitize_external_text(text: str, *, preserve_public_afi_phone: bool = True) -> str:
    """Scrub PII and server secrets from a single text string before external egress."""
    if not text:
        return ""
    s = str(text)
    had_afi_phone = False
    if preserve_public_afi_phone and _PUBLIC_AFI_PHONE_RE.search(s):
        had_afi_phone = True
        s = _PUBLIC_AFI_PHONE_RE.sub(_PUBLIC_AFI_PHONE_TOKEN, s)

    # 1. Scrub all configured server secrets first
    for secret in _active_server_secrets():
        if secret in s:
            s = s.replace(secret, "[REDACTED_SECRET]")

    # 2. Apply full BNF16 PII anonymizer (handles Unicode digits, emails, RNE, CIN, phones, names)
    s = anonymize_text(s)

    # 3. Restore verified public AFI phone if explicitly permitted
    if had_afi_phone:
        s = s.replace(_PUBLIC_AFI_PHONE_TOKEN, "+216 71 124 260")

    return s


def sanitize_external_payload(payload: Any, *, preserve_public_afi_phone: bool = True) -> Any:
    """Recursively sanitize every string inside a dict/list/tuple payload (all roles, history, metadata)."""
    if isinstance(payload, str):
        return sanitize_external_text(payload, preserve_public_afi_phone=preserve_public_afi_phone)
    if isinstance(payload, list):
        return [sanitize_external_payload(v, preserve_public_afi_phone=preserve_public_afi_phone) for v in payload]
    if isinstance(payload, tuple):
        return tuple(sanitize_external_payload(v, preserve_public_afi_phone=preserve_public_afi_phone) for v in payload)
    if isinstance(payload, dict):
        return {
            k: sanitize_external_payload(v, preserve_public_afi_phone=preserve_public_afi_phone)
            for k, v in payload.items()
        }
    return payload


def audit_external_payload(serialized: str) -> dict[str, Any]:
    """Inspect a final serialized external payload for any residual PII or server secrets."""
    raw = serialized or ""
    # Mask verified public AFI phone before scanning for private phone numbers
    scan_text = _PUBLIC_AFI_PHONE_RE.sub("", raw).translate(_ARABIC_DIGITS_TRANS)
    leaks: list[str] = []

    if EMAIL_RE.search(scan_text):
        leaks.append("email")
    if RNE_RE.search(scan_text):
        leaks.append("rne")
    if CIN_LABELED_RE.search(scan_text):
        leaks.append("cin")
    if INTL_PHONE_RE.search(scan_text):
        leaks.append("intl_phone")
    if EIGHT_DIGIT_ID_OR_PHONE_RE.search(scan_text):
        leaks.append("eight_digit_id_or_phone")
    for secret in _active_server_secrets():
        if secret in raw:
            leaks.append("server_secret")
            break

    return {"safe": len(leaks) == 0, "leaks": leaks}


def prepare_and_verify_external_payload(
    payload: Any,
    *,
    preserve_public_afi_phone: bool = True,
) -> tuple[bool, Any, dict[str, Any]]:
    """Sanitize and audit the final serialized payload before external transmission."""
    sanitized = sanitize_external_payload(payload, preserve_public_afi_phone=preserve_public_afi_phone)
    serialized = sanitized if isinstance(sanitized, str) else json.dumps(sanitized, ensure_ascii=False)
    audit = audit_external_payload(serialized)
    return audit["safe"], sanitized, audit
