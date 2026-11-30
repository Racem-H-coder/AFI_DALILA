"""Dalila — Agentic AI Investor Advisor API (AFI Tunisie)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from email.parser import BytesParser
from email.policy import default as email_default_policy
import hmac
import json
import math
import os
import re
import sqlite3
from typing import Any, Optional

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from backend.config import LANGUAGE_REGISTRY, PROJECT_ROOT, settings
from backend.db.connection import get_db_connection
from backend.db.queries import (
    GOVERNORATES,
    NON_INDUSTRIAL_LOT_NUMS,
    _DIRTY_LOT_LABEL_RE,
    _load_cahiers_index,
    _lot_status_label,
    compare_zones,
    search_lots,
)
from backend.services.agent import handle_chat, handle_chat_with_stream
from backend.services.language import TEXT_LANGUAGE_CODES
from backend.services.learning import (
    get_audit_log,
    get_unrecognized_questions,
    record_feedback,
    rollback_learning_entry,
    run_auto_learning,
)
from backend.services.ontology import PRESET_SPARQL_QUERIES, get_ontology
from backend.services.pdf_gen import generate_predossier_pdf
from backend.services.runtime import ASR_POOL, CHAT_POOL, DELIVERY_METRICS
from backend.services.router import model_runtime_status
from backend.services.sources import add_source, list_sources, refresh_source
from backend.services.voice import (
    MAX_AUDIO_UPLOAD_BYTES,
    MAX_MULTIPART_HEADER_BYTES,
    MAX_MULTIPART_PARTS,
    get_speech_plan_store,
    is_asr_warmed,
    open_speech_stream,
    synthesize_speech,
    transcribe_audio,
    warmup_whisper_model,
)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    warmup_task = None
    if os.environ.get("DALILA_SKIP_ASR_WARMUP", "").strip().lower() not in ("1", "true", "yes"):
        warmup_task = asyncio.create_task(ASR_POOL.run(warmup_whisper_model, timeout_s=60))
    try:
        yield
    finally:
        if warmup_task and not warmup_task.done():
            warmup_task.cancel()


app = FastAPI(
    title="Dalila — AFI Investor Advisor API",
    description="Agentic AI assistant for Tunisia's Agence Foncière Industrielle (AFI).",
    version="0.4.0",
    lifespan=_lifespan,
)

_DEFAULT_CORS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
_ALLOWED_ORIGINS = list(dict.fromkeys(_DEFAULT_CORS + settings.cors_origin_list))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Voice", "X-Latency-Ms", "X-Provider", "X-First-Audible-Ms", "X-Cache", "X-Verified-Plan"],
)

_VALID_CHAT_LANGS = {"auto", *TEXT_LANGUAGE_CODES}


# =====================================================================
# Staff Authentication Dependency (Fail-Closed — Cahier VI.4, BF21, BNF15)
# =====================================================================
async def require_afi_admin(
    x_afi_admin_token: Optional[str] = Header(default=None, alias="X-AFI-Admin-Token"),
) -> str:
    """Protect staff-only endpoints via X-AFI-Admin-Token verified against AFI_ADMIN_TOKEN in .env.
    Fail-closed (503) if AFI_ADMIN_TOKEN is unconfigured; 401 if missing; 403 if invalid.
    Never trusts any role field in request JSON.
    """
    expected = (settings.afi_admin_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Staff authentication is not configured on this server (AFI_ADMIN_TOKEN unset).",
        )
    if not x_afi_admin_token or not x_afi_admin_token.strip():
        raise HTTPException(
            status_code=401,
            detail="Authentication required: missing X-AFI-Admin-Token header.",
        )
    if not hmac.compare_digest(x_afi_admin_token.strip(), expected):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: invalid X-AFI-Admin-Token.",
        )
    return "afi_staff"


from backend.api_insights import insights_router
app.include_router(insights_router(require_afi_admin))


# =====================================================================
# Strict Pydantic Request Schemas (Cahier IV.1 F01, BNF4, BF11)
# =====================================================================
class ChatRequest(BaseModel):
    message: str = Field(..., max_length=500, description="Visitor message (max 500 chars; empty/whitespace allowed)")
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    lang: Optional[str] = Field(default="auto", description="Language code: auto, fr, en, ar, tn")
    contexte: dict[str, Any] = Field(default_factory=dict)

    @field_validator("lang")
    @classmethod
    def validate_lang(cls, v: Optional[str]) -> str:
        norm = (v or "auto").strip().lower()
        if norm not in _VALID_CHAT_LANGS:
            raise ValueError(f"Unsupported lang '{v}'. Allowed values: {sorted(_VALID_CHAT_LANGS)}")
        return norm

    @field_validator("contexte")
    @classmethod
    def validate_contexte(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(v) > 40:
            raise ValueError('Too many context fields')
        for key in ('analytics_consent', 'voice_reviewed'):
            if key in v and type(v[key]) is not bool:
                raise ValueError(f'contexte.{key} must be a boolean')
        for key, max_len in (('session_id',120), ('request_id',80)):
            if key in v and (not isinstance(v[key], str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,' + str(max_len) + '}', v[key])):
                raise ValueError(f'Invalid contexte.{key}')
        if v.get('asr_uncertainty') is not None:
            risk = v['asr_uncertainty']
            if not isinstance(risk, dict) or ('needs_confirmation' in risk and type(risk['needs_confirmation']) is not bool):
                raise ValueError('Invalid ASR uncertainty metadata')
        for key in ("surface_m2", "surface"):
            if key in v and v[key] is not None:
                val = v[key]
                if isinstance(val, bool):
                    raise ValueError(f"contexte.{key} must be a finite positive number.")
                try:
                    num = float(val)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"contexte.{key} must be a finite positive number.") from exc
                if not math.isfinite(num) or num <= 0 or num > 10_000_000:
                    raise ValueError(f"contexte.{key} must be a finite positive number <= 10,000,000.")
                v[key] = num
        return v

    @field_validator('history')
    @classmethod
    def validate_history(cls, value):
        for turn in value:
            if turn.get('role') not in ('user', 'assistant'):
                raise ValueError('History supports user and assistant turns only')
            content = turn.get('content') or turn.get('message') or turn.get('text') or ''
            if not isinstance(content, str) or len(content) > 4000:
                raise ValueError('Each history message must contain at most 4000 characters')
        return value


class SparqlRequest(BaseModel):
    query: str = Field(..., description="Read-only SPARQL 1.1 SELECT or ASK query")


class AnalyzeRequest(BaseModel):
    text: str = Field(..., description="Visitor text in any supported language or Arabizi")


class TtsRequest(BaseModel):
    text: str = Field(default="", max_length=3000, description="Text to synthesize (fallback when reply_id omitted)")
    lang: str = Field(default="fr", description="Language code: tn, ar, fr, en (extensible)")
    script: str = Field(default="latin", description="Script: arabizi, arabic, latin")
    reply_id: Optional[str] = Field(default=None, max_length=64, description="Server-issued verified ReplyPlan ID")
    session_id: Optional[str] = Field(default=None, max_length=120, description="Session ID bound to reply_id")


class DossierPdfRequest(BaseModel):
    investor_project: str = Field(default="Projet industriel", max_length=300)
    surface_m2: Optional[float] = None
    governorate: Optional[str] = Field(default=None, max_length=120)
    zone_codes: Optional[list[int]] = Field(default=None, max_length=10)
    zone_ids: Optional[list[int]] = Field(default=None, max_length=10)
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("surface_m2")
    @classmethod
    def validate_surface_m2(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        if isinstance(v, bool) or not math.isfinite(float(v)) or float(v) <= 0 or float(v) > 10_000_000:
            raise ValueError("surface_m2 must be a finite positive number <= 10,000,000.")
        return float(v)


class FeedbackRequest(BaseModel):
    log_id: int
    avis: int = Field(..., description="1 for positive, -1 for negative")
    commentaire: Optional[str] = None


class LearningRunRequest(BaseModel):
    candidates: Optional[list[dict[str, Any]]] = None


class SourceCreateRequest(BaseModel):
    name: str
    url: str
    acronym: Optional[str] = None
    category: str = "externe"
    fetch_now: bool = True


@app.get("/health/live")
async def health_live() -> dict[str, Any]:
    """Instant non-blocking liveness probe (never touches DB, ontology, or Ollama)."""
    return {"status": "alive", "service": "dalila-afi-advisor"}


@app.get("/health/ready")
async def health_ready() -> dict[str, Any]:
    """Readiness probe separating data/lexicon/ontology/model readiness and live bounded-pool metrics."""
    db_ok = settings.db_file.exists()
    ont_ok = settings.ontology_file.exists()
    lex_ok = settings.derja_lexicon_file.exists()
    ollama_reachable = False
    loaded_models: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=1.0, read=1.5, write=1.0, pool=1.0)) as client:
            r = await client.get(f"{settings.ollama_base_url.rstrip('/')}/api/ps")
            if r.status_code == 200:
                ollama_reachable = True
                loaded_models = [m.get("name", "") for m in r.json().get("models", [])]
    except Exception:
        pass
    return {
        "status": "ready" if (db_ok and ont_ok and lex_ok) else "degraded",
        "db_ready": db_ok,
        "ontology_ready": ont_ok,
        "lexicon_ready": lex_ok,
        "asr_warmed": is_asr_warmed(),
        "ollama_reachable": ollama_reachable,
        "ollama_loaded_models": loaded_models,
        # Is the LLM actually used? False = every reply comes from the verified templates (instant, ~0 s).
        "llm_rewrite_enabled": bool(settings.chat_rewrite_enabled),
        "llm_model": model_runtime_status(settings.ollama_model_general),
        "workers": {
            "chat": CHAT_POOL.stats(),
            "asr": ASR_POOL.stats(),
        },
        "delivery_metrics": DELIVERY_METRICS.snapshot(),
    }


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "dalila-afi-advisor",
        "llm_provider": settings.llm_provider,
        "ollama_model": settings.ollama_model,
        "stt_provider": settings.stt_provider,
        "tts_provider": settings.tts_provider,
        "languages": {k: v["name"] for k, v in LANGUAGE_REGISTRY.items() if v["v1_enabled"]},
        "db_ready": settings.db_file.exists(),
        "cahiers_index_ready": settings.cahiers_index_file.exists(),
        "ontology_ready": settings.ontology_file.exists(),
    }


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    """Detailed system health: DB row counts, ontology triples, Ollama status, STT & TTS."""
    db_status: dict[str, Any] = {"ready": False, "tables": {}, "total_rows": 0}
    if settings.db_file.exists():
        try:
            conn = sqlite3.connect(str(settings.db_file))
            cur = conn.cursor()
            tbls = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
            counts = {t: cur.execute(f"SELECT COUNT(*) FROM `{t}`").fetchone()[0] for t in tbls}
            conn.close()
            db_status = {"ready": True, "tables_count": len(tbls), "total_rows": sum(counts.values()), "tables": counts}
        except Exception as exc:
            db_status = {"ready": False, "error": str(exc)}

    ont = get_ontology()
    ont_status = {
        "ready": settings.ontology_file.exists(),
        "version": ont.version,
        "total_triples": len(ont.graph),
        "indexed_labels": len(ont._exact_map),
    }

    ollama_status: dict[str, Any] = {
        "base_url": settings.ollama_base_url,
        "configured_model_general": settings.ollama_model_general,
        "configured_model_tn": settings.ollama_model_tn or None,
        "tn_override_active": bool((settings.ollama_model_tn or "").strip()),
        "tn_llm_base_url": settings.tn_llm_base_url or None,
        "think_enabled": bool(settings.ollama_think),
        "reachable": False,
        "model_present": False,
        "models": [],
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(connect=1.0, read=2.0, write=1.0, pool=1.0)) as client:
            r = client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
            if r.status_code == 200:
                models = [m.get("name", "") for m in r.json().get("models", [])]
                ollama_status["reachable"] = True
                ollama_status["models"] = models
                ollama_status["model_present"] = any(settings.ollama_model_general in m for m in models)
    except Exception:
        pass

    return {
        "status": "ok" if (db_status.get("ready") and ont_status.get("ready")) else "degraded",
        "db": db_status,
        "ontology": ont_status,
        "ollama": ollama_status,
        "stt": {
            "provider": settings.stt_provider,
            "model": settings.whisper_model,
            "device": settings.whisper_device,
            "compute_type": settings.whisper_compute_type,
        },
        "tts": {
            "provider": settings.tts_provider,
            "default_tn_voice": LANGUAGE_REGISTRY["tn"]["tts_voice"],
        },
    }


# =====================================================================
# Phase 3: Conversational Agent (Laravel 8 Compatible POST /carte/chatbot)
# =====================================================================
@app.post("/carte/chatbot")
async def carte_chatbot(req: ChatRequest) -> dict[str, Any]:
    """AFI Laravel 8 compatible conversational agent endpoint (runs off the async event loop via bounded CHAT_POOL)."""
    try:
        result, queue_wait_ms = await CHAT_POOL.run(
            handle_chat,
            message=req.message,
            history=req.history,
            lang=req.lang or "auto",
            contexte=req.contexte,
        )
        if isinstance(result, dict):
            result["queue_wait_ms"] = queue_wait_ms
        return result
    except TimeoutError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/carte/chatbot/stream")
async def carte_chatbot_stream(req: ChatRequest) -> StreamingResponse:
    """Real-time SSE token streaming endpoint emitting `event: token` deltas and final verified `event: done` payload."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

    def _on_token(delta: str) -> None:
        if delta:
            loop.call_soon_threadsafe(queue.put_nowait, ("token", {"delta": delta}))

    async def _producer() -> None:
        try:
            result, queue_wait_ms = await CHAT_POOL.run(
                handle_chat_with_stream,
                message=req.message,
                history=req.history,
                lang=req.lang or "auto",
                contexte=req.contexte,
                token_callback=_on_token,
            )
            if isinstance(result, dict):
                result["queue_wait_ms"] = queue_wait_ms
            await queue.put(("done", result))
        except TimeoutError as exc:
            await queue.put(("error", {"detail": str(exc)}))
        except Exception:
            await queue.put(("error", {"detail": "Internal streaming error."}))
        finally:
            await queue.put(("eof", None))

    producer_task = asyncio.create_task(_producer())

    async def _sse_generator():
        try:
            while True:
                evt_name, payload = await queue.get()
                if evt_name == "eof":
                    break
                data_json = json.dumps(payload, ensure_ascii=False)
                yield f"event: {evt_name}\ndata: {data_json}\n\n"
        finally:
            if not producer_task.done():
                producer_task.cancel()

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# =====================================================================
# Phase 3: Local-First Voice Microservice (STT faster-whisper + TTS edge-tts)
# =====================================================================
@app.post("/api/voice/stt")
async def voice_stt(request: Request) -> dict[str, Any]:
    """Transcribe audio locally via faster-whisper strictly in memory (BNF8: 0 bytes written to disk).
    Enforces byte, multipart header, part-count, and duplicate-part limits without allocating fake oversize buffers.
    """
    content_type = request.headers.get("content-type", "")
    hard_cap = MAX_AUDIO_UPLOAD_BYTES + MAX_MULTIPART_HEADER_BYTES
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > hard_cap:
            return {
                "ok": False,
                "text": "",
                "detected_lang": "fr",
                "latency_ms": 0.0,
                "provider": f"faster_whisper:{settings.whisper_model}",
                "error_code": "STT_TOO_LARGE",
                "error": "Le fichier audio est trop volumineux (max 15 Mo). Veuillez envoyer un extrait plus court ou écrire votre question.",
            }
        buf.extend(chunk)

    audio_bytes = b""
    filename = "audio.webm"
    lang_hint: Optional[str] = None

    if "multipart/form-data" in content_type.lower():
        if "boundary=" not in content_type.lower():
            return {
                "ok": False,
                "text": "",
                "detected_lang": "fr",
                "latency_ms": 0.0,
                "provider": f"faster_whisper:{settings.whisper_model}",
                "error_code": "STT_INVALID_MULTIPART",
                "error": "Le format d'envoi audio est invalide. Veuillez réessayer.",
            }
        raw_msg = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", errors="ignore") + bytes(buf)
        parsed = BytesParser(policy=email_default_policy).parsebytes(raw_msg)
        if not parsed.is_multipart():
            return {
                "ok": False,
                "text": "",
                "detected_lang": "fr",
                "latency_ms": 0.0,
                "provider": f"faster_whisper:{settings.whisper_model}",
                "error_code": "STT_INVALID_MULTIPART",
                "error": "Le format d'envoi audio est invalide. Veuillez réessayer.",
            }
        parts = list(parsed.iter_parts())
        if len(parts) > MAX_MULTIPART_PARTS:
            return {
                "ok": False,
                "text": "",
                "detected_lang": "fr",
                "latency_ms": 0.0,
                "provider": f"faster_whisper:{settings.whisper_model}",
                "error_code": "STT_INVALID_MULTIPART",
                "error": "Le format d'envoi audio est invalide. Veuillez réessayer.",
            }
        audio_parts_seen = 0
        for part in parts:
            disp_name = part.get_param("name", header="content-disposition")
            if disp_name == "audio":
                audio_parts_seen += 1
                if audio_parts_seen > 1:
                    return {
                        "ok": False,
                        "text": "",
                        "detected_lang": "fr",
                        "latency_ms": 0.0,
                        "provider": f"faster_whisper:{settings.whisper_model}",
                        "error_code": "STT_INVALID_MULTIPART",
                        "error": "Le format d'envoi audio est invalide. Veuillez réessayer.",
                    }
                audio_bytes = part.get_payload(decode=True) or b""
                filename = part.get_filename() or "audio.webm"
            elif disp_name in ("lang", "lang_hint"):
                val = part.get_payload(decode=True)
                lang_hint = (val.decode("utf-8", errors="ignore") if isinstance(val, bytes) else str(val or "")).strip() or None
    else:
        audio_bytes = bytes(buf)
        lang_hint = request.query_params.get("lang")

    try:
        stt_res, queue_wait_ms = await ASR_POOL.run(
            transcribe_audio,
            audio_bytes,
            filename=filename,
            lang_hint=lang_hint,
        )
        if isinstance(stt_res, dict):
            stt_res["queue_wait_ms"] = queue_wait_ms
        return stt_res
    except TimeoutError as exc:
        return {
            "ok": False,
            "text": "",
            "detected_lang": (lang_hint or "fr"),
            "latency_ms": 0.0,
            "provider": f"faster_whisper:{settings.whisper_model}",
            "error_code": "STT_BUSY" if 'busy' in str(exc) else "STT_TIMEOUT",
            "error": "Service de reconnaissance vocale saturé. Veuillez réessayer dans un instant.",
        }


