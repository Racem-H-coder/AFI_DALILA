"""Speech boundary regressions; no native model or external provider required."""
import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

import backend.services.voice as voice
from backend.services.phonetics import get_phonetic_index
from backend.tests.test_sales_discovery_analytics import client

MP3=b'\xff\xfb'+b'\x00'*3000


def test_language_restriction_does_not_inflate_weak_absolute_confidence():
    model=SimpleNamespace(detect_language=lambda a:('ur',.98,[('ur',.98),('ar',.012),('fr',.007),('en',.001)]))
    lang,confidence,probs=voice._detect_locked_language(model,np.zeros(16000,np.float32))
    assert lang=='ar' and set(probs)=={'fr','ar','en'}
    assert confidence==pytest.approx(.012), 'Restricted ranking must not turn weak evidence into high confidence.'


def test_weak_auto_language_evidence_requires_review(monkeypatch):
    model=SimpleNamespace(detect_language=lambda a:('ur',.98,[('ur',.98),('ar',.012),('fr',.007),('en',.001)]))
    model.transcribe=lambda *a,**k:([SimpleNamespace(text='أريد أرضا في سوسة',avg_logprob=-.1,no_speech_prob=0,words=[])],SimpleNamespace(language='ar'))
    monkeypatch.setattr(voice,'_decode_audio_to_float32_16k',lambda b:np.zeros(16000,np.float32))
    monkeypatch.setattr(voice,'_condition_audio',lambda a:(a,{}))
    monkeypatch.setattr(voice,'get_whisper_model',lambda **k:(model,'small'))
    result=voice.transcribe_audio(b'fake',lang_hint='auto')
    assert result['ok'] and result['uncertainty']['needs_confirmation']
    assert 'low_language_confidence' in result['uncertainty']['high_risk_flags']


def test_uncertain_spelled_amount_is_suggested_without_overwriting():
    raw='نحب أرض في سوسة ميزانية ميطيني مليون'
    result=get_phonetic_index().recover_transcript(raw)
    assert 'ميطيني' in result['text'], 'An uncertain spoken amount must not be silently changed.'
    assert any(item.get('raw')=='ميطيني' for item in result['suggestions'])


def test_tts_metrics_are_accessible_to_cross_origin_frontend(client,monkeypatch):
    class Fake:
        def __init__(self,**k):pass
        async def stream(self):yield {'type':'audio','data':MP3}
    monkeypatch.setattr(voice.edge_tts,'Communicate',Fake)
    voice.get_tts_audio_cache().clear()
    result=client.post('/api/voice/tts',json={'text':'Bonjour test métriques','lang':'fr'},headers={'Origin':'http://localhost:5173'})
    exposed={h.strip().lower() for h in result.headers.get('access-control-expose-headers','').split(',')}
    assert {'x-first-audible-ms','x-cache','x-verified-plan'}<=exposed


def test_partial_provider_stream_is_not_reported_as_complete_or_cached(monkeypatch):
    class Broken:
        def __init__(self,**k):pass
        async def stream(self):
            yield {'type':'audio','data':MP3}
            raise RuntimeError('PRIVATE_PROVIDER_ERROR')
    monkeypatch.setattr(voice.edge_tts,'Communicate',Broken)
    voice.get_tts_audio_cache().clear()
    async def run():
        opened=await voice.open_speech_stream('Bonjour interruption réelle','fr')
        with pytest.raises(RuntimeError,match='TTS_STREAM_INTERRUPTED'):
            _=[chunk async for chunk in opened['stream']]
        assert not len(voice.get_tts_audio_cache())
        audio,meta=await voice.synthesize_speech('Bonjour interruption réelle','fr')
        assert audio is None and not meta['ok'] and 'PRIVATE_PROVIDER_ERROR' not in str(meta)
    asyncio.run(run())


def test_cache_hit_cannot_bypass_verified_plan_ownership(client,monkeypatch):
    class Fake:
        def __init__(self,**k):pass
        async def stream(self):yield {'type':'audio','data':MP3}
    monkeypatch.setattr(voice.edge_tts,'Communicate',Fake)
    voice.get_tts_audio_cache().clear()
    voice.get_speech_plan_store().register('speech-owned','owner','Bonjour propriétaire','fr','latin')
    owner=client.post('/api/voice/tts',json={'reply_id':'speech-owned','session_id':'owner','lang':'fr'})
    assert owner.status_code==200 and len(voice.get_tts_audio_cache())
    intruder=client.post('/api/voice/tts',json={'reply_id':'speech-owned','session_id':'intruder','lang':'fr'})
    assert intruder.status_code==403
