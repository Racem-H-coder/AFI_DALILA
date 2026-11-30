"""Reported numeric follow-ups, area corrections and truthful near-match advice."""
import json
import os
from pathlib import Path
import re
import tempfile

import pytest

from backend.tests.test_sales_discovery_analytics import client
from backend.db.queries import search_lots


def chat(client, message, sid='constraint-refinements', history=None):
    response = client.post('/carte/chatbot', json={'message': message, 'lang': 'auto',
        'history': history or [], 'contexte': {'session_id': sid, 'analytics_consent': False}})
    body = response.json()
    out = Path(os.environ.get('DALILA_SEMANTICS_QA_OUT', tempfile.gettempdir()))
    with (out / 'constraint_cases.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'test': os.environ.get('PYTEST_CURRENT_TEST'), 'input': message,
                                 'response': body}, ensure_ascii=False) + '\n')
    assert response.status_code == 200 and body.get('action') != 'safe_fallback', body
    return body


def slots(body):
    return body['session_state']['confirmed_slots']


KNOWN = 'I need 250 m² in Sfax for textile manufacturing. My land budget is 10000 DT.'


def test_plain_number_answers_the_budget_question(client):
    first = chat(client, 'I need 250 m² in Sfax for textile manufacturing')
    assert first['pending_question'] == 'budget'
    body = chat(client, '10000')
    assert slots(body)['total_budget_dt'] == 10000 and slots(body)['surface_m2'] == 250
    assert body['action'] == 'no_matching_lots'
    assert not re.search(r'did not understand|ne.*compris|ma fhemt', body['message'], re.I)


@pytest.mark.parametrize('correction', [
    '100 metre au carre', '100 mètres au carré', '100 metres carres',
    '100 m²', '100 square meters', '100 متر مربع',
])
def test_latest_area_overrides_old_area_and_survives_next_turn(client, correction):
    chat(client, KNOWN)
    body = chat(client, correction)
    assert slots(body)['surface_m2'] == 100, body
    assert slots(body)['total_budget_dt'] == 10000 and slots(body)['governorate'] == 'Sfax'
    assert body['action'] == 'no_matching_lots'
    repeated = chat(client, 'sfax', history=[{'role':'user','content':KNOWN},
        {'role':'assistant','content':body['message']}, {'role':'user','content':correction}])
    assert slots(repeated)['surface_m2'] == 100 and slots(repeated)['total_budget_dt'] == 10000


@pytest.mark.parametrize('price', ['100 DT/m²', '100 dinars par metre carre', '100 dt par metre au carre'])
def test_price_per_square_metre_never_overwrites_area(client, price):
    chat(client, KNOWN)
    body = chat(client, price)
    assert slots(body)['surface_m2'] == 250 and slots(body)['total_budget_dt'] == 10000
    assert slots(body)['max_price_m2_dt'] == 100, body


@pytest.mark.parametrize('message,language', [
    (KNOWN, 'en'),
    ('Je cherche un terrain de 250 m² à Sfax pour le textile. Mon budget est 10000 DT.', 'fr'),
    ('nheb ardh 250 m² fi Sfax khiyata budget 10000 DT', 'tn'),
])
def test_no_exact_match_explains_actual_local_alternatives_and_budget_gap(client, message, language):
    body = chat(client, message)
    assert body['action'] == 'no_matching_lots' and not body['zones'] and not body['lots']
    assert slots(body)['surface_m2'] == 250 and slots(body)['total_budget_dt'] == 10000
    assert slots(body)['governorate'] == 'Sfax' and body['detected_lang'] == language
    options = body.get('alternatives') or []
    assert options, 'Do not end at no match: compare real local plots with their actual acquisition cost.'
    inventory = search_lots(governorate='Sfax', min_surface=100, limit=200, include_hidden=True)['zones']
    actual = {(z['code_zone'], str(lot['lot_num'])): (z, lot)
              for z in inventory for lot in z['matching_lots']}
    for option in options:
        z, lot = actual[option['code_zone'], str(option['lot_num'])]
        assert option['governorate_fr'] == 'Sfax'
        assert option['surface_m2'] == lot['surface_m2']
        assert option['estimated_cost_dt'] == round(lot['surface_m2'] * float(z['prix_m2_dt']), 2)
        assert option['budget_gap_dt'] == max(0, round(option['estimated_cost_dt'] - 10000, 2))
        assert option['area_delta_m2'] == round(option['surface_m2'] - 250, 1)
        assert option['is_exact_match'] is False and option['eligibility_verified'] is False
    assert re.search(r'budget|mizaniya|ميزاني', body['message'], re.I)
    assert body['pending_question'] == 'tradeoff'
    assert len(re.findall(r'[?؟]', body['message'])) == 1, body['message']
    if min(option['estimated_cost_dt'] for option in options) > 20000:
        assert re.search(r'workshop|atelier|rental|location|local bel kre', body['message'], re.I)
    if language == 'tn':
        assert not body['message'].startswith('Aucun'), 'Arabizi replies must stay in Tunisian.'


