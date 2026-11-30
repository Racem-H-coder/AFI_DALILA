"""Fast regressions for the speech upgrade (no network, no Whisper model, no disk writes)."""
from __future__ import annotations

import asyncio

import numpy as np
import pytest

import backend.services.voice as voice
from backend.services.phonetics import get_phonetic_index
from backend.tests.test_sales_discovery_analytics import client  # noqa: F401  (disposable DB fixture)

SR = 16000
_T = np.arange(SR * 2) / SR
_BURST = (np.sin(2 * np.pi * 220 * _T) * (np.sin(2 * np.pi * 2 * _T) > 0)).astype(np.float32)
_RNG = np.random.default_rng(3)


# ---------------------------------------------------------------- STT: audio conditioning
@pytest.mark.parametrize("audio,reason", [
    (np.zeros(SR * 2, np.float32), "silence"),
    (_RNG.normal(0, 0.004, SR * 2).astype(np.float32), "noise_floor"),
    (np.zeros(100, np.float32), "too_short"),
])
def test_silence_and_noise_floor_are_rejected_before_whisper(audio, reason):
    out, info = voice._condition_audio(audio)
    assert out is None and info["reason"] == reason


def test_quiet_speech_is_lifted_without_clipping_and_dc_removed():
    out, info = voice._condition_audio((0.01 * _BURST + 0.05).astype(np.float32))
    assert out is not None and info["gain"] > 1
    assert float(np.max(np.abs(out))) <= 0.951 and abs(float(np.mean(out))) < 0.01
    assert not out[:6400].any() and not out[-6400:].any()  # 400 ms digital-silence context


def test_loud_speech_is_not_attenuated_below_its_level():
    out, info = voice._condition_audio((0.3 * _BURST).astype(np.float32))
    assert info["gain"] == 1.0 and float(np.max(np.abs(out))) == pytest.approx(0.3, abs=0.01)


def test_noisy_speech_is_kept():
    noisy = (0.2 * _BURST + _RNG.normal(0, 0.035, SR * 2)).astype(np.float32)
    out, _ = voice._condition_audio(noisy)
    assert out is not None


def test_transcribe_silence_returns_no_speech_without_loading_whisper(monkeypatch):
    monkeypatch.setattr(voice, "get_whisper_model", lambda **k: (_ for _ in ()).throw(AssertionError("Whisper must not run on silence")))
    import io, wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(b"\x00\x00" * SR * 2)
    res = voice.transcribe_audio(buf.getvalue(), filename="s.wav", lang_hint="auto")
    assert res["ok"] is False and res["error_code"] == "STT_NO_SPEECH" and res["latency_ms"] < 200


# ---------------------------------------------------------------- STT: language + hallucinations
def test_language_detection_is_restricted_to_fr_ar_en():
    probs = voice._restricted_probs([("he", 0.5), ("ar", 0.3), ("fr", 0.15), ("ur", 0.04), ("en", 0.01)])
    assert set(probs) == {"fr", "ar", "en"} and max(probs, key=probs.get) == "ar"
    assert sum(probs.values()) == pytest.approx(1.0, abs=1e-3)


@pytest.mark.parametrize("text,expected", [
    ("Sous-titres réalisés par la communauté d'Amara.org", ""),
    ("Je cherche un terrain. Merci d'avoir regardé !", "Je cherche un terrain."),
    ("Thank you for watching!", ""),
    ("اشترك في القناة", ""),
    ("ترجمة نانسي قنقر", ""),
    ("lots lots lots lots à Sfax", "lots à Sfax"),
    ("Bonjour Dalila, des lots à Bizerte", "Bonjour Dalila, des lots à Bizerte"),
])
def test_whisper_phantoms_and_loops_are_removed(text, expected):
    assert voice._strip_hallucinations(text)[0] == expected


@pytest.mark.parametrize("text,lang,garbled", [
    ("כדי ששאומי בסביחה", "ar", True),       # Hebrew decode of Tunisian speech
    ("Прогиб.", "fr", True),                  # Cyrillic phantom seen in production logs
    ("اللہ او ڈالیلہ", "ar", True),            # Urdu letters seen in production logs for a Tunisian turn
    ("قداش السوم في السبيخة", "ar", False),
    ("نحب نعمل usine textile في سوسة", "ar", False),
    ("Je cherche un terrain à Sfax", "fr", False),
])
def test_garbled_decode_detection(text, lang, garbled):
    assert voice._looks_garbled(text, lang) is garbled


