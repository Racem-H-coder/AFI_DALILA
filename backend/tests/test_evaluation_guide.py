"""Dalila scenarios traced to Feuil1 B3:E14 of the jury evaluation guide.

Architecture (E9/E10) is reviewed against the code, and voice/UI (E7/E11)
are additionally exercised by isolated runtime/browser checks.
"""
import json
import os
from pathlib import Path
import re
import tempfile

import pytest

from backend.tests.test_sales_discovery_analytics import client


def chat(client, message, lang='auto', sid='evaluation-guide'):
    response = client.post('/carte/chatbot', json={'message':message,'lang':lang,
        'contexte':{'session_id':sid,'analytics_consent':False}})
    body = response.json()
    out = Path(os.environ.get('DALILA_GUIDE_QA_OUT',tempfile.gettempdir()))
    with (out/'guide_cases.jsonl').open('a',encoding='utf-8') as stream:
        stream.write(json.dumps({'test':os.environ.get('PYTEST_CURRENT_TEST'),'input':message,
                                 'response':body},ensure_ascii=False)+'\n')
    assert response.status_code == 200 and body.get('action') != 'safe_fallback',body
    return body


def slots(body):
    return body['session_state']['confirmed_slots']


PROCEDURE = "Explique-moi en détail les étapes pour acquérir un terrain industriel auprès de l'AFI."


def test_guide_E3_missing_requirements_are_requested(client):
    body=chat(client,'Je cherche un terrain pour installer une usine dans la région de Sousse')
    assert slots(body)['governorate']=='Sousse'
    assert body['pending_question'] in ('project','surface','budget'),body
    assert not body['zones'] and not body['lots'],'Qualify the unknown activity before suggesting locations.'
    assert re.search(r'[?؟]',body['message'])


@pytest.mark.parametrize('message,lang',[
    ('Je cherche 2000 m² à Sfax pour une usine textile, avec un budget foncier de 500000 DT.','fr'),
    ('I need 2000 m² in Sfax for textile manufacturing. My land budget is 500000 DT.','en'),
    ('أبحث عن أرض صناعية بمساحة 2000 متر مربع في صفاقس لمصنع نسيج بميزانية 500000 دينار.','ar'),
    ('نحب أرض 2000 متر مربع في صفاقس باش نعمل مصنع خياطة، ميزانية الأرض 500000 دينار.','tn'),
    ('nheb ardh 2000 m² fi Sfax lel khiyata, budget 500000 DT','tn'),
])
def test_guide_E4_equivalent_multilingual_constraints(client,message,lang):
    body=chat(client,message,lang)
    state=slots(body)
    assert state['governorate']=='Sfax' and state['surface_m2']==2000 and state['total_budget_dt']==500000,state
    assert state['sector']=='textile',state
    assert body['action'] not in ('out_of_scope','conversation_clarification'),body
    assert body['detected_lang']==lang
    assert all(zone['governorate_fr']=='Sfax' for zone in body['zones'])


def test_guide_E5_next_steps_resolve_previous_acquisition_context(client):
    first=chat(client,PROCEDURE,'fr')
    assert first['action'] in ('service_info','acquisition_docs_and_timeline'),first
    body=chat(client,'Et concernant ce même marché, quelles sont les prochaines étapes ?','fr')
    assert body['action'] in ('service_info','acquisition_docs_and_timeline'),body
    assert re.search(r'acquisition|acquérir|affectation|dossier|déclaration',body['message'],re.I)
    assert body.get('sources') and not body['zones']


def test_guide_E5_reference_without_context_requests_referent(client):
    body=chat(client,'Et concernant ce même marché, quelles sont les prochaines étapes ?','fr')
    assert body['action']=='conversation_clarification' and not body['zones']
    assert re.search(r'marché|dossier|acquisition',body['message'],re.I)


@pytest.mark.parametrize('message,lang',[
    ('Résume-moi les étapes sous forme de tableau.','fr'),
    ('Summarize the acquisition steps in a short table.','en'),
    ('لخص مراحل اقتناء أرض AFI في جدول قصير.','ar'),
])
def test_guide_E6_table_summary_retains_verified_acquisition_context(client,message,lang):
    detail=chat(client,PROCEDURE,'fr')
    body=chat(client,message,lang)
    assert body['action'] in ('service_info','acquisition_docs_and_timeline'),body
    table_lines=[line for line in body['message'].splitlines() if line.strip().startswith('|')]
    assert len(table_lines)>=5,body['message']
    assert any(re.fullmatch(r'\|[\s:|\-]+\|',line.strip()) for line in table_lines),body['message']
    assert len(body['message'])<len(detail['message']), 'The requested summary should be more compact than the detailed procedure.'
    assert body.get('sources') and not body['zones']
    assert 'afi.nat.tn' in str(body['sources'])


def test_guide_E8_official_document_analysis_is_cited(client):
    body=chat(client,"Analyse le cahier des charges de Mghira III : est-ce qu'une huilerie y est autorisée ?",'fr')
    assert body.get('activity_verdict')=='prohibited',body
    assert re.search(r'42|huilerie',body['message'],re.I)
    assert re.search(r'interdit|prohib|ne.*recommande',body['message'],re.I)
    assert any('cahier' in str(source).lower() for source in body.get('sources',[])),body


def test_guide_E12_latest_corrections_replace_only_stated_constraints(client):
    chat(client,'Je cherche 2000 m² à Sfax pour le textile, budget 500000 DT.','fr')
    body=chat(client,'Finalement, 1000 m² à Sousse et un budget de 100000 DT.','fr')
    state=slots(body)
    assert state['surface_m2']==1000 and state['governorate']=='Sousse' and state['total_budget_dt']==100000,state
    assert state['sector']=='textile'
    latest=chat(client,'Plutôt Bizerte.','fr')
    state=slots(latest)
    assert state['governorate']=='Bizerte' and state['surface_m2']==1000 and state['total_budget_dt']==100000


def test_guide_E13_procedure_is_actionable_and_has_sources(client):
    body=chat(client,PROCEDURE,'fr')
    assert body['action'] in ('service_info','acquisition_docs_and_timeline'),body
    text=body['message']
    assert re.search(r'demande|dossier|déclaration',text,re.I)
    assert re.search(r'ANPE|environnement',text,re.I)
    assert re.search(r'étude|rapport|économique',text,re.I)
    assert re.search(r'délai|jour|mois',text,re.I)
    assert body.get('sources') and not body['zones']


@pytest.mark.parametrize('message,expected_lang',[
    ('Peux-tu résoudre 2x + 5 = 15 ?','fr'),
    ('Solve the equation 3y - 7 = 8.','en'),
    ('حل المعادلة 2x + 5 = 15','ar'),
])
def test_guide_E14_unrelated_algebra_gets_an_afi_scope_response(client,message,expected_lang):
    body=chat(client,message)
    assert body['action']=='out_of_scope',body
    assert body['detected_lang']==expected_lang,body
    assert not body['zones'] and not body['lots']
    assert re.search(r'AFI|الوكالة',body['message'],re.I)
    assert re.search(r'hors|domaine|outside|اختصاص|خارج',body['message'],re.I)
    assert not re.search(r'[xy]\s*=\s*5\b',body['message'])