def test_full_land_refinement_keeps_numeric_answers_and_corrected_region(client):
    chat(client, 'ahla bik')
    initial = chat(client, 'nheb ardh')
    assert initial['pending_question'] == 'project'
    project = chat(client, 'khiyata')
    assert project['pending_question'] == 'location'
    location = chat(client, 'nhebfi bizerte')
    assert location['pending_question'] == 'surface'
    area = chat(client, '250')
    assert slots(area)['surface_m2'] == 250 and area['pending_question'] == 'budget'
    budget = chat(client, '10000')
    assert slots(budget)['total_budget_dt'] == 10000
    sfax = chat(client, 'fi sfax')
    assert slots(sfax)['governorate'] == 'Sfax' and slots(sfax)['surface_m2'] == 250
    revised = chat(client, '100 metre au carre')
    assert slots(revised)['surface_m2'] == 100 and slots(revised)['total_budget_dt'] == 10000
    final = chat(client, 'sfax')
    assert slots(final)['surface_m2'] == 100 and slots(final)['governorate'] == 'Sfax'


def test_greeting_is_recognized_as_tunisian(client):
    body = chat(client, 'ahla bik')
    assert body['action'] == 'small_talk' and body['detected_lang'] == 'tn'
    assert 'Dalila' in body['message']


def test_shop_does_not_generate_fishing_inferences(client):
    for message in ('nheb nhel hanout', 'le hanout kaskroutet'):
        body = chat(client, message)
        reasoning = body['ontology_reasoning']
        assert 'APIA' not in reasoning.get('inferred_organisms', [])
        assert not any(c['local_name'] == 'SecteurPeche' for c in reasoning['matched_concepts'])


def test_explicit_fish_sector_keeps_its_grounded_ontology_evidence(client):
    body = chat(client, 'nheb usine sardina fi Bizerte')
    assert any(c['local_name'] == 'SecteurPeche' for c in body['ontology_reasoning']['matched_concepts'])
    assert 'APIA' in body['ontology_reasoning']['inferred_organisms']


@pytest.mark.parametrize('cap', [20, 40])
def test_alternatives_preserve_explicit_unit_price_cap_and_region(client, cap):
    body = chat(client, KNOWN + f' Maximum unit price: {cap} DT/m².')
    assert body['action'] == 'no_matching_lots'
    assert slots(body)['max_price_m2_dt'] == cap and slots(body)['total_budget_dt'] == 10000
    assert all(option['prix_m2_dt'] <= cap and option['governorate_fr'] == 'Sfax'
               for option in body.get('alternatives', []))
    if not body.get('alternatives'):
        assert re.search(r'no priced|aucune alternative|ma fammech alternative', body['message'], re.I)
    assert slots(body)['surface_m2'] == 250 and body['pending_question'] == 'tradeoff'


def test_unasked_number_during_tradeoff_does_not_guess_which_constraint_to_change(client):
    chat(client, KNOWN)
    body = chat(client, '100')
    assert slots(body)['surface_m2'] == 250 and slots(body)['total_budget_dt'] == 10000
    assert slots(body)['governorate'] == 'Sfax'
    assert body['action'] == 'conversation_clarification'
    assert re.search(r'budget|area|surface|superficie', body['message'], re.I)
    assert not re.search(r'couldn.t understand|gibberish', body['message'], re.I)


def test_dominated_large_expensive_parcel_does_not_overwhelm_low_budget_advice(client):
    body = chat(client, KNOWN)
    options = body['alternatives']
    for option in options:
        assert not any(other['estimated_cost_dt'] <= option['estimated_cost_dt']
                       and abs(other['area_delta_m2']) <= abs(option['area_delta_m2'])
                       and (other['estimated_cost_dt'] < option['estimated_cost_dt']
                            or abs(other['area_delta_m2']) < abs(option['area_delta_m2']))
                       for other in options)


def test_advice_retains_dinar_millime_precision_in_rates_and_budget():
    from backend.services.constraint_advice import render_no_match_advice
    text = render_no_match_advice([], lang='en', script='latin', location='Sfax',
                                 surface=100, budget=10000.125, max_price=45.375, next_question='tradeoff')
    assert '10 000.125 DT' in text and '45.375 DT/m²' in text