# ---------------------------------------------------------------- Phonetic domain mapper
@pytest.mark.parametrize("raw,expected", [
    ("je cherche un terrain dans sfa", "je cherche un terrain dans Sfax"),
    ("un terrain à bizer pour mon usine", "un terrain à Bizerte pour mon usine"),
    ("terrain industriel à Mghir", "terrain industriel à Mghira"),
    ("je veux un lot à Monast", "je veux un lot à Monastir"),
    ("terrain à Solim", "terrain à Soliman"),
    ("terrain à Sbikh", "terrain à Sbikha"),
    ("Bonjour les lilas, je cherche un terrain", "Bonjour Dalila, je cherche un terrain"),
    ("recommande-moi de l'eau industriels à Bizerte", "recommande-moi des lots industriels à Bizerte"),
    ("أعطيني أرض فريانة الصغرى", "أعطيني أرض في أريانة الصغرى"),
    ("نحب قطعة في المقيرة ثلاثة", "نحب قطعة في المغيرة ثلاثة"),
    ("أريد قطعة أرض صناعية فيقابس", "أريد قطعة أرض صناعية في قابس"),
    ("Bonjour Dalila, recommande-moi des lois industrielles à Bizerte", "Bonjour Dalila, recommande-moi des lots industriels à Bizerte"),
])
def test_phonetic_recovery(raw, expected):
    assert get_phonetic_index().recover_transcript(raw)["text"] == expected


@pytest.mark.parametrize("raw", [
    "في الخزانة سبيكة ذهب",
    "Notre usine est certifiée ISO9001, en B2B, avec impression 3D",
    "MGHIRA III et GP1, A1, RN1",
    "à mon avis le prix est bon",
    "je cherche un terrain avec de l'eau à Sfax",   # real need: water access, never 'des lots'
    "terrain sans accès à de l'eau",
    "budget 200 mille dinars à Sfax",
    "Quelles sont les lois industrielles en Tunisie",  # a real regulation question
    "فيه مشكلة في الملف",
])
def test_phonetic_mapper_never_corrupts(raw):
    res = get_phonetic_index().recover_transcript(raw)
    assert res["text"].replace(" ", "") == raw.replace(" ", "") and not res["applied_recoveries"]


def test_ambiguous_homophone_is_only_suggested():
    res = get_phonetic_index().recover_transcript("je veux un terrain, de l'eau à Bizerte")
    assert "de l'eau" in res["text"] and res["suggestions"][0]["suggested"] == "des lots"


# ---------------------------------------------------------------- TTS: spoken text
REPLY = ("**Voici 2 zones** : [[ZONE:930209:MGHIRA III]] — **100 DT/m²**, lots de 2 000 m² à 12 km.\n"
         "- Certifiée ISO9001 en B2B.\n- Détails : https://tia.gov.tn/fr/x/ et https://www.afi.nat.tn\n"
         "Contact : amel@example.invalid, 22 123 456.\n[[CHOIX:Estimer le coût]]")


def test_french_spoken_text_is_clean_and_natural():
    out = voice.prepare_tts_text(REPLY, lang="fr")
    for gone in ("http", "**", "[[", "amel@", "22 123", "Estimer le coût", "DT", "m²", "MGHIRA", "- "):
        assert gone not in out, gone
    for said in ("Mghira trois", "100 dinars par mètre carré", "2 000 mètres carrés", "12 kilomètres", "ISO 9001", "B2B",
                 "sur le portail officiel de la TIA", "sur le site officiel de l'AFI"):
        assert said in out, said


def test_english_and_arabic_units_and_zone_names():
    en = voice.prepare_tts_text("[[ZONE:1:MGHIRA III]] at 100 DT/m², 2,000 m², see https://www.afi.nat.tn", lang="en")
    assert "Mghira three" in en and "dinars per square meter" in en and "square meters" in en and "official AFI website" in en
    ar = voice.prepare_tts_text("[[ZONE:1:MGHIRA III]] بسعر 100 DT/m² مساحة 2000 m² https://www.afi.nat.tn", lang="ar", script="arabic")
    assert "المغيرة ثلاثة" in ar and "دينار للمتر المربع" in ar and "متر مربع" in ar and "http" not in ar


def test_arabizi_reply_becomes_natural_tunisian_arabic_with_codes_intact():
    out = voice.prepare_tts_text("Marhba bik! Fi [[ZONE:1:MGHIRA III]] el soum 100 DT/m² w el 9at3a 2000 m2. ISO9001 w B2B. "
                                 "T7eb nwasse3 el recherche l Tounes lkol? Kallemni 22123456.", lang="tn", script="arabizi")
    assert "المغيرة ثلاثة" in out and "السوم" in out and "لتونس الكل" in out and "ISO 9001" in out and "B2B" in out
    assert "22123456" not in out and "kallemni" not in out.lower() and "؟" in out


