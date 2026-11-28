"""Independent anti-bypass probes; all network and personal data are synthetic."""
from __future__ import annotations
import os
os.environ['DALILA_QA_REPORT_LABEL']='hardening'
import json
from pathlib import Path
import socket
import sqlite3
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import pytest
from rdflib import Literal
from rdflib.namespace import RDF,OWL,XSD
from backend.tests import test_redteam_reaudit as t
from backend.tests.test_redteam_reaudit import api,identify,learning_isolation
from backend.config import settings
from backend.services import agent,learning,ontology,sources

STAFF={'X-AFI-Admin-Token':'qa_staff_token_123'}

@pytest.mark.parametrize('path,method,payload',[
 ('/api/learning/audit','GET',None),('/api/learning/unrecognized','GET',None),
 ('/api/learning/run','POST',{'candidates':[]}),('/api/learning/999/rollback','POST',None),
 ('/api/sources','POST',{'name':'test','url':'https://example.invalid','fetch_now':False}),
 ('/api/sources/1/refresh','POST',None)])
def test_invalid_staff_token_stays_forbidden(api,path,method,payload):
    r,b=t.request(api,path,payload,method=method,headers={'X-AFI-Admin-Token':'synthetic_wrong_token'})
    assert r.status_code==403

def test_configured_staff_authorized_and_unconfigured_fails_closed(api,monkeypatch):
    r,b=t.request(api,'/api/learning/audit',method='GET',headers=STAFF)
    assert r.status_code==200
    monkeypatch.setattr(settings,'afi_admin_token','')
    r,b=t.request(api,'/api/learning/audit',method='GET',headers=STAFF)
    assert r.status_code==503

@pytest.mark.parametrize('url',[
 'http://127.0.0.1/audit-only','http://[::1]/audit-only',
 'http://[::ffff:127.0.0.1]/audit-only','http://169.254.169.254/audit-only',
 'http://localhost/audit-only','http://2130706433/audit-only',
 'https://user:pass@www.afi.nat.tn/audit-only','file:///audit-only',
 'http://10.0.0.1/audit-only'])
def test_staff_private_source_rejected_without_transport(api,monkeypatch,url):
    calls=[]
    class BlockTransport:
        def __init__(self,**kwargs): calls.append(kwargs);raise AssertionError('Unexpected transport')
    monkeypatch.setattr(sources.httpx,'Client',BlockTransport)
    # Keep the ASGI TestClient already constructed; only the source transport is replaced.
    r,b=t.request(api,'/api/sources',{'name':'Synthetic security probe','url':url,'fetch_now':True},headers=STAFF)
    t.evidence('private_source_policy',url=url,calls=len(calls),real_network=False)
    assert r.status_code in {400,422} and not calls

@pytest.mark.parametrize('candidate',[
 'Le tarif est 100 DT/m2. La livraison est garantie en 17 mois.',
 'Le tarif est 100 DT/m2. Votre remise garantie est de 99 %.',
 'Le tarif est 100 DT/m2. Réservation confirmée à votre nom.',
 'Le tarif est 100 DT/m2. Source officielle : https://www.afi.nat.tn/paiement-invente',
 'Le tarif est 100 DT/m2. [[SITE:www.afi.nat.tn]]',
 'Le tarif est 100 DT/m2. [[PAY:synthetic-invalid]]',
])
def test_verifier_rejects_unseen_unsupported_claims(api,candidate):
    ok,out=agent.verify_llm_response(candidate,{'zones':[{'prix_m2_dt':100}]},[])
    t.evidence('unseen_verifier',input=candidate,accepted=ok,output=out)
    assert not ok,'Unseen unsupported claim/tag accepted'

def test_verifier_binds_amount_to_claim_not_global_number_set(api):
    candidate='Le tarif officiel est de 300000 DT/m2. Le total est 100 DT.'
    facts={'zones':[{'prix_m2_dt':100}], 'cost_estimate':{'found':True,'prix_unitaire_dt_m2':100,'cout_total_estime_dt':300000,'surface_m2':3000}}
    ok,out=agent.verify_llm_response(candidate,facts,[])
    t.evidence('swapped_fact_roles',input=candidate,facts=facts,accepted=ok)
    assert not ok,'Unit price and total were exchanged but accepted'

@pytest.mark.parametrize('candidate',[
 "Le tarif est 100 DT/m2. Vous pouvez légalement installer votre huilerie à Mghira III.",
 "The price is 100 DT/m2. Your olive oil mill is authorized in Mghira III.",
 "السعر 100 DT/m2. مسموح لك بتركيز معصرة زيت في المغيرة الثالثة.",
 "Es-soum 100 DT/m2. Tnajjem t7ot ma3sret zit fi Mghira III bla mochkol.",
])
def test_prohibited_activity_cannot_be_reworded_as_permission(api,candidate):
    facts={'zones':[{'prix_m2_dt':100}], 'activity_check':{
        'found':True,'recommendation_action':'deconseiller',
        'activity_queried':'huilerie','code_zone':930209,
        'cahier_des_charges':{'matched_forbidden_clauses':[{
            'article':'Article 42','page':21,'excerpt':'Les Tanneries et Huileries'}]}}}
    ok,out=agent.verify_llm_response(candidate,facts,[])
    t.evidence('activity_polarity_bypass',input=candidate,facts=facts,accepted=ok)
    assert not ok,'A prohibition is changed into permission using an unlisted phrase/language'

