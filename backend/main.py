"""Dalila — Agentic AI Investor Advisor API (AFI Tunisie)."""

from __future__ import annotations

from email.parser import BytesParser
from email.policy import default as email_default_policy
import hmac
import math
import sqlite3
from typing import Any, Optional

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, field_validator

from backend.config import LANGUAGE_REGISTRY, PROJECT_ROOT, settings
from backend.db.queries import compare_zones
from backend.services.agent import handle_chat
from backend.services.learning import (
    get_audit_log,
    get_unrecognized_questions,
    record_feedback,
    rollback_learning_entry,
    run_auto_learning,
)
from backend.services.ontology import PRESET_SPARQL_QUERIES, get_ontology
from backend.services.pdf_gen import generate_predossier_pdf
from backend.services.sources import add_source, list_sources, refresh_source
from backend.services.voice import MAX_AUDIO_UPLOAD_BYTES, synthesize_speech, transcribe_audio

app = FastAPI(
    title="Dalila — AFI Investor Advisor API",
    description="Agentic AI assistant for Tunisia's Agence Foncière Industrielle (AFI).",
    version="0.4.0",
)

_DEFAULT_CORS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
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
    expose_headers=["Content-Disposition", "X-Voice", "X-Latency-Ms", "X-Provider"],
)

_VALID_CHAT_LANGS = {"auto", "fr", "en", "ar", "tn"}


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


class SparqlRequest(BaseModel):
    query: str = Field(..., description="Read-only SPARQL 1.1 SELECT or ASK query")


class AnalyzeRequest(BaseModel):
    text: str = Field(..., description="Visitor text in any supported language or Arabizi")


class TtsRequest(BaseModel):
    text: str = Field(..., description="Text to synthesize")
    lang: str = Field(default="fr", description="Language code: tn, ar, fr, en (extensible)")
    script: str = Field(default="latin", description="Script: arabizi, arabic, latin")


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
    """AFI Laravel 8 compatible conversational agent endpoint."""
    return handle_chat(
        message=req.message,
        history=req.history,
        lang=req.lang or "auto",
        contexte=req.contexte,
    )


# =====================================================================
# Phase 3: Local-First Voice Microservice (STT faster-whisper + TTS edge-tts)
# =====================================================================
@app.post("/api/voice/stt")
async def voice_stt(request: Request) -> dict[str, Any]:
    """Transcribe audio locally via faster-whisper strictly in memory (BNF8: 0 bytes written to disk)."""
    content_type = request.headers.get("content-type", "")
    hard_cap = MAX_AUDIO_UPLOAD_BYTES + 262_144  # 15 MB audio + multipart header headroom
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > hard_cap:
            return transcribe_audio(b"0" * (MAX_AUDIO_UPLOAD_BYTES + 1), filename="audio.webm", lang_hint=None)

    audio_bytes = b""
    filename = "audio.webm"
    lang_hint: Optional[str] = None

    if "multipart/form-data" in content_type.lower():
        raw_msg = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + bytes(buf)
        parsed = BytesParser(policy=email_default_policy).parsebytes(raw_msg)
        for part in parsed.iter_parts():
            disp_name = part.get_param("name", header="content-disposition")
            if disp_name == "audio":
                audio_bytes = part.get_payload(decode=True) or b""
                filename = part.get_filename() or "audio.webm"
            elif disp_name in ("lang", "lang_hint"):
                val = part.get_payload(decode=True)
                lang_hint = (val.decode("utf-8", errors="ignore") if isinstance(val, bytes) else str(val or "")).strip() or None
    else:
        audio_bytes = bytes(buf)
        lang_hint = request.query_params.get("lang")

    return transcribe_audio(audio_bytes, filename=filename, lang_hint=lang_hint)


@app.post("/api/voice/tts")
async def voice_tts(req: TtsRequest) -> Response:
    """Synthesize MP3 speech via edge-tts (ar-TN-ReemNeural for Tunisian) with graceful fallback."""
    audio_bytes, meta = await synthesize_speech(text=req.text, lang=req.lang, script=req.script)
    if audio_bytes is None:
        return JSONResponse(status_code=200, content={"ok": False, **meta, "fallback_text": req.text})
    return Response(
        content=audio_bytes,
        media_type="audio/mpeg",
        headers={
            "X-Voice": str(meta.get("voice", "")),
            "X-Latency-Ms": str(meta.get("latency_ms", "")),
            "X-Provider": str(meta.get("provider", "edge_tts")),
        },
    )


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
