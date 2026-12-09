import json
from io import BytesIO
from dataclasses import replace
import pytest
from pydantic import BaseModel
from server.foundation.ollama import Ollama
from server.foundation.answering import ModelUnavailable, SelectionError
from server.tests.test_foundation import client, database

class Sample(BaseModel):
    answer: str

def test_local_structured_vision_transport_never_uses_paid_provider(monkeypatch):
    monkeypatch.setattr('server.foundation.gemini.Gemini.generate',lambda *a,**k:pytest.fail('Paid generation attempted'))
    provider=Ollama('http://127.0.0.1:11435','gemma3:4b')
    monkeypatch.setattr(provider.client.http,'open',lambda *a,**k:BytesIO(json.dumps({'models':[{'name':'gemma3:4b'}]}).encode()))
    def post(path,payload,timeout):
        assert path=='/api/chat' and payload['stream'] is False
        assert payload['format']==Sample.model_json_schema()
        assert payload['messages'][1]['images']==['synthetic-base64']
        assert timeout==180
        return {'done':True,'done_reason':'stop','message':{'content':'{"answer":"Synthetic local result"}'}}
    monkeypatch.setattr(provider.client,'post',post)
    assert provider.generate('Read synthetic content',[{'text':'test'},{'inlineData':{'mimeType':'image/png','data':'synthetic-base64'}}],Sample).answer=='Synthetic local result'
    with pytest.raises(SelectionError,match='Render document'):
        provider.generate('test',[{'inlineData':{'mimeType':'application/pdf','data':'synthetic'}}],Sample)

def test_local_provider_fails_closed_for_remote_models_and_invalid_responses(monkeypatch):
    with pytest.raises(ValueError):Ollama('https://example.com:11435','gemma3:4b')
    with pytest.raises(ValueError):Ollama('http://127.0.0.1:11435','gemma3:cloud')
    provider=Ollama('http://127.0.0.1:11435','gemma3:4b')
    monkeypatch.setattr(provider.client.http,'open',lambda *a,**k:BytesIO(json.dumps({'models':[{'name':'gemma3:4b'}]}).encode()))
    monkeypatch.setattr(provider.client,'post',lambda *a,**k:{'done':True,'done_reason':'length'})
    with pytest.raises(SelectionError,match='did not finish'):provider.generate('test',[],Sample)
    monkeypatch.setattr(provider.client,'post',lambda *a,**k:{'done':True,'message':{'content':'bad-json'}})
    with pytest.raises(SelectionError,match='structured'):provider.generate('test',[],Sample)

def test_pinned_local_revision_change_prevents_generation(monkeypatch):
    provider=Ollama('http://127.0.0.1:11435','gemma3:4b','expected')
    monkeypatch.setattr(provider.client.http,'open',lambda *a,**k:BytesIO(json.dumps({'models':[{'name':'gemma3:4b','digest':'changed'}]}).encode()))
    monkeypatch.setattr(provider.client,'post',lambda *a,**k:pytest.fail('Changed model must not generate'))
    with pytest.raises(ModelUnavailable,match='changed'):provider.generate('test',[],Sample)


def test_remote_alias_cannot_trigger_cloud_inference(monkeypatch):
    provider=Ollama('http://127.0.0.1:11435','local-looking-alias')
    monkeypatch.setattr(provider.client.http,'open',lambda *a,**k:BytesIO(json.dumps({'models':[{'name':'local-looking-alias','remote_host':'https://ollama.com'}]}).encode()))
    monkeypatch.setattr(provider.client,'post',lambda *a,**k:pytest.fail('Cloud alias must not generate'))
    with pytest.raises(ModelUnavailable,match='local generation'):provider.generate('test',[],Sample)

def test_local_profile_is_selected_without_constructing_paid_generator(client,monkeypatch):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask
    from server.main import create_app
    from server.foundation.answering import ModelUnavailable
    api,codes=client
    settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama',rag_model_url='http://127.0.0.1:11435')
    local_app=create_app(settings)
    assert isinstance(local_app.state.explainer,Ollama)
    owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    class UnavailableLocal:
        def generate(self,*a,**k):raise ModelUnavailable('Local service down')
    api.app.state.settings=settings;api.app.state.explainer=UnavailableLocal()
    result=ask(api,chat,owner,'Hi')
    assert result['status']=='local_ai_unavailable' and 'Local AI' in result['answer']

