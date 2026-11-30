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

import asyncio
import difflib
import io
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
import uuid
from typing import Any, Optional

# Prevent HuggingFace Xet stalls on Windows
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import av
import edge_tts
import numpy as np

from backend.config import TTS_VOICES, settings
from backend.services.derja import clean_stt_tunisian_terms, is_protected_code
from backend.services.egress import prepare_and_verify_external_payload
from backend.services.language import arabizi_to_arabic, detect_language_and_script, strip_interactive_tags
from backend.services.phonetics import get_phonetic_index
from backend.services.runtime import remaining_request_seconds
from backend.services.language import TEXT_LANGUAGE_CODES

logger = logging.getLogger(__name__)

MAX_AUDIO_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB cap
MAX_MULTIPART_HEADER_BYTES = 64 * 1024     # 64 KB multipart header cap
MAX_MULTIPART_PARTS = 6                    # Max parts per multipart/form-data upload
MAX_DECODED_DURATION_SECONDS = 60.0        # 60 s decoded audio cap (prevents compressed audio bombs)
MAX_DECODED_SAMPLES = int(16000 * MAX_DECODED_DURATION_SECONDS)

# Concise language-pure AFI domain prompts (short <= 12 anchors to prevent prompt-echo hallucinations on noisy clips)
PROMPT_FR = "Dalila, AFI, Mghira, Sfax, Bizerte, Soliman, Enfidha, lots industriels, huilerie."
PROMPT_AR_TN = "عسلامة دليلة، نحب نشري أرض صناعية، المغيرة، صفاقس، سوسة، بنزرت، السبيخة، أريانة."
PROMPT_EN = "Dalila, AFI, Tunisia, industrial plot, square meters, Mghira, Sfax, Gabes, Bizerte."
# Backward-compatible alias for any external/test imports
AFI_DOMAIN_PROMPT = PROMPT_FR

_ALLOWED_STT_LANGS = tuple((TEXT_LANGUAGE_CODES - {'tn', 'dz', 'ly', 'zh-cn', 'zh-tw'}) | {'zh'})
_STT_PROMPTS_BY_LANG: dict[str, str] = {
    "fr": PROMPT_FR,
    "ar": PROMPT_AR_TN,
    "en": PROMPT_EN,
}
# Relaxed Silero VAD parameters so first/last Tunisian syllables & FR/TN code-switches are never clipped
_STT_VAD_PARAMETERS: dict[str, Any] = {
    "min_silence_duration_ms": 500,
    "speech_pad_ms": 300,
}


# Automatic detection only chooses among the languages Dalila serves; Whisper may never pick
# Urdu, Persian, Welsh, Spanish... for Tunisian speech.
_AUTO_DETECT_LANGS: tuple[str, ...] = ("fr", "ar", "en")
# Runner-up probability that triggers the bounded fr <-> ar second pass on code-switched speech.
_CODE_SWITCH_RUNNER_UP_P = 0.18

# Whisper's own hallucination guards, explicit; temperature fallback bounded so a bad clip cannot
# trigger six slow re-decodes on CPU.
_ANTI_HALLUCINATION_KW: dict[str, Any] = {
    "no_speech_threshold": 0.6,
    "compression_ratio_threshold": 2.4,
    "log_prob_threshold": -1.0,
    # Quality retries are explicitly budgeted below; avoid hidden decoder retries.
    "temperature": 0.0,
}

_SAMPLE_RATE = 16000
_FRAME = 320           # 20 ms analysis frames
_TRIM_PAD = 2400       # keep 150 ms around detected speech
_CONTEXT_PAD = 6400    # then add 400 ms of digital silence on each side
_MIN_VOICED_S = 0.20   # less voiced audio than this is not a question


def _restricted_probs(all_probs: Any) -> dict[str, float]:
    """Keep only fr/ar/en and renormalize, so margins are comparable."""
    probs = {str(code).lower().strip(): float(prob) for code, prob in (all_probs or [])}
    kept = {code: probs.get(code, 0.0) for code in _AUTO_DETECT_LANGS}
    total = sum(kept.values())
    return {code: round(p / total, 4) for code, p in kept.items()} if total > 0 else {}


def _condition_audio(audio_np: np.ndarray) -> tuple[Optional[np.ndarray], dict[str, Any]]:
    """In-RAM conditioning before Whisper: DC removal, silence trim (150 ms pad), gentle level normalization.

    Returns (None, info) for pure silence or noise-floor-only clips so they are rejected in a few
    milliseconds without ever reaching Whisper (no hallucinated text on silence).
    """
    t0 = time.perf_counter()
    if audio_np.size < _FRAME * 3:
        return None, {"reason": "too_short", "ms": 0.0}
    x = (audio_np - np.float32(np.mean(audio_np))).astype(np.float32)
    n = x.size // _FRAME
    rms = np.sqrt(np.mean(x[: n * _FRAME].reshape(n, _FRAME) ** 2, axis=1)) + 1e-9
    peak = float(np.max(np.abs(x)))
    floor = float(np.percentile(rms, 20))
    top = float(np.percentile(rms, 95))
    info: dict[str, Any] = {"peak": round(peak, 4), "noise_floor_rms": round(floor, 5), "speech_rms": round(top, 5)}
    if peak < 0.003 or top < 0.0015:
        return None, {**info, "reason": "silence", "ms": round((time.perf_counter() - t0) * 1000, 2)}
    if top / floor < 2.5:
        # Flat energy profile: steady noise/hum with no speech bursts.
        return None, {**info, "reason": "noise_floor", "ms": round((time.perf_counter() - t0) * 1000, 2)}
    threshold = max(floor * 2.0, top * 0.08, 0.0015)
    voiced = np.flatnonzero(rms > threshold)
    if voiced.size * _FRAME < _MIN_VOICED_S * _SAMPLE_RATE:
        return None, {**info, "reason": "no_speech_energy", "ms": round((time.perf_counter() - t0) * 1000, 2)}
    start = max(0, int(voiced[0]) * _FRAME - _TRIM_PAD)
    end = min(x.size, (int(voiced[-1]) + 1) * _FRAME + _TRIM_PAD)
    y = x[start:end]
    y_rms = float(np.sqrt(np.mean(y ** 2))) + 1e-9
    y_peak = float(np.max(np.abs(y))) + 1e-9
    # Lift quiet laptop mics towards speech level (max x8), never above a 0.95 peak; normal or loud
    # speech is left as is (only pulled back if it would clip).
    gain = min(max(0.08 / y_rms, 1.0), 0.95 / y_peak, 8.0)
    if abs(gain - 1.0) > 0.05:
        y = (y * gain).astype(np.float32)
    # Re-pad with clean digital silence: the noisy dead air is gone, but Whisper and the VAD keep the
    # context they need around first/last syllables (measured: '150 ms trim only' turned 'à Sfax' into 'asfax').
    context = np.zeros(_CONTEXT_PAD, dtype=np.float32)
    y = np.concatenate([context, y, context])
    info.update({"reason": None, "gain": round(gain, 2), "trimmed_s": round((x.size - y.size) / _SAMPLE_RATE, 2),
                 "ms": round((time.perf_counter() - t0) * 1000, 2)})
    return y, info


# Known Whisper "phantom" phrases learnt from subtitle data (never spoken by a visitor to Dalila).
_PHANTOM_RE = re.compile(
    r"(?:[^.!?]*amara\.org|sous[- ]?titr(?:es|age)\s+(?:r[ée]alis[ée]s?|par|fait)[^.!?]*|merci d['’]avoir regard[ée][^.!?]*|"
    r"abonnez[- ]vous[^.!?]*|n['’]oubliez pas de vous abonner[^.!?]*|amara\.org[^.!?]*|"
    r"thank(?:s| you) for watching[^.!?]*|please subscribe[^.!?]*|like and subscribe[^.!?]*|subtitles? by[^.!?]*|"
    r"اشترك(?:وا)?\s+في\s+القناة[^.!؟]*|لا\s+تنس(?:وا)?\s+الاشتراك[^.!؟]*|شكرا(?:ً)?\s+(?:على|لكم\s+على|ل)\s*المشاهدة[^.!؟]*|"
    r"ترجمة\s+نانسي\s+قنقر[^.!؟]*|سبحان\s+الله\s+وبحمده[^.!؟]*)[.!?؟]*",
    re.I,
)


