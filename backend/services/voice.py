"""Phase 3 (Hardened) — Local-First Voice Microservice (BF7, BF8, BF9, BNF3, BNF4, BNF8).

- Sets HF_HUB_DISABLE_XET=1 at import time so HuggingFace downloads never hang on Windows.
- Thread-safe WhisperModel singleton (threading.Lock) reading WHISPER_MODEL from .env
  (default 'small', swappable to 'large-v3-turbo'), using vad_filter=True + AFI domain initial_prompt.
- Pure in-memory PyAV decoding (0 bytes written to disk for BNF8 privacy).
- Natural TTS preprocessing: strips markdown/tags/URLs, converts Arabizi -> Arabic for ar-TN-ReemNeural,
  and expands units (DT/m², m², DT, km) into natural spoken words per language.
"""

from __future__ import annotations

import io
import os
import re
import threading
import time
from typing import Any, Optional

# Prevent HuggingFace Xet stalls on Windows
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import av
import edge_tts
import numpy as np

from backend.config import TTS_VOICES, settings
from backend.services.language import arabizi_to_arabic, detect_language_and_script, strip_interactive_tags

AFI_DOMAIN_PROMPT = (
    "AFI, Dalila, Sfax, Mghira, Ben Arous, Bizerte, Sousse, Kairouan, Sbikha, Utique, Soliman, "
    "lot industriel, terrain, mètre carré, APII, APIA, TIA, hypothèque, mainlevée, enchères, "
    "نحب، حاجتي، قطعة أرض، منطقة صناعية"
)

# Post-STT cleanup for frequent Whisper mishearings of Tunisian/AFI terms
STT_DOMAIN_CORRECTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:Maghira|M'ghira|Meghira)\b", flags=re.I), "Mghira"),
    (re.compile(r"\b(?:Sfaks|Asfax|Karias\s+Fax|Sfaxs)\b", flags=re.I), "Sfax"),
    (re.compile(r"\b(?:Sbika|Sbekha)\b", flags=re.I), "Sbikha"),
    (re.compile(r"\b(?:Ben\s+Arouz|Ben\s+Arouse)\b", flags=re.I), "Ben Arous"),
    (re.compile(r"\bA\.\s*F\.\s*I\.?", flags=re.I), "AFI"),
    (re.compile(r"\bA\.\s*P\.\s*I\.\s*I\.?", flags=re.I), "APII"),
    (re.compile(r"\bA\.\s*P\.\s*I\.\s*A\.?", flags=re.I), "APIA"),
]