@app.post("/api/voice/tts")
async def voice_tts(req: TtsRequest) -> Response:
    """Synthesize MP3 speech via edge-tts, preferring server-verified ReplyPlan by reply_id when provided."""
    target_text = req.text
    target_lang = req.lang
    target_script = req.script
    used_verified_plan = False

    if req.reply_id:
        plan = get_speech_plan_store().get(req.reply_id, session_id=req.session_id)
        if plan is None:
            raise HTTPException(
                status_code=403,
                detail="Invalid, expired, or unauthorized verified speech plan binding.",
            )
        target_text = plan["spoken_plan"]
        target_lang = plan["lang"]
        target_script = plan["script"]
        used_verified_plan = True

    # Start sending MP3 as soon as the first frame exists (or instantly from the in-memory cache).
    opened = await open_speech_stream(text=target_text, lang=target_lang, script=target_script)
    if not opened.get("ok"):
        meta = {k: v for k, v in opened.items() if k not in ("stream", "audio", "spoken_text")}
        return JSONResponse(status_code=200, content={"ok": False, **meta, "fallback_text": target_text})
    headers = {
        "X-Voice": str(opened.get("voice", "")),
        "X-Latency-Ms": str(opened.get("first_audible_ms", "")),
        "X-First-Audible-Ms": str(opened.get("first_audible_ms", "")),
        "X-Cache": str(opened.get("cache", "miss")),
        "X-Provider": str(opened.get("provider", "edge_tts")),
        "X-Verified-Plan": "1" if used_verified_plan else "0",
    }
    if opened["cache"] == "hit":
        return Response(content=opened["audio"], media_type="audio/mpeg", headers=headers)
    return StreamingResponse(opened["stream"], media_type="audio/mpeg", headers=headers)