def _strip_hallucinations(text: str) -> tuple[str, list[str]]:
    """Remove phantom subtitle phrases and repeated n-gram loops ('lots lots lots ...')."""
    removed: list[str] = []
    cleaned = text or ""
    for m in _PHANTOM_RE.finditer(cleaned):
        removed.append(m.group(0).strip())
    cleaned = _PHANTOM_RE.sub(" ", cleaned)
    tokens = cleaned.split()
    out: list[str] = []
    i = 0
    while i < len(tokens):
        collapsed = False
        for size in (4, 3, 2, 1):
            gram = tokens[i:i + size]
            if len(gram) < size:
                continue
            reps = 1
            while tokens[i + reps * size:i + (reps + 1) * size] == gram:
                reps += 1
            if reps >= 3:
                out.extend(gram)
                removed.append(f"loop x{reps}: {' '.join(gram)}")
                i += reps * size
                collapsed = True
                break
        if not collapsed:
            out.append(tokens[i])
            i += 1
    return re.sub(r"\s+", " ", " ".join(out)).strip(" ,;"), removed


# Cyrillic, Hebrew, Devanagari, Japanese, CJK, Hangul, Thai — plus Urdu-only letters inside the Arabic block
# (ٹ ڈ ڑ ں ہ ھ ے ۓ), seen in production as 'اللہ او ڈالیلہ' for a Tunisian voice turn.
_FOREIGN_SCRIPT_RE = re.compile(r"[Ѐ-ӿ֐-׿ऀ-ॿ぀-ヿ一-鿿가-힯฀-๿ٹڈڑںہھےۓ]")


def _looks_garbled(text: str, lang: str) -> bool:
    """Signs of a decode in the wrong language: foreign scripts, wrong script for the decode language, or loops."""
    if not text.strip():
        return True
    if _FOREIGN_SCRIPT_RE.search(text):
        return True
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True
    arabic_share = sum(1 for c in letters if "؀" <= c <= "ۿ") / len(letters)
    if lang == "ar" and arabic_share < 0.35:
        return True
    if lang in ("fr", "en") and arabic_share > 0.5:
        return True
    return bool(_strip_hallucinations(text)[1])


def _detect_locked_language(model: Any, audio_np: np.ndarray) -> tuple[str, float, dict[str, float]]:
    """Stage 1 fast language probe with NO initial_prompt, strictly restricted to ('fr', 'ar', 'en')."""
    try:
        if hasattr(model, "detect_language"):
            det_lang, det_prob, all_probs = model.detect_language(audio_np)
            probs_map = _restricted_probs(all_probs)
            if probs_map:
                best_lang, best_prob = max(probs_map.items(), key=lambda kv: kv[1])
                return best_lang, float(dict(all_probs or []).get(best_lang, 0.0)), probs_map
            norm_det = str(det_lang or "").lower().strip()
            if norm_det in _AUTO_DETECT_LANGS:
                p = float(det_prob or 0.0)
                return norm_det, p, {norm_det: p}
    except Exception:
        logger.debug("model.detect_language() unavailable or failed; falling back to unprompted probe", exc_info=True)

    # Fallback Stage 1 probe: first 8 seconds with NO initial_prompt
    try:
        probe_audio = audio_np[: 16000 * 8]
        _, probe_info = model.transcribe(
            probe_audio,
            language=None,
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        probs_map = _restricted_probs(getattr(probe_info, "all_language_probs", None))
        if probs_map:
            best_lang, best_prob = max(probs_map.items(), key=lambda kv: kv[1])
            absolute = dict(getattr(probe_info, "all_language_probs", None) or []).get(best_lang, 0.0)
            return best_lang, float(absolute), probs_map
        raw_lang = str(getattr(probe_info, "language", "") or "").lower().strip()
        if raw_lang in _AUTO_DETECT_LANGS:
            p = float(getattr(probe_info, "language_probability", 0.0) or 0.0)
            return raw_lang, p, {raw_lang: p}
    except Exception:
        logger.debug("Unprompted language probe failed; defaulting to 'fr'", exc_info=True)
    return "fr", 0.0, {"fr": 0.0}


class AudioTooLongError(ValueError):
    """Raised during streaming PyAV decode when decoded samples exceed MAX_DECODED_SAMPLES."""


class SpeechPlanStore:
    """Server-side TTL-bounded store binding verified spoken plans to (reply_id, session_id)."""

    def __init__(self, ttl_seconds: float = 1800.0, max_items: int = 500) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, dict[str, Any]] = {}
        self._ttl = ttl_seconds
        self._max_items = max_items

    def _evict_locked(self, now: float) -> None:
        expired = [k for k, v in self._items.items() if v["expires_at"] < now]
        for k in expired:
            self._items.pop(k, None)
        if len(self._items) > self._max_items:
            by_age = sorted(self._items.items(), key=lambda kv: kv[1]["created_at"])
            for k, _ in by_age[: len(self._items) - self._max_items]:
                self._items.pop(k, None)

    def register(self, reply_id: str, session_id: str, spoken_plan: str, lang: str, script: str) -> None:
        now = time.time()
        with self._lock:
            self._evict_locked(now)
            self._items[reply_id] = {
                "reply_id": reply_id,
                "session_id": session_id,
                "spoken_plan": spoken_plan,
                "lang": lang,
                "script": script,
                "created_at": now,
                "expires_at": now + self._ttl,
            }

    def get(self, reply_id: str, session_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Fail-closed lookup: requires non-empty session_id matching the plan owner."""
        if not reply_id or not session_id or not str(session_id).strip():
            return None
        now = time.time()
        with self._lock:
            self._evict_locked(now)
            item = self._items.get(reply_id)
            if item is None:
                return None
            if item["session_id"] != str(session_id).strip():
                return None
            return dict(item)


_SPEECH_PLAN_STORE = SpeechPlanStore()


def get_speech_plan_store() -> SpeechPlanStore:
    return _SPEECH_PLAN_STORE


class RecognitionStore:
    """Short-lived opaque receipts preserve the server's actual review decision."""
    def __init__(self, ttl=300.0, max_items=500):
        self._lock = threading.Lock()
        self._items = {}
        self.ttl = ttl
        self.max_items = max_items

    def register(self, text, uncertainty):
        import hashlib
        now = time.monotonic()
        rid = 'asr_' + uuid.uuid4().hex
        with self._lock:
            self._items = {k:v for k,v in self._items.items() if v['expires_at'] > now}
            while len(self._items) >= self.max_items:
                self._items.pop(next(iter(self._items)))
            self._items[rid] = {'text_hash': hashlib.sha256(text.encode()).hexdigest(), 'needs_confirmation': bool(uncertainty.get('needs_confirmation')), 'expires_at': now + self.ttl}
        return rid

    def get(self, rid):
        with self._lock:
            result = self._items.get(rid)
            if result and result['expires_at'] > time.monotonic():
                return dict(result)
            self._items.pop(rid, None)
            return None


_RECOGNITIONS = RecognitionStore()

def get_recognition_store():
    return _RECOGNITIONS

# Post-STT cleanup for frequent Whisper mishearings of Tunisian/AFI terms & TN+FR code-switched loanwords
STT_DOMAIN_CORRECTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:Maghira|M'ghira|Meghira)\b", flags=re.I), "Mghira"),
    (re.compile(r"\b(?:Sfaks|Asfax|Karias\s+Fax|Sfaxs)\b", flags=re.I), "Sfax"),
    (re.compile(r"\b(?:Sbika|Sbekha)\b", flags=re.I), "Sbikha"),
    (re.compile(r"\b(?:Ben\s+Arouz|Ben\s+Arouse)\b", flags=re.I), "Ben Arous"),
    (re.compile(r"\bA\.\s*F\.\s*I\.?", flags=re.I), "AFI"),
    (re.compile(r"\bA\.\s*P\.\s*I\.\s*I\.?", flags=re.I), "APII"),
    (re.compile(r"\bA\.\s*P\.\s*I\.\s*A\.?", flags=re.I), "APIA"),
    (re.compile(r"(\d+\s+)m[eè]tres?\s+carr[eé](?!s)\b", flags=re.I), r"\1mètres carrés"),
    # Tunisian Arabic & code-switched FR loanword phonetic cleanups
    (re.compile(r"(نحب\s+)نشر(\s+(?:أرض|ارض|قطعة|مقسم))"), r"\1نشري\2"),
    (re.compile(r"((?:ألفين|الفين|ألف|الف|مية|مئة|خمسة\s+آلاف|\d+)\s+)مثل(?=\s|[.،؟!?]|$)"), r"\1متر"),
    (re.compile(r"ميطين"), "ميتين"),
    (re.compile(r"مليونة(?=\s|[.،؟!?]|$)"), "مليون"),
    (re.compile(r"(?:بروجي|بروجيه)"), "projet"),
    (re.compile(r"(?:تاكس\s*تيلف[،,]?\s*|تاكستيل|تيكستيل|تكستيل)"), "textile "),
    (re.compile(r"(?:بجت|بودجي|بدجي)"), "budget"),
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
    "STT_TOO_LONG": {
        "fr": "L'enregistrement dépasse la durée maximale autorisée (60 secondes). Veuillez envoyer un extrait plus court.",
        "en": "The audio clip exceeds the maximum allowed duration (60 seconds). Please send a shorter clip.",
        "ar": "يتجاوز التسجيل الصوتي المدة القصوى المسموح بها (60 ثانية). يرجى إرسال مقطع أقصر.",
        "tn": "Et-tasjil twil barcha (max 60 secondes). Ab3ath tasjil a9sar.",
    },
    "STT_NO_SPEECH": {
        "fr": "Aucune parole exploitable n'a été détectée. Veuillez réessayer ou saisir votre question par écrit.",
        "en": "No intelligible speech was detected. Please try again or type your question.",
        "ar": "لم يتم التقاط كلام واضح. يرجى إعادة المحاولة أو كتابة سؤالك.",
        "tn": "Ma tsam3ech klem wadha7. 3awed jarreb walla ekteb sou2elek.",
    },
    "STT_INVALID_MULTIPART": {
        "fr": "Le format d'envoi audio est invalide. Veuillez réessayer.",
        "en": "The uploaded audio request is malformed. Please try again.",
        "ar": "صيغة إرسال الملف الصوتي غير صالحة. يرجى إعادة المحاولة.",
        "tn": "Format el audio mouch s7i7. 3awed jarreb.",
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


def _normalize_audio_level(audio_np: np.ndarray) -> np.ndarray:
    """Gentle in-memory AGC for quiet microphones (skips pure silence & low-level noise)."""
    if audio_np.size == 0:
        return audio_np
    peak = float(np.max(np.abs(audio_np)))
    rms = float(np.sqrt(np.mean(audio_np ** 2)))
    # Skip silence or flat low-level background noise (low crest factor / very low peak)
    if peak < 0.02 or rms < 0.003:
        return audio_np
    crest = peak / (rms + 1e-9)
    if crest < 2.2:
        # Flat noise-only signal — do not amplify!
        return audio_np
    if rms < 0.065:
        gain = min(0.085 / (rms + 1e-9), 0.92 / (peak + 1e-9), 4.0)
        return np.clip(audio_np * gain, -1.0, 1.0).astype(np.float32)
    return audio_np


def _is_prompt_echo(text: str, prompt: Optional[str]) -> bool:
    """Detect Whisper prompt-echo hallucinations (e.g. repeating 4+ consecutive prompt tokens)."""
    if not text or not prompt:
        return False
    t_tokens = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF]+", text.lower())
    p_tokens = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ\u0600-\u06FF]+", prompt.lower()))
    if len(t_tokens) < 4:
        return False
    overlap = sum(1 for tok in t_tokens if tok in p_tokens)
    return (overlap / len(t_tokens)) >= 0.72 and len(t_tokens) >= 5


