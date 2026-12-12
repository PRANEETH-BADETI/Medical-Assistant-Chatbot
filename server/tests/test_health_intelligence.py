from dataclasses import replace
from uuid import UUID
import pytest
from sqlalchemy import select
from server.foundation.normalization import normalize, report_day
from server.foundation.health_agent import Decision, AgentAnswer
from server.foundation.models import Document, PatientArtifact
from server.tests.test_foundation import client, database, signup, FIRST_EMAIL, SECOND_EMAIL
from server.tests.test_assistant import ask, conversation, seed_document

def test_measurement_equivalence_and_ambiguity():
    a=normalize({'name':'PLT','value':'150000','unit':'/µL'})
    b=normalize({'name':'Platelet Count','value':'150','unit':'10³/µL'})
    assert (a['name'],a['numeric'],a['unit'])==(b['name'],b['numeric'],b['unit'])
    assert normalize({'name':'Platelets','value':'150','unit':'10³/mL'})['unit']!='10^9/L'
    assert normalize({'name':'CRP','value':'1','unit':'mg/dL'})['numeric']==10
    assert normalize({'name':'Unmapped test','value':'1','unit':'mmol/L'})['unit']=='mmol/L'
    assert normalize({'name':'Hb','value':'<5','unit':'g/dL'})['numeric'] is None
    assert report_day('15/02/2026')=='2026-02-15'
    assert report_day('02/03/04') is None

def test_langgraph_multi_tool_answer_and_history_are_source_scoped(client):
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL);other=signup(api,codes,SECOND_EMAIL)
    doc=seed_document(api,FIRST_EMAIL);seed_document(api,SECOND_EMAIL,'Other patient forbidden content')
    chat=conversation(api,owner)
    class Fake:
        model='synthetic-graph-model'
        decisions=0
        def generate(self,instruction,parts,shape):
            import json
            data=json.loads(parts[0]['text'])
            assert 'Other patient forbidden content' not in str(data)
            if shape is Decision:
                self.decisions+=1
                return Decision(calls=[{'name':'get_latest_results','query':''},{'name':'search_medical_knowledge','query':'complete blood count'}] if self.decisions==1 else [],subquestions=['my result','CBC meaning'])
            assert shape is AgentAnswer
            source=next(s for s in data['sources'] if s['kind']=='lab')
            return AgentAnswer(paragraphs=[{'text':'Your recorded result is 01.20 mg/dL.','sources':[source['id']]}])
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True)
    api.app.state.explainer=Fake()
    answer=ask(api,chat,owner,'How is my blood test, and what is a CBC?')
    assert answer['answer_mode']=='generated'
    assert len(answer['activity'])==2
    assert answer['citations'][0]['document_id']==doc
    assert api.get(chat+'/messages',headers=other).status_code==404
    assert api.get(chat+'/messages',headers=owner).json()[-1]['answer']==answer['answer']

def test_history_and_visit_briefs_do_not_cross_accounts(client):
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL);other=signup(api,codes,SECOND_EMAIL)
    doc=seed_document(api,FIRST_EMAIL)
    assert len(api.get('/health-history',headers=owner).json()['records'])==1
    assert api.get('/health-history',headers=other).json()['records']==[]
    with api.app.state.sessions.begin() as db:
        from server.foundation.intelligence import history
        from server.foundation.models import PatientProfile
        record=db.get(Document,UUID(doc))
        account=db.scalar(select(PatientProfile.account_id).where(PatientProfile.id==record.patient_id))
        item=PatientArtifact(account_id=account,kind='brief',status='ready',payload={'summary':'Synthetic'},source_digest=history(db,account)['digest'])
        db.add(item);db.flush();identifier=str(item.id)
    assert api.get('/visit-briefs/'+identifier+'/pdf',headers=other).status_code==404
    assert api.get('/visit-briefs/'+identifier+'/pdf',headers=owner).content.startswith(b'%PDF')
    api.delete('/documents/'+doc,headers=owner)
    assert api.get('/visit-briefs/'+identifier+'/pdf',headers=owner).status_code==409


def test_inline_citation_formatting_cannot_expand_authorized_sources():
    from server.foundation.health_agent import strip_citation_markers
    from server.foundation.answering import SelectionError
    assert strip_citation_markers('Recorded finding [1, 2].',[1,2])=='Recorded finding.'
    with pytest.raises(SelectionError):strip_citation_markers('Claim [3].',[1,2])