# =====================================================================
# Phase 3: Investor Pre-Dossier PDF Generator (BF11 — Server-Verified Only)
# =====================================================================
@app.post("/api/dossier/pdf")
async def dossier_pdf(req: DossierPdfRequest) -> Response:
    """Generate an AFI-branded investor pre-dossier PDF using strictly server-fetched AFI DB facts."""
    requested_ids = list(dict.fromkeys((req.zone_codes or []) + (req.zone_ids or [])))
    zones_data = compare_zones(requested_ids[:6]).get("zones", []) if requested_ids else []
    try:
        pdf_bytes = generate_predossier_pdf(
            investor_project=req.investor_project,
            surface_m2=req.surface_m2,
            governorate=req.governorate,
            zones=zones_data,
            notes=req.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="PDF generation failed.") from exc

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="dalila_predossier_afi.pdf"'},
    )


# =====================================================================
# R04: Allowlisted Official Zone Cahier des Charges PDF Route
# =====================================================================
@app.get("/data/cahier_charges/{filename:path}")
async def download_cahier_pdf(filename: str) -> FileResponse:
    """Serve ONLY approved .pdf files inside data/cahier_charges/ with strict path-traversal containment."""
    if not filename or ".." in filename or "/" in filename or "\\" in filename or "\x00" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only official PDF files are allowed.")

    cahiers_dir = (PROJECT_ROOT / "data" / "cahier_charges").resolve()
    target = (cahiers_dir / filename).resolve()
    if target.parent != cahiers_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="Cahier des charges PDF not found.")

    return FileResponse(
        path=str(target),
        media_type="application/pdf",
        filename=target.name,
    )