def _decode_audio_to_float32_16k(
    audio_bytes: bytes,
    *,
    max_samples: int = MAX_DECODED_SAMPLES,
) -> np.ndarray:
    """Decode any audio container (mp3/webm/wav/ogg) purely in memory to 16 kHz mono float32 (BNF8).
    Enforces max_samples mid-stream so compressed audio bombs cannot exhaust RAM.
    """
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks: list[np.ndarray] = []
    total_samples = 0
    with av.open(io.BytesIO(audio_bytes)) as container:
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                arr = resampled.to_ndarray().reshape(-1)
                total_samples += int(arr.size)
                if total_samples > max_samples:
                    raise AudioTooLongError(
                        f"Decoded audio exceeds max duration ({max_samples / 16000.0:.1f}s)."
                    )
                chunks.append(arr)
        for resampled in resampler.resample(None):
            arr = resampled.to_ndarray().reshape(-1)
            total_samples += int(arr.size)
            if total_samples > max_samples:
                raise AudioTooLongError(
                    f"Decoded audio exceeds max duration ({max_samples / 16000.0:.1f}s)."
                )
            chunks.append(arr)
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm16 = np.concatenate(chunks)
    return pcm16.astype(np.float32) / 32768.0


def _is_vad_dependency_error(exc: Exception) -> bool:
    """Diagnose whether an exception specifically originated from VAD / ONNX / silero dependency failure."""
    if isinstance(exc, (MemoryError, ValueError, TypeError, OSError)):
        # Do NOT misclassify OOM or corrupt input as a VAD dependency failure unless explicitly silero/onnx
        msg = str(exc).lower()
        return any(k in msg for k in ("silero", "onnxruntime", "vad_filter"))
    mod = (getattr(type(exc), "__module__", "") or "").lower()
    msg = str(exc).lower()
    return any(k in mod or k in msg for k in ("onnx", "silero", "vad"))