def test_spoken_text_never_contains_pii_after_normalization():
    out = voice.prepare_tts_text("Je m'appelle Amel Trabelsi, amel@example.invalid, CIN 88123456", lang="fr")
    assert "amel@example.invalid" not in out and "88123456" not in out and "Amel Trabelsi" not in out


def test_very_long_reply_is_spoken_concisely():
    long_reply = " ".join(f"Zone {i} à Sfax propose des lots de {1000 + i} m² à 35 DT/m²." for i in range(40))
    out = voice.prepare_tts_text(long_reply, lang="fr")
    assert len(out) < 760 and out.endswith("Le détail complet est affiché à l'écran.")


# ---------------------------------------------------------------- TTS: cache + streaming
FAKE_MP3 = b"ID3" + b"\x00" * 2000


def _fake_communicate(log):
    class Fake:
        def __init__(self, text, voice):
            log.append(text)

        async def stream(self):
            yield {"type": "WordBoundary"}
            yield {"type": "audio", "data": FAKE_MP3[:1000]}
            yield {"type": "audio", "data": FAKE_MP3[1000:]}
    return Fake


def test_audio_lru_cache_evicts_and_expires():
    cache = voice.AudioLRUCache(max_items=2, ttl_seconds=60)
    cache.put(("v", "a"), b"1"); cache.put(("v", "b"), b"2"); cache.get(("v", "a")); cache.put(("v", "c"), b"3")
    assert cache.get(("v", "b")) is None and cache.get(("v", "a")) == b"1" and len(cache) == 2
    expired = voice.AudioLRUCache(ttl_seconds=-1)
    expired.put(("v", "x"), b"1")
    assert expired.get(("v", "x")) is None


def test_stream_starts_on_first_chunk_then_serves_from_cache(monkeypatch):
    log: list[str] = []
    monkeypatch.setattr(voice.edge_tts, "Communicate", _fake_communicate(log))
    voice.get_tts_audio_cache().clear()

    async def run():
        first = await voice.open_speech_stream("Bonjour, Dalila à votre service.", lang="fr")
        assert first["ok"] and first["cache"] == "miss"
        audio = b"".join([c async for c in first["stream"]])
        again = await voice.open_speech_stream("Bonjour, Dalila à votre service.", lang="fr")
        return audio, again
    audio, again = asyncio.run(run())
    assert audio == FAKE_MP3 and again["cache"] == "hit" and again["audio"] == FAKE_MP3 and len(log) == 1


def test_invalid_audio_is_never_cached(monkeypatch):
    class Junk:
        def __init__(self, **kw): pass
        async def stream(self): yield {"type": "audio", "data": b"AUDIT_FAKE_AUDIO"}
    monkeypatch.setattr(voice.edge_tts, "Communicate", Junk)
    voice.get_tts_audio_cache().clear()
    audio, meta = asyncio.run(voice.synthesize_speech("Texte unique non mis en cache.", lang="fr"))
    assert audio == b"AUDIT_FAKE_AUDIO" and len(voice.get_tts_audio_cache()) == 0


def test_provider_failure_is_clean(monkeypatch):
    def broken(**kw): raise RuntimeError("AUDIT_RAW_EXCEPTION")
    monkeypatch.setattr(voice.edge_tts, "Communicate", broken)
    voice.get_tts_audio_cache().clear()
    audio, meta = asyncio.run(voice.synthesize_speech("Bonjour panne", lang="fr"))
    assert audio is None and meta["error_code"] == "TTS_UNAVAILABLE" and "AUDIT_RAW_EXCEPTION" not in str(meta)


def test_tts_endpoint_streams_mp3_with_latency_and_cache_headers(client, monkeypatch):
    log: list[str] = []
    monkeypatch.setattr(voice.edge_tts, "Communicate", _fake_communicate(log))
    voice.get_tts_audio_cache().clear()
    body = {"text": "Bienvenue chez Dalila, 100 DT/m² à Mghira.", "lang": "fr", "script": "latin"}
    cold = client.post("/api/voice/tts", json=body)
    warm = client.post("/api/voice/tts", json=body)
    for r in (cold, warm):
        assert r.status_code == 200 and "audio" in r.headers["content-type"] and r.content == FAKE_MP3
        assert float(r.headers["X-First-Audible-Ms"]) >= 0
    assert cold.headers["X-Cache"] == "miss" and warm.headers["X-Cache"] == "hit" and len(log) == 1
    assert "dinars par mètre carré" in log[0]


def test_tts_endpoint_keeps_fail_closed_reply_binding(client):
    voice.get_speech_plan_store().register("reply_test_1", "session_owner", "Bonjour", "fr", "latin")
    r = client.post("/api/voice/tts", json={"text": "x", "lang": "fr", "reply_id": "reply_test_1", "session_id": "intruder"})
    assert r.status_code == 403