# =====================================================================
# Phase 2: OWL 2 / RDF Ontology & SPARQL 1.1 Endpoints
# =====================================================================
@app.get("/api/ontology/summary")
async def ontology_summary() -> dict[str, Any]:
    return get_ontology().summary()


@app.get("/api/ontology/export")
async def ontology_export() -> FileResponse:
    ont = get_ontology()
    if not ont.ttl_path.exists():
        ont.rebuild()
    return FileResponse(
        path=str(ont.ttl_path),
        media_type="text/turtle",
        filename="dalila_ontology.ttl",
    )


@app.post("/api/ontology/sparql")
async def ontology_sparql(req: SparqlRequest) -> dict[str, Any]:
    try:
        return get_ontology().run_sparql(req.query)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SPARQL execution error: {exc}") from exc


@app.post("/api/ontology/analyze")
async def ontology_analyze(req: AnalyzeRequest) -> dict[str, Any]:
    return get_ontology().semantic_analyze(req.text)


@app.get("/api/ontology/preset-queries")
async def ontology_preset_queries() -> dict[str, Any]:
    return {"count": len(PRESET_SPARQL_QUERIES), "queries": PRESET_SPARQL_QUERIES}


# =====================================================================
# Phase 4: Controlled Auto-Learning, Feedback, Audit/Rollback & Sources
# =====================================================================
@app.post("/api/feedback")
async def post_feedback(req: FeedbackRequest) -> dict[str, Any]:
    try:
        return record_feedback(log_id=req.log_id, avis=req.avis, commentaire=req.commentaire)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/learning/run", dependencies=[Depends(require_afi_admin)])
