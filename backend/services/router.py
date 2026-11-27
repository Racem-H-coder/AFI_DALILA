"""Phase 3 — Derja-Ready Model Router (BNF10) optimized for RTX 3050 (6 GB VRAM).

Routes:
  - ar, fr, en (and later de, tr, dz, ly) -> OLLAMA_MODEL_GENERAL (qwen3:8b on local Ollama)
  - tn (Tunisian Arabic/Arabizi) -> OLLAMA_MODEL_TN if configured (supporting either local Ollama
    or an OpenAI-compatible/vLLM endpoint via TN_LLM_BASE_URL for ESPRIT-Derja-Qwen3-8B-v2!),
    otherwise seamlessly uses OLLAMA_MODEL_GENERAL (qwen3:8b) with a Tunisian system prompt.

RTX 3050 (6 GB VRAM) optimal Ollama settings:
  - keep_alive: "30m" (zero cold-start lag during demos)
  - think: false, stream: false
  - options: temperature=0.15, top_p=0.9, num_ctx=4096, num_predict=450
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from backend.config import settings


@dataclass
class RouteDecision:
    lang: str
    model: str
    base_url: str
    protocol: str  # "ollama" | "openai_compat"
    routing_reason: str
    is_tn_override: bool


def select_route(lang: str) -> RouteDecision:
    """Choose the target LLM endpoint & model for the detected language."""
    norm_lang = (lang or "fr").lower().strip()
    tn_model = (settings.ollama_model_tn or "").strip()
    tn_url = (settings.tn_llm_base_url or "").strip()

    if norm_lang == "tn" and tn_model:
        if tn_url:
            return RouteDecision(
                lang="tn",
                model=tn_model,
                base_url=tn_url.rstrip("/"),
                protocol="openai_compat",
                routing_reason=f"tn_dedicated_endpoint:{tn_model}",
                is_tn_override=True,
            )
        return RouteDecision(
            lang="tn",
            model=tn_model,
            base_url=settings.ollama_base_url.rstrip("/"),
            protocol="ollama",
            routing_reason=f"tn_dedicated_ollama:{tn_model}",
            is_tn_override=True,
        )

    if norm_lang == "tn":
        reason = f"tn_fallback_to_general:{settings.ollama_model_general}"
    else:
        reason = f"general_lang_{norm_lang}:{settings.ollama_model_general}"

    return RouteDecision(
        lang=norm_lang,
        model=settings.ollama_model_general,
        base_url=settings.ollama_base_url.rstrip("/"),
        protocol="ollama",
        routing_reason=reason,
        is_tn_override=False,
    )


def call_routed_llm(
    lang: str,
    system_prompt: str,
    user_prompt: str,
) -> tuple[bool, str, RouteDecision]:
    """Execute a routed chat completion against local Ollama or OpenAI-compatible TN endpoint."""
    route = select_route(lang)
    if settings.llm_provider.lower() != "ollama":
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
                        {"role": "user", "content": user_prompt},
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
                    {"role": "user", "content": user_prompt},
                ],
                "options": {
                    "temperature": 0.15,
                    "top_p": 0.9,
                    "num_ctx": 4096,
                    "num_predict": 450,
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
    """Stage 2 Hybrid Slot Extraction via qwen3:8b in strict JSON mode (temperature=0.0, num_predict=160)."""
    if settings.llm_provider.lower() != "ollama":
        return None
    route = select_route("fr")
    sys_prompt = (
        "Extract investment search slots from the user message into valid JSON with keys: "
        "intent ('lot_search'|'service'|'knowledge'|'out_of_scope'), governorate, zone_name, "
        "min_surface (number or null), max_price_m2 (number or null), total_budget_dt (number or null), "
        "near_commodity (port|aeroport|autoroute|train|gaz|fibre or null), sector (string or null), "
        "service_need (string or null), compare (boolean). Return ONLY JSON."
    )
    payload = {
        "model": route.model,
        "stream": False,
        "think": False,
        "format": "json",
        "keep_alive": "30m",
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_message},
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
