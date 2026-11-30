"""Independent behavioral QA for consultative discovery (no live models or live-data writes).

This suite uses the established disposable database/ontology fixture. Evidence contains
synthetic test dialogues only; statement quality is checked separately from transport.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import pytest

from backend.tests.test_sales_discovery_analytics import client  # isolated fixture

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get('DALILA_DISCOVERY_QA_OUT', str(Path(tempfile.gettempdir())/'dalila-qualification-qa')))
OUT.mkdir(parents=True, exist_ok=True)
EVIDENCE = OUT / (os.environ.get('DALILA_DISCOVERY_QA_LABEL', 'initial') + '.jsonl')
IMPORT_HASHES = {
    str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
    for p in (
        ROOT/'backend/services/agent.py',
        ROOT/'backend/services/discovery.py',
        ROOT/'backend/services/session_state.py',
        ROOT/'backend/domain/contracts.py',
    )
    if p.exists()
}


def turn(client, text, sid, *, history=None, **extra):
    response = client.post('/carte/chatbot', json={'message':text, 'lang':'auto', 'history':history or [], 'contexte':{'session_id':sid, 'analytics_consent':False, **extra}})
    body = response.json()
    record = {'test':os.environ.get('PYTEST_CURRENT_TEST','unknown'), 'input':text, 'history':history or [], 'session_id':sid, 'http_status':response.status_code, 'import_source_hashes':IMPORT_HASHES, 'response':body}
    with EVIDENCE.open('a', encoding='utf-8') as file:
        file.write(json.dumps(record, ensure_ascii=False, default=str)+'\n')
    assert response.status_code == 200, record
    assert body.get('action') != 'safe_fallback', record
    return body


def prose(body):
    return re.sub(r'\[\[[^\]]+\]\]', '', body['message'])


def assert_one_question(body):
    assert len(re.findall(r'[?؟]', prose(body))) == 1, body


def assert_no_fabricated_requirements(body):
    slots = body['session_state']['confirmed_slots']
    for key in ('governorate','zone_name','zone_code','sector','surface_m2','total_budget_dt','max_price_m2_dt'):
        assert slots.get(key) is None, (key, slots, body)


VAGUE_PROJECTS = [
    'نحب نعمل projet.',
    'نحب نعمل مشروع.',
    'عندي فكرة مشروع',
    'nheb na3mel projet',
    'n7eb na3mel projet.',
    '3andi projet',
    'J’ai un projet.',
    'Je veux lancer un projet.',
    'I want to start a project.',
    'I have a business idea.',
    'Ich möchte ein Projekt starten.',
    'Bir proje başlatmak istiyorum.',
    'Quiero iniciar un proyecto.',
    'Vorrei avviare un progetto.',
    "I'd like to set up a factory but I don't know where to start.",
    'Je réfléchis à une activité industrielle, comment démarrer ?',
    '3andi fekra mta3 machrou3',
]


@pytest.mark.parametrize('message', VAGUE_PROJECTS)
def test_generic_project_requires_discovery_before_inventory(client, message):
    body = turn(client, message, 'vague-project')
    assert not body.get('zones'), 'Unqualified project was turned into a plot recommendation: '+json.dumps(body,ensure_ascii=False)
    assert not body.get('lots')
    assert body.get('cost_estimate') is None
    assert body.get('pdf_inputs',{}).get('surface_m2') is None
    assert not re.search(r'(?:coût|cost|التكلفة).*3000',body['message'],re.I)
    assert body.get('pending_question') == 'project', 'Ask what the project does before choosing its location or land.'
    assert_no_fabricated_requirements(body)
    assert_one_question(body)


@pytest.mark.parametrize('offer', [
    'Available: Sfax, lot 61, 3000 m² for textiles at 70 DT/m². Estimated land cost: 210000 DT.',
    '[[ZONE:931009:EL MAHRES]] Sfax, lot 61: 3000 m². [[ZONE:932119:Ras El Morj Monastir]] Lot 61: 3000 m², 70 DT/m².',
])
def test_reported_opener_does_not_accept_assistant_offers_as_requirements(client, offer):
    body=turn(client, 'نحب نعمل projet.', 'offered-only', history=[
        {'role':'user', 'content':'Hello'},
        {'role':'assistant', 'content':offer},
    ])
    assert_no_fabricated_requirements(body)
    assert not body.get('zones') and not body.get('lots'), body
    assert body.get('cost_estimate') is None
    assert body.get('pdf_inputs',{}).get('surface_m2') is None
    assert not re.search(r'(?:coût|cost|التكلفة|تكلفة).*3[ ,]?000',body['message'],re.I)
    assert body.get('pending_question')=='project'
    assert_one_question(body)


def test_yes_to_open_project_question_is_not_a_meaningful_project_answer(client):
    turn(client, 'نحب نعمل projet.', 'ambiguous-project-answer')
    body=turn(client, 'yes', 'ambiguous-project-answer')
    assert_no_fabricated_requirements(body)
    assert not body.get('zones') and body.get('cost_estimate') is None
    assert body.get('pending_question')=='project'
    assert_one_question(body)


@pytest.mark.parametrize('reply', ['200000', '3000'])
def test_unlabelled_number_after_project_question_does_not_become_area_or_money(client, reply):
    turn(client, 'نحب نعمل projet.', 'bare-number')
    body=turn(client, reply, 'bare-number')
    slots=body['session_state']['confirmed_slots']
    assert slots['surface_m2'] is None and slots['total_budget_dt'] is None, body
    assert not body.get('zones') and body.get('cost_estimate') is None
    assert_one_question(body)


@pytest.mark.parametrize('reply', ['مازلت مانعرفش', 'I do not know yet', 'Je ne sais pas encore'])
def test_unknown_project_gets_helpful_discovery_without_an_inventory_dump(client, reply):
    first=turn(client, 'I want to start a project.', 'unknown-project')
    body=turn(client, reply, 'unknown-project')
    assert not body.get('zones'), body
    assert not body['session_state']['confirmed_slots']['sector'], body
    assert body.get('pending_question') is not None, 'Keep the project discovery context when a client is unsure.'
    assert prose(body).strip() != prose(first).strip(), 'An unknown answer must not produce the exact same question loop.'
    assert_one_question(body)


def test_qualification_questions_use_answers_and_do_not_repeat_known_region(client):
    turn(client, 'I want to start a project.', 'qualification-path')
    body=turn(client, 'Textile manufacturing', 'qualification-path')
    assert body['session_state']['confirmed_slots']['sector'] == 'textile'
    assert body.get('pending_question') == 'location'
    assert not body.get('zones'), 'A sector alone is not enough to recommend unrelated locations.'
    body=turn(client, 'Sfax', 'qualification-path')
    assert body['session_state']['confirmed_slots']['governorate']=='Sfax'
    assert body.get('pending_question') in ('surface','budget')
    assert 'which governorate' not in prose(body).lower()
    assert_one_question(body)


@pytest.mark.parametrize('message', ['Textile manufacturing', 'I want to open a textile factory'])
def test_fresh_activity_statement_asks_location_before_recommending_inventory(client, message):
    body=turn(client,message,'fresh-activity')
    slots=body['session_state']['confirmed_slots']
    assert slots['sector']=='textile'
    assert slots['governorate'] is None and slots['surface_m2'] is None and slots['total_budget_dt'] is None
    assert not body.get('zones') and not body.get('lots'),'An activity statement is not permission for arbitrary national recommendations.'
    assert body.get('pending_question')=='location'
    assert_one_question(body)


def test_existing_requirements_survive_a_service_tangent(client):
    first=turn(client,'I need 2000 m² in Sfax for textiles. My land budget is 500000 DT.','service-tangent')
    before=first['session_state']['confirmed_slots']
    info=turn(client,'What documents do I need for acquisition?','service-tangent')
    assert info['action'] in ('acquisition_docs_and_timeline','service_info'),info
    after=info['session_state']['confirmed_slots']
    for key in ('governorate','surface_m2','sector','total_budget_dt'):
        assert after[key]==before[key],(key,before,after)
    refined=turn(client,'Actually make the area 2500 m².','service-tangent')
    slots=refined['session_state']['confirmed_slots']
    assert slots['surface_m2']==2500 and slots['governorate']=='Sfax' and slots['sector']=='textile'


def test_explicit_start_over_clears_previous_project_requirements(client):
    turn(client,'I need 2000 m² in Sfax for textiles. My budget is 500000 DT.','start-over')
    body=turn(client,'Start over. This is a different project.','start-over')
    assert_no_fabricated_requirements(body)
    assert not body.get('zones') and body.get('cost_estimate') is None
    assert body.get('pending_question')=='project'
    assert_one_question(body)


def test_start_over_boundary_prevents_requirements_resurrecting_from_full_history(client):
    initial='I need 2000 m² in Sfax for textiles. My budget is 500000 DT.'
    first=turn(client,initial,'history-reset')
    history=[{'role':'user','content':initial},{'role':'assistant','content':first['message']}]
    reset='Start over. This is a different project.'
    cleared=turn(client,reset,'history-reset',history=history)
    assert_no_fabricated_requirements(cleared)
    history.extend([{'role':'user','content':reset},{'role':'assistant','content':cleared['message']}])
    body=turn(client,'I am considering food processing.','history-reset',history=history)
    slots=body['session_state']['confirmed_slots']
    assert slots['governorate'] is None and slots['surface_m2'] is None and slots['total_budget_dt'] is None, body
    assert slots['sector'] != 'textile'
    assert not body.get('zones') and body.get('cost_estimate') is None
    assert body.get('pending_question')=='location'
    assert_one_question(body)


def test_excluding_confirmed_region_removes_contradictory_active_target(client):
    turn(client,'I need 2000 m² in Sfax for textiles.','exclude-region')
    body=turn(client,'I do not want Sfax anymore.','exclude-region')
    slots=body['session_state']['confirmed_slots']
    assert 'Sfax' in slots['excluded_governorates'],body
    assert slots['governorate']!='Sfax','Excluded region remains the active requested region.'
    assert all(z.get('governorate_fr')!='Sfax' for z in body.get('zones',[])),body


def test_region_alternatives_are_not_silently_confirmed_as_one(client):
    body=turn(client,'I need 2000 m² for textiles in Sfax or Ben Arous.','region-alternatives')
    slots=body['session_state']['confirmed_slots']
    alternatives=set(slots.get('governorates') or body['session_state'].get('investor_profile',{}).get('preferred_governorates') or [])
    assert slots.get('governorate') is None or {'Sfax','Ben Arous'} <= alternatives,body
    assert all(z.get('governorate_fr') in ('Sfax','Ben Arous') for z in body.get('zones',[])),body


def test_explicit_broad_browsing_is_not_blocked_by_sales_interrogation(client):
    body=turn(client,'Show me all industrial zones in Tunisia. I am just browsing.','browsing')
    assert body.get('zones'),'Explicit browsing should show factual options without forcing full qualification.'
    slots=body['session_state']['confirmed_slots']
    assert slots['surface_m2'] is None and slots['total_budget_dt'] is None


def test_user_can_allow_national_options_during_location_discovery(client):
    turn(client,'I want to start a project.','location-flexibility')
    activity=turn(client,'Textile manufacturing','location-flexibility')
    assert activity.get('pending_question')=='location'
    body=turn(client,'Anywhere in Tunisia, show me some options.','location-flexibility')
    assert body.get('zones'),'Explicit permission for national options must release the location gate.'
    assert body['session_state']['confirmed_slots']['governorate'] is None
    assert body['session_state']['confirmed_slots']['surface_m2'] is None
    assert body.get('pending_question')!='location'


@pytest.mark.parametrize('message', [
    "Sfax could work, but I haven't decided. I want a textile project.",
    "Peut-être Sfax pour mon projet textile, mais ce n'est pas encore décidé.",
    'ممكن صفاقس أما ما قررتش، نحب مشروع نسيج',
])
def test_tentative_region_does_not_become_confirmed_requirement(client, message):
    body=turn(client,message,'tentative-region')
    slots=body['session_state']['confirmed_slots']
    assert slots['governorate'] is None,'A possible region is not a confirmed location choice.'
    assert not body.get('zones'),'Resolve the stated location uncertainty before presenting tailored matches.'
    assert body.get('pending_question')=='location'
    assert re.search(r'Sfax|صفاقس',prose(body),re.I),'The clarification should acknowledge the tentative choice.'
    assert_one_question(body)


def test_declining_budget_is_respected_across_followups(client):
    first=turn(client,'I need 2000 m² in Sfax for textiles.','budget-refusal')
    assert first.get('pending_question')=='budget',first
    declined=turn(client,'I prefer not to say.','budget-refusal')
    assert declined.get('pending_question')!='budget',declined
    next_turn=turn(client,'local market','budget-refusal')
    assert next_turn.get('pending_question')!='budget'
    assert next_turn['session_state']['confirmed_slots']['total_budget_dt'] is None
    assert_one_question(next_turn)
