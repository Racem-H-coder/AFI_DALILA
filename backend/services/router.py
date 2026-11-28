"""Phase 3 (Hardened) — Multi-Provider & Derja-Ready Model Router (BNF10, BNF16).

Routes:
  - LLM_PROVIDER=ollama (default local-first):
      * ar, fr, en -> OLLAMA_MODEL_GENERAL (qwen3:8b on local Ollama)
      * tn -> OLLAMA_MODEL_TN if configured (local Ollama or OpenAI-compat TN_LLM_BASE_URL),
              otherwise seamlessly uses OLLAMA_MODEL_GENERAL with a Tunisian system prompt.
  - LLM_PROVIDER=groq -> Real Groq API dispatch via `groq.Groq` (validates GROQ_API_KEY).
  - LLM_PROVIDER=gemini -> Real Google Gemini dispatch via `google.genai.Client` (validates GEMINI_API_KEY).
  - PII Boundary (BNF16): ANY outbound call to a remote endpoint (groq, gemini, or non-local
    TN_LLM_BASE_URL) automatically scrubs PII from user_prompt via anonymize_text().
  - Truthful provider reporting: if a provider key is missing or fails, returns (False, "", route)
    so the caller falls back to `deterministic_fallback` and NEVER claims the failed provider.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from backend.config import settings
from backend.services.learning import anonymize_text

logger = logging.getLogger(__name__)

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _is_remote_url(url: str) -> bool:
    host = (urlsplit(url or "").hostname or "").strip().lower()
    return host not in _LOCAL_HOSTS


@dataclass
class RouteDecision:
    lang: str
    model: str
    base_url: str
    protocol: str  # "ollama" | "openai_compat" | "groq" | "gemini" | "unsupported"
    routing_reason: str
    is_tn_override: bool
    is_remote: bool = False


def select_route(lang: str) -> RouteDecision:
    """Choose the target LLM provider, endpoint & model for the detected language."""
    norm_lang = (lang or "fr").lower().strip()
    provider = (settings.llm_provider or "ollama").lower().strip()

    if provider == "groq":
        return RouteDecision(
            lang=norm_lang,
            model=settings.groq_model,
            base_url="https://api.groq.com",
            protocol="groq",
            routing_reason=f"groq:{settings.groq_model}",
            is_tn_override=False,
            is_remote=True,
        )

    if provider == "gemini":
        return RouteDecision(
            lang=norm_lang,
            model=settings.gemini_model,
            base_url="https://generativelanguage.googleapis.com",
            protocol="gemini",
            routing_reason=f"gemini:{settings.gemini_model}",
            is_tn_override=False,
            is_remote=True,
        )

    if provider != "ollama":
        return RouteDecision(
            lang=norm_lang,
            model="none",
            base_url="",
            protocol="unsupported",
            routing_reason=f"unsupported_provider:{provider}",
            is_tn_override=False,
            is_remote=False,
        )

    tn_model = (settings.ollama_model_tn or "").strip()
    tn_url = (settings.tn_llm_base_url or "").strip()

    if norm_lang == "tn" and tn_model:
        if tn_url:
            clean_tn_url = tn_url.rstrip("/")
            return RouteDecision(
                lang="tn",
                model=tn_model,
                base_url=clean_tn_url,
                protocol="openai_compat",
                routing_reason=f"tn_dedicated_endpoint:{tn_model}",
                is_tn_override=True,
                is_remote=_is_remote_url(clean_tn_url),
            )
        base = settings.ollama_base_url.rstrip("/")
        return RouteDecision(
            lang="tn",
            model=tn_model,
            base_url=base,
            protocol="ollama",
            routing_reason=f"tn_dedicated_ollama:{tn_model}",
            is_tn_override=True,
            is_remote=_is_remote_url(base),
        )

    if norm_lang == "tn":
        reason = f"tn_fallback_to_general:{settings.ollama_model_general}"
    else:
        reason = f"general_lang_{norm_lang}:{settings.ollama_model_general}"

    base = settings.ollama_base_url.rstrip("/")
    return RouteDecision(
        lang=norm_lang,
        model=settings.ollama_model_general,
        base_url=base,
        protocol="ollama",
        routing_reason=reason,
        is_tn_override=False,
        is_remote=_is_remote_url(base),
    )


def call_routed_llm(
    lang: str,
    system_prompt: str,
    user_prompt: str,
) -> tuple[bool, str, RouteDecision]:
    """Execute a routed chat completion against Ollama, OpenAI-compat TN endpoint, Groq, or Gemini."""
    route = select_route(lang)

    if route.protocol == "unsupported":
        return False, "", route

    # Enforce strict PII scrubbing before ANY remote LLM transmission (BNF16)
    safe_user_prompt = anonymize_text(user_prompt) if route.is_remote else user_prompt

    if route.protocol == "groq":
        api_key = (settings.groq_api_key or "").strip()
        if not api_key:
            route.routing_reason = "groq_missing_api_key"
            return False, "", route
        try:
            from groq import Groq

            client = Groq(api_key=api_key, timeout=settings.ollama_timeout_seconds)
            resp = client.chat.completions.create(
                model=route.model,
                temperature=0.15,
                top_p=0.9,
                max_tokens=450,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": safe_user_prompt},
                ],
            )
            content = ((resp.choices[0].message.content if resp.choices else "") or "").strip()
            return bool(content), content, route
        except Exception:
            logger.exception("Groq LLM call failed")
            route.routing_reason = f"groq_error:{route.model}"
            return False, "", route

    if route.protocol == "gemini":
        api_key = (settings.gemini_api_key or "").strip()
        if not api_key:
            route.routing_reason = "gemini_missing_api_key"
            return False, "", route
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=route.model,
                contents=safe_user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.15,
                    top_p=0.9,
                    max_output_tokens=450,
                ),
            )
            content = (getattr(resp, "text", None) or "").strip()
            return bool(content), content, route
        except Exception:
            logger.exception("Gemini LLM call failed")
            route.routing_reason = f"gemini_error:{route.model}"
            return False, "", route

    timeout = httpx.Timeout(
        connect=2.0,
        read=settings.ollama_timeout_seconds,
        write=5.0,
        pool=2.0,
    )

    try:
        with httpx.Client(timeout=timeout) as client:
            if route.protocol == "openai_compat":
                url = f"{route.base_url}/v1/chat/completions"
                payload: dict[str, Any] = {
                    "model": route.model,
                    "stream": False,
                    "temperature": 0.15,
                    "top_p": 0.9,
                    "max_tokens": 450,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": safe_user_prompt},
                    ],
                }
                resp = client.post(url, json=payload)
                if resp.status_code != 200:
                    return False, "", route
                data = resp.json()
                choices = data.get("choices") or []
                content = ((choices[0].get("message") or {}).get("content", "") if choices else "").strip()
                return bool(content), content, route

            # RTX 3050 (6 GB VRAM) optimal Ollama /api/chat payload
            url = f"{route.base_url}/api/chat"
            payload = {
                "model": route.model,
                "stream": False,
                "think": bool(settings.ollama_think),
                "keep_alive": "30m",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": safe_user_prompt},
                ],
                "options": {
                    "temperature": 0.15,
                    "top_p": 0.9,
                    "num_ctx": 4096,
                    "num_predict": 300,
                    "repeat_penalty": 1.18,
                    "repeat_last_n": 64,
                },
            }
            resp = client.post(url, json=payload)
            if resp.status_code != 200:
                return False, "", route
            data = resp.json()
            content = (data.get("message") or {}).get("content", "").strip()
            return bool(content), content, route
    except Exception:
        return False, "", route


def call_routed_json_extractor(user_message: str) -> Optional[dict[str, Any]]:
    """Stage 2 Hybrid Slot Extraction in strict JSON mode (respects configured provider & PII boundary)."""
    route = select_route("fr")
    if route.protocol == "unsupported":
        return None
    sys_prompt = (
        "Extract investment search slots from the user message into valid JSON with keys: "
        "intent ('lot_search'|'service'|'knowledge'|'out_of_scope'), governorate, zone_name, "
        "min_surface (number or null), max_price_m2 (number or null), total_budget_dt (number or null), "
        "near_commodity (port|aeroport|autoroute|train|gaz|fibre or null), sector (string or null), "
        "service_need (string or null), compare (boolean). Return ONLY JSON."
    )
    safe_msg = anonymize_text(user_message) if route.is_remote else user_message

    if route.protocol in ("groq", "gemini"):
        ok, raw, _ = call_routed_llm("fr", sys_prompt, safe_msg)
        if not ok:
            return None
        try:
            raw = re.sub(r"```(?:json)?\s*|\s*```", "", raw).strip()
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    payload = {
        "model": route.model,
        "stream": False,
        "think": False,
        "format": "json",
        "keep_alive": "30m",
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": safe_msg},
        ],
        "options": {"temperature": 0.0, "num_ctx": 2048, "num_predict": 160},
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(connect=1.5, read=12.0, write=3.0, pool=1.5)) as client:
            resp = client.post(f"{route.base_url}/api/chat", json=payload)
            if resp.status_code != 200:
                return None
            raw = (resp.json().get("message") or {}).get("content", "").strip()
            raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
    except Exception:
        return None