async def learning_run(req: Optional[LearningRunRequest] = None) -> dict[str, Any]:
    cands = req.candidates if req else None
    return run_auto_learning(candidates=cands)


@app.get("/api/learning/audit", dependencies=[Depends(require_afi_admin)])
async def learning_audit() -> dict[str, Any]:
    return get_audit_log()


@app.get("/api/learning/unrecognized", dependencies=[Depends(require_afi_admin)])
async def learning_unrecognized(limit: int = 30) -> dict[str, Any]:
    """List anonymized unrecognized / negatively rated dialect questions for AFI agents (BF12)."""
    return get_unrecognized_questions(limit=limit)


@app.post("/api/learning/{audit_id}/rollback", dependencies=[Depends(require_afi_admin)])
async def learning_rollback(audit_id: int) -> dict[str, Any]:
    try:
        return rollback_learning_entry(audit_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/sources")
async def get_sources() -> dict[str, Any]:
    return list_sources()


@app.post("/api/sources", dependencies=[Depends(require_afi_admin)])
async def post_source(req: SourceCreateRequest) -> dict[str, Any]:
    try:
        return add_source(
            name=req.name,
            url=req.url,
            acronym=req.acronym,
            category=req.category,
            fetch_now=req.fetch_now,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sources/{source_id}/refresh", dependencies=[Depends(require_afi_admin)])
async def post_source_refresh(source_id: int) -> dict[str, Any]:
    try:
        return refresh_source(source_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# =====================================================================
# Frontend Read-Only Zone Explorer & Comparison Compatibility Routes
# (Non-breaking endpoints expected by frontend/src/services/api.js)
# =====================================================================
class ZoneCompareRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=10)


# Real GPS centroids for all 24 Tunisian governorates (fallback when a zone row lacks valid lat/long)
_GOVERNORATE_GPS: dict[int, tuple[float, float]] = {
    1: (36.8065, 10.1815),   # Tunis
    2: (36.8625, 10.1956),   # Ariana
    3: (36.7531, 10.2189),   # Ben Arous
    4: (36.8080, 10.0972),   # Manouba
    5: (36.7256, 9.1817),    # Béja
    6: (37.2746, 9.8739),    # Bizerte
    7: (33.8815, 10.0982),   # Gabès
    8: (34.4250, 8.7842),    # Gafsa
    9: (36.5011, 8.7802),    # Jendouba
    10: (35.6781, 10.0963),  # Kairouan
    11: (35.1676, 8.8365),   # Kasserine
    12: (33.7044, 8.9690),   # Kébili
    13: (36.1742, 8.7049),   # Le Kef
    14: (35.5047, 11.0622),  # Mahdia
    15: (33.3549, 10.5055),  # Médenine
    16: (35.7643, 10.8113),  # Monastir
    17: (36.4561, 10.7376),  # Nabeul
    18: (35.0382, 9.4849),   # Sidi Bouzid
    19: (36.0849, 9.3708),   # Siliana
    20: (34.7406, 10.7603),  # Sfax
    21: (35.8256, 10.6369),  # Sousse
    22: (32.9297, 10.4518),  # Tataouine
    23: (33.9197, 8.1335),   # Tozeur
    24: (36.4029, 10.1429),  # Zaghouan
}


def _valid_tunisia_gps(lat_raw: Any, lng_raw: Any) -> Optional[dict[str, float]]:
    """Return {'lat': float, 'long': float} if valid inside Tunisia bounding box, else None."""
    try:
        lat = float(lat_raw)
        lng = float(lng_raw)
        if math.isfinite(lat) and math.isfinite(lng) and 30.0 <= lat <= 38.0 and 7.0 <= lng <= 12.5:
            return {"lat": round(lat, 6), "long": round(lng, 6)}
    except (TypeError, ValueError):
        pass
    return None


def _resolve_zone_gps(
    lat_raw: Any,
    lng_raw: Any,
    *,
    hull: Optional[list[list[float]]] = None,
    services: Optional[list[dict[str, Any]]] = None,
    gouv_id: Optional[int] = None,
) -> dict[str, float]:
    """Guarantee valid Tunisia GPS for every zone: (1) DB row, (2) KML hull centroid, (3) zone_services centroid, (4) governorate centroid."""
    direct = _valid_tunisia_gps(lat_raw, lng_raw)
    if direct:
        return direct
    if hull:
        lat_c = sum(p[0] for p in hull) / len(hull)
        lng_c = sum(p[1] for p in hull) / len(hull)
        from_hull = _valid_tunisia_gps(lat_c, lng_c)
        if from_hull:
            return from_hull
    if services:
        valid_svcs = [_valid_tunisia_gps(s.get("lat"), s.get("lng")) for s in services]
        valid_svcs = [v for v in valid_svcs if v is not None]
        if valid_svcs:
            return {
                "lat": round(sum(v["lat"] for v in valid_svcs) / len(valid_svcs), 6),
                "long": round(sum(v["long"] for v in valid_svcs) / len(valid_svcs), 6),
            }
    if gouv_id in _GOVERNORATE_GPS:
        glat, glng = _GOVERNORATE_GPS[gouv_id]
        return {"lat": glat, "long": glng}
    return {"lat": 36.8065, "long": 10.1815}


def _parse_kml_polygon(coord_str: Optional[str]) -> Optional[list[list[float]]]:
    """Parse KML 'lng,lat[,alt] ...' string into Leaflet [[lat, lng], ...] polygon."""
    if not coord_str:
        return None
    pts: list[list[float]] = []
    for token in str(coord_str).strip().split():
        parts = token.split(",")
        if len(parts) < 2:
            continue
        try:
            lng = float(parts[0])
            lat = float(parts[1])
            if math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180:
                pts.append([lat, lng])
        except ValueError:
            continue
    return pts if len(pts) >= 3 else None


def _convex_hull_latlng(points: list[list[float]]) -> Optional[list[list[float]]]:
    """Compute monotone-chain 2D convex hull for [[lat, lng], ...] zone envelope."""
    unique = sorted({(p[0], p[1]) for p in points})
    if len(unique) < 3:
        return None

    def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    return [[p[0], p[1]] for p in hull] if len(hull) >= 3 else None


@app.get("/api/governorates")
async def api_governorates() -> dict[str, Any]:
    """List all 24 Tunisian governorates with their real AFI zone counts."""
    counts: dict[int, int] = {}
    conn = get_db_connection(db_path=settings.db_file)
    try:
        rows = conn.execute("SELECT gouv_id, COUNT(*) AS cnt FROM zones GROUP BY gouv_id").fetchall()
        for r in rows:
            gid = int(r["gouv_id"] if isinstance(r, dict) or hasattr(r, "keys") else r[0])
            cnt = int(r["cnt"] if isinstance(r, dict) or hasattr(r, "keys") else r[1])
            counts[gid] = cnt
    finally:
        conn.close()

    items = [
        {
            "id": gid,
            "fr": meta["fr"],
            "ar": meta["ar"],
            "zones": counts.get(gid, 0),
        }
        for gid, meta in GOVERNORATES.items()
    ]
    items.sort(key=lambda x: x["fr"])
    return {"governorates": items}


@app.get("/api/zones")
async def api_search_zones(
    governorate: Optional[str] = None,
    zone_name: Optional[str] = None,
    min_surface: Optional[float] = None,
    max_surface: Optional[float] = None,
    max_price_m2: Optional[float] = None,
    total_budget_dt: Optional[float] = None,
    dev_regional_only: bool = False,
    enchere_only: bool = False,
    near: Optional[str] = None,
    max_distance_km: Optional[float] = None,
    limit: int = 60,
    include_hidden: bool = False,
) -> dict[str, Any]:
    """Read-only zone search wrapping deterministic queries.search_lots()."""
    safe_limit = max(1, min(int(limit), 5000))
    res = search_lots(
        governorate=governorate,
        zone_name=zone_name,
        min_surface=min_surface,
        max_surface=max_surface,
        max_price_m2=max_price_m2,
        total_budget_dt=total_budget_dt,
        near_commodity=near,
        dev_regional_only=dev_regional_only,
        enchere_only=enchere_only,
        limit=safe_limit,
        include_hidden=include_hidden,
    )
    zones = list(res.get("zones", []))
    # Ensure every zone returned by GET /api/zones has valid Tunisia GPS (never null/0/out-of-bounds)
    for z in zones:
        g = z.get("gps") or {}
        if not _valid_tunisia_gps(g.get("lat"), g.get("long")):
            z["gps"] = _resolve_zone_gps(
                g.get("lat"),
                g.get("long"),
                gouv_id=z.get("governorate_id"),
            )
    if near:
        near_low = near.strip().lower()
        filtered: list[dict[str, Any]] = []
        for z in zones:
            coms = z.get("commodities") or []
            matching_coms = [
                c for c in coms
                if (near_low in str(c.get("type") or "").lower() or near_low in str(c.get("label_fr") or "").lower())
                and c.get("distance") is not None
            ]
            if not matching_coms:
                continue
            matching_coms.sort(key=lambda c: float(c["distance"]))
            nearest = matching_coms[0]
            if max_distance_km is not None and float(nearest["distance"]) > float(max_distance_km):
                continue
            z_copy = dict(z)
            z_copy["nearest"] = nearest
            filtered.append(z_copy)
        filtered.sort(key=lambda z: float(z["nearest"]["distance"]))
        zones = filtered
    return {
        "source": "data/afi.db",
        "total_zones_matched": len(zones),
        "zones": zones,
    }


@app.get("/api/zones/{code_zone}")
async def api_zone_detail(code_zone: int) -> dict[str, Any]:
    """Read-only full zone detail with all lots, real lots_kml polygons, convex-hull zone outline, and zone_services.
    Strictly omits LOT_PROMOTEUR / personal identities (BNF16).
    """
    cmp_res = compare_zones([code_zone])
    z_list = cmp_res.get("zones") or []
    if not z_list:
        raise HTTPException(status_code=404, detail=f"Zone {code_zone} not found.")

    base = dict(z_list[0])
    prix = float(base.get("prix_m2_dt") or 0.0)

    conn = get_db_connection(db_path=settings.db_file)
    try:
        z_row = conn.execute(
            "SELECT gouv_id, zone_lat, zone_long, zone_sup_total FROM zones WHERE code_zone = ?",
            (int(code_zone),),
        ).fetchone()
        z_gouv_id = int(z_row["gouv_id"] if isinstance(z_row, dict) or hasattr(z_row, "keys") else z_row[0]) if z_row else None
        z_lat_raw = (z_row["zone_lat"] if isinstance(z_row, dict) or hasattr(z_row, "keys") else z_row[1]) if z_row else None
        z_lng_raw = (z_row["zone_long"] if isinstance(z_row, dict) or hasattr(z_row, "keys") else z_row[2]) if z_row else None
        z_sup_total = (z_row["zone_sup_total"] if isinstance(z_row, dict) or hasattr(z_row, "keys") else z_row[3]) if z_row else None

        # Load real KML polygons for this zone's lots
        kml_rows = conn.execute(
            "SELECT LOT_NUM, LOT_COORDINATES FROM lots_kml WHERE ZONE_ID = ?",
            (str(code_zone),),
        ).fetchall()
        kml_map: dict[str, list[list[float]]] = {}
        all_pts: list[list[float]] = []
        for kr in kml_rows:
            lnum = str((kr["LOT_NUM"] if isinstance(kr, dict) or hasattr(kr, "keys") else kr[0]) or "").strip()
            coords = kr["LOT_COORDINATES"] if isinstance(kr, dict) or hasattr(kr, "keys") else kr[1]
            poly = _parse_kml_polygon(coords)
            if poly:
                if lnum and lnum not in kml_map:
                    kml_map[lnum] = poly
                all_pts.extend(poly)

        # Load all real sellable/industrial lots (exclude 0 m², Lot XX/V/CV/EV, and فارق مخزون/reliquat/stock artifacts!)
        lot_rows = conn.execute(
            """
            SELECT LOT_ID, LOT_NUM, LOT_SUP_LOTIS, LOT_SUP_PIQ, LOT_ETAT, LOT_ETAPE,
                   CASE WHEN TRIM(COALESCE(LOT_PROMOTEUR, '')) = '' THEN '' ELSE '1' END AS prom_flag
            FROM lots
            WHERE ZONE_ID = ?
            ORDER BY LOT_ID
            """,
            (str(code_zone),),
        ).fetchall()
        lots_out: list[dict[str, Any]] = []
        avail_count = 0
        for lr in lot_rows:
            l_id = lr["LOT_ID"] if isinstance(lr, dict) or hasattr(lr, "keys") else lr[0]
            l_num = str((lr["LOT_NUM"] if isinstance(lr, dict) or hasattr(lr, "keys") else lr[1]) or "").strip()
            sup_l = lr["LOT_SUP_LOTIS"] if isinstance(lr, dict) or hasattr(lr, "keys") else lr[2]
            sup_p = lr["LOT_SUP_PIQ"] if isinstance(lr, dict) or hasattr(lr, "keys") else lr[3]
            l_etat = lr["LOT_ETAT"] if isinstance(lr, dict) or hasattr(lr, "keys") else lr[4]
            l_etape = lr["LOT_ETAPE"] if isinstance(lr, dict) or hasattr(lr, "keys") else lr[5]
            prom_flag = lr["prom_flag"] if isinstance(lr, dict) or hasattr(lr, "keys") else lr[6]
            surf = float(sup_p or sup_l or 0)
            l_num_clean = "".join(l_num.split()).upper()
            if surf <= 0 or not l_num_clean or l_num_clean in NON_INDUSTRIAL_LOT_NUMS or _DIRTY_LOT_LABEL_RE.search(l_num):
                continue
            status = _lot_status_label({"LOT_ETAT": l_etat, "LOT_ETAPE": l_etape, "LOT_PROMOTEUR": prom_flag})
            is_avail = status in ("disponible", "enchere")
            if is_avail:
                avail_count += 1
            lots_out.append({
                "lot_id": l_id,
                "lot_num": l_num,
                "surface_m2": round(surf, 1),
                "lot_status": status,
                "available": is_avail,
                "estimated_cost_dt": round(surf * prix, 1) if (prix > 0 and surf > 0) else None,
                "boundary": kml_map.get(l_num),
            })

        # Load geolocated nearby services
        svc_rows = conn.execute(
            """
            SELECT id, categorie, nom, lat, lng, distance_km, source
            FROM zone_services
            WHERE code_zone = ?
            ORDER BY distance_km ASC
            LIMIT 100
            """,
            (int(code_zone),),
        ).fetchall()
        services_out = [
            {
                "id": sr["id"] if isinstance(sr, dict) or hasattr(sr, "keys") else sr[0],
                "categorie": sr["categorie"] if isinstance(sr, dict) or hasattr(sr, "keys") else sr[1],
                "nom": sr["nom"] if isinstance(sr, dict) or hasattr(sr, "keys") else sr[2],
                "lat": sr["lat"] if isinstance(sr, dict) or hasattr(sr, "keys") else sr[3],
                "lng": sr["lng"] if isinstance(sr, dict) or hasattr(sr, "keys") else sr[4],
                "distance_km": sr["distance_km"] if isinstance(sr, dict) or hasattr(sr, "keys") else sr[5],
                "source": sr["source"] if isinstance(sr, dict) or hasattr(sr, "keys") else sr[6],
            }
            for sr in svc_rows
        ]
    finally:
        conn.close()

    hull = _convex_hull_latlng(all_pts) if all_pts else None
    cahiers_idx = _load_cahiers_index()
    cahier_entry = cahiers_idx.get(str(code_zone))
    gouv_meta = GOVERNORATES.get(z_gouv_id, {}) if z_gouv_id is not None else {}

    base["governorate_id"] = z_gouv_id
    base["governorate_ar"] = gouv_meta.get("ar", "")
    base["zone_sup_total_m2"] = z_sup_total
    base["gps"] = _resolve_zone_gps(
        z_lat_raw,
        z_lng_raw,
        hull=hull,
        services=services_out,
        gouv_id=z_gouv_id,
    )
    base["available_lots_count"] = avail_count
    base["total_lots_count"] = len(lots_out)
    base["lots"] = lots_out
    base["boundary"] = hull
    base["boundary_kind"] = "lots_hull" if hull else None
    base["services"] = services_out
    base["video"] = None
    base["has_cahier_des_charges"] = bool(cahier_entry)
    base["cahier_pdf"] = cahier_entry.get("pdf_filename") if cahier_entry else base.get("cahier_pdf")
    return base


@app.post("/api/zones/compare")
async def api_compare_zones(req: ZoneCompareRequest) -> dict[str, Any]:
    """Read-only zone comparison endpoint wrapping deterministic queries.compare_zones()."""
    return compare_zones(req.ids)
