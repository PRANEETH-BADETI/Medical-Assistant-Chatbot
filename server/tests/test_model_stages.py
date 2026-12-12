from dataclasses import replace
import json
import pytest
from server.tests.test_foundation import client,database,signup,FIRST_EMAIL
from server.tests.test_assistant import conversation,ask,seed_document
from server.foundation.health_agent import Decision,AgentAnswer
from server.foundation.generation import greet,SocialReply


def test_planning_and_answering_use_separate_providers_and_keep_answer_provenance(client):
 api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
 seed_document(api,FIRST_EMAIL)
 calls=[]
 class Planner:
  model='synthetic-planner'
  def generate(self,instruction,parts,shape):
   assert shape is Decision;calls.append('plan')
   return Decision(calls=[{'name':'get_latest_results','query':'Demo analyte'}],subquestions=['value'])
 class Answerer:
  model='synthetic-answer';planner=Planner()
  def generate(self,instruction,parts,shape):
   assert shape is AgentAnswer;calls.append('answer')
   data=json.loads(parts[0]['text']);assert data['sources']
   return AgentAnswer(paragraphs=[{'text':'Your report lists 01.20 mg/dL.','sources':[data['sources'][0]['id']]}])
 api.app.state.settings=replace(api.app.state.settings,agent_enabled=True)
 api.app.state.explainer=Answerer()
 result=ask(api,chat,owner,'What is my recorded value?')
 assert calls==['plan','answer'] and result['model']=='synthetic-answer' and result['citations']


def test_greeting_uses_lightweight_stage_and_reports_its_actual_model():
 class Planner:
  model='synthetic-lightweight'
  def generate(self,instruction,parts,shape):
   assert shape is SocialReply
   return SocialReply(text='Hello! How can I help?')
 class Answerer:
  model='synthetic-strong';planner=Planner()
  def generate(self,*args,**kwargs):pytest.fail('Heavy answer stage used for greeting')
 assert greet(Answerer(),'Hi')['model']=='synthetic-lightweight'


def test_new_stage_settings_and_reviewed_reservation_rates(monkeypatch):
 from server.foundation.settings import Settings
 from server.foundation.ai_budget import reservation_cost
 from server.foundation.answering import ModelUnavailable
 monkeypatch.setenv('SECRET_KEY','synthetic-signing-key-with-over-32-bytes')
 monkeypatch.setenv('DATABASE_URL','sqlite://')
 monkeypatch.setenv('GEMINI_PLANNER_MODEL','gemini-3.5-flash-lite')
 monkeypatch.setenv('GEMINI_SUMMARY_MODEL','gemini-3.6-flash')
 settings=Settings.from_env()
 assert settings.gemini_planner_model=='gemini-3.5-flash-lite'
 assert settings.gemini_summary_model=='gemini-3.6-flash'
 assert reservation_cost('gemini-3.6-flash',1000,1000)>=9900
 assert reservation_cost('gemini-3.5-flash-lite',1000,1000)>=3080
 with pytest.raises(ModelUnavailable):reservation_cost('unreviewed',1,1)
 with pytest.raises(ModelUnavailable):reservation_cost('gemini-3.6-flash',-1,1)


def test_loopback_alias_allowed_only_for_matching_http_dev_port(client):
 api,codes=client;signup(api,codes,FIRST_EMAIL)
 body={'username':FIRST_EMAIL,'password':'synthetic test password'}
 assert api.post('/auth/browser-session',headers={'Origin':'http://127.0.0.1:5173'},data=body).status_code==200
 assert api.post('/auth/logout',headers={'Origin':'http://127.0.0.1:5174'}).status_code==403
 api.app.state.settings=replace(api.app.state.settings,allowed_origin='https://health.example')
 assert api.post('/auth/logout',headers={'Origin':'http://127.0.0.1:5173'}).status_code==403