def test_local_compaction_rejects_citations_not_shown_to_model(client):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask,seed_document
    from server.foundation.health_agent import Decision,AgentAnswer
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    for i in range(25):seed_document(api,FIRST_EMAIL,'Synthetic record '+str(i))
    class Local:
        local=True
        model='synthetic-local'
        def generate(self,instruction,parts,shape):
            if shape is Decision:return Decision(calls=[{'name':'get_patient_summary','query':''}],subquestions=['history'])
            data=json.loads(parts[0]['text'])
            assert 0<len(data['sources'])<=24
            return AgentAnswer(paragraphs=[{'text':'A recorded finding.','sources':[25]}])
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    api.app.state.explainer=Local()
    assert ask(api,chat,owner,'Explain my history')['status']=='invalid_evidence'

def test_local_schema_limits_citations_to_supplied_source_ids():
    from server.foundation.ollama import source_schema
    from server.foundation.health_agent import AgentAnswer
    from server.foundation.intelligence import Insight
    schema=source_schema(AgentAnswer,[{'text':json.dumps({'sources':[{'id':2},{'id':9}]})}])
    assert schema['$defs']['AgentParagraph']['properties']['sources']['items']['enum']==[2,9]
    schema=source_schema(Insight,[{'text':json.dumps({'records':[{'source':1}]})}])
    assert schema['properties']['sources']['items']['enum']==[1]
    assert schema['$defs']['Episode']['properties']['sources']['items']['enum']==[1]

def test_insights_accept_equivalent_dates_but_reject_invented_numbers():
    from server.foundation.intelligence import Insight,synthesize
    from server.foundation.answering import SelectionError
    snapshot={'records':[{'id':'synthetic-record','filename':'fixture.pdf','date':'2026-09-01','summary':'Platelets 220 10^9/L'}],'events':[]}
    trends={'series':[{'name':'Platelets','unit':'10^9/L','points':[{'date':'2026-09-01','numeric':220,'document_id':'synthetic-record'}]}]}
    class Local:
        model='synthetic'
        number=220
        def generate(self,*a,**k):return Insight(summary=f'On September 1, 2026, platelets were {self.number} 10^9/L.',changes=[],questions=[],sources=[1])
    model=Local();assert synthesize(model,snapshot,trends,'update')['summary']
    model.number=221
    with pytest.raises(SelectionError,match='Unsupported'):synthesize(model,snapshot,trends,'update')

def test_explicit_cbc_title_and_supported_summary_formats_are_preserved():
    from server.foundation.document_ai import DocumentAnalysis,merge_analysis
    from server.foundation.extraction import Extraction,Page,lab_values
    from server.foundation.ollama import source_schema
    text='Complete Blood Count (CBC)\n2026-09-01\nPlatelets | 220 | 10^9/L | 150 - 400\nFictional'
    base=Extraction('unknown','2026-09-01',[Page(1,text,'native',False)],[(1,'Platelets | 220 | 10^9/L | 150 - 400',lab_values('Platelets','220','10^9/L','150 - 400'),False)],False)
    model=DocumentAnalysis(kind='radiology_report',labs=[],findings=[{'page':1,'quote':'Fictional','label':'Disclaimer','value':'Fictional','uncertain':False}],report_date='2026-09-01',summary='On September 1, 2026, platelets were 220 10^9/L.')
    result=merge_analysis(base,model,{1:base.pages[0]},True)
    assert result.kind=='lab_report' and result.analysis['summary'] and result.analysis['findings']==[]
    model.summary='Platelets were 221 10^9/L.'
    assert merge_analysis(base,model,{1:base.pages[0]},True).analysis['summary'] is None
    schema=source_schema(DocumentAnalysis,[{'text':text}])
    assert schema['properties']['kind']['enum']==['lab_report']
    assert schema['properties']['summary']['type']=='string'
    assert len(source_schema(DocumentAnalysis,[{'text':'A prior complete blood count was discussed.'}])['properties']['kind']['enum'])>1

