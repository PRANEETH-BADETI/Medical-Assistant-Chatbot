from uuid import UUID
from sqlalchemy import select
from server.foundation.routing import Route, plan
from server.foundation.trends import series
from server.foundation.answering import guardrail, SelectionError
from server.foundation.models import Document
from server.tests.test_foundation import client, database, signup, FIRST_EMAIL, SECOND_EMAIL
from server.tests.test_assistant import seed_document, conversation
import pytest


def test_general_pet_question_is_not_personal_diagnosis():
    assert guardrail("What is PET scan? Is it used to diagnose cancer?", explain_reports=True) is None
    assert guardrail("Do I have cancer?", explain_reports=True) == "medical_advice"


def test_planner_inventory_is_private_and_rejects_invented_ids(client):
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL)
    signup(api,codes,SECOND_EMAIL)
    doc=seed_document(api,FIRST_EMAIL)
    seed_document(api,SECOND_EMAIL)
    chat=conversation(api,owner).rsplit('/',1)[-1]
    class Fake:
        def generate(self,system,parts,shape):
            import json
            payload=json.loads(parts[0]['text'])
            assert len(payload['reports']) == 1
            return Route(intent='records',query='complete blood count',documents=[2],overview=True)
    from server.foundation.models import Account
    with api.app.state.sessions() as db:
        account=db.scalar(select(Account).where(Account.email == FIRST_EMAIL))
        with pytest.raises(SelectionError): plan(Fake(),db,account.id,UUID(chat),'my blood test')


def test_trends_require_dated_certain_matching_units_and_owner(client):
    api,codes=client
    signup(api,codes,FIRST_EMAIL); signup(api,codes,SECOND_EMAIL)
    first=seed_document(api,FIRST_EMAIL)
    from server.foundation.models import Account,DocumentPage,LabResult
    with api.app.state.sessions.begin() as db:
        doc=db.get(Document,UUID(first)); doc.report_date='2026-01-01'
        lab=db.scalar(select(LabResult).join(DocumentPage).where(DocumentPage.document_id==doc.id))
        original=dict(lab.extracted)
        for day,unit in [('2026-02-01','mg/dL'),('2026-03-01','mmol/L')]:
            clone=Document(patient_id=doc.patient_id,filename=day,status='ready',kind='lab_report',report_date=day)
            db.add(clone);db.flush()
            page=DocumentPage(document_id=clone.id,number=1,text='Synthetic',method='native',uncertain=False)
            db.add(page);db.flush()
            db.add(LabResult(page_id=page.id,source_text='Synthetic',extracted={**original,'unit':unit},uncertain=False))
    with api.app.state.sessions() as db:
        account=db.scalar(select(Account).where(Account.email==FIRST_EMAIL))
        other=db.scalar(select(Account).where(Account.email==SECOND_EMAIL))
        result=series(db,account.id)
        assert len(result['series'])==2
        assert {s['unit'] for s in result['series']} == {'mg/dL','mmol/L'}
        assert len(result['series'][0]['points'])==2
        assert series(db,other.id)['series']==[]
