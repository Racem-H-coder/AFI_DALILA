"""Focused dialogue regressions; every turn uses disposable DB/ontology fixtures."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import pytest

from backend.tests.test_sales_discovery_analytics import client

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get('DALILA_DIALOGUE_QA_OUT', str(Path(tempfile.gettempdir())/'dalila-dialogue-qa')))
HASHES = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'backend/services/agent.py', ROOT/'backend/services/discovery.py', ROOT/'backend/services/session_state.py')}


def chat(client, message, sid='dialogue-refinements'):
    response = client.post('/carte/chatbot', json={'message': message, 'lang': 'auto', 'contexte': {'session_id': sid, 'analytics_consent': False}})
    body = response.json()
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT/(os.environ.get('DALILA_DIALOGUE_QA_LABEL','run')+'.jsonl')).open('a',encoding='utf8') as stream:
        stream.write(json.dumps({'test':os.environ.get('PYTEST_CURRENT_TEST'),'input':message,'status':response.status_code,'hashes':HASHES,'response':body},ensure_ascii=False)+'\n')
    assert response.status_code == 200, body
    assert body.get('action') != 'safe_fallback', body
    return body


def prose(body):
    return re.sub(r'\[\[[^\]]+\]\]','',body['message'])


def one_question(body):
    assert len(re.findall(r'[?؟]',prose(body))) == 1, body


@pytest.mark.parametrize('message', ['nheb 9at3et ardh','نحب قطعة أرض','Je cherche un terrain industriel','I need industrial land'])
def test_bare_land_starts_with_activity_discovery(client,message):
    body=chat(client,message)
    assert body.get('pending_question') == 'project', body
    assert not body.get('zones') and not body.get('lots'), body
    slots=body['session_state']['confirmed_slots']
    assert all(slots.get(k) is None for k in ('sector','governorate','surface_m2','total_budget_dt')), slots
    one_question(body)


@pytest.mark.parametrize('activity',['khyata','5yata','khiyata','5iyata'])
def test_sewing_spelling_variants_answer_project_question(client,activity):
    chat(client,'nheb na3mel projet')
    body=chat(client,activity)
    assert body['session_state']['confirmed_slots']['sector'] == 'textile', body
    assert body.get('pending_question') == 'location', body
    assert not body.get('zones'), body
    one_question(body)


@pytest.mark.parametrize('answer',['no','la','non'])
def test_no_location_preference_advances_advisory_discovery(client,answer):
    chat(client,'nheb na3mel projet')
    location=chat(client,'khiyata')
    assert location.get('pending_question') == 'location'
    body=chat(client,answer)
    state=body['session_state']
    assert state['investor_profile'].get('open_regions') is True, body
    assert state['confirmed_slots']['governorate'] is None
    assert state['confirmed_slots']['sector']=='textile'
    assert body.get('pending_question') in ('surface','budget','market'), body
    one_question(body)


KNOWN='I need 2000 m² in Bizerte for textiles. My land budget is 500000 DT. I do not want Sfax.'


@pytest.mark.parametrize('utterance',[
    'nheb haja ma ar5es',
    'nheb haja ar5es fl soum',
    'nheb haja arkhes',
    'I want something cheaper',
    'Je veux quelque chose de moins cher',
])
def test_cheaper_refinement_retains_requirements_and_explains_price_criterion(client,utterance):
    known=chat(client,KNOWN)
    before=known['session_state']['confirmed_slots']
    assert before['governorate']=='Bizerte' and before['sector']=='textile' and before['surface_m2']==2000
    body=chat(client,utterance)
    after=body['session_state']['confirmed_slots']
    for key in ('governorate','sector','surface_m2','total_budget_dt','max_price_m2_dt','excluded_governorates'):
        assert after[key] == before[key], (key,before,after)
    assert body.get('action') not in ('knowledge','conversation_clarification'), body
    assert all(z.get('governorate_fr')=='Bizerte' for z in body.get('zones',[])), body
    text=prose(body)
    assert re.search(r'cheaper|lowest|lower.{0,20}price|moins cher|prix.{0,20}(?:bas|croissant)|ar[k5]he?s|ar5es|أرخص|ارخص',text,re.I), 'Acknowledge the requested price refinement explicitly.'
    assert re.search(r'DT\s*/\s*m[²2]|دينار\s*/\s*(?:م[²2]|متر)|dinar.{0,15}m[²2]',text,re.I), 'Explain that the comparison uses official unit prices.'
    first_zone=body['message'].find('[[ZONE:')
    if first_zone >= 0:
        assert re.search(r'DT\s*/\s*m[²2]|دينار\s*/\s*م[²2]', body['message'][:first_zone], re.I), 'Explain the price criterion before presenting options.'
    repeated=chat(client,utterance)
    assert repeated['session_state']['confirmed_slots']['governorate']=='Bizerte', 'Repeating cheaper is not approval to drop the chosen region.'
    assert all(z.get('governorate_fr')=='Bizerte' for z in repeated.get('zones',[]))


def test_explicit_anywhere_permission_can_broaden_previous_region(client):
    chat(client,KNOWN)
    body=chat(client,'Anywhere in Tunisia is fine now; show me cheaper options.')
    state=body['session_state']
    assert state['investor_profile'].get('open_regions') is True, body
    assert state['confirmed_slots']['governorate'] is None, 'A superseded region must not remain a hard requirement.'
    assert state['confirmed_slots']['sector']=='textile' and state['confirmed_slots']['surface_m2']==2000
    assert state['confirmed_slots']['total_budget_dt']==500000
    assert 'Sfax' in state['confirmed_slots']['excluded_governorates']
    assert any(z.get('governorate_fr')!='Bizerte' for z in body.get('zones',[])),body
    assert all(z.get('governorate_fr')!='Sfax' for z in body.get('zones',[])),body