def _assess_asr_uncertainty(
    raw_text: str,
    cleaned_text: str,
    seg_list: list[Any],
    decoded_duration_s: float,
) -> dict[str, Any]:
    """Surface uncertainty around low ASR confidence, numbers, negation, and STT entity rewrites."""
    logprobs = [float(getattr(s, "avg_logprob", 0.0)) for s in seg_list if getattr(s, "avg_logprob", None) is not None]
    no_speech_probs = [float(getattr(s, "no_speech_prob", 0.0)) for s in seg_list if getattr(s, "no_speech_prob", None) is not None]
    avg_logprob = round(sum(logprobs) / len(logprobs), 3) if logprobs else None
    max_no_speech = round(max(no_speech_probs), 3) if no_speech_probs else None

    flags: list[str] = []
    if avg_logprob is not None and avg_logprob < -0.75:
        flags.append("low_asr_confidence")
    if max_no_speech is not None and max_no_speech > 0.65:
        flags.append("high_no_speech_prob")
    if re.search(r"\d|[٠-٩]", cleaned_text):
        flags.append("contains_numbers")
    if re.search(r"(?:\b(?:iso\s*\d+|b2b|b2c|3d|2d|a1|gp1|rn1|apii|apia)\b)", cleaned_text, flags=re.I):
        flags.append("contains_technical_codes")
    if re.search(r"(?:\b(?:budget|melyoun|malyoun|million|milliard|dinar|dinars|millimes?)\b|مليون|مليار|دينار|مليم|ألفين|ميتين)", cleaned_text, flags=re.I):
        flags.append("contains_budget_or_currency")
    if re.search(r"[\u0600-\u06FF]", cleaned_text) and re.search(r"[A-Za-z]{2,}", cleaned_text):
        flags.append("mixed_language_audio")
    if re.search(r"(?:\b(?:ma|pas|non|sans|not|no|moch|mouch|man7ebch|mafamech)\b|(?:ما|موش|مش|ليس|لا\s))", cleaned_text, flags=re.I):
        flags.append("contains_negation")
    if raw_text.strip() and cleaned_text.strip() and raw_text.strip() != cleaned_text.strip():
        flags.append("stt_entity_rewritten")

    uncertain_words = [getattr(w, 'word', '').strip() for s in seg_list for w in (getattr(s, 'words', None) or []) if getattr(w, 'probability', None) is not None and w.probability < .25]
    if uncertain_words:
        flags.append('uncertain_words')
    review_flags = {'low_asr_confidence', 'high_no_speech_prob', 'stt_entity_rewritten', 'uncertain_words',
                    'contains_technical_codes', 'contains_budget_or_currency', 'contains_negation'}
    return {
        "needs_confirmation": bool(review_flags.intersection(flags)),
        "high_risk_flags": flags,
        "uncertain_words": uncertain_words[:12],
        "confidence_kind": 'uncalibrated_model_diagnostics',
        "avg_logprob": avg_logprob,
        "max_no_speech_prob": max_no_speech,
        "decoded_duration_s": round(decoded_duration_s, 2),
    }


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
                    cpu_threads=min(8, os.cpu_count() or 4),
                )
    return _WHISPER_MODEL, settings.whisper_model


_ASR_WARMED = False


def is_asr_warmed() -> bool:
    return _ASR_WARMED