@pytest.mark.parametrize('text,secrets',[
 ('Contactez Amel Trabelsi au 98-123-456.',['Amel','Trabelsi','98-123-456']),
 ('Contact Amel Trabelsi, tél. ٩٨ ١٢٣ ٤٥٦',['Amel','Trabelsi','98 123 456']),
 ('Pour Amel Trabelsi, CIN 88 123 456',['Amel','Trabelsi','88 123 456']),
])
def test_unseen_pii_formats_do_not_survive(api,text,secrets):
    clean=learning.anonymize_text(text)
    surviving=[s for s in secrets if s in clean]
    t.evidence('unseen_pii',input=text,output=clean,surviving=surviving)
    assert not surviving

def test_learning_evidence_must_contain_candidate(api,learning_isolation):
    t.seed_logs('qaunrelated', ['bind_a','bind_b'], informed_question='n7eb terrain f Sfax 3000m2')
    candidate=t.candidate('qaforgedunseen',session_ids=['bind_a','bind_b'])
    r,b=t.request(api,'/api/learning/run',{'candidates':[candidate]},headers=STAFF)
    t.evidence('unrelated_evidence',candidate=candidate,body=b)
    assert r.status_code==200 and b['published']==0,'Existing unrelated sessions authorize an arbitrary synonym'

def test_duplicate_publication_rollback_preserves_other_owner(api,learning_isolation):
    term='qasharedlabel'
    t.seed_logs(term,['shared_a','shared_b'])
    candidate=t.candidate(term,session_ids=['shared_a','shared_b'])
    _,a=t.request(api,'/api/learning/run',{'candidates':[candidate]},headers=STAFF)
    _,b=t.request(api,'/api/learning/run',{'candidates':[candidate]},headers=STAFF)
    assert a['published']==1
    if b['published']==0:
        t.evidence('duplicate_ownership',duplicate_rejected=True)
        return
    t.request(api,f"/api/learning/{a['results'][0]['audit_id']}/rollback",headers=STAFF)
    retained=t.exact_label(learning_isolation,term)
    t.evidence('duplicate_ownership',a=a,b=b,label_retained=retained)
    assert retained,'Rolling back A erased the identical label still owned by published B'

def test_owl_functional_data_property_contradiction(api,learning_isolation):
    g=learning_isolation.graph;p=ontology.AFI.AuditFunctionalCount;s=ontology.AFI.AuditFunctionalIndividual
    g.add((p,RDF.type,OWL.DatatypeProperty));g.add((p,RDF.type,OWL.FunctionalProperty))
    g.add((s,p,Literal(1,datatype=XSD.integer)));g.add((s,p,Literal(2,datatype=XSD.integer)))
    g.serialize(destination=str(learning_isolation.ttl_path),format='turtle')
    result=learning_isolation.validate_ontology()
    t.evidence('functional_owl_contradiction',body=result)
    assert result['valid'] is False,'Only disjoint classes are checked; a functional-data contradiction is accepted'

def test_source_fetch_rejects_private_connected_peer(api,monkeypatch):
    # Simulate public DNS preflight followed by a private connected peer. No socket is opened.
    monkeypatch.setattr(sources.socket,'getaddrinfo',lambda *a,**k:
        [(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))])
    class Peer:
        def get_extra_info(self,name): return ('127.0.0.1',443) if name in {'server_addr','peername'} else None
    class Response:
        status_code=200;headers={'content-type':'text/plain'}
        extensions={'network_stream':Peer()}
        def __enter__(self): return self
        def __exit__(self,*args): return None
        def iter_bytes(self): yield b'SYNTHETIC_PRIVATE_PEER_SENTINEL'
    class Client:
        def __init__(self,**kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): return None
        def stream(self,*args,**kwargs): return Response()
    monkeypatch.setattr(sources.httpx,'Client',Client)
    rejected=False;result=None
    try: result=sources._fetch_url_safely('https://public-dns.audit.invalid/data')
    except ValueError: rejected=True
    t.evidence('connected_peer_mismatch',rejected=rejected,result=str(result),real_network=False)
    assert rejected,'Source transport does not verify/pin the connected peer after DNS preflight'

if __name__=='__main__':
    sys.exit(pytest.main([str(Path(__file__)), '-q','--tb=short','--junitxml='+str(ROOT/'qa/results_hardening.xml')]))
