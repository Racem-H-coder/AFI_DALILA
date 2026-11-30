"""Independent customer-facing feasibility checks, against disposable AFI data only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile

import pytest

from backend.tests.test_sales_discovery_analytics import client

OUT = Path(os.environ.get('DALILA_FEASIBILITY_QA_OUT', str(Path(tempfile.gettempdir()) / 'dalila-feasibility-qa')))
OUT.mkdir(parents=True, exist_ok=True)


def turn(client, text, sid='feasibility'):
    response = client.post('/carte/chatbot', json={
        'message': text, 'lang': 'en',
        'contexte': {'session_id': sid, 'analytics_consent': False},
    })
    body = response.json()
    with (OUT / (os.environ.get('DALILA_FEASIBILITY_QA_LABEL', 'initial') + '.jsonl')).open('a', encoding='utf-8') as handle:
        handle.write(json.dumps({'test': os.environ.get('PYTEST_CURRENT_TEST'), 'input': text, 'status': response.status_code, 'response': body}, ensure_ascii=False, default=str) + '\n')
    assert response.status_code == 200, body
    assert body['action'] != 'safe_fallback', body
    return body


@pytest.mark.parametrize('region', ['Sfax', 'Ben Arous'])
def test_impossible_budget_is_not_silently_relaxed(client, region):
    result = turn(client, f'I need 5000 m² in {region} for textiles. My total land budget is 1000 DT.')
    assert result['session_state']['confirmed_slots']['total_budget_dt'] == 1000
    assert not result['zones'], 'Unaffordable plots must not be presented as matching this budget.'
    assert not result['lots']
    assert result['cost_estimate'] is None
    assert result['action'] == 'no_matching_lots', result
    assert 'budget' in result['message'].lower() and re.search(r'1[\s,]?000', result['message']), result
    assert len(re.findall(r'[?؟]', re.sub(r'\[\[[^\]]+\]\]', '', result['message']))) == 1, 'Ask which requirement can change after explaining that no match exists.'


def test_inherited_budget_stays_binding_when_surface_changes(client):
    turn(client, 'I need industrial land in Sfax for textiles. My total land budget is 1000 DT.')
    result = turn(client, 'I need an area of 5000 m².')
    slots = result['session_state']['confirmed_slots']
    assert slots['total_budget_dt'] == 1000 and slots['surface_m2'] == 5000
    assert not result['zones'] and result['cost_estimate'] is None, result
    assert 'budget' in result['message'].lower() and re.search(r'1[\s,]?000', result['message']), 'Report inherited constraints as well as constraints typed this turn.'


def test_maximum_unit_price_is_not_removed_by_size_fallback(client):
    result = turn(client, 'I need 5000 m² in Sfax for textiles. My maximum price is 1 DT/m².')
    slots = result['session_state']['confirmed_slots']
    assert slots['max_price_m2_dt'] == 1, result
    assert all(z.get('prix_m2_dt') is not None and 0 < z['prix_m2_dt'] <= 1 for z in result['zones']), 'A relaxed size search must retain the explicit price cap.'


def test_national_browsing_reports_the_number_of_zones_actually_shown(client):
    result = turn(client, 'Show me all available industrial zones in Tunisia. I am just browsing.')
    assert result['zones'], result
    shown = re.findall(r'\[\[ZONE:([^:]+):', result['message'])
    claim = re.search(r'I found\s+(\d+)\s+official', result['message'])
    assert claim, result['message']
    assert int(claim.group(1)) == len(shown), 'The stated result count must equal the rendered list, or explicitly explain pagination.'
    assert set(shown) == {str(z['code_zone']) for z in result['zones']}, 'Response data and displayed recommendation list must agree.'


@pytest.mark.parametrize('region', ['Sfax', 'Ben Arous'])
def test_export_preference_cannot_override_the_requested_region(client, region):
    result = turn(client, f'I need 2000 m² in {region} for textile manufacturing. I will export my products.')
    assert result['session_state']['confirmed_slots']['governorate'] == region
    assert result['session_state']['investor_profile']['export_oriented'] is True
    assert all(z.get('governorate_fr') == region for z in result['zones']), 'Proximity to an export port is a ranking preference within the requested region, not permission to search elsewhere.'


def test_price_objection_followup_keeps_the_actual_tradeoff_question(client):
    turn(client, 'I need 2000 m² in Sfax for textiles. My total land budget is 600000 DT.')
    objection = turn(client, 'It is too expensive.')
    assert objection.get('pending_question') == 'tradeoff', 'A tradeoff question must become the active pending question.'
    clarified = turn(client, 'yes')
    assert clarified.get('pending_question') == 'tradeoff'
    assert not clarified['zones'] and clarified['cost_estimate'] is None
    assert 'which' in clarified['message'].lower() and 'budget' in clarified['message'].lower(), 'A vague yes must clarify the tradeoff, rather than restart project qualification.'
    adjusted = turn(client, 'My new land budget is 800000 DT.')
    assert adjusted['session_state']['confirmed_slots']['total_budget_dt'] == 800000
    assert adjusted.get('pending_question') != 'tradeoff', 'An explicit adjusted constraint resolves the tradeoff question.'