def warmup_whisper_model() -> bool:
    """Preload faster-whisper & warm up CTranslate2 + Silero VAD before serving traffic (Stage 3 #8)."""
    global _ASR_WARMED
    if _ASR_WARMED:
        return True
    try:
        get_phonetic_index().preload()  # afi.db domain index, read-only, built once
        _condition_audio(np.zeros(_SAMPLE_RATE, dtype=np.float32))  # warm numpy paths (silence gate < 5 ms)
    except Exception:
        logger.warning("Phonetic index preload failed; it will load on first transcript.", exc_info=True)
    try:
        model, _ = get_whisper_model()
        tiny_silence = np.zeros(4000, dtype=np.float32)  # 0.25 s at 16 kHz
        segs, _ = model.transcribe(
            tiny_silence,
            language="fr",
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        list(segs)
        _ASR_WARMED = True
        logger.info("Whisper ASR model '%s' preloaded and warmed up.", settings.whisper_model)
        return True
    except Exception:
        logger.warning("Whisper ASR warmup skipped/failed; model will lazy-load on first request.", exc_info=True)
        return False


def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "audio.mp3",
    lang_hint: Optional[str] = None,
) -> dict[str, Any]:
    """Transcribe uploaded audio purely in memory via local faster-whisper (BNF8: zero disk retention)."""
    global _ASR_WARMED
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
        except AudioTooLongError:
            return {
                "ok": False,
                "text": "",
                "detected_lang": safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "provider": f"faster_whisper:{settings.whisper_model}",
                "error_code": "STT_TOO_LONG",
                "error": _safe_speech_error("STT_TOO_LONG", safe_lang),
            }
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

        decoded_duration_s = float(audio_np.size) / 16000.0
        conditioned, conditioning = _condition_audio(audio_np)
        if conditioned is None:
            # Silence / steady noise: answer in a few ms, never ask Whisper to invent words.
            det_err_lang = safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr"
            return {
                "ok": False,
                "text": "",
                "raw_text": "",
                "detected_lang": det_err_lang,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "provider": f"faster_whisper:{settings.whisper_model}",
                "audio_conditioning": conditioning,
                "error_code": "STT_NO_SPEECH",
                "error": _safe_speech_error("STT_NO_SPEECH", safe_lang),
            }
        audio_np = conditioned
        model, active_model_name = get_whisper_model(lang_hint=lang_hint)

        # Stage 1: Determine locked language strictly in ('fr', 'ar', 'en') on first 6s with NO prompt contamination
        norm_hint = (lang_hint or "").lower().strip()
        is_auto_lang = (not norm_hint or norm_hint == "auto")
        probs_map: dict[str, float] = {}
        _lang_prob = 1.0
        if is_auto_lang:
            whisper_lang, _lang_prob, probs_map = _detect_locked_language(model, audio_np[: 16000 * 6])
            if whisper_lang == 'ar' and (settings.whisper_model_tn or '').strip():
                model, active_model_name = get_whisper_model(lang_hint='tn')
        elif norm_hint in ("tn", "ar", "dz", "ly"):
            whisper_lang = "ar"
        elif norm_hint in _ALLOWED_STT_LANGS:
            whisper_lang = norm_hint
        else:
            whisper_lang = "fr"

        decode_passes = 0
        def _run_whisper_pass(target_lang: str, *, use_prompt: bool = True) -> tuple[list[Any], Any, bool]:
            nonlocal decode_passes
            if decode_passes >= 2 or remaining_request_seconds(1.0) <= 0:
                raise TimeoutError('ASR decode budget exhausted')
            decode_passes += 1
            prompt = _STT_PROMPTS_BY_LANG.get(target_lang, PROMPT_FR) if use_prompt else None
            try:
                segs, inf = model.transcribe(
                    audio_np,
                    language=target_lang,
                    beam_size=max(1, min(5, settings.whisper_beam_size)),
                    best_of=1,
                    word_timestamps=settings.whisper_word_timestamps,
                    vad_filter=True,
                    vad_parameters=_STT_VAD_PARAMETERS,
                    condition_on_previous_text=False,
                    initial_prompt=prompt,
                    **_ANTI_HALLUCINATION_KW,
                )
                return list(segs), inf, False
            except Exception as vad_exc:
                if not _is_vad_dependency_error(vad_exc):
                    raise
                logger.warning("VAD dependency error diagnosed (%s); running bounded vad_filter=False fallback", type(vad_exc).__name__)
                segs, inf = model.transcribe(
                    audio_np,
                    language=target_lang,
                    beam_size=max(1, min(5, settings.whisper_beam_size)),
                    best_of=1,
                    word_timestamps=settings.whisper_word_timestamps,
                    vad_filter=False,
                    condition_on_previous_text=False,
                    initial_prompt=prompt,
                    **_ANTI_HALLUCINATION_KW,
                )
                return list(segs), inf, True

        def _mean_logprob(segs: list[Any]) -> float:
            vals = [float(getattr(s, "avg_logprob", -9.9)) for s in segs if getattr(s, "avg_logprob", None) is not None]
            return (sum(vals) / len(vals)) if vals else -9.9

        def _max_no_speech(segs: list[Any]) -> float:
            vals = [float(getattr(s, "no_speech_prob", 0.0)) for s in segs if getattr(s, "no_speech_prob", None) is not None]
            return max(vals) if vals else 0.0

        # Stage 2: Transcribe with locked language, relaxed VAD, and concise single-language prompt
        first_decode_start = time.perf_counter()
        seg_list, info, degraded_vad_fallback = _run_whisper_pass(whisper_lang, use_prompt=True)
        _ASR_WARMED = True
        first_decode_seconds = time.perf_counter() - first_decode_start
        pass1_text = " ".join(seg.text.strip() for seg in seg_list if getattr(seg, "text", "").strip()).strip()
        pass1_lp = _mean_logprob(seg_list)
        pass1_nsp = _max_no_speech(seg_list)
        pass1_echo = _is_prompt_echo(pass1_text, _STT_PROMPTS_BY_LANG.get(whisper_lang))
        alternatives = [{'text': pass1_text, 'language': whisper_lang}]

        def can_retry():
            retry_budget = min(settings.whisper_retry_budget_seconds, 3.8)
            available = min(retry_budget - (time.perf_counter()-t0), remaining_request_seconds(retry_budget))
            return decode_passes < 2 and available > first_decode_seconds * 1.15 + .1

        # Anti-echo retry: if Whisper echoed our initial_prompt, immediately re-decode with initial_prompt=None
        if pass1_echo and (pass1_lp < -.75 or pass1_nsp > .65) and can_retry():
            seg_list, info, degraded_vad_fallback = _run_whisper_pass(whisper_lang, use_prompt=False)
            pass1_text = " ".join(seg.text.strip() for seg in seg_list if getattr(seg, "text", "").strip()).strip()
            pass1_lp = _mean_logprob(seg_list)
            pass1_nsp = _max_no_speech(seg_list)
            pass1_echo = False
            alternatives.append({'text': pass1_text, 'language': whisper_lang})

        # At most one quality-triggered retry; native decode itself is not preemptible.
        second_pass_reason: Optional[str] = None
        if settings.whisper_second_pass and is_auto_lang and can_retry():
            runner_up: Optional[str] = None
            pass1_garbled = _looks_garbled(pass1_text, whisper_lang)
            low_quality = pass1_lp < -0.75 or pass1_nsp > 0.65 or pass1_garbled
            if whisper_lang == "fr" and (probs_map.get("ar", 0.0) >= _CODE_SWITCH_RUNNER_UP_P or low_quality):
                runner_up = "ar"
            elif whisper_lang == "ar" and (probs_map.get("fr", 0.0) >= _CODE_SWITCH_RUNNER_UP_P or low_quality):
                runner_up = "fr"
            elif whisper_lang == "en" and (low_quality or pass1_echo) and probs_map.get("ar", 0.0) >= 0.10:
                runner_up = "ar"
            if runner_up:
                second_pass_reason = "garbled" if pass1_garbled else ("low_confidence" if low_quality else "close_language_margin")
                try:
                    alt_segs, alt_info, alt_degraded = _run_whisper_pass(runner_up, use_prompt=True)
                    alt_txt = " ".join(s.text.strip() for s in alt_segs if getattr(s, "text", "").strip()).strip()
                    alternatives.append({'text': alt_txt, 'language': runner_up})
                    # Compare confidence, penalising decodes that look like the wrong language.
                    alt_score = _mean_logprob(alt_segs) - (1.0 if _looks_garbled(alt_txt, runner_up) else 0.0)
                    pass1_score = pass1_lp - (1.0 if pass1_garbled else 0.0)
                    if alt_segs and alt_score > pass1_score:
                        seg_list, info, degraded_vad_fallback = alt_segs, alt_info, alt_degraded
                        whisper_lang = runner_up
                except Exception:
                    logger.debug("Dual-pass runner-up '%s' decode failed; keeping primary pass", runner_up, exc_info=True)

        text = " ".join(seg.text.strip() for seg in seg_list if getattr(seg, "text", "").strip()).strip()
        text, hallucinations_removed = _strip_hallucinations(text)
        if _FOREIGN_SCRIPT_RE.search(text):
            # A decode in a script Dalila never serves (Hebrew, Cyrillic, CJK...) is noise, not speech.
            hallucinations_removed.append("foreign_script_decode")
            text = ""
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        raw_text = text
        cleaned_text = clean_stt_domain_terms(raw_text)
        phonetic_res = get_phonetic_index().recover_transcript(cleaned_text)
        cleaned_text = phonetic_res["text"]

        # Empty / no-speech results are NEVER ok=True!
        if not cleaned_text:
            det_err_lang = safe_lang if safe_lang in ("fr", "en", "ar", "tn") else "fr"
            det_err_script = "arabic" if det_err_lang == "ar" else ("arabizi" if det_err_lang == "tn" else "latin")
            return {
                "ok": False,
                "text": "",
                "raw_text": "",
                "detected_lang": det_err_lang,
                "script": det_err_script,
                "rtl": det_err_script == "arabic",
                "whisper_raw_lang": getattr(info, "language", ""),
                "latency_ms": latency_ms,
                "provider": f"faster_whisper:{active_model_name}",
                "degraded_vad_fallback": degraded_vad_fallback,
                "error_code": "STT_NO_SPEECH",
                "error": _safe_speech_error("STT_NO_SPEECH", safe_lang),
            }

        refined = detect_language_and_script(cleaned_text)
        det_lang = refined["lang"]
        if is_auto_lang and det_lang not in ('fr', 'en', 'ar', 'tn'):
            det_lang = whisper_lang
        det_script = refined.get("script", "latin")
        det_rtl = bool(refined.get("rtl", det_script == "arabic"))
        uncertainty = _assess_asr_uncertainty(raw_text, cleaned_text, seg_list, decoded_duration_s)
        if is_auto_lang:
            uncertainty['language_confidence'] = round(_lang_prob, 4)
            if _lang_prob < 0.35:
                uncertainty['needs_confirmation'] = True
                uncertainty['high_risk_flags'].append('low_language_confidence')
        distinct = {re.sub(r'\s+', ' ', item['text']).strip(' .،!?؟').casefold() for item in alternatives if item['text']}
        if len(distinct) > 1:
            uncertainty['needs_confirmation'] = True
            uncertainty['high_risk_flags'].append('decoding_disagreement')
            uncertainty['alternatives'] = alternatives
        if phonetic_res.get("suggestions"):
            uncertainty["needs_confirmation"] = True
            uncertainty["suggested_correction"] = phonetic_res["suggestions"][0]
            if "phonetic_ambiguous_entity" not in uncertainty["high_risk_flags"]:
                uncertainty["high_risk_flags"].append("phonetic_ambiguous_entity")
        if phonetic_res.get("applied_recoveries"):
            uncertainty["phonetic_recoveries"] = phonetic_res["applied_recoveries"]
        if hallucinations_removed:
            uncertainty["hallucinations_removed"] = hallucinations_removed
        uncertainty["language_probs"] = probs_map
        if second_pass_reason:
            uncertainty["second_pass_reason"] = second_pass_reason
        uncertainty["audio_conditioning"] = conditioning

        recognition_id = get_recognition_store().register(cleaned_text, uncertainty)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        return {
            "ok": True,
            "recognition_id": recognition_id,
            "decode_passes": decode_passes,
            "text": cleaned_text,
            "raw_text": raw_text,
            "detected_lang": det_lang,
            "script": det_script,
            "rtl": det_rtl,
            "whisper_raw_lang": getattr(info, "language", ""),
            "latency_ms": latency_ms,
            "provider": f"faster_whisper:{active_model_name}",
            "degraded_vad_fallback": degraded_vad_fallback,
            "uncertainty": uncertainty,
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

# =====================================================================
# Text-to-speech: crystal-clear spoken text, streaming, in-memory audio cache
# =====================================================================
_LIST_BULLET_RE = re.compile(r"^\s*(?:[-*•▪◦]|\d{1,2}[.)])\s+", re.M)
_SENTENCE_END = ".!?؟:;؛،,"
# Acronyms that must stay letter-perfect (never title-cased, never transliterated).
_SPOKEN_ACRONYMS = {
    "AFI", "APII", "APIA", "TIA", "ANPE", "ISO", "B2B", "B2C", "CIN", "RNE", "TVA", "PDF", "SARL", "GPS",
    "STEG", "SONEDE", "ONAS", "CNSS", "FIPA", "API", "ZDR", "EIE", "BNA", "BTS",
}
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
_NUM_WORDS = {
    "fr": ["", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix"],
    "en": ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"],
    "ar": ["", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة"],
}
_SPOKEN_LINKS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (re.compile(r"(?:https?://)?(?:www\.)?tia\.gov\.tn\S*", re.I), {
        "fr": "sur le portail officiel de la TIA", "en": "on the official TIA portal",
        "ar": "على البوابة الرسمية للهيئة التونسية للاستثمار", "tn-ar": "في البوابة الرسمية متاع الهيئة التونسية للاستثمار"}),
    (re.compile(r"(?:https?://)?(?:www\.)?afi\.nat\.tn\S*", re.I), {
        "fr": "sur le site officiel de l'AFI", "en": "on the official AFI website",
        "ar": "على الموقع الرسمي للوكالة العقارية الصناعية", "tn-ar": "في السيت الرسمي متاع الوكالة العقارية الصناعية"}),
    (re.compile(r"(?:https?://)?(?:www\.)?tunisieindustrie\.nat\.tn\S*", re.I), {
        "fr": "sur le site officiel de l'APII", "en": "on the official APII website",
        "ar": "على الموقع الرسمي لوكالة النهوض بالصناعة والتجديد", "tn-ar": "في السيت الرسمي متاع وكالة النهوض بالصناعة"}),
    (re.compile(r"(?:https?://)?(?:www\.)?apia\.com\.tn\S*", re.I), {
        "fr": "sur le site officiel de l'APIA", "en": "on the official APIA website",
        "ar": "على الموقع الرسمي لوكالة النهوض بالاستثمارات الفلاحية", "tn-ar": "في السيت الرسمي متاع وكالة النهوض بالاستثمارات الفلاحية"}),
    (re.compile(r"/data/cahier_charges/\S+", re.I), {
        "fr": "dans le cahier des charges", "en": "in the zone specifications",
        "ar": "في كراس الشروط", "tn-ar": "في كراس الشروط"}),
    (re.compile(r"(?:https?://|www\.)\S+", re.I), {
        "fr": "sur le lien affiché à l'écran", "en": "through the link shown on screen",
        "ar": "عبر الرابط الظاهر على الشاشة", "tn-ar": "في الرابط اللي ظاهر على الشاشة"}),
]
_LONG_REPLY_CHARS = 650
_LONG_REPLY_CLOSING = {
    "fr": "Le détail complet est affiché à l'écran.", "en": "The full details are shown on screen.",
    "ar": "التفاصيل الكاملة معروضة على الشاشة.", "tn-ar": "التفاصيل الكل ظاهرة على الشاشة.",
}
_ZONE_AR_PATTERN: Optional[tuple[re.Pattern[str], dict[str, str]]] = None


def _spoken_loc(lang: str, script: str) -> str:
    if lang == "tn":
        return "tn-ar"  # ar-TN-ReemNeural always receives Arabic script (Arabizi is converted)
    if lang in ("ar", "dz", "ly"):
        return "ar"
    return lang if lang in ("fr", "en") else ""


def _zone_ar_pattern() -> Optional[tuple[re.Pattern[str], dict[str, str]]]:
    """French zone label -> official Arabic label, from afi.db via the phonetic index (built once)."""
    global _ZONE_AR_PATTERN
    if _ZONE_AR_PATTERN is None:
        try:
            names = {fr: ar for fr, ar in get_phonetic_index().zone_arabic_names().items() if len(fr) >= 4}
        except Exception:
            names = {}
        if not names:
            return None
        alternation = "|".join(re.escape(fr).replace(r"\ ", r"\s+") for fr in sorted(names, key=len, reverse=True))
        _ZONE_AR_PATTERN = (re.compile(rf"(?<![\w])(?:{alternation})(?![\w])", re.I), names)
    return _ZONE_AR_PATTERN


def _speak_latin_names(text: str, loc: str) -> str:
    """'MGHIRA III' -> 'Mghira trois' / 'Mghira three'; '&' -> 'et'/'and'; ISO9001 -> 'ISO 9001'."""
    words = _NUM_WORDS.get(loc)
    if words:
        def roman(m: re.Match[str]) -> str:
            n = _ROMAN.get(m.group(2).upper())
            return f"{m.group(1)} {words[n]}" if n else m.group(0)
        # A roman numeral directly after a place word (II..X always; I only inside a 'I & II' sequence).
        text = re.sub(r"\b([A-Za-zÀ-ÿ'][\w'-]*)\s+(II|III|IV|VI{0,3}|IX|X)\b", roman, text)
        text = re.sub(r"\b([A-Za-zÀ-ÿ'][\w'-]*)\s+(I)(?=\s*(?:&|et|and)\s*(?:II|deux|two)\b)", roman, text)
        text = re.sub(r"(?<=[\s&])(II|III|IV)(?=\s*(?:&|\bet\b|\band\b)|\s*$|[.,;])", lambda m: words[_ROMAN[m.group(1)]], text)
        text = re.sub(r"\s*&\s*", " et " if loc == "fr" else " and ", text)

    def title(m: re.Match[str]) -> str:
        w = m.group(0)
        return w if w in _SPOKEN_ACRONYMS else w.capitalize()
    text = re.sub(r"\b[A-ZÀ-Ý]{4,}\b", title, text)  # MGHIRA -> Mghira (never spelled letter by letter)
    return text


def _protect_tokens(text: str) -> tuple[str, list[str]]:
    """Shield codes/acronyms (ISO 9001, B2B, 3D, AFI, APII, TIA...) from Arabizi transliteration."""
    kept: list[str] = []

    def keep(m: re.Match[str]) -> str:
        kept.append(m.group(0))
        return chr(0xE000 + len(kept) - 1)
    pattern = r"\bISO\s?\d{3,5}\b|\b[A-Z]\d[A-Z0-9]*\b|\b\d[A-Z]\b|\b(?:" + "|".join(sorted(_SPOKEN_ACRONYMS, key=len, reverse=True)) + r")\b"
    return re.sub(pattern, keep, text), kept


def _restore_tokens(text: str, kept: list[str]) -> str:
    for i, token in enumerate(kept):
        text = text.replace(chr(0xE000 + i), token)
    return text


def _concise_spoken(text: str, loc: str) -> str:
    """Very long replies: speak the first complete sentences (they carry the key facts), point to the screen."""
    if len(text) <= _LONG_REPLY_CHARS:
        return text
    sentences = re.split(r"(?<=[.!?؟])\s+", text)
    spoken = ""
    for sentence in sentences:
        if spoken and len(spoken) + len(sentence) > _LONG_REPLY_CHARS:
            break
        spoken = f"{spoken} {sentence}".strip()
    closing = _LONG_REPLY_CLOSING.get(loc, "")
    return f"{spoken} {closing}".strip() if spoken else text[:_LONG_REPLY_CHARS]


def prepare_tts_text(text: str, lang: str = "fr", script: str = "latin") -> str:
    """Turn a chat reply into clean, natural spoken text for edge-tts.

    - Strips markdown, tables, bullets and interactive [[ZONE/LOT/PDF/CHOIX]] tags (list items become sentences).
    - Speaks links naturally ('sur le site officiel de l'AFI') instead of reading 'h t t p s ...'.
    - Expands units per language (m², DT/m², DT, TND, km, %), zone phases (MGHIRA III -> Mghira trois / المغيرة 3).
    - Shields codes (ISO 9001, B2B, 3D, AFI, APII, TIA) from letter-by-letter garbling and Arabizi transliteration.
    - Enforces the external-egress privacy gateway (BNF16) before AND after normalization.
    """
    norm_lang = (lang or "fr").lower().strip()
    loc = _spoken_loc(norm_lang, script)

    # Interactive tags: keep what is said (zone / lot / document names), drop buttons.
    cleaned = re.sub(r"\[\[CHOIX:[^\]]*\]\]", " ", text or "")
    cleaned = re.sub(r"\[\[(?:ZONE|LOT):[^\]:]*:([^\]]*)\]\]", r"\1", cleaned)
    cleaned = re.sub(r"\[\[PDF:[^\]]*:([^\]:]*)\]\]", r"\1", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)  # edge-tts does not accept custom SSML

    # Markdown structure -> spoken pauses (while line breaks still exist).
    cleaned = re.sub(r"^\s*#{1,6}\s*", "", cleaned, flags=re.M)
    cleaned = re.sub(r"^\s*\|?\s*:?-{3,}.*$", "", cleaned, flags=re.M)  # table separator rows
    cleaned = cleaned.replace("|", ", ")
    cleaned = _LIST_BULLET_RE.sub("", cleaned)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    cleaned = " ".join(ln if ln[-1] in _SENTENCE_END else ln + "." for ln in lines)
    cleaned = re.sub(r"\s+[-•▪]\s+(?=\S)", ". ", cleaned)  # inline ' - ' list separators

    # Links -> natural phrases (kept as private-use placeholders until the very end).
    link_phrases: list[str] = []

    def link(phrases: dict[str, str]):
        def inner(_m: re.Match[str]) -> str:
            phrase = phrases.get(loc, "")
            if not phrase:
                return " "
            link_phrases.append(phrase)
            return chr(0xF000 + len(link_phrases) - 1)
        return inner
    for pattern, phrases in _SPOKEN_LINKS:
        cleaned = pattern.sub(link(phrases), cleaned)
    cleaned = strip_interactive_tags(cleaned)
    cleaned = re.sub(r"[*_`~]+", "", cleaned)
    cleaned = re.sub(r"\s+[—–]\s+", ", ", cleaned)

    # Privacy gateway on the raw content first (BNF16)...
    is_safe, cleaned, _audit = prepare_and_verify_external_payload(cleaned, preserve_public_afi_phone=True)
    if not is_safe:
        return ""
    cleaned = re.sub(r"\[(?:EMAIL|RNE|TEL|CIN|ID_OR_TEL|NOM|REDACTED_SECRET)\]", " ", cleaned)
    cleaned = re.sub(r"\bISO\s?(\d{3,5})\b", r"ISO \1", cleaned, flags=re.I)

    if norm_lang in ("tn", "ar", "dz", "ly"):
        zone_map = _zone_ar_pattern()
        if zone_map:
            pattern, names = zone_map
            def spoken_zone(match):
                name = names.get(re.sub(r"\s+", " ", match.group(0)).casefold(), match.group(0))
                # Expand phase numbers inside verified zone labels; Latin codes
                # such as A1/GP1 and all amounts outside the name stay protected.
                return re.sub(r'(?<![A-Za-z\d])([1-9]|10)(?!\d)',
                              lambda n: ' ' + _NUM_WORDS['ar'][int(n.group(1))] + ' ', name)
            cleaned = pattern.sub(spoken_zone, cleaned)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND|dinars?)\s*/\s*m[²2](?=\W|$)", r"\1 دينار للمتر المربع", cleaned, flags=re.I)
        cleaned = re.sub(r"\b(?:DT|TND)\s*/\s*m[²2](?=\W|$)", "دينار للمتر المربع", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*m[²2](?=\W|$)", r"\1 متر مربع", cleaned, flags=re.I)
        cleaned = re.sub(r"\bm[²2](?=\W|$)", "متر مربع", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND)(?=\W|$)", r"\1 دينار", cleaned, flags=re.I)
        cleaned = re.sub(r"\b(?:DT|TND)\b", "دينار", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*km(?=\W|$)", r"\1 كيلومتر", cleaned, flags=re.I)
        cleaned = re.sub(r"\bkm\b", "كيلومتر", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", r"\1 بالمائة", cleaned)
        cleaned = re.sub(r"\b(II|III|IV)\b", lambda m: _NUM_WORDS['ar'][_ROMAN[m.group(1)]], cleaned)
        cleaned = re.sub(r"\s*&\s*", " و ", cleaned)
        if norm_lang == "tn" and script == "arabizi":
            shielded, kept = _protect_tokens(cleaned)
            cleaned = _restore_tokens(arabizi_to_arabic(shielded), kept)
    elif norm_lang == "en":
        cleaned = _speak_latin_names(cleaned, "en")
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND)\s*/\s*m[²2](?=\W|$)", r"\1 dinars per square meter", cleaned, flags=re.I)
        cleaned = re.sub(r"\b(?:DT|TND)\s*/\s*m[²2](?=\W|$)", "dinars per square meter", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*m[²2](?=\W|$)", r"\1 square meters", cleaned, flags=re.I)
        cleaned = re.sub(r"\bm[²2](?=\W|$)", "square meters", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND)(?=\W|$)", r"\1 Tunisian dinars", cleaned, flags=re.I)
        cleaned = re.sub(r"\b(?:DT|TND)\b", "Tunisian dinars", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*km(?=\W|$)", r"\1 kilometers", cleaned, flags=re.I)
        cleaned = re.sub(r"\bkm\b", "kilometers", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", r"\1 percent", cleaned)
    elif norm_lang == "fr":
        cleaned = _speak_latin_names(cleaned, "fr")
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND)\s*/\s*m[²2](?=\W|$)", r"\1 dinars par mètre carré", cleaned, flags=re.I)
        cleaned = re.sub(r"\b(?:DT|TND)\s*/\s*m[²2](?=\W|$)", "dinars par mètre carré", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*m[²2](?=\W|$)", r"\1 mètres carrés", cleaned, flags=re.I)
        cleaned = re.sub(r"\bm[²2](?=\W|$)", "mètres carrés", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:DT|TND)(?=\W|$)", r"\1 dinars tunisiens", cleaned, flags=re.I)
        cleaned = re.sub(r"\b(?:DT|TND)\b", "dinars tunisiens", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*km(?=\W|$)", r"\1 kilomètres", cleaned, flags=re.I)
        cleaned = re.sub(r"\bkm\b", "kilomètres", cleaned, flags=re.I)
        cleaned = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", r"\1 pour cent", cleaned)

    for i, phrase in enumerate(link_phrases):
        cleaned = cleaned.replace(chr(0xF000 + i), phrase)
    # "See <link>" / "المزيد على <link>": avoid "See on the..." and doubled prepositions.
    cleaned = re.sub(r"\b(?:see|visit)\s+(?=(?:on|through)\b)", "More information ", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(?:voir|consultez)\s+(?=(?:sur|dans)\b)", "Plus d'informations ", cleaned, flags=re.I)
    cleaned = re.sub(r"(?<!\S)(على|في|sur|on|dans)\s+\1(?!\S)", r"\1", cleaned)
    if loc in ("ar", "tn-ar"):
        cleaned = cleaned.replace("?", "؟")
    cleaned = re.sub(r"[-]", " ", cleaned)
    cleaned = re.sub(r"\s+([.,!?;:،؟])", r"\1", cleaned)
    cleaned = re.sub(r"([.,;:،])(?:\s*[.,;:،])+", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;")
    cleaned = _concise_spoken(cleaned, loc)

    # ...and on the FINAL spoken text, right before it can leave the machine.
    is_safe, cleaned, _audit = prepare_and_verify_external_payload(cleaned, preserve_public_afi_phone=True)
    if not is_safe:
        return ""
    cleaned = re.sub(r"\[(?:EMAIL|RNE|TEL|CIN|ID_OR_TEL|NOM|REDACTED_SECRET)\]", " ", cleaned)
    cleaned = _drop_dangling_labels(cleaned)
    cleaned = re.sub(r"\s+([.,!?;:،؟])", r"\1", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip(" ,;")


# Labels left with nothing to say once personal data was removed ("Contact :", "kallemni 3la").
_DANGLING_RE = re.compile(
    r"(?:\b(?:contact(?:ez(?:-nous)?)?|t[ée]l(?:[ée]phone)?|e-?mail|appelez(?:-moi)?|call(?:\s+me)?|reach\s+me|kallemni|e?tasel)\b"
    r"|\bje\s+m['’]appelle|\bmon\s+(?:num[ée]ro|nom|e-?mail|mail|t[ée]l[ée]phone)(?:\s+est)?|\bmy\s+(?:name|number|phone|e-?mail)(?:\s+is)?"
    r"|(?:و)?كلمني|للتواصل|اتصل(?:\s+بي)?|اسمي|رقمي)"
    r"(?:\s+(?:at|au|à|sur|on|via|3la|على|ب))?\s*[:：]?\s*(?=[.!?؟,]|$)",
    re.I,
)


def _drop_dangling_labels(text: str) -> str:
    text = _DANGLING_RE.sub("", text)
    text = re.sub(r"\b(?:at|au|à|sur|on|via)\s*(?=[.!?؟]|$)", "", text, flags=re.I)  # "Contact John at [EMAIL]."
    text = re.sub(r"(?<=\s)(?:على|ب)\s*(?=[.!?؟]|$)", "", text)
    text = re.sub(r"\s(?:و|w|et|and)\s*(?=[.!?؟]|$)", "", text, flags=re.I)  # "... w [phone]." -> "..."
    text = re.sub(r"([.!?؟])(?:\s*[.,;:،]+)+", r"\1", text)
    text = re.sub(r"^[\s.,;:،]+", "", text)  # a sentence that was only personal data
    return re.sub(r"\s{2,}", " ", text)


class AudioLRUCache:
    """Thread-safe in-memory LRU of synthesized MP3 (never written to disk), keyed by (voice, text hash)."""

    def __init__(self, max_items: int = 64, ttl_seconds: float = 1800.0) -> None:
        from collections import OrderedDict
        self._items: "OrderedDict[tuple[str, str], tuple[float, bytes]]" = OrderedDict()
        self._lock = threading.Lock()
        self.max_items = max_items
        self.ttl = ttl_seconds

    def get(self, key: tuple[str, str]) -> Optional[bytes]:
        now = time.monotonic()
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            if item[0] < now:
                self._items.pop(key, None)
                return None
            self._items.move_to_end(key)
            return item[1]

    def put(self, key: tuple[str, str], audio: bytes) -> None:
        with self._lock:
            self._items[key] = (time.monotonic() + self.ttl, audio)
            self._items.move_to_end(key)
            while len(self._items) > self.max_items:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


_AUDIO_CACHE = AudioLRUCache()


def get_tts_audio_cache() -> AudioLRUCache:
    return _AUDIO_CACHE


def _looks_like_mp3(data: bytes) -> bool:
    return len(data) > 1000 and (data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0))


def _tts_failure(code: str, lang: str, voice: Optional[str] = None, provider: str = "edge_tts_fallback") -> dict[str, Any]:
    meta: dict[str, Any] = {"ok": False, "provider": provider, "error_code": code}
    if voice:
        meta["voice"] = voice
    meta["error"] = ("No configured voice for this language." if code == "TTS_LANGUAGE_UNAVAILABLE"
                     else _safe_speech_error(code, lang))
    return meta


_FIRST_AUDIO_TIMEOUT_S = 8.0


async def open_speech_stream(text: str, lang: str = "fr", script: str = "latin") -> dict[str, Any]:
    """Start speaking as soon as edge-tts returns its first MP3 frame.

    Returns {"ok": True, "cache": "hit", "audio": bytes, ...} from the in-memory LRU, or
    {"ok": True, "cache": "miss", "stream": async iterator, ...} whose first chunk is already received,
    or a failure dict (never a raw provider exception). Audio stays in RAM (BNF8).
    """
    t0 = time.perf_counter()
    norm_lang = (lang or "fr").lower().strip()
    spoken_text = prepare_tts_text(text, lang=norm_lang, script=script)
    if not spoken_text:
        return _tts_failure("TTS_EMPTY", norm_lang, provider="edge_tts")
    voice = TTS_VOICES.get(norm_lang)
    if voice is None:
        return _tts_failure("TTS_LANGUAGE_UNAVAILABLE", norm_lang, provider="text_only")

    import hashlib
    key = (voice, hashlib.sha256(spoken_text.encode("utf-8")).hexdigest())
    cached = _AUDIO_CACHE.get(key)
    if cached is not None:
        return {"ok": True, "cache": "hit", "audio": cached, "voice": voice, "spoken_text": spoken_text,
                "first_audible_ms": round((time.perf_counter() - t0) * 1000.0, 1), "provider": "edge_tts_cache"}

    try:
        stream = edge_tts.Communicate(text=spoken_text, voice=voice).stream().__aiter__()
        first_chunk = b""
        while not first_chunk:
            available = _FIRST_AUDIO_TIMEOUT_S - (time.perf_counter() - t0)
            if available <= 0:
                raise TimeoutError('TTS first audio deadline exceeded')
            chunk = await asyncio.wait_for(stream.__anext__(), timeout=available)
            if chunk.get("type") == "audio" and chunk.get("data"):
                first_chunk = chunk["data"]
    except StopAsyncIteration:
        return _tts_failure("TTS_UNAVAILABLE", norm_lang, voice)
    except Exception:
        logger.warning("TTS synthesis failed before first audio for voice '%s'", voice, exc_info=True)
        return _tts_failure("TTS_UNAVAILABLE", norm_lang, voice)
    first_audible_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    async def audio_chunks():
        buffer = bytearray(first_chunk)
        complete = False
        try:
            yield first_chunk
            async for chunk in stream:
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buffer.extend(chunk["data"])
                    yield chunk["data"]
            complete = True
        except Exception:
            logger.warning("TTS stream interrupted for voice '%s'", voice, exc_info=True)
            raise RuntimeError('TTS_STREAM_INTERRUPTED') from None
        finally:
            audio = bytes(buffer)
            if complete and _looks_like_mp3(audio):
                _AUDIO_CACHE.put(key, audio)

    return {"ok": True, "cache": "miss", "stream": audio_chunks(), "voice": voice, "spoken_text": spoken_text,
            "first_audible_ms": first_audible_ms, "provider": "edge_tts"}


async def synthesize_speech(
    text: str,
    lang: str = "fr",
    script: str = "latin",
) -> tuple[Optional[bytes], dict[str, Any]]:
    """Full-buffer synthesis (used by tests and non-streaming callers); shares the streaming path and cache."""
    t0 = time.perf_counter()
    opened = await open_speech_stream(text, lang=lang, script=script)
    if not opened.get("ok"):
        return None, opened
    if opened["cache"] == "hit":
        audio_bytes = opened["audio"]
    else:
        try:
            parts = [part async for part in opened["stream"]]
            audio_bytes = b"".join(parts)
        except Exception:
            return None, _tts_failure("TTS_UNAVAILABLE", (lang or "fr").lower(), opened.get("voice"))
    if not audio_bytes:
        return None, _tts_failure("TTS_UNAVAILABLE", (lang or "fr").lower(), opened.get("voice"))
    return audio_bytes, {
        "ok": True,
        "voice": opened["voice"],
        "spoken_text": opened["spoken_text"],
        "bytes": len(audio_bytes),
        "first_audible_ms": opened["first_audible_ms"],
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "provider": opened["provider"],
        "cache": opened["cache"],
    }
