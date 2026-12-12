import io
import json
import math
import pytest
from server.foundation.semantic import GoogleEmbedding
from server.foundation.answering import SelectionError


def test_google_tasks_dimensions_normalization_and_reservation(monkeypatch):
    reservations=[];requests=[]
    monkeypatch.setattr('server.foundation.ai_budget.reserve',lambda *args:reservations.append(args))
    class HTTP:
        def open(self,request,timeout):
            if request.full_url.endswith(':countTokens'):return io.BytesIO(b'{"totalTokens":3}')
            requests.append(json.loads(request.data))
            assert reservations, 'Reserve before sending'
            return io.BytesIO(json.dumps({'embeddings':[{'values':[2.0]*768}]}).encode())
    model=GoogleEmbedding('test-key');model.http=HTTP()
    vector=model.vectors(['CBC question'])[0]
    assert len(vector)==768 and math.isclose(math.hypot(*vector),1)
    assert requests[-1]['requests'][0]['taskType']=='RETRIEVAL_QUERY'
    assert len(json.loads(model.literals(['CBC document'])[0]))==768
    assert requests[-1]['requests'][0]['taskType']=='RETRIEVAL_DOCUMENT'
    assert reservations[0]==('gemini-embedding-001',35,0)


@pytest.mark.parametrize('values',[[1.0]*384,[float('nan')]*768,[0.0]*768])
def test_google_rejects_invalid_vectors(values,monkeypatch):
    monkeypatch.setattr('server.foundation.ai_budget.reserve',lambda *args:None)
    class HTTP:
        def open(self,request,**kwargs):
            if request.full_url.endswith(':countTokens'):return io.BytesIO(b'{"totalTokens":1}')
            return io.BytesIO(json.dumps({'embeddings':[{'values':values}]}).encode())
    model=GoogleEmbedding('test-key');model.http=HTTP()
    with pytest.raises(SelectionError):model.vectors(['test'])


def test_google_budget_failure_prevents_network(monkeypatch):
    from server.foundation.answering import AIBudgetExceeded
    def deny(*args):raise AIBudgetExceeded('exhausted')
    monkeypatch.setattr('server.foundation.ai_budget.reserve',deny)
    model=GoogleEmbedding('test-key')
    class HTTP:
        def open(self,request,**kwargs):
            assert request.full_url.endswith(':countTokens'), 'No paid call after budget exhaustion'
            return io.BytesIO(b'{"totalTokens":1}')
    model.http=HTTP()
    with pytest.raises(AIBudgetExceeded):model.vectors(['test'])


def test_paid_models_require_explicit_budget(monkeypatch):
    from server.foundation.gemini import Gemini
    from server.foundation.ai_budget import reserve
    from server.foundation.answering import ModelUnavailable
    from server.foundation.generation import SocialReply
    monkeypatch.delenv('AI_TEST_BUDGET_USD',raising=False)
    with pytest.raises(ModelUnavailable,match='spending limit'):
        reserve('gemini-embedding-001',1,0)
    model=Gemini('test-key','gemini-3.5-flash-lite');model.http=object()
    with pytest.raises(ModelUnavailable,match='spending limit'):
        model.generate('Hi',[{'text':'Hi'}],SocialReply)


def test_explicit_cap_removal_skips_ledger_and_count_request(monkeypatch):
    from server.foundation.ai_budget import reserve
    from server.foundation.gemini import Gemini
    from server.foundation.generation import SocialReply
    monkeypatch.setenv('AI_SPENDING_CAP_ENABLED','0')
    monkeypatch.delenv('AI_TEST_BUDGET_USD',raising=False)
    monkeypatch.delenv('DATABASE_URL',raising=False)
    reserve('gemini-3.6-flash',100000,2048)
    calls=[]
    class HTTP:
        def open(self,request,**kwargs):
            assert request.full_url.endswith(':generateContent')
            calls.append(request)
            return io.BytesIO(json.dumps({'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"text":"Hello"}'}]}}]}).encode())
    model=Gemini('test-key','gemini-3.5-flash-lite');model.http=HTTP()
    assert model.generate('Greeting',[{'text':'Hi'}],SocialReply).text=='Hello'
    assert len(calls)==1


def test_semantic_shortlist_prefers_relevance_over_generic_keywords():
    from types import SimpleNamespace
    from server.foundation.retrieval import semantic_score
    relevant=SimpleNamespace(semantic_model='test',semantic_embedding='[1,0]',text='Inflammation marker',title='CRP')
    generic=SimpleNamespace(semantic_model='test',semantic_embedding='[0,1]',text='protein protein reactive',title='Dietary proteins')
    assert semantic_score(relevant,[1,0],'test',{'reactive','protein'})>semantic_score(generic,[1,0],'test',{'reactive','protein'})


def test_native_hba1c_row_survives_equivalent_ai_label_without_duplicate():
    from server.foundation.document_ai import DocumentAnalysis,Lab,merge_analysis
    from server.foundation.extraction import Extraction,Page,lab_values
    source='% Hemoglobin A1c | 6.2 | % | 4.0 - 6.0'
    page=Page(1,source,'native',False)
    base=Extraction('lab_report','2026-01-01',[page],[(1,source,lab_values('% Hemoglobin A1c','6.2','%','4.0 - 6.0'),False)],False)
    output=DocumentAnalysis(kind='lab_report',labs=[Lab(page=1,quote=source,label='HbA1c',value='6.2',unit='%',reference='4.0 - 6.0',reported_flag=None,uncertain=False)],findings=[],report_date=None,summary='Recorded HbA1c is 6.2%.')
    merged=merge_analysis(base,output,{1:page},False)
    assert len(merged.results)==1 and merged.results[0][2]['name']=='% Hemoglobin A1c'


def test_mimic_redacted_text_uses_recorded_numeric_column_and_missing_range():
    from scripts.prepare_mimic_demo import result_text
    from server.foundation.extraction import Page,lab_rows
    assert result_text({'value':'___','valuenum':'128'})=='128'
    assert result_text({'value':'<5','valuenum':'5'})=='<5'
    assert result_text({'value':'1.00','valuenum':'1'})=='1.00'
    rows,ambiguous=lab_rows(Page(1,'Test | Result | Unit | Reference\nHDL | 26 | mg/dL | Not recorded','native',False))
    assert not ambiguous and rows[0][2]['reference'] is None and rows[0][2]['range_flag']=='unavailable'


def test_summary_uses_checked_changes_when_severity_is_not_recorded():
    from server.foundation.intelligence import synthesize,Insight
    class Captured:
        model='synthetic-test'
        def generate(self,*args):return Insight(summary='These results indicate mild anemia.',
            changes=['Hemoglobin is 11.0 g/dL.'],questions=[],sources=[1])
    snapshot={'records':[{'id':'synthetic','filename':'fictional.txt','date':'2026-01-01',
        'recorded_results':[{'name':'Hemoglobin','value':'11.0','unit':'g/dL'}]}],'events':[]}
    result=synthesize(Captured(),snapshot,{'series':[]},'update')
    assert result['summary']=='Hemoglobin is 11.0 g/dL.' and result['summary_basis']=='dated_result_changes'