def test_count_unit_wording_is_grounded_in_source_measurements():
    from server.foundation.health_agent import source_count_units
    from server.foundation.retrieval import Evidence
    from server.foundation.answering import SelectionError
    from uuid import uuid4
    evidence=Evidence(uuid4(),'lab','Platelets | 68 | 10^9/L | 150 - 400','Fixture',document_id=uuid4(),lab={'name':'Platelets','value':'68','unit':'10^9/L','reference':'150 - 400'})
    assert source_count_units('Platelets were 68 per microliter.',[evidence])=='Platelets were 68 10^9/L.'
    assert source_count_units('Platelets were 68 /\u00b5L.',[evidence])=='Platelets were 68 10^9/L.'
    assert source_count_units('Platelets were 68/\u03bcL.',[evidence])=='Platelets were 68 10^9/L.'
    with pytest.raises(SelectionError):source_count_units('Platelets were 69 per microliter.',[evidence])
    with pytest.raises(SelectionError):source_count_units('Platelets were 68 million per microliter.',[evidence])
    evidence=replace(evidence,lab={'name':'Platelets','value':'68000','unit':'/uL'})
    assert source_count_units('Platelets were 68000 per microliter.',[evidence])=='Platelets were 68000 per microliter.'
    assert source_count_units('Platelets were 68 per microliter.',[evidence])=='Platelets were 68 10^9/L.'


def test_greeting_after_medical_discussion_uses_ai_without_patient_context(client):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask
    from server.foundation.generation import SocialReply
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    assert ask(api,chat,owner,'What is a CBC?')['citations']
    class Local:
        model='synthetic-local'
        def generate(self,instruction,parts,shape):
            assert shape is SocialReply and parts==[{'text':'Hi'}]
            return SocialReply(text='Hello! What would you like to explore today?')
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    api.app.state.explainer=Local()
    answer=ask(api,chat,owner,'Hi')
    assert answer['status']=='social' and answer['answer_mode']=='generated'
    assert answer['model']=='synthetic-local' and not answer['citations']


def test_local_full_history_uses_one_planning_pass_and_no_duplicate_record_payload(client):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask,seed_document
    from server.foundation.health_agent import Decision,AgentAnswer
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    for i in range(35):seed_document(api,FIRST_EMAIL,'Fictional clinical note '+str(i))
    class Local:
        local=True;model='synthetic-local';plans=0
        def generate(self,instruction,parts,shape):
            data=json.loads(parts[0]['text'])
            if shape is Decision:
                self.plans+=1
                assert self.plans==1 and all('summary' not in r for r in data['records'])
                return Decision(calls=[{'name':'get_patient_summary','query':''}],subquestions=['history'],needs_followup=True)
            assert shape is AgentAnswer and data['sources']
            assert all('preview' not in t and 'records' not in t['data'] for t in data['tools'])
            return AgentAnswer(paragraphs=[{'text':'Your uploaded history is available.','sources':[data['sources'][0]['id']]}])
    provider=Local()
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    api.app.state.explainer=provider
    answer=ask(api,chat,owner,'Explain my history')
    assert answer['status']=='generated' and provider.plans==1


