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
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Generator, Optional
from urllib.parse import urlsplit

import httpx

from backend.config import settings
from backend.services.egress import prepare_and_verify_external_payload
from backend.services.learning import anonymize_text
from backend.services.runtime import DELIVERY_METRICS, remaining_request_seconds

logger = logging.getLogger(__name__)

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
# Enforce single-concurrency local Ollama inference on RTX 3050 (6 GB VRAM) to prevent KV-cache OOM
_LOCAL_OLLAMA_LOCK = threading.Lock()
RTX3050_NUM_CTX = 2048
RTX3050_NUM_PREDICT = 192

@contextmanager
def _bounded_ollama_slot(client):
    budget = remaining_request_seconds(float(settings.chat_model_budget_seconds))
    deadline = time.perf_counter() + budget
    if budget <= 0 or not _LOCAL_OLLAMA_LOCK.acquire(timeout=budget):
        raise TimeoutError('Local model admission deadline exceeded')
    try:
        remaining = min(deadline-time.perf_counter(), remaining_request_seconds(budget))
        if remaining <= 0:
            raise TimeoutError('Local model request expired')
        client.timeout = httpx.Timeout(connect=min(1.0, remaining), read=remaining, write=min(1.0, remaining), pool=min(1.0, remaining))
        yield
    finally:
        _LOCAL_OLLAMA_LOCK.release()


def _effective_ollama_think(model_name: str) -> bool:
    """Always disable thinking mode on Qwen3 models for fast, bounded local inference."""
    if "qwen3" in (model_name or "").lower():
        return False
    return bool(settings.ollama_think)


def _apply_no_think_prompt(model_name: str, system_prompt: str) -> str:
    """Append Qwen3's official /no_think directive so 8B never emits chain-of-thought in content."""
    if "qwen3" in (model_name or "").lower() and "/no_think" not in (system_prompt or ""):
        return f"{system_prompt}\n/no_think"
    return system_prompt


# Thinking-only builds (e.g. Qwen3-4B-Thinking-2507 tagged 'qwen3:4b') ignore think=false, '/no_think' and closed
# <think></think> blocks: they spend the whole token budget reasoning in plain text. Never show that to a visitor,
# and stop calling such a model for a while instead of paying the full timeout on every turn.
_REASONING_LEAK_RE = re.compile(
    r"^\s*(?:okay|ok|alright|hmm+|so|well)[,.!]?\s+(?:so\s+)?(?:the\s+user|i\s+need|let\s+me|let'?s|first)|^\s*(?:let\s+me\s+think|first,?\s+i\s+need|the\s+user\s+(?:wants|is\s+asking|asked))"
    r"|\bthe\s+user\s+wants\s+me\s+to\b|\bwait,\s+the\s+(?:user|instruction)\b",
    re.I,
)
_REASONING_STRIKES: dict[str, int] = {}
_REASONING_ONLY_UNTIL: dict[str, float] = {}
_REASONING_BACKOFF_S = 600.0


def _clean_model_output(model: str, content: str) -> str:
    """Drop <think> blocks; reject leaked chain-of-thought (returns '') and track repeat offenders."""
    text = re.sub(r"<think>.*?</think>", "", content or "", flags=re.S | re.I)
    text = re.sub(r"^.*?</think>", "", text, flags=re.S | re.I).strip()  # unterminated opening block
    if text and not _REASONING_LEAK_RE.search(text[:400]):
        _REASONING_STRIKES[model] = 0
        return text
    strikes = _REASONING_STRIKES.get(model, 0) + 1
    _REASONING_STRIKES[model] = strikes
    if strikes >= 2:
        _REASONING_ONLY_UNTIL[model] = time.monotonic() + _REASONING_BACKOFF_S
        logger.warning("Model '%s' only returns chain-of-thought (thinking-only build?); deterministic replies for %.0f s. "
                       "Use a non-thinking model such as qwen3:4b-instruct-2507, or qwen3:8b with think disabled.", model, _REASONING_BACKOFF_S)
    return ""


def model_runtime_status(model: str) -> dict[str, Any]:
    """Exposed by /health/ready: is the configured local model usable for rewriting?"""
    blocked = _REASONING_ONLY_UNTIL.get(model, 0.0) > time.monotonic()
    return {"model": model, "reasoning_only_suspected": blocked, "reasoning_strikes": _REASONING_STRIKES.get(model, 0)}


def _uses_raw_nothink_generate(model_name: str) -> bool:
    """Ollama's qwen3:4b (2507) chat template hardcodes `<think>\\n`; use raw /api/generate with closed <think> block."""
    low = (model_name or "").lower()
    return "qwen3:4b" in low and "instruct" not in low


