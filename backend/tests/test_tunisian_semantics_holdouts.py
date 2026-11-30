"""Independent composition cases: verified vocabulary must preserve business purpose."""
import re
import unicodedata
import pytest
from backend.tests.test_sales_discovery_analytics import client


def turn(client,text):
    result=client.post('/carte/chatbot',json={'message':text,'lang':'auto','contexte':{'session_id':'industrial-holdout','analytics_consent':False}})
    assert result.status_code==200
    body=result.json()
    assert body['action']!='safe_fallback',body
    return body


def simple(text):
    return ''.join(c for c in unicodedata.normalize('NFKD',text or '') if not unicodedata.combining(c)).lower()


@pytest.mark.parametrize('text,sector',[
    ('nheb na3mel atelier 7did fi Bizerte','mecan'),
    ('نحب نعمل مصنع صابون','chim'),
    ('nheb na3mel usine mta3 7lib','agro'),
    ('nheb na3mel atelier njara','bois'),
])
def test_material_and_process_compose_a_production_meaning(client,text,sector):
    body=turn(client,text)
    confirmed=body['session_state']['confirmed_slots']
    assert sector in simple(confirmed.get('sector')),body
    if 'Bizerte' in text:assert confirmed['governorate']=='Bizerte'
    assert confirmed['surface_m2'] is None and confirmed['total_budget_dt'] is None


@pytest.mark.parametrize('product,meaning',[('7did',r'7did|حديد|steel|iron'),('7lib',r'7lib|حليب|milk')])
def test_known_retail_product_is_acknowledged_without_inventing_a_factory(client,product,meaning):
    body=turn(client,'nheb nhel hanout nbi3 fih '+product)
    assert not body['zones'] and body['session_state']['confirmed_slots']['sector'] is None
    assert re.search(meaning,body['message'],re.I),body
    assert 'chnoua bech tbi3' not in body['message'].lower(), 'The product was already supplied.'
    info=turn(client,'What documents do I need for acquisition?')
    assert info['action'] in ('acquisition_docs_and_timeline','service_info'),info


def test_compound_spice_name_does_not_create_a_retail_shop(client):
    body=turn(client,'nheb na3mel usine ta3lib ras el hanout')
    profile=body['session_state'].get('investor_profile',{})
    assert profile.get('business_interpretation',{}).get('category') not in ('retail','food_service'),body
    assert 'chnoua bech tbi3 fih' not in body['message'].lower()


def test_negated_shop_is_not_resurrected_by_dictionary_glosses(client):
    body=turn(client,'mouch hanout, nheb na3mel usine mta3 7lib')
    assert 'agro' in simple(body['session_state']['confirmed_slots'].get('sector')),body