def test_native_flagged_text_table_keeps_qualitative_test_and_title_contracts(tmp_path):
    from server.foundation.extraction import Page,lab_rows,explicit_report_kind,extract_document
    from server.foundation.document_ai import DocumentAnalysis
    from server.foundation.ollama import source_schema
    text='Dengue NS1 antigen | Negative | - | Negative | -'
    rows,ambiguous=lab_rows(Page(1,text,'native',False))
    assert len(rows)==1 and rows[0][2]['value']=='Negative' and rows[0][2]['value_type']=='text'
    assert rows[0][2]['range_flag']=='unavailable' and not rows[0][3] and not ambiguous
    rows,_=lab_rows(Page(1,'Platelets | 61 | 10^3/uL | 150 - 450 | L','native',False))
    assert rows[0][2]['value']=='61' and rows[0][2]['range_flag']=='below'
    schema=source_schema(DocumentAnalysis,[{'text':'Patient History\nMedication history: fictional medicine documented.'}])
    assert schema['properties']['kind']['enum']==['consultation_note']
    assert schema['properties']['labs']['maxItems']==0 and 'events' in schema['required']
    assert explicit_report_kind('ECG Report\nRate 72')=='cardiology_report'
    assert explicit_report_kind('Upper GI Endoscopy\nNo ulcer described.')=='procedure_report'
    report=tmp_path/'antigen.txt'
    report.write_text('Fictional person | SIM-001 | Male | DOB 1971-02-18\nReport date: 2026-12-02\nAntigen test\nTest | Result | Unit | Printed reference | Flag\n'+text,encoding='utf-8')
    extracted=extract_document(report,'text/plain')
    assert extracted.kind=='lab_report' and len(extracted.results)==1 and not extracted.needs_review


def test_administrative_and_narrative_fields_do_not_become_lab_measurements():
    from server.foundation.document_ai import DocumentAnalysis,merge_analysis
    from server.foundation.extraction import Extraction,Page
    text='Upper GI Endoscopy\nReport date: 2023-08-17\nIndication: intermittent epigastric burning.'
    page=Page(1,text,'native',False)
    base=Extraction('unknown','2023-08-17',[page],[],False)
    model=DocumentAnalysis(kind='lab_report',labs=[
        {'page':1,'quote':'Report date: 2023-08-17','label':'Report date','value':'2023-08-17','unit':None,'reference':None,'reported_flag':None,'uncertain':False},
        {'page':1,'quote':'Indication: intermittent epigastric burning.','label':'Indication','value':'intermittent epigastric burning','unit':None,'reference':None,'reported_flag':None,'uncertain':False}],
        findings=[],report_date='2023-08-17',summary='Intermittent epigastric burning is recorded.')
    result=merge_analysis(base,model,{1:page},False)
    assert result.kind=='procedure_report' and result.results==[]
    assert len(result.analysis['findings'])==1 and result.analysis['findings'][0]['label']=='Indication'


def test_agent_releases_database_during_generation_and_rejects_concurrent_turn(client,monkeypatch):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask
    from server.foundation import health_agent
    from server.foundation.assistant_models import Conversation
    from sqlalchemy import update
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    def concurrent(provider,embedder,db,account_id,conversation_id,*args):
        assert not db.in_transaction()
        with api.app.state.sessions.begin() as other:
            other.execute(update(Conversation).where(Conversation.id==conversation_id).values(next_sequence=3))
        return {'text':'A generated reply.','positions':[],'model':'synthetic'},[]
    monkeypatch.setattr(health_agent,'run',concurrent)
    response=api.post(chat+'/messages',headers=owner,json={'question':'Explain my history'})
    assert response.status_code==409
    assert api.get(chat+'/messages',headers=owner).json()==[]


def test_batch_source_recheck_is_bounded_and_keeps_tenant_isolation(client):
    from server.tests.test_foundation import signup,FIRST_EMAIL,SECOND_EMAIL
    from server.tests.test_assistant import seed_document
    from server.foundation.models import Account,DocumentPage,LabResult
    from server.foundation.assistant_models import DocumentChunk
    from server.foundation.retrieval import resolve_evidence_batch
    from sqlalchemy import select,event
    api,codes=client
    signup(api,codes,FIRST_EMAIL);signup(api,codes,SECOND_EMAIL)
    owned={seed_document(api,FIRST_EMAIL) for _ in range(20)}
    foreign=seed_document(api,SECOND_EMAIL)
    with api.app.state.sessions() as db:
        account=db.scalar(select(Account.id).where(Account.email==FIRST_EMAIL))
        chunks=db.execute(select(DocumentChunk.id,DocumentPage.document_id).join(DocumentPage)).all()
        labs=db.execute(select(LabResult.id,DocumentPage.document_id).join(DocumentPage)).all()
        references=[(id,'document') for id,doc in chunks]+[(id,'lab') for id,doc in labs]
        expected=[str(doc) in owned for _,doc in chunks+labs]
        db.rollback();queries=[];engine=db.get_bind()
        def count(*args):queries.append(1)
        event.listen(engine,'before_cursor_execute',count)
        try:resolved=resolve_evidence_batch(db,account,references,lock=True)
        finally:event.remove(engine,'before_cursor_execute',count)
        assert [r is not None for r in resolved]==expected
        assert len(queries)<=4 and all(str(r.document_id)!=foreign for r in resolved if r)


