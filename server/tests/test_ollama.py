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
            assert len(data['sources'])==24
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