def clean_stt_domain_terms(raw_text: str) -> str:
    """Correct common Whisper mishearings of Tunisian industrial zone & AFI names."""
    cleaned = raw_text or ""
    for pat, repl in STT_DOMAIN_CORRECTIONS:
        cleaned = pat.sub(repl, cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()

_WHISPER_MODEL: Any = None
_WHISPER_LOCK = threading.Lock()


def _decode_audio_to_float32_16k(audio_bytes: bytes) -> np.ndarray:
    """Decode any audio container (mp3/webm/wav/ogg) purely in memory to 16 kHz mono float32 (BNF8)."""
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks: list[np.ndarray] = []
    with av.open(io.BytesIO(audio_bytes)) as container:
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                chunks.append(resampled.to_ndarray().reshape(-1))
        for resampled in resampler.resample(None):
            chunks.append(resampled.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm16 = np.concatenate(chunks)
    return pcm16.astype(np.float32) / 32768.0


def get_whisper_model() -> Any:
    """Thread-safe lazy singleton for faster-whisper WhisperModel."""
    global _WHISPER_MODEL
    if _WHISPER_MODEL is None:
        with _WHISPER_LOCK:
            if _WHISPER_MODEL is None:
                from faster_whisper import WhisperModel

                _WHISPER_MODEL = WhisperModel(
                    settings.whisper_model,
                    device=settings.whisper_device,
                    compute_type=settings.whisper_compute_type,
                )
    return _WHISPER_MODEL


def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "audio.mp3",
    lang_hint: Optional[str] = None,
) -> dict[str, Any]:
    """Transcribe uploaded audio purely in memory via local faster-whisper (BNF8: zero disk retention)."""
    if not audio_bytes:
        return {
            "ok": False,
            "text": "",
            "detected_lang": "fr",
            "latency_ms": 0.0,
            "provider": f"faster_whisper:{settings.whisper_model}",
            "error": "Empty audio payload",
        }

    t0 = time.perf_counter()
    try:
        audio_np = _decode_audio_to_float32_16k(audio_bytes)
        if audio_np.size == 0:
            return {
                "ok": False,
                "text": "",
                "detected_lang": lang_hint or "fr",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "provider": f"faster_whisper:{settings.whisper_model}",
                "error": "Aucun flux audio décodable",
            }

        model = get_whisper_model()
        whisper_lang: Optional[str] = None
        if lang_hint and lang_hint not in ("auto", ""):
            whisper_lang = "ar" if lang_hint in ("tn", "ar", "dz", "ly") else lang_hint

        try:
            segments, info = model.transcribe(
                audio_np,
                language=whisper_lang,
                beam_size=1,
                vad_filter=True,
                initial_prompt=AFI_DOMAIN_PROMPT,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        except Exception:
            # Graceful fallback if onnxruntime/Silero VAD is unavailable on the host Python build
            segments, info = model.transcribe(
                audio_np,
                language=whisper_lang,
                beam_size=1,
                vad_filter=False,
                initial_prompt=AFI_DOMAIN_PROMPT,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        raw_text = text
        cleaned_text = clean_stt_domain_terms(raw_text)
        refined = detect_language_and_script(cleaned_text) if cleaned_text else {"lang": getattr(info, "language", "fr") or "fr"}
        det_lang = refined["lang"]

        return {
            "ok": True,
            "text": cleaned_text,
            "raw_text": raw_text,
            "detected_lang": det_lang,
            "whisper_raw_lang": getattr(info, "language", ""),
            "latency_ms": latency_ms,
            "provider": f"faster_whisper:{settings.whisper_model}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "text": "",
            "detected_lang": lang_hint or "fr",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "provider": "faster_whisper_fallback",
            "error": f"STT temporairement indisponible : {exc}",
        }


def prepare_tts_text(text: str, lang: str = "fr", script: str = "latin") -> str:
    """Clean markdown/tags/URLs, expand units naturally, and convert Arabizi -> Arabic if needed."""
    cleaned = strip_interactive_tags(text)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"[\*_`#~|]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    norm_lang = (lang or "fr").lower().strip()

    if norm_lang in ("tn", "ar", "dz", "ly"):
        cleaned = re.sub(r"\bDT\s*/\s*m[²2](?=\s|$|[.,!?;:])", "دينار للمتر المربع", cleaned, flags=re.I)
        cleaned = re.sub(r"\bm[²2](?=\s|$|[.,!?;:])", "متر مربع", cleaned, flags=re.I)
        cleaned = re.sub(r"\bDT\b", "دينار تونسي", cleaned, flags=re.I)
        cleaned = re.sub(r"\bkm\b", "كيلومتر", cleaned, flags=re.I)
        if norm_lang == "tn" and script == "arabizi":
            cleaned = arabizi_to_arabic(cleaned)
    elif norm_lang == "en":
        cleaned = re.sub(r"\bDT\s*/\s*m[²2](?=\s|$|[.,!?;:])", "dinars per square meter", cleaned, flags=re.I)
        cleaned = re.sub(r"\bm[²2](?=\s|$|[.,!?;:])", "square meters", cleaned, flags=re.I)
        cleaned = re.sub(r"\bDT\b", "Tunisian dinars", cleaned, flags=re.I)
        cleaned = re.sub(r"\bkm\b", "kilometers", cleaned, flags=re.I)
    else:
        cleaned = re.sub(r"\bDT\s*/\s*m[²2](?=\s|$|[.,!?;:])", "dinars par mètre carré", cleaned, flags=re.I)
        cleaned = re.sub(r"\bm[²2](?=\s|$|[.,!?;:])", "mètres carrés", cleaned, flags=re.I)
        cleaned = re.sub(r"\bDT\b", "dinars tunisiens", cleaned, flags=re.I)
        cleaned = re.sub(r"\bkm\b", "kilomètres", cleaned, flags=re.I)

    return re.sub(r"\s+", " ", cleaned).strip()


async def synthesize_speech(
    text: str,
    lang: str = "fr",
    script: str = "latin",
) -> tuple[Optional[bytes], dict[str, Any]]:
    """Synthesize MP3 speech via edge-tts with natural unit expansion & Tunisian voice."""
    t0 = time.perf_counter()
    norm_lang = (lang or "fr").lower().strip()
    spoken_text = prepare_tts_text(text, lang=norm_lang, script=script)
    if not spoken_text:
        return None, {"ok": False, "error": "Texte vide pour la synthèse vocale."}

    voice = TTS_VOICES.get(norm_lang, TTS_VOICES["fr"])

    try:
        communicate = edge_tts.Communicate(text=spoken_text, voice=voice)
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            return None, {"ok": False, "voice": voice, "error": "Aucun flux audio généré par edge-tts."}
        return audio_bytes, {
            "ok": True,
            "voice": voice,
            "spoken_text": spoken_text,
            "bytes": len(audio_bytes),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "provider": "edge_tts",
        }
    except Exception as exc:
        return None, {
            "ok": False,
            "voice": voice,
            "provider": "edge_tts_fallback",
            "error": f"Synthèse vocale indisponible (mode texte maintenu) : {exc}",
        }