@pytest.mark.parametrize('local,correct,rounds,status',[(True,True,2,'generated'),(True,False,2,'invalid_evidence'),(False,True,1,'invalid_evidence')])
def test_numeric_repair_is_local_bounded_and_does_not_relax_validation(client,local,correct,rounds,status):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask,seed_document
    from server.foundation.health_agent import Decision,AgentAnswer
    api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    seed_document(api,FIRST_EMAIL)
    class Model:
        model='synthetic';answers=0
        def generate(self,instruction,parts,shape):
            if shape is Decision:return Decision(calls=[{'name':'get_latest_results','query':'Demo analyte'}],subquestions=['value'])
            self.answers+=1;data=json.loads(parts[0]['text'])
            if self.answers==2:assert data['validation_feedback']['unmatched_numbers']==['221']
            value='01.20' if self.answers==2 and correct else '221'
            return AgentAnswer(paragraphs=[{'text':f'Your report lists {value} mg/dL.','sources':[1]}])
    provider=Model();provider.local=local
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    api.app.state.explainer=provider
    answer=ask(api,chat,owner,'What was the recorded value?')
    assert answer['status']==status and provider.answers==rounds


def test_local_compact_source_ids_map_back_to_the_correct_citation(client):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask,seed_document
    from server.foundation.health_agent import Decision,AgentAnswer
    api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    for _ in range(2):seed_document(api,FIRST_EMAIL)
    from server.foundation.models import Document
    from sqlalchemy import update
    with api.app.state.sessions.begin() as db:db.execute(update(Document).values(kind='consultation_note'))
    class Local:
        local=True;model='synthetic-local'
        def generate(self,instruction,parts,shape):
            if shape is Decision:return Decision(calls=[{'name':'get_patient_summary','query':''},{'name':'get_latest_results','query':'Demo analyte'}],subquestions=['value'])
            data=json.loads(parts[0]['text']);sources=data['sources']
            assert [s['id'] for s in sources]==list(range(1,len(sources)+1))
            source=next(s for s in sources if s['kind']=='lab')
            return AgentAnswer(paragraphs=[{'text':'Your report lists 01.20 mg/dL.','sources':[source['id']]}])
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    api.app.state.explainer=Local()
    answer=ask(api,chat,owner,'What was the value?')
    assert answer['status']=='generated' and answer['citations'][0]['kind']=='lab'


def test_local_insight_uses_short_source_ids_and_retains_original_validation():
    from server.foundation.intelligence import Insight,synthesize
    record='synthetic-document-identifier'
    snapshot={'records':[{'id':record,'filename':'fixture.txt','date':'2026-09-01','summary':'Platelets 220 10^9/L'}],
              'events':[{'document_id':record,'category':'finding','label':'Platelets','value':'220','date':'2026-09-01'}]}
    trends={'series':[{'name':'Platelets','unit':'10^9/L','points':[{'date':'2026-09-01','canonical_value':'220','numeric':220,'document_id':record}]}]}
    class Local:
        local=True;model='synthetic'
        def generate(self,instruction,parts,shape):
            data=json.loads(parts[0]['text'])
            assert 'id' not in data['records'][0] and data['events'][0]['source']==1
            point=data['trends']['series'][0]['points'][0]
            assert point['source']==1 and 'document_id' not in point
            return Insight(summary='Platelets were 220 10^9/L.',changes=[],questions=[],sources=[1])
    assert synthesize(Local(),snapshot,trends,'update')['sources'][0]['id']==record