def test_call_ceiling_extension_preserves_original_dollar_limit_and_ledger(client,monkeypatch):
 from sqlalchemy import select
 from server.foundation.ai_budget import reserve
 from server.foundation.models import AIBudget
 from server.foundation.answering import ModelUnavailable
 api,_=client
 monkeypatch.setenv('AI_TEST_BUDGET_USD','0.01');monkeypatch.setenv('AI_TEST_BUDGET_ID','synthetic-extension')
 monkeypatch.setenv('AI_TEST_MAX_CALLS','1')
 reserve('gemini-3.5-flash-lite',100,100)
 with pytest.raises(ModelUnavailable,match='exhausted'):reserve('gemini-3.5-flash-lite',100,100)
 monkeypatch.setenv('AI_TEST_MAX_CALLS','2');monkeypatch.setenv('AI_TEST_BUDGET_USD','2')
 reserve('gemini-3.6-flash',100,100)
 with api.app.state.sessions() as db:
  row=db.get(AIBudget,'synthetic-extension')
  assert row.calls==2 and row.limit_micro==10000 and 0<row.reserved_micro<10000


def test_existing_history_excludes_administrative_misclassification(client):
 from uuid import UUID
 from server.foundation.models import Document
 from server.foundation.intelligence import history
 from server.foundation.extraction import administrative_label
 api,codes=client;owner=signup(api,codes,FIRST_EMAIL);identifier=seed_document(api,FIRST_EMAIL)
 account_id=UUID(api.get('/auth/me',headers=owner).json()['id'])
 with api.app.state.sessions.begin() as db:
  db.get(Document,UUID(identifier)).analysis={'events':[
    {'category':'condition','label':'Patient Identifier','value':'Fictional person'},
    {'category':'condition','label':'History','value':'Recorded hypertension'}]}
 with api.app.state.sessions() as db:
  events=history(db,account_id)['events']
  assert len(events)==1 and events[0]['value']=='Recorded hypertension'
 assert administrative_label('Patient-ID') and not administrative_label('History')


