"""Phase 3 (Hardened) — Local-First Voice Microservice (BF7, BF8, BF9, BNF3, BNF4, BNF8, BNF16).

- Sets HF_HUB_DISABLE_XET=1 at import time so HuggingFace downloads never hang on Windows.
- Thread-safe WhisperModel singleton (threading.Lock) reading WHISPER_MODEL from .env
  (default 'small', swappable to 'large-v3-turbo'), using vad_filter=True + AFI domain initial_prompt.
- Pure in-memory PyAV decoding (0 bytes written to disk for BNF8 privacy).
- Strict PII scrubbing before any text is sent to external edge-tts (BNF16).
- Fixed localized error codes/messages on corrupt audio or TTS failure — zero raw exceptions,
  Errno strings, or internal file paths exposed to callers.
"""

from __future__ import annotations

import io
import logging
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
from backend.services.derja import clean_stt_tunisian_terms
from backend.services.language import arabizi_to_arabic, detect_language_and_script, strip_interactive_tags
from backend.services.learning import anonymize_text

logger = logging.getLogger(__name__)

MAX_AUDIO_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB cap

AFI_DOMAIN_PROMPT = (
    "AFI, Dalila, Sfax, Mghira, Ben Arous, Bizerte, Sousse, Kairouan, Sbikha, Utique, Soliman, "
    "lot industriel, terrain, mètre carré, APII, APIA, TIA, hypothèque, mainlevée, enchères, "
    "نحب، حاجتي، قطعة أرض، منطقة صناعية، معصرة زيت، مقسم، السبيخة، المغيرة، صفاقس، "
    "قداش السوم، شهادة رهن، رفع اليد، مزاد علني"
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

_LOCALIZED_SPEECH_ERRORS: dict[str, dict[str, str]] = {
    "STT_EMPTY": {
        "fr": "Aucun audio reçu. Veuillez réessayer ou saisir votre question par écrit.",
        "en": "No audio received. Please try again or type your question.",
        "ar": "لم يتم استلام أي تسجيل صوتي. يرجى المحاولة مجدداً أو كتابة سؤالك.",
        "tn": "Ma wselch sout. 3awed jarreb walla ekteb sou2elek.",
    },
    "STT_TOO_LARGE": {
        "fr": "Le fichier audio est trop volumineux (max 15 Mo). Veuillez envoyer un extrait plus court ou écrire votre question.",
        "en": "Audio file is too large (max 15 MB). Please send a shorter clip or type your question.",
        "ar": "الملف الصوتي كبير جداً. يرجى إرسال تسجيل أقصر أو كتابة سؤالك.",
        "tn": "El fichier audio kbir barcha. Ab3ath tasjil a9sar walla ekteb sou2elek.",
    },
    "STT_DECODE_ERROR": {
        "fr": "Le fichier audio n'a pas pu être lu. Veuillez réessayer ou saisir votre question par écrit.",
        "en": "The audio clip could not be decoded. Please try again or type your question.",
        "ar": "تعذر قراءة الملف الصوتي. يرجى المحاولة مجدداً أو كتابة سؤالك.",
        "tn": "Ma najamnech na9raw el fichier audio. 3awed jarreb walla ekteb sou2elek.",
    },
    "STT_UNAVAILABLE": {
        "fr": "La reconnaissance vocale est temporairement indisponible. Vous pouvez saisir votre question par écrit.",
        "en": "Speech recognition is temporarily unavailable. You can type your question instead.",
        "ar": "التعرف الصوتي غير متاح مؤقتاً. يمكنك كتابة سؤالك مباشرة.",
        "tn": "El reconnaissance vocale mahich mawjouda tawa. Tnajjem tekteb sou2elek.",
    },
    "TTS_EMPTY": {
        "fr": "Texte vide pour la synthèse vocale.",
        "en": "Empty text for speech synthesis.",
        "ar": "النص فارغ للتحويل إلى صوت.",
        "tn": "El nass faregh.",
    },
    "TTS_UNAVAILABLE": {
        "fr": "La synthèse vocale est temporairement indisponible. Le mode texte reste actif.",
        "en": "Text-to-speech is temporarily unavailable. Text mode remains active.",
        "ar": "التحويل الصوتي غير متاح مؤقتاً. يمكنك قراءة الإجابة النصية.",
        "tn": "El sout mahouch mawjoud tawa, amma el ijeeba bel ktiba mawjouda.",
    },
}


def _safe_speech_error(code: str, lang: Optional[str]) -> str:
    norm = (lang or "fr").lower().strip()
    if norm not in ("fr", "en", "ar", "tn"):
        norm = "fr"
    return _LOCALIZED_SPEECH_ERRORS.get(code, _LOCALIZED_SPEECH_ERRORS["STT_UNAVAILABLE"]).get(norm, "")


def clean_stt_domain_terms(raw_text: str) -> str:
    """Correct common Whisper mishearings of Tunisian industrial zone & Derja AFI terms."""
    cleaned = clean_stt_tunisian_terms(raw_text or "")
    for pat, repl in STT_DOMAIN_CORRECTIONS:
        cleaned = pat.sub(repl, cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


_WHISPER_MODEL: Any = None
_WHISPER_MODEL_TN: Any = None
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


def get_whisper_model(lang_hint: Optional[str] = None) -> tuple[Any, str]:
    """Thread-safe lazy singleton for faster-whisper WhisperModel.

    Supports optional WHISPER_MODEL_TN (CTranslate2 Tunisian Whisper on CPU int8) when lang_hint == 'tn'
    and WHISPER_MODEL_TN is configured, with automatic fallback to WHISPER_MODEL=small.
    """
    global _WHISPER_MODEL, _WHISPER_MODEL_TN
    use_tn = (lang_hint or "").lower().strip() == "tn" and bool((settings.whisper_model_tn or "").strip())
    if use_tn:
        if _WHISPER_MODEL_TN is None:
            with _WHISPER_LOCK:
                if _WHISPER_MODEL_TN is None:
                    try:
                        from faster_whisper import WhisperModel

                        _WHISPER_MODEL_TN = WhisperModel(
                            settings.whisper_model_tn.strip(),
                            device=settings.whisper_device,
                            compute_type=settings.whisper_compute_type,
                        )
                    except Exception:
                        logger.warning("Failed to load WHISPER_MODEL_TN='%s'; falling back to '%s'", settings.whisper_model_tn, settings.whisper_model)
                        _WHISPER_MODEL_TN = False
        if _WHISPER_MODEL_TN not in (None, False):
            return _WHISPER_MODEL_TN, settings.whisper_model_tn.strip()

    if _WHISPER_MODEL is None:
        with _WHISPER_LOCK:
            if _WHISPER_MODEL is None:
                from faster_whisper import WhisperModel

                _WHISPER_MODEL = WhisperModel(
                    settings.whisper_model,
                    device=settings.whisper_device,
                    compute_type=settings.whisper_compute_type,
                )
    return _WHISPER_MODEL, settings.whisper_model


def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "audio.mp3",
    lang_hint: Optional[str] = None,
) -> dict[str, Any]:
    """Transcribe uploaded audio purely in memory via local faster-whisper (BNF8: zero disk retention)."""
    safe_lang = (lang_hint or "fr").lower().strip()
    if not audio_bytes:
        return {
            "ok": False,
            "text": "",
            "detected_lang": safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr",
            "latency_ms": 0.0,
            "provider": f"faster_whisper:{settings.whisper_model}",
            "error_code": "STT_EMPTY",
            "error": _safe_speech_error("STT_EMPTY", safe_lang),
        }

    if len(audio_bytes) > MAX_AUDIO_UPLOAD_BYTES:
        return {
            "ok": False,
            "text": "",
            "detected_lang": safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr",
            "latency_ms": 0.0,
            "provider": f"faster_whisper:{settings.whisper_model}",
            "error_code": "STT_TOO_LARGE",
            "error": _safe_speech_error("STT_TOO_LARGE", safe_lang),
        }

    t0 = time.perf_counter()
    try:
        try:
            audio_np = _decode_audio_to_float32_16k(audio_bytes)
        except Exception:
            logger.exception("STT audio decode failed for upload '%s'", filename)
            return {
                "ok": False,
                "text": "",
                "detected_lang": safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "provider": "faster_whisper_fallback",
                "error_code": "STT_DECODE_ERROR",
                "error": _safe_speech_error("STT_DECODE_ERROR", safe_lang),
            }

        if audio_np.size == 0:
            return {
                "ok": False,
                "text": "",
                "detected_lang": safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "provider": f"faster_whisper:{settings.whisper_model}",
                "error_code": "STT_DECODE_ERROR",
                "error": _safe_speech_error("STT_DECODE_ERROR", safe_lang),
            }

        model, active_model_name = get_whisper_model(lang_hint=lang_hint)
        whisper_lang: Optional[str] = None
        if lang_hint and lang_hint not in ("auto", ""):
            whisper_lang = "ar" if lang_hint in ("tn", "ar", "dz", "ly") else lang_hint

        try:
            segments, info = model.transcribe(
                audio_np,
                language=whisper_lang,
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
                initial_prompt=AFI_DOMAIN_PROMPT,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        except Exception:
            segments, info = model.transcribe(
                audio_np,
                language=whisper_lang,
                beam_size=1,
                vad_filter=False,
                condition_on_previous_text=False,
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
            "provider": f"faster_whisper:{active_model_name}",
        }
    except Exception:
        logger.exception("STT transcription failed unexpectedly")
        return {
            "ok": False,
            "text": "",
            "detected_lang": safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "provider": "faster_whisper_fallback",
            "error_code": "STT_UNAVAILABLE",
            "error": _safe_speech_error("STT_UNAVAILABLE", safe_lang),
        }


def prepare_tts_text(text: str, lang: str = "fr", script: str = "latin") -> str:
    """Clean markdown/tags/URLs, scrub ALL PII (BNF16), expand units naturally, and convert Arabizi -> Arabic."""
    cleaned = strip_interactive_tags(text)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"[\*_`#~|]+", " ", cleaned)
    # Enforce strict PII scrubbing BEFORE any text leaves the machine to external edge-tts!
    cleaned = anonymize_text(cleaned)
    cleaned = re.sub(r"\[(?:EMAIL|RNE|TEL|CIN|ID_OR_TEL|NOM)\]", " ", cleaned)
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
    """Synthesize MP3 speech via edge-tts with PII scrubbing, natural unit expansion & clean error handling."""
    t0 = time.perf_counter()
    norm_lang = (lang or "fr").lower().strip()
    spoken_text = prepare_tts_text(text, lang=norm_lang, script=script)
    if not spoken_text:
        return None, {
            "ok": False,
            "error_code": "TTS_EMPTY",
            "error": _safe_speech_error("TTS_EMPTY", norm_lang),
        }

    voice = TTS_VOICES.get(norm_lang, TTS_VOICES["fr"])

    try:
        communicate = edge_tts.Communicate(text=spoken_text, voice=voice)
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            return None, {
                "ok": False,
                "voice": voice,
                "provider": "edge_tts_fallback",
                "error_code": "TTS_UNAVAILABLE",
                "error": _safe_speech_error("TTS_UNAVAILABLE", norm_lang),
            }
        return audio_bytes, {
            "ok": True,
            "voice": voice,
            "spoken_text": spoken_text,
            "bytes": len(audio_bytes),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "provider": "edge_tts",
        }
    except Exception:
        logger.exception("TTS synthesis failed for voice '%s'", voice)
        return None, {
            "ok": False,
            "voice": voice,
            "provider": "edge_tts_fallback",
            "error_code": "TTS_UNAVAILABLE",
            "error": _safe_speech_error("TTS_UNAVAILABLE", norm_lang),
        }