def test_local_http_status_is_visible_without_logging_response_payload(monkeypatch):
    from urllib.error import HTTPError
    from server.foundation.answering import LocalModel
    client=LocalModel('http://127.0.0.1:11435')
    def reject(*args,**kwargs):raise HTTPError(client.base_url,400,'Bad Request',{},None)
    monkeypatch.setattr(client.http,'open',reject)
    with pytest.raises(ModelUnavailable,match='HTTP 400'):client.post('/api/chat',{},1)


def test_recent_percentage_requires_both_dated_reading_sources():
    from types import SimpleNamespace
    from server.foundation.health_agent import derived_numbers
    data=[{'data':{'series':[{'change':-140,'percentage_change':-55.555,'recent_change':51,'points':[
        {'document_id':'old','numeric':252},{'document_id':'previous','numeric':61},{'document_id':'latest','numeric':112}]}]}}]
    latest=SimpleNamespace(document_id='latest');previous=SimpleNamespace(document_id='previous')
    allowed=derived_numbers(data,[previous,latest])
    assert '83.6' in allowed and '51' in allowed and '-55.6' not in allowed
    assert '83.6' not in derived_numbers(data,[latest])


def test_broad_local_summary_supplies_current_readings_not_old_baselines(client):
    from uuid import UUID
    from sqlalchemy import select
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask,seed_document
    from server.foundation.models import Document,DocumentPage,LabResult
    from server.foundation.extraction import lab_values
    from server.foundation.health_agent import Decision,AgentAnswer
    api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    for date,value in [('2023-01-01','1.2'),('2026-12-06','2.3')]:
        id=seed_document(api,FIRST_EMAIL)
        with api.app.state.sessions.begin() as db:
            db.get(Document,UUID(id)).report_date=date
            row=db.scalar(select(LabResult).join(DocumentPage).where(DocumentPage.document_id==UUID(id)))
            row.extracted=lab_values('Demo analyte',value,'mg/dL','1 - 3')
            row.source_text=f'Demo analyte | {value} | mg/dL | 1 - 3'
    class Local:
        local=True;model='synthetic-local'
        def generate(self,instruction,parts,shape):
            if shape is Decision:return Decision(calls=[{'name':'get_patient_summary','query':''}],subquestions=['overview'])
            sources=json.loads(parts[0]['text'])['sources']
            assert len(sources)==1 and sources[0]['lab']['value']=='2.3' and sources[0]['lab']['report_date']=='2026-12-06'
            return AgentAnswer(paragraphs=[{'text':'Your latest report lists 2.3 mg/dL.','sources':[1]}])
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    api.app.state.explainer=Local()
    assert ask(api,chat,owner,'How is my health recently?')['status']=='generated'


def test_agent_private_search_uses_the_configured_semantic_embedding(client,monkeypatch):
    from server.tests.test_foundation import signup,FIRST_EMAIL
    from server.tests.test_assistant import conversation,ask,seed_document
    from server.foundation import health_agent
    api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
    seed_document(api,FIRST_EMAIL)
    original=health_agent.retrieve_private;calls=[]
    def search(db,account,query,selected,**options):
        calls.append(options);return original(db,account,query,selected)
    monkeypatch.setattr(health_agent,'retrieve_private',search)
    class Embedder:
        model_id='synthetic-pinned'
        def vectors(self,queries):return [[0.0]*384]
    class Local:
        local=True;model='synthetic-local'
        def generate(self,instruction,parts,shape):
            if shape is health_agent.Decision:return shape(calls=[{'name':'search_medical_records','query':'cedar'}],subquestions=['report'])
            return shape(paragraphs=[{'text':'Your uploaded report is available.','sources':[1]}])
    api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='ollama')
    api.app.state.embedder=Embedder();api.app.state.explainer=Local()
    assert ask(api,chat,owner,'Explain my report')['status']=='generated'
    assert calls[0]['model_id']=='synthetic-pinned' and len(calls[0]['semantic'])==384