def test_shared_ai_budget_fails_closed_without_resetting(client,monkeypatch):
    from server.foundation.ai_budget import reserve
    from server.foundation.answering import ModelUnavailable
    from server.foundation.models import AIBudget
    api,_=client
    monkeypatch.setenv('AI_TEST_BUDGET_USD','0.01')
    monkeypatch.setenv('AI_TEST_BUDGET_ID','synthetic-test-budget')
    reserve('gemini-3.1-flash-lite',100,4096)
    with pytest.raises(ModelUnavailable,match='exhausted'):reserve('gemini-3.1-flash-lite',100,4096)
    with api.app.state.sessions() as db:
        ledger=db.get(AIBudget,'synthetic-test-budget')
        assert ledger.calls==1 and 0<ledger.reserved_micro<=ledger.limit_micro
    with pytest.raises(ModelUnavailable,match='Unbudgeted'):reserve('gemini-unreviewed',1,1)


def test_provider_schema_preserves_data_fields_named_title():
    from server.foundation.gemini import provider_schema
    from server.foundation.intelligence import Insight
    schema=provider_schema(Insight.model_json_schema())
    assert 'title' in schema['$defs']['Episode']['properties']
    assert 'title' in schema['$defs']['Episode']['required']


def test_computed_changes_require_both_endpoint_sources():
    from server.foundation.health_agent import derived_numbers
    from server.foundation.retrieval import Evidence
    from uuid import uuid4
    first,last=uuid4(),uuid4()
    observations=[{'data':{'series':[{'points':[{'document_id':str(first)},{'document_id':str(last)}],
        'change':-152,'percentage_change':-69.09,'recent_change':-152}]}}]
    a=Evidence(uuid4(),'lab','first','',document_id=first)
    b=Evidence(uuid4(),'lab','last','',document_id=last)
    assert '-152' not in derived_numbers(observations,[b])
    assert '-152' in derived_numbers(observations,[a,b])

def test_source_numbers_accept_date_and_decimal_display_only():
    from server.foundation.health_agent import source_number_keys,number_keys
    from server.foundation.retrieval import Evidence
    from uuid import uuid4
    e=Evidence(uuid4(),'lab','reading','',document_id=uuid4(),lab={'value':'6.40','report_date':'2026-09-01','reference':'4.0 - 11.0'})
    allowed=source_number_keys([e])
    assert not number_keys('6.4 on September 1, 2026')-allowed
    assert number_keys('6.5')-allowed
    assert number_keys('12.12.2026')=={'literal:12.12.2026'}

def test_reviewed_followups_and_episode_groups_require_owned_current_sources(client):
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL);other=signup(api,codes,SECOND_EMAIL)
    first=seed_document(api,FIRST_EMAIL);second=seed_document(api,FIRST_EMAIL,'Second synthetic record')
    with api.app.state.sessions.begin() as db:
        doc=db.get(Document,UUID(first))
        doc.analysis={'events':[{'category':'followup','label':'Recorded plan','value':'Repeat CBC','uncertain':False}]}
    h=api.get('/health-history',headers=owner).json()
    f=api.post('/followups',headers=owner,json={'document_id':first,'event_index':0})
    assert f.status_code==201 and f.json()['payload']['text']=='Recorded plan: Repeat CBC'
    assert api.patch('/followups/'+f.json()['id'],headers=other,json={'status':'completed'}).status_code==404
    assert api.patch('/followups/'+f.json()['id'],headers=owner,json={'status':'completed'}).json()['status']=='completed'
    body={'title':'Patient-reviewed group','document_ids':[first,second],'source_digest':h['digest']}
    assert api.post('/episodes',headers=other,json=body).status_code==409
    duplicate={**body,'document_ids':[first,first]}
    assert api.post('/episodes',headers=owner,json=duplicate).status_code==422
    episode=api.post('/episodes',headers=owner,json=body)
    assert episode.status_code==201
    assert api.patch('/episodes/'+episode.json()['id'],headers=other).status_code==404
    api.delete('/documents/'+second,headers=owner)
    h=api.get('/health-history',headers=owner).json()
    assert h['episodes'][0]['status']=='stale' and h['episodes'][0]['payload']=={}