def test_gemini_stage_limits_and_thinking_are_bounded_without_live_calls(monkeypatch):
 from io import BytesIO
 from server.foundation.gemini import Gemini
 monkeypatch.setenv('AI_TEST_BUDGET_USD','1')
 monkeypatch.setattr('server.foundation.ai_budget.reserve',lambda *args:None)
 class Transport:
  def open(self,request,timeout):
   if request.full_url.endswith(':countTokens'):return BytesIO(b'{"totalTokens":10}')
   config=json.loads(request.data)['generationConfig']
   assert config['maxOutputTokens']==256
   assert config['thinkingConfig']=={'thinkingLevel':'MINIMAL'}
   return BytesIO(json.dumps({'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps({'text':'Hello!'})}]}}]}).encode())
 model=Gemini('synthetic-key','gemini-3.5-flash-lite');model.http=Transport()
 assert model.generate('Greeting',[{'text':'Hi'}],SocialReply).text=='Hello!'


def test_summary_uses_qualitative_recorded_results_not_previous_ai_prose(client):
 from uuid import UUID
 from sqlalchemy import select
 from server.foundation.models import Document,DocumentPage,LabResult
 from server.foundation.extraction import lab_values
 from server.foundation.intelligence import history,synthesize,Insight
 from server.foundation.answering import SelectionError
 api,codes=client;owner=signup(api,codes,FIRST_EMAIL);identifier=seed_document(api,FIRST_EMAIL)
 account_id=UUID(api.get('/auth/me',headers=owner).json()['id'])
 with api.app.state.sessions.begin() as db:
  db.get(Document,UUID(identifier)).analysis={'summary':'Unsupported previous AI value 9999.'}
  row=db.scalar(select(LabResult).join(DocumentPage).where(DocumentPage.document_id==UUID(identifier)))
  row.extracted=lab_values('Parasite antigen','Positive',None,'Negative')
 with api.app.state.sessions() as db:snapshot=history(db,account_id)
 class Model:
  model='synthetic';bad=False
  def generate(self,instruction,parts,shape):
   prompt=json.loads(parts[0]['text'])
   assert '9999' not in parts[0]['text'] and 'summary' not in prompt['records'][0]
   assert prompt['records'][0]['recorded_results'][0]['value']=='Positive'
   return Insight(summary='A recorded positive antigen result.' if not self.bad else 'The value was 9999.',changes=[],questions=[],sources=[1])
 model=Model();assert synthesize(model,snapshot,{'series':[]},'update')['summary']=='A recorded positive antigen result.'
 model.bad=True
 with pytest.raises(SelectionError):synthesize(model,snapshot,{'series':[]},'update')


def test_count_validator_preserves_verified_scientific_units_and_rejects_wrong_exponents():
 from uuid import uuid4
 from server.foundation.health_agent import source_count_units
 from server.foundation.retrieval import Evidence
 from server.foundation.answering import SelectionError
 evidence=Evidence(uuid4(),'lab','Platelets | 112 | 10^3/uL | 150 - 450','Fixture',document_id=uuid4(),lab={'name':'Platelets','value':'112','unit':'10^3/uL','reference':'150 - 450'})
 for text in ['Platelets are 112 x10^3/uL.','Platelets are 112 10^3/uL.','Platelets are 112 \u00d7 10\u00b3/\u00b5L.','Platelets are 112 x10^9/L.']:
  assert source_count_units(text,[evidence])==text
 with pytest.raises(SelectionError):source_count_units('Platelets are 112 x10^6/uL.',[evidence])
 with pytest.raises(SelectionError):source_count_units('Platelets are 113 x10^3/uL.',[evidence])


def test_count_words_accept_adjacent_report_units_even_with_mixed_citations():
 from uuid import uuid4
 from server.foundation.health_agent import source_count_units
 from server.foundation.retrieval import Evidence
 from server.foundation.answering import SelectionError
 report=Evidence(uuid4(),'document','Fixture','Platelets 112 10^3/uL\nEarlier platelets 61 10*3/uL',document_id=uuid4())
 unrelated=Evidence(uuid4(),'lab','Fixture','Hemoglobin 12.7 g/dL',document_id=uuid4(),lab={'name':'Hemoglobin','value':'12.7','unit':'g/dL'})
 for value in ('112','61'):
  text=f'Platelets were {value} thousand per microliter.'
  assert source_count_units(text,[report,unrelated])==text
 assert source_count_units('Platelets were 112,000 per microliter.',[report,unrelated])=='Platelets were 112,000 per microliter.'
 from server.foundation.health_agent import number_keys,source_number_keys
 assert number_keys('112,000')<=source_number_keys([report])
 for text in ('Platelets were 113 thousand per microliter.','Platelets were 112 million per microliter.'):
  with pytest.raises(SelectionError):source_count_units(text,[report,unrelated])
 # A value elsewhere in the passage must not borrow another result's unit.
 wrong=Evidence(uuid4(),'document','Fixture','Platelets 112 /uL\nWBC 61 10^3/uL',document_id=uuid4())
 with pytest.raises(SelectionError):source_count_units('Platelets were 112 thousand per microliter.',[wrong])
 corrected=Evidence(uuid4(),'lab','Fixture','Platelets 112 10^3/uL',document_id=uuid4(),lab={'name':'Platelets','value':'113','unit':'10^3/uL'},corrected=True)
 with pytest.raises(SelectionError):source_count_units('Platelets were 112,000 per microliter.',[corrected])
 assert number_keys('112,000')-source_number_keys([corrected])


def test_cloud_summary_supplies_structured_latest_results(client):
 api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
 seed_document(api,FIRST_EMAIL)
 class Model:
  model='synthetic-cloud'
  def generate(self,instruction,parts,shape):
   data=json.loads(parts[0]['text'])
   if shape is Decision:
    return Decision(calls=[{'name':'get_patient_summary','query':''}],subquestions=['recent reports'])
   source=next(s for s in data['sources'] if s['kind']=='lab')
   assert source['lab']['value']=='01.20'
   return AgentAnswer(paragraphs=[{'text':'The report records 01.20 mg/dL.','sources':[source['id']]}])
 api.app.state.settings=replace(api.app.state.settings,agent_enabled=True)
 api.app.state.explainer=Model()
 result=ask(api,chat,owner,'How are my recent reports?')
 assert result['status']=='generated' and result['citations'][0]['kind']=='lab'


def test_record_anchor_date_is_context_but_not_an_allowed_measurement():
 from server.foundation.health_agent import patient_number_keys,number_keys
 assert patient_number_keys('Compared with December 2026, the test is older.','2026-12-06')==set()
 assert patient_number_keys('The records run through 2026-12-06.','2026-12-06')==set()
 assert patient_number_keys('The level was 2026 mg/dL.','2026-12-06')==number_keys('2026')
 assert patient_number_keys('December 2025','2026-12-06')==number_keys('2025')


@pytest.mark.parametrize('correct,status',[(True,'generated'),(False,'invalid_evidence')])
def test_bad_count_units_receive_one_rewrite_and_still_require_validation(client,correct,status):
 from uuid import UUID
 from sqlalchemy import select
 from server.foundation.models import DocumentPage,LabResult
 from server.foundation.extraction import lab_values
 api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
 doc=seed_document(api,FIRST_EMAIL)
 with api.app.state.sessions.begin() as db:
  row=db.scalar(select(LabResult).join(DocumentPage).where(DocumentPage.document_id==UUID(doc)))
  row.extracted=lab_values('Platelets','112','10^3/uL','150 - 450');row.source_text='Platelets 112 10^3/uL'
 class Model:
  model='synthetic-cloud';answers=0
  def generate(self,instruction,parts,shape):
   if shape is Decision:return Decision(calls=[{'name':'get_latest_results','query':'Platelets'}],subquestions=['count'])
   assert shape is AgentAnswer;self.answers+=1
   data=json.loads(parts[0]['text'])
   if self.answers==2:assert 'previous_draft' in data and 'validation_feedback' in data
   value='112 thousand' if correct and self.answers==2 else '112 million'
   return AgentAnswer(paragraphs=[{'text':f'Platelets were {value} per microliter.','sources':[data['sources'][0]['id']]}])
 model=Model();api.app.state.settings=replace(api.app.state.settings,agent_enabled=True);api.app.state.explainer=model
 assert ask(api,chat,owner,'Explain my platelets')['status']==status and model.answers==2


@pytest.mark.parametrize('correct,status',[(True,'generated'),(False,'invalid_evidence')])
def test_citation_only_repair_is_bounded_keeps_text_and_revalidates(client,correct,status):
 from uuid import UUID
 from sqlalchemy import select
 from server.foundation.models import DocumentPage,LabResult
 from server.foundation.extraction import lab_values
 from server.foundation.health_agent import CitationLinks
 api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
 first=seed_document(api,FIRST_EMAIL);second=seed_document(api,FIRST_EMAIL)
 with api.app.state.sessions.begin() as db:
  row=db.scalar(select(LabResult).join(DocumentPage).where(DocumentPage.document_id==UUID(second)))
  row.extracted=lab_values('Demo analyte','2.30','mg/dL','1 - 3');row.source_text='Demo analyte | 2.30 | mg/dL | 1 - 3'
 state={'repairs':0,'answers':0}
 class Planner:
  model='synthetic-planner'
  def generate(self,instruction,parts,shape):
   if shape is Decision:return Decision(calls=[{'name':'get_biomarker_history','query':'Demo analyte'}],subquestions=['value'])
   assert shape is CitationLinks;state['repairs']+=1
   data=json.loads(parts[0]['text']);assert data['paragraphs'][0]['text']=='The recorded value is 2.30 mg/dL.'
   return CitationLinks(sources=[[state['right'] if correct else state['wrong']]])
 class Answerer:
  model='synthetic-answer';planner=Planner()
  def generate(self,instruction,parts,shape):
   state['answers']+=1;sources=json.loads(parts[0]['text'])['sources']
   state['right']=next(s['id'] for s in sources if s['lab']['value']=='2.30')
   state['wrong']=next(s['id'] for s in sources if s['lab']['value']!='2.30')
   return AgentAnswer(paragraphs=[{'text':'The recorded value is 2.30 mg/dL.','sources':[state['wrong']]}])
 api.app.state.settings=replace(api.app.state.settings,agent_enabled=True)
 api.app.state.explainer=Answerer()
 result=ask(api,chat,owner,'What value did the report record?')
 assert result['status']==status and state['answers']==1 and state['repairs']==1
 if correct:assert result['answer']=='The recorded value is 2.30 mg/dL.' and result['activity'][-1]['tool']=='verify_answer'


def test_budget_exhaustion_is_distinct_from_provider_outage(client):
 from server.foundation.answering import AIBudgetExceeded
 api,codes=client;owner=signup(api,codes,FIRST_EMAIL);chat=conversation(api,owner)
 class Limited:
  model='synthetic-limited'
  def generate(self,*args,**kwargs):raise AIBudgetExceeded('Authorized test budget exhausted')
 api.app.state.settings=replace(api.app.state.settings,agent_enabled=True,ai_provider='gemini')
 api.app.state.explainer=Limited()
 result=ask(api,chat,owner,'Explain my reports')
 assert result['status']=='ai_budget_exhausted' and 'allowance' in result['answer']
