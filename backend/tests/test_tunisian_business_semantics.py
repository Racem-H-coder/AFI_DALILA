"""Compositional Tunisian business meanings; isolated data and no live model calls."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

import pytest

from backend.tests.test_sales_discovery_analytics import client

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get('DALILA_SEMANTICS_QA_OUT', str(ROOT/'backend/.qa_tmp/semantics_evidence')))
HASHES = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'backend/services/agent.py',ROOT/'backend/services/discovery.py',ROOT/'backend/services/business_semantics.py') if p.exists()}
RETAIL = r'hanout|7anout|h anout|حانوت|دكان|محل|magasin|boutique|commerce|retail|shop|store'
FOOD = r'kaskr|casse.cro[uû]te|sandwich|snack|restaura|كسكروت|كاسكروت|سندوي|سندوت|مأكولات'
GENERIC_MENU = r'are you looking for land.*comparing costs|cherchez-vous un terrain.*coûts|t7eb ardh.*koufla|تحب أرض.*الكلفة'


def chat(client,message,sid='business-semantics'):
    response=client.post('/carte/chatbot',json={'message':message,'lang':'auto','contexte':{'session_id':sid,'analytics_consent':False}})
    body=response.json()
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/(os.environ.get('DALILA_SEMANTICS_QA_LABEL','run')+'.jsonl')).open('a',encoding='utf8') as stream:
        stream.write(json.dumps({'test':os.environ.get('PYTEST_CURRENT_TEST'),'input':message,'status':response.status_code,'hashes':HASHES,'response':body},ensure_ascii=False)+'\n')
    assert response.status_code==200 and body.get('action')!='safe_fallback',body
    return body


def prose(body):
    return re.sub(r'\[\[[^\]]+\]\]','',body['message'])


def focused(body,meaning):
    text=prose(body)
    assert re.search(meaning,text,re.I),'Acknowledge the actual business meaning: '+text
    assert not re.search(GENERIC_MENU,text,re.I),'An unrelated intent menu loses the business request.'
    assert len(re.findall(r'[?؟]',text))==1,'Ask one focused question: '+text


def not_industrial(body):
    assert not body.get('zones') and not body.get('lots') and body.get('cost_estimate') is None,body
    assert body['session_state']['confirmed_slots']['sector'] is None,'Retail/service activity must not become a confirmed manufacturing sector.'


@pytest.mark.parametrize('message,meaning',[
    ('nheb nhel hanout',RETAIL),
    ('n7eb n7el 7anout',RETAIL),
    ('nheb nhel h anout',RETAIL),
    ('نحب نحل حانوت',RETAIL),
    ('n7ebn7el boutique',RETAIL),
    ('نحب نفتح محل',RETAIL),
    ('nheb nhel hanout kaskroutet',FOOD),
    ('n7eb n7el 7anout kaskrout',FOOD),
    ('نحب نحل حانوت كسكروت',FOOD),
    ('nheb nhel snack mta3 sandwich',FOOD),
    ('je veux ouvrir hanout de kaskroutet',FOOD),
    ('nheb nhel hanout nbi3 fih dbach',RETAIL),
    ('نحب نحل حانوت نبيع فيه دبش',RETAIL),
    ('nheb nhel garage mécanique réparation karhba',r'garage|repair|répar|تصليح|ڨاراج|garaj'),
    ('نحب نحل ڨاراج تصليح كراهب',r'garage|repair|répar|تصليح|ڨاراج|garaj'),
    ('nheb hanout nbi3 fih khobz',r'bread|pain|khobz|خبز'),
    ('نحب حانوت نبيع فيه خبز',r'bread|pain|khobz|خبز'),
])
def test_retail_or_service_is_understood_without_false_industrial_recommendations(client,message,meaning):
    body=chat(client,message)
    not_industrial(body)
    focused(body,meaning)
    slots=body['session_state']['confirmed_slots']
    assert slots['governorate'] is None and slots['surface_m2'] is None and slots['total_budget_dt'] is None


@pytest.mark.parametrize('message,sectors',[
    ('nheb atelier khyata nsanna3 fih dbach',{'textile'}),
    ('نحب ورشة خياطة نصنع فيها ملابس',{'textile'}),
    ('nheb usine mécanique nsanna3 fiha pièces auto',{'mécanique','mecanique','mechanical','mechanical_electronics'}),
    ('نحب مصنع لصناعة قطع غيار السيارات',{'mécanique','mecanique','mechanical','mechanical_electronics'}),
    ('nheb usine agroalimentaire pour produire des sandwichs emballés',{'agroalimentaire','conserverie'}),
    ('nheb usine agroalimentaire nsanna3 fiha khobz industriel',{'agroalimentaire'}),
    ('nheb makhzen stockage w logistique',{'logistique','logistics'}),
])
def test_actual_production_and_logistics_are_distinguished_from_retail(client,message,sectors):
    body=chat(client,message)
    slots=body['session_state']['confirmed_slots']
    assert slots['sector'] in sectors,body
    assert slots['governorate'] is None and slots['surface_m2'] is None and slots['total_budget_dt'] is None
    assert not body.get('zones'),'Ask for missing requirements before recommending industrial locations.'
    focused(body,r'proje|machrou3|activité|activity|région|region|wilaya|zone|production|مشروع|نشاط|ولاية|جهة|صناع')


@pytest.mark.parametrize('first,correction,meaning',[
    ('nheb nhel hanout','le hanout kaskroutet',FOOD),
    ('nheb nhel hanout','لا، حانوت كسكروت',FOOD),
    ('nheb usine textile','mech usine, hanout nbi3 dbach',RETAIL),
])
def test_correction_updates_business_meaning_instead_of_repeating_generic_menu(client,first,correction,meaning):
    previous=chat(client,first)
    body=chat(client,correction)
    not_industrial(body)
    focused(body,meaning)
    assert prose(body)!=prose(previous),'The correction must update the response.'


def test_unknown_business_word_gets_focused_help_instead_of_generic_loop(client):
    first=chat(client,'nheb nhel zargloub')
    body=chat(client,'zargloub')
    for answer in (first,body):
        not_industrial(answer)
        focused(answer,r'zargloub|activité|activity|business|proje|machrou3|نشاط|مشروع|تعمل|ta3mel')
    assert prose(body)!=prose(first),'Rephrase or offer business examples when the unknown word is repeated.'


def test_business_correction_preserves_explicit_numbers_and_region(client):
    chat(client,'I need 2000 m² in Bizerte for textiles. My land budget is 500000 DT.')
    body=chat(client,'le mech usine, nheb hanout kaskroutet')
    not_industrial(body)
    focused(body,FOOD)
    slots=body['session_state']['confirmed_slots']
    assert slots['governorate']=='Bizerte' and slots['surface_m2']==2000 and slots['total_budget_dt']==500000,slots


def test_explicit_non_factory_intent_keeps_stated_budget_and_location(client):
    body=chat(client,'nheb nhel hanout, mech usine, fi Bizerte. budget 50000 DT.')
    not_industrial(body)
    focused(body,RETAIL)
    slots=body['session_state']['confirmed_slots']
    assert slots['governorate']=='Bizerte' and slots['total_budget_dt']==50000 and slots['surface_m2'] is None


@pytest.mark.parametrize('message,kind',[
    ('Show me industrial zones in Bizerte','browse'),
    ('What documents do I need for acquisition?','documents'),
    ('I need industrial land in Sfax for textile manufacturing, 2000 m²','industrial'),
])
def test_existing_afi_search_and_services_remain_available(client,message,kind):
    body=chat(client,message)
    if kind=='documents':
        assert re.search(r'documents|pièces|وثائق',prose(body),re.I)
        assert re.search(r'acquisition|اقتناء|APII|TIA',prose(body),re.I)
    else:
        assert body.get('zones'),body
        expected='Bizerte' if kind=='browse' else 'Sfax'
        assert all(z.get('governorate_fr')==expected for z in body['zones']),body
