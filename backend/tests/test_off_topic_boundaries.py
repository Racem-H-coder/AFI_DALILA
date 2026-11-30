"""Clear unrelated questions need an AFI scope response, without losing discovery state."""
import json
import os
from pathlib import Path
import re
import tempfile

import pytest

from backend.tests.test_sales_discovery_analytics import client


def chat(client, message, lang='auto', sid='off-topic-boundary'):
    response = client.post('/carte/chatbot', json={'message': message, 'lang': lang,
        'contexte': {'session_id': sid, 'analytics_consent': False}})
    body = response.json()
    out = Path(os.environ.get('DALILA_SCOPE_QA_OUT', tempfile.gettempdir()))
    with (out / 'cases.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'test': os.environ.get('PYTEST_CURRENT_TEST'), 'input': message,
                                 'response': body}, ensure_ascii=False) + '\n')
    assert response.status_code == 200 and body.get('action') != 'safe_fallback', body
    return body


SCOPE_MARKERS = {
    'fr': r'hors.*(?:domaine|périmètre|cadre)|pas mon domaine|sort.*(?:domaine|cadre)|en dehors',
    'en': r'outside|out of.*scope|not.*(?:domain|special)',
    'tn': r'mouch.*ikhtisasi|barra.*ikhtisasi',
    'ar': r'خارج|موش من اختصاصي',
    'de': r'außerhalb|ausserhalb|nicht.*(?:bereich|zuständig)',
    'es': r'fuera|no.*(?:ámbito|competencia)',
}


@pytest.mark.parametrize('message,lang,expected', [
    ('c qui superman', 'auto', 'fr'),
    ("c'est qui Superman ?", 'fr', 'fr'),
    ('superman c qui', 'fr', 'fr'),
    ('c qui supermaan', 'fr', 'fr'),
    ('Qui est Batman ?', 'fr', 'fr'),
    ("c quoi Harry Potter", 'fr', 'fr'),
    ('Raconte-moi l’histoire de Superman.', 'fr', 'fr'),
    ('Who is Superman?', 'en', 'en'),
    ('What is the plot of Superman?', 'en', 'en'),
    ('Tell me about Superman in 1978.', 'en', 'en'),
    ('Could you please tell me who Superman is and what his powers are in the comics?', 'en', 'en'),
    ('AFI, tell me who Superman is.', 'en', 'en'),
    ('chkoun superman', 'tn', 'tn'),
    ('chkoun batman', 'tn', 'tn'),
    ('شكون سوبرمان', 'ar', 'ar'),
    ('نحب نعرف شكون سوبرمان', 'ar', 'ar'),
    ('من هو باتمان؟', 'ar', 'ar'),
    ('Was ist Superman?', 'de', 'de'),
    ('¿Quién es Batman?', 'es', 'es'),
    ('c quoi la photosynthèse', 'fr', 'fr'),
    ('Who is Einstein?', 'en', 'en'),
    ('Why is the sky blue?', 'en', 'en'),
])
def test_clear_off_topic_explains_afi_scope(client, message, lang, expected):
    body = chat(client, message, lang)
    assert body['action'] == 'out_of_scope', body
    assert not body['zones'] and not body['lots'] and not body.get('alternatives'), body
    text = re.sub(r'\[\[[^\]]*\]\]', '', body['message'])
    assert re.search(r'AFI|الوكالة', text, re.I), text
    assert re.search(r'Dalila|دليلة', text, re.I), text
    assert re.search(SCOPE_MARKERS[expected], text, re.I), text
    assert not re.search(r'Clark Kent|Krypton', text, re.I), 'Do not answer the unrelated trivia.'


def test_off_topic_detour_preserves_budget_question_and_land_requirements(client):
    first = chat(client, 'I need 250 m² in Sfax for textile manufacturing', 'en')
    assert first['pending_question'] == 'budget'
    before = first['session_state']['confirmed_slots']
    detour = chat(client, 'Who is Superman in Bizerte in 1978?', 'en')
    assert detour['action'] == 'out_of_scope' and not detour['zones']
    after = detour['session_state']['confirmed_slots']
    for key in ('governorate','zone_name','surface_m2','sector','total_budget_dt','max_price_m2_dt','near_commodity','excluded_governorates'):
        assert after[key] == before[key], (key,before,after)
    assert detour['pending_question'] == 'budget'
    final = chat(client, '10000', 'en')
    slots = final['session_state']['confirmed_slots']
    assert slots['governorate'] == 'Sfax' and slots['surface_m2'] == 250 and slots['total_budget_dt'] == 10000
    assert final['action'] == 'no_matching_lots'


def test_off_topic_detour_does_not_replace_shop_product_discovery(client):
    first = chat(client, 'nheb nhel hanout', 'tn')
    assert first['pending_question'] == 'business_products'
    meaning = first['session_state']['investor_profile']['business_interpretation']
    detour = chat(client, 'chkoun superman', 'tn')
    assert detour['action'] == 'out_of_scope'
    assert detour['pending_question'] == 'business_products'
    assert detour['session_state']['investor_profile']['business_interpretation'] == meaning
    resume = chat(client, 'kaskroutet', 'tn')
    assert re.search(r'kaskrout|sandwich', resume['message'], re.I)
    assert resume['pending_question'] == 'business_operation' and not resume['zones']


@pytest.mark.parametrize('message', [
    "c qui l'AFI", 'c quoi ANPE', 'c quoi APII', "Qui est le directeur de l'AFI ?",
    'nheb nhel hanout', 'production de films plastiques pour emballage',
    'nheb nhel supermarche',
    'nheb nhel hanout Batman',
    'nheb nhel garage Superman',
    'نحب نعمل مشروع اسمو Superman',
    'شركة Batman',
    'نحب معلومات على مؤسسة Superman',
    'We manufacture Superman toys and need 2000 m² in Bizerte.',
    'Je cherche un terrain industriel pour une entreprise appelée Superman.',
    'We manufacture steel parts for a company called Batman.',
    'nheb machine 500 newton pour mon atelier',
])
def test_afi_and_business_context_are_not_rejected(client, message):
    body = chat(client, message)
    assert body['action'] != 'out_of_scope', body


def test_unknown_fragment_stays_a_clarification(client):
    body = chat(client, 'zargloub')
    assert body['action'] == 'conversation_clarification'