def _build_qwen3_raw_prompt(system_prompt: str, user_prompt: str, lang: str) -> tuple[str, str]:
    """Close the thinking block without forcing an unsolicited greeting or a language."""
    prefix = ''
    raw_prompt = (
        f"<|im_start|>system\n{system_prompt}<|im_end|>\n"
        f"<|im_start|>user\n{user_prompt}<|im_end|>\n"
        f"<|im_start|>assistant\n<think>\n\n</think>\n{prefix}"
    )
    return raw_prompt, prefix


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

    # Enforce single external payload privacy gateway BEFORE ANY remote LLM transmission (BNF16)
    safe_system_prompt = system_prompt
    safe_user_prompt = user_prompt
    if route.is_remote:
        ok_egress, sanitized_pair, audit = prepare_and_verify_external_payload(
            {"system": system_prompt, "user": user_prompt},
            preserve_public_afi_phone=True,
        )
        if not ok_egress:
            logger.warning("Blocked remote LLM payload due to residual egress leaks: %s", audit["leaks"])
            route.routing_reason = f"egress_privacy_blocked:{','.join(audit['leaks'])}"
            return False, "", route
        safe_system_prompt = sanitized_pair["system"]
        safe_user_prompt = sanitized_pair["user"]

    if route.protocol == "groq":
        api_key = (settings.groq_api_key or "").strip()
        if not api_key:
            route.routing_reason = "groq_missing_api_key"
            return False, "", route
        try:
            from groq import Groq

            client = Groq(api_key=api_key, timeout=remaining_request_seconds(float(settings.chat_model_budget_seconds)), max_retries=0)
            resp = client.chat.completions.create(
                model=route.model,
                temperature=0.15,
                top_p=0.9,
                max_tokens=450,
                messages=[
                    {"role": "system", "content": safe_system_prompt},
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

            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=max(1, int(remaining_request_seconds(float(settings.chat_model_budget_seconds))*1000)), retry_options=types.HttpRetryOptions(attempts=1)))
            resp = client.models.generate_content(
                model=route.model,
                contents=safe_user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=safe_system_prompt,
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

    if _REASONING_ONLY_UNTIL.get(route.model, 0.0) > time.monotonic():
        # Known thinking-only model: answer deterministically now instead of waiting for a full timeout.
        route.routing_reason = f"model_reasoning_only:{route.model}"
        return False, "", route

    # Keep Ollama read timeout strictly below CHAT_POOL's 35s deadline so slow GPU/CPU
    # inference falls back cleanly to a grounded deterministic reply instead of HTTP 503.
    effective_ollama_read = min(float(settings.ollama_timeout_seconds or 14.0), float(settings.chat_model_budget_seconds))
    timeout = httpx.Timeout(
        connect=2.0,
        read=effective_ollama_read,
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
                        {"role": "system", "content": safe_system_prompt},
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

            # RTX 3050 (6 GB VRAM) bounded single-model Ollama profile
            if _uses_raw_nothink_generate(route.model):
                raw_prompt, prefix = _build_qwen3_raw_prompt(safe_system_prompt, safe_user_prompt, lang)
                url = f"{route.base_url}/api/generate"
                payload = {
                    "model": route.model,
                    "prompt": raw_prompt,
                    "raw": True,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {
                        "temperature": 0.15,
                        "top_p": 0.9,
                        "num_ctx": RTX3050_NUM_CTX,
                        "num_predict": RTX3050_NUM_PREDICT,
                        "repeat_penalty": 1.18,
                        "repeat_last_n": 64,
                        "stop": ["<|im_end|>", "<|im_start|>"],
                    },
                }
                DELIVERY_METRICS.inc("model_calls")
                with _bounded_ollama_slot(client):
                    resp = client.post(url, json=payload)
                if resp.status_code != 200:
                    return False, "", route
                data = resp.json()
                body = _clean_model_output(route.model, (data.get("response") or "").strip())
                content = f"{prefix}{body}".strip() if body else ""
                if not content:
                    route.routing_reason = f"model_reasoning_leak:{route.model}"
                return bool(content), content, route

            url = f"{route.base_url}/api/chat"
            payload = {
                "model": route.model,
                "stream": False,
                "think": _effective_ollama_think(route.model),
                "keep_alive": "30m",
                "messages": [
                    {"role": "system", "content": _apply_no_think_prompt(route.model, safe_system_prompt)},
                    {"role": "user", "content": safe_user_prompt},
                ],
                "options": {
                    "temperature": 0.15,
                    "top_p": 0.9,
                    "num_ctx": RTX3050_NUM_CTX,
                    "num_predict": RTX3050_NUM_PREDICT,
                    "repeat_penalty": 1.18,
                    "repeat_last_n": 64,
                },
            }
            DELIVERY_METRICS.inc("model_calls")
            with _bounded_ollama_slot(client):
                resp = client.post(url, json=payload)
            if resp.status_code != 200:
                return False, "", route
            data = resp.json()
            content = _clean_model_output(route.model, (data.get("message") or {}).get("content", "").strip())
            if not content:
                route.routing_reason = f"model_reasoning_leak:{route.model}"
            return bool(content), content, route
    except Exception:
        return False, "", route


def stream_routed_llm(
    lang: str,
    system_prompt: str,
    user_prompt: str,
) -> Generator[tuple[str, Any], None, None]:
    """Stream token deltas from local Ollama (`stream: true`) or fallback cleanly for other providers.

    Yields:
      - ("delta", str) as each non-empty token arrives
      - ("end", (ok: bool, full_content: str, route: RouteDecision)) once complete
    """
    route = select_route(lang)
    if route.protocol == "unsupported":
        yield ("end", (False, "", route))
        return

    # Non-Ollama protocols delegate to call_routed_llm and emit as a single chunk
    if route.protocol != "ollama":
        ok, content, r = call_routed_llm(lang=lang, system_prompt=system_prompt, user_prompt=user_prompt)
        if ok and content:
            yield ("delta", content)
        yield ("end", (ok, content, r))
        return

    safe_system_prompt = system_prompt
    safe_user_prompt = user_prompt
    if route.is_remote:
        ok_egress, sanitized_pair, audit = prepare_and_verify_external_payload(
            {"system": system_prompt, "user": user_prompt},
            preserve_public_afi_phone=True,
        )
        if not ok_egress:
            logger.warning("Blocked remote streaming LLM payload due to residual egress leaks: %s", audit["leaks"])
            route.routing_reason = f"egress_privacy_blocked:{','.join(audit['leaks'])}"
            yield ("end", (False, "", route))
            return
        safe_system_prompt = sanitized_pair["system"]
        safe_user_prompt = sanitized_pair["user"]

    effective_ollama_read = min(float(settings.ollama_timeout_seconds or 14.0), float(settings.chat_model_budget_seconds))
    timeout = httpx.Timeout(
        connect=2.0,
        read=effective_ollama_read,
        write=5.0,
        pool=2.0,
    )
    use_raw_generate = _uses_raw_nothink_generate(route.model)
    prefix = ""
    if use_raw_generate:
        raw_prompt, prefix = _build_qwen3_raw_prompt(safe_system_prompt, safe_user_prompt, lang)
        url = f"{route.base_url}/api/generate"
        payload = {
            "model": route.model,
            "prompt": raw_prompt,
            "raw": True,
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "temperature": 0.15,
                "top_p": 0.9,
                "num_ctx": RTX3050_NUM_CTX,
                "num_predict": RTX3050_NUM_PREDICT,
                "repeat_penalty": 1.18,
                "repeat_last_n": 64,
                "stop": ["<|im_end|>", "<|im_start|>"],
            },
        }
    else:
        url = f"{route.base_url}/api/chat"
        payload = {
            "model": route.model,
            "stream": True,
            "think": _effective_ollama_think(route.model),
            "keep_alive": "30m",
            "messages": [
                {"role": "system", "content": _apply_no_think_prompt(route.model, safe_system_prompt)},
                {"role": "user", "content": safe_user_prompt},
            ],
            "options": {
                "temperature": 0.15,
                "top_p": 0.9,
                "num_ctx": RTX3050_NUM_CTX,
                "num_predict": RTX3050_NUM_PREDICT,
                "repeat_penalty": 1.18,
                "repeat_last_n": 64,
            },
        }

    chunks: list[str] = []
    prefix_emitted = False
    try:
        DELIVERY_METRICS.inc("model_calls")
        with _bounded_ollama_slot(client):
            with httpx.Client(timeout=timeout) as client:
                with client.stream("POST", url, json=payload) as resp:
                    if resp.status_code != 200:
                        yield ("end", (False, "", route))
                        return
                    for raw_line in resp.iter_lines():
                        if not raw_line:
                            continue
                        try:
                            evt = json.loads(raw_line)
                        except Exception:
                            continue
                        delta = (evt.get("response") or "") if use_raw_generate else ((evt.get("message") or {}).get("content") or "")
                        if delta:
                            if use_raw_generate and prefix and not prefix_emitted:
                                chunks.append(prefix)
                                yield ("delta", prefix)
                                prefix_emitted = True
                            chunks.append(delta)
                            yield ("delta", delta)
                        if evt.get("done"):
                            break
        full_text = "".join(chunks).strip()
        yield ("end", (bool(full_text), full_text, route))
    except Exception:
        full_text = "".join(chunks).strip()
        logger.warning("Streaming Ollama call interrupted/timed out for model '%s'", route.model)
        yield ("end", (False, full_text, route))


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
