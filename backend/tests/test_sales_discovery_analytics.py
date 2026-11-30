"""Behavioral regressions for discovery, grounded quotes, insight integrity and deadlines.

Every write uses disposable databases. Mock decoder tests verify contracts, not ASR accuracy.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import sqlite3
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.config import settings
import backend.db.queries as queries
import backend.services.agent as agent
import backend.services.ontology as ontology
import backend.services.learning as learning
import backend.services.sources as sources
from backend.services.client_analytics import ClientInsights, get_insights, qualification
from backend.services.discovery import choose_question, consume_answer
from backend.services.session_state import get_session_store
from backend.services.runtime import BoundedWorkerPool
from backend.services.voice import get_recognition_store, _assess_asr_uncertainty
from backend.main import app

ROOT = Path(__file__).resolve().parents[2]
ADMIN = {'X-AFI-Admin-Token': 'sales-test-only-token'}

@pytest.fixture
def client(tmp_path, monkeypatch):
    database = tmp_path / 'afi.db'
    src = sqlite3.connect(f'file:{(ROOT / "data/afi.db").as_posix()}?mode=ro', uri=True)
    dst = sqlite3.connect(database)
    src.backup(dst); dst.close(); src.close()
    ttl = tmp_path / 'ontology.ttl'
    shutil.copy2(ROOT / 'data/dalila_ontology.ttl', ttl)
    monkeypatch.setattr(settings, 'afi_db_path', str(database))
    monkeypatch.setattr(settings, 'analytics_db_path', str(tmp_path / 'insights.db'))
    monkeypatch.setattr(settings, 'analytics_enabled', True)
    monkeypatch.setattr(settings, 'afi_admin_token', ADMIN['X-AFI-Admin-Token'])
    monkeypatch.setattr(settings, 'chat_rewrite_enabled', False)
    monkeypatch.setattr(queries, 'DB_PATH', database)
    monkeypatch.setattr(learning, 'DB_PATH', database, raising=False)
    monkeypatch.setattr(sources, 'DB_PATH', database, raising=False)
    monkeypatch.setattr(ontology, 'ONTOLOGY_PATH', ttl)
    monkeypatch.setattr(ontology, 'VERSIONS_DIR', tmp_path / 'versions')
    monkeypatch.setattr(ontology, 'DB_PATH', database)
    monkeypatch.setattr(ontology, 'PROVENANCE_LOG_PATH', tmp_path / 'versions/provenance_log.json')
    monkeypatch.setattr(ontology, '_ONTOLOGY_SINGLETON', None)
    monkeypatch.setenv('DALILA_SKIP_ASR_WARMUP', '1')
    monkeypatch.setattr(agent, 'call_routed_llm', lambda *a, **k: (_ for _ in ()).throw(AssertionError('Fast replies must not call an LLM')))
    get_session_store().clear()
    return TestClient(app)

def chat(client, message, sid='sales-test', **context):
    response = client.post('/carte/chatbot', json={'message': message, 'lang': 'auto', 'contexte': {'session_id': sid, **context}})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['action'] != 'safe_fallback', result
    return result

@pytest.mark.parametrize('message', ['yes', 'no', 'oui', 'non', 'Is that suitable for me?', 'What about that?'])
def test_ambiguous_requests_do_not_return_random_knowledge(client, message):
    result = chat(client, message)
    assert result['action'] == 'conversation_clarification'
    assert result['zones'] == []
    assert '?' in result['message'] or '؟' in result['message']

def test_cost_requires_user_area_and_selected_target(client):
    chat(client, 'I need industrial land in Sfax')
    result = chat(client, 'How much will it cost?')
    assert result['action'] == 'conversation_clarification'
    assert result['cost_estimate'] is None
    assert result['session_state']['confirmed_slots']['surface_m2'] is None
    assert '3 000' not in result['message']

def test_progressive_discovery_and_qualification(client):
    first = chat(client, 'I need industrial land in Sfax')
    assert first['pending_question'] == 'project'
    project = chat(client, 'logistics')
    assert project['pending_question'] == 'surface'
    assert all(z['governorate_fr'] == 'Sfax' for z in project['zones'])
    area = chat(client, '2000')
    assert area['session_state']['confirmed_slots']['surface_m2'] == 2000
    assert area['session_state']['confirmed_slots']['total_budget_dt'] is None
    chat(client, 'My land budget is 200000 DT')
    market = chat(client, 'Local market')
    assert market['session_state']['investor_profile']['export_oriented'] is False
    assert market['pending_question'] == 'timeline'
    final = chat(client, 'within 3 months')
    assert final['session_state']['investor_profile']['timeline_months'] == 3
    data = get_insights().clients()['items'][0]
    assert data['stage'] == 'qualified'
    assert data['qualification']['predicted_probability'] is None

@pytest.mark.parametrize('message', ["I don't export", 'No export, local market', 'marché local', 'للسوق المحلية'])
def test_negative_export_is_not_positive(message):
    profile = {'pending_question': 'market'}
    consume_answer(message, profile)
    assert profile['export_oriented'] is False

def test_skip_optional_questions_and_keep_known_fields():
    profile = {'pending_question': 'budget'}
    _, handled = consume_answer('prefer not to say', profile)
    assert handled
    _, key = choose_question(profile, {'governorate': 'Sfax', 'sector':'textile', 'surface':2000}, 'en', 'latin')
    assert key == 'market'
    assert 'budget' in profile['declined_questions']

@pytest.mark.parametrize(('message','code','forbidden'), [
    ('Hallo, ich suche ein Industriegrundstück', 'de', 'Voici'),
    ('Merhaba, sanayi arsası arıyorum', 'tr', 'Quel type'),
    ('Hola, necesito un terreno industrial', 'es', 'To give you'),
    ('Buongiorno, cerco un terreno industriale', 'it', 'Voici'),
    ('نحب أرض صناعية', 'tn', 'Dans quel'),
    ('nheb ardh', 'tn', 'Dans quel'),
])
def test_fast_replies_match_language(client, message, code, forbidden):
    result = chat(client, message)
    assert result['detected_lang'] == code
    assert forbidden not in result['message']
    assert result['provider'] == 'deterministic_direct'

def test_uncertain_voice_cannot_mutate_confirmed_slots(client):
    rid = get_recognition_store().register('budget 500000 DT', {'needs_confirmation': True})
    result = chat(client, 'budget 500000 DT', provenance='asr', recognition_id=rid)
    assert result['action'] == 'voice_clarification'
    assert result['session_state']['confirmed_slots']['total_budget_dt'] is None
    reviewed = chat(client, 'budget 500000 DT', provenance='asr', recognition_id=rid, voice_reviewed=True)
    assert reviewed['session_state']['confirmed_slots']['total_budget_dt'] == 500000

def test_asr_numbers_are_risk_metadata_not_automatic_failure():
    segment = SimpleNamespace(avg_logprob=-.1, no_speech_prob=.01, words=[])
    result = _assess_asr_uncertainty('2000 m2', '2000 m2', [segment], 2.0)
    assert 'contains_numbers' in result['high_risk_flags']
    assert result['needs_confirmation'] is False
    result = _assess_asr_uncertainty('5000', '50000', [segment], 2.0)
    assert result['needs_confirmation'] is True

def test_retry_is_idempotent_for_state_and_analytics(client):
    first = chat(client, 'I need land in Sfax', request_id='retry-001')
    second = chat(client, 'I need land in Sfax', request_id='retry-001')
    assert second['reply_id'] == first['reply_id']
    assert second['session_state']['revision'] == first['session_state']['revision']
    assert get_insights().summary()['turns'] == 1

def test_opt_out_excludes_new_insights(client):
    chat(client, 'My budget is 500000 DT', analytics_consent=False)
    assert get_insights().summary()['clients'] == 0

def test_reports_are_staff_only(client):
    for path in ('summary', 'clients', 'export.csv'):
        assert client.get('/api/admin/analytics/' + path).status_code == 401
        assert client.get('/api/admin/analytics/' + path, headers=ADMIN).status_code == 200

def test_budget_is_never_counted_as_revenue_and_outcomes_are_audited(client):
    chat(client, 'My land budget is 500000 DT', outcome='won', revenue_dt=500000)
    summary = get_insights().summary()
    assert summary['recorded_revenue_dt'] == 0
    cid = get_insights().clients()['items'][0]['client_id']
    assert client.patch(f'/api/admin/analytics/clients/{cid}/outcome', json={'outcome':'won','revenue_dt':100000,'cost_dt':70000}).status_code == 401
    response = client.patch(f'/api/admin/analytics/clients/{cid}/outcome', headers=ADMIN, json={'outcome':'won','revenue_dt':100000,'cost_dt':70000})
    assert response.status_code == 200
    assert response.json()['profit_dt'] == 30000
    assert len(response.json()['outcome_audit']) == 1
    assert get_insights().summary()['recorded_revenue_dt'] == 100000
    assert get_insights().summary()['recorded_profit_dt'] == 30000

@pytest.mark.parametrize('payload', [{'outcome':'lost','revenue_dt':10}, {'outcome':'won','cost_dt':-1}, {'outcome':'won','revenue_dt':1e20}])
def test_invalid_outcomes_rejected(client, payload):
    assert client.patch('/api/admin/analytics/clients/nonexistent/outcome', headers=ADMIN, json=payload).status_code == 422

def test_score_ignores_demographics_language_and_budget_magnitude():
    a = {'sector':'textile','governorate':'Sfax','total_budget_dt':10000}
    b = {**a, 'governorate':'Tunis', 'total_budget_dt':10000000, 'language':'de', 'nationality':'x', 'gender':'y'}
    assert qualification(a) == qualification(b)

def test_observation_history_preserves_corrections(client):
    chat(client, 'My budget is 200000 DT')
    chat(client, 'Actually my land budget is 300000 DT')
    cid = get_insights().clients()['items'][0]['client_id']
    detail = get_insights().detail(cid)
    values = [json.loads(o['value_json']) for o in detail['observations'] if o['field'] == 'total_budget_dt']
    assert values == [300000, 200000]
    assert detail['profile']['total_budget_dt'] == 300000

def test_insights_do_not_store_raw_text_or_contact_details(client):
    chat(client, 'My name is John Smith, john@example.com, 22123456. I need land in Sfax.')
    conn = sqlite3.connect(settings.analytics_db_file)
    dump = '\n'.join(conn.iterdump()); conn.close()
    assert all(value not in dump for value in ('John Smith', 'john@example.com', '22123456', 'I need land'))

def test_unknown_fields_are_visible_in_charts_and_deletion_cascades(client):
    chat(client, 'hello')
    store = get_insights()
    assert store.summary()['by_sector'] == [{'label':'unknown','count':1}]
    cid = store.clients()['items'][0]['client_id']
    assert client.delete(f'/api/admin/analytics/clients/{cid}', headers=ADMIN).status_code == 200
    assert store.summary()['clients'] == store.summary()['turns'] == 0

def test_parallel_analytics_are_not_dropped(tmp_path):
    from backend.domain.contracts import SessionState
    store = ClientInsights(tmp_path / 'parallel.db')
    state = SessionState(session_id='parallel')
    state.confirmed_slots.governorate = 'Sfax'
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: store.record('session-'+str(i), 'turn', state, {}, {'action':'test','latency_ms':1}), range(24)))
    assert all(results)
    assert store.summary()['turns'] == 24

def test_expired_queued_work_never_runs():
    async def run():
        pool = BoundedWorkerPool('regression', max_workers=1, max_queue=3, default_timeout_s=.04)
        gate = threading.Event()
        started = threading.Event()
        ran = []
        def first():
            started.set(); gate.wait(.3)
        one = asyncio.create_task(pool.run(first, timeout_s=.2))
        await asyncio.to_thread(started.wait, .2)
        with pytest.raises(TimeoutError):
            await pool.run(lambda: ran.append('expired'), timeout_s=.02)
        gate.set(); await one
        await asyncio.sleep(.03)
        assert ran == []
        assert pool.stats()['in_flight'] == 0
        pool._executor.shutdown(wait=True)
    asyncio.run(run())

def test_unverified_model_tokens_never_reach_stream(client, monkeypatch):
    from backend.services.router import select_route
    monkeypatch.setattr(settings, 'chat_rewrite_enabled', True)
    monkeypatch.setattr(settings, 'llm_provider', 'ollama')
    route = select_route('en')
    monkeypatch.setattr(agent, 'call_routed_llm', lambda **k: (True, 'Invented price: 1 DT', route))
    monkeypatch.setattr(agent, 'verify_llm_response', lambda *a, **k: (False, ''))
    tokens = []
    result = agent._rewrite_with_router('query', 'Verified answer', 'en', 'latin', {}, [], action='test_dynamic_answer', token_callback=tokens.append)
    assert result[0] == 'Verified answer'
    assert 'Invented' not in ''.join(tokens)
    assert ''.join(tokens) == 'Verified answer'

def test_budget_answer_keeps_region_and_does_not_become_area(client):
    state = get_session_store().get_or_create('sales-test')
    state.confirmed_slots.governorate = 'Sfax'
    state.confirmed_slots.surface_m2 = 2000
    state.confirmed_slots.sector = 'textile'
    state.investor_profile['pending_question'] = 'budget'
    result = chat(client, '500000')
    assert result['session_state']['confirmed_slots']['total_budget_dt'] == 500000
    assert result['session_state']['confirmed_slots']['surface_m2'] == 2000
    assert all(z['governorate_fr'] == 'Sfax' for z in result['zones'])

def test_home_is_not_destination(client):
    result = chat(client, 'I live in Sousse but I need industrial land in Sfax')
    assert result['session_state']['confirmed_slots']['governorate'] == 'Sfax'
    assert all(z['governorate_fr'] == 'Sfax' for z in result['zones'])

def test_budget_objection_asks_about_tradeoffs_not_a_higher_budget(client):
    chat(client, 'I need land in Sfax, my land budget is 200000 DT')
    result = chat(client, 'That is too expensive')
    assert result['action'] == 'conversation_clarification'
    assert 'adjust' in result['message']
    assert result['session_state']['confirmed_slots']['total_budget_dt'] == 200000

def test_one_word_market_answer_binds_pending_question():
    profile = {'pending_question':'market'}
    _, handled = consume_answer('local', profile)
    assert handled and profile['market'] == 'local'

def test_countrywide_answer_advances_discovery():
    profile = {'pending_question':'location'}
    _, handled = consume_answer('anywhere', profile)
    assert handled
    _, key = choose_question(profile, {}, 'en', 'latin')
    assert key == 'project'

@pytest.mark.parametrize(('message','code'), [('Hallo','de'),('Merhaba','tr'),('Hola','es'),('Ciao','it')])
def test_short_multilingual_openings(client, message, code):
    result = chat(client, message)
    assert result['detected_lang'] == code
    assert result['action'] == 'small_talk'
    assert '?' in result['message']

@pytest.mark.parametrize('context', [{'analytics_consent':'false'}, {'voice_reviewed':'false'}, {'session_id':'../../other'}, {'asr_uncertainty':{'needs_confirmation':'false'}}])
def test_context_flags_cannot_be_bypassed_with_strings(client, context):
    assert client.post('/carte/chatbot',json={'message':'hello','contexte':context}).status_code == 422

def test_staff_money_boolean_rejected(client):
    assert client.patch('/api/admin/analytics/clients/nonexistent/outcome',headers=ADMIN,json={'outcome':'won','revenue_dt':True}).status_code == 422

def test_csv_formula_sanitization():
    from backend.api_insights import csv_cell
    assert csv_cell('=HYPERLINK("bad")').startswith("'")
    assert csv_cell('  @SUM(1,2)').startswith("'")
    assert csv_cell(100000) == 100000

@pytest.mark.parametrize('message', ['combien ça coûte ?', 'Compare les deux', 'yes'])
def test_fuzzy_matches_do_not_invent_business_activity(client, message):
    result = chat(client, message)
    assert result['session_state']['confirmed_slots']['sector'] is None

def test_project_reply_asks_one_question_and_keeps_known_region(client):
    result = chat(client, 'Je cherche 3000 m² pour huile d’olive à Sfax')
    assert 'Dans quel gouvernorat' not in result['message']
    assert result['message'].count('?') == 1
    assert result['activity_check']

def test_metrics_and_place_codes_do_not_trigger_unrelated_language(client):
    result = chat(client, '500 000 000 m² à Mghira')
    assert result['detected_lang'] == 'fr'
    assert 'afi.nat.tn' in result['message']

def test_parallel_chat_logging_has_unique_ids(client):
    with ThreadPoolExecutor(max_workers=6) as pool:
        replies = list(pool.map(lambda i: chat(client, 'hello', sid='parallel-chat-'+str(i)), range(12)))
    ids = [r['log_id'] for r in replies]
    assert min(ids) > 0
    assert len(set(ids)) == 12
    assert get_insights().summary()['turns'] == 12

def test_busy_asr_admission_rejects_immediately():
    async def run():
        pool = BoundedWorkerPool('asr-test', max_workers=1, reject_when_busy=True)
        entered, release = threading.Event(), threading.Event()
        def native():
            entered.set(); release.wait(.5)
        task = asyncio.create_task(pool.run(native))
        await asyncio.to_thread(entered.wait,.3)
        start = time.perf_counter()
        with pytest.raises(TimeoutError, match='busy'):
            await pool.run(lambda: None)
        assert time.perf_counter()-start < .1
        release.set(); await task
        pool._executor.shutdown(wait=True)
    asyncio.run(run())

def test_startup_warmup_is_nonblocking_and_uses_asr_capacity(client, monkeypatch):
    import backend.main as main
    entered, release = threading.Event(), threading.Event()
    def warm():
        entered.set(); release.wait(1)
        return True
    monkeypatch.delenv('DALILA_SKIP_ASR_WARMUP', raising=False)
    monkeypatch.setattr(main, 'warmup_whisper_model', warm)
    with TestClient(app) as live:
        assert entered.wait(.5)
        start=time.perf_counter()
        assert live.get('/health/live').status_code == 200
        response=live.post('/api/voice/stt', content=b'not-decoded-while-busy', headers={'Content-Type':'audio/wav'})
        assert response.json()['error_code'] == 'STT_BUSY'
        assert time.perf_counter()-start < .5
        release.set()
