"""Same-login profile boundaries, including aggregated reads and direct resource IDs."""
from io import BytesIO
from uuid import UUID, uuid4
from sqlalchemy import select
from server.tests.test_foundation import client, database, signup, FIRST_EMAIL, SECOND_EMAIL
from server.tests.test_assistant import conversation, seed_document
from server.foundation.models import PatientArtifact
from server.foundation.intelligence import queue_insight


def test_profiles_isolate_reports_chat_metrics_history_and_artifacts(client):
    api,codes=client
    owner=signup(api,codes,FIRST_EMAIL)
    other=signup(api,codes,SECOND_EMAIL)
    first=api.get('/profiles',headers=owner).json()[0]
    original=seed_document(api,FIRST_EMAIL)
    a={**owner,'X-Profile-ID':first['id']}
    chat=conversation(api,a)
    second=api.post('/profiles',headers=owner,json={'display_name':'Parent'}).json()
    b={**owner,'X-Profile-ID':second['id']}
    assert api.get('/documents',headers=b).json()==[]
    assert api.get('/overview',headers=b).json()['reports']==0
    assert api.get('/health-history',headers=b).json()['records']==[]
    assert api.get('/conversations',headers=b).json()==[]
    for path in [f'/documents/{original}',f'/documents/{original}/download',chat+'/messages']:
        assert api.get(path,headers=b).status_code==404,path
    assert api.get('/documents/'+original,headers=a).status_code==200
    uploaded=api.post('/documents',headers=b,files={'file':('parent.txt',BytesIO(b'Patient Parent\nGlucose | 110 | mg/dL | 70 - 100'),'text/plain')})
    assert uploaded.status_code==202,uploaded.text
    doc=uploaded.json()['document']['id'];job=uploaded.json()['job']['id']
    assert api.get('/documents/'+doc,headers=a).status_code==404
    assert api.get('/jobs/'+job,headers=a).status_code==404
    assert len(api.get('/documents',headers=a).json())==1
    assert len(api.get('/documents',headers=b).json())==1
    with api.app.state.sessions.begin() as db:
        queue_insight(db,UUID(first['id']))
        queue_insight(db,UUID(second['id']))
    with api.app.state.sessions() as db:
        items=db.scalars(select(PatientArtifact).where(PatientArtifact.kind=='insight')).all()
        assert len(items)==2 and all(i.status=='pending' for i in items)
    for headers in (other,{**owner,'X-Profile-ID':str(uuid4())}):
        forged={**headers,'X-Profile-ID':second['id']} if headers is other else headers
        assert api.get('/documents',headers=forged).status_code==404
    assert api.delete('/profiles/'+second['id'],headers=other).status_code==404
    assert api.get('/documents',headers={**owner,'X-Profile-ID':'bad'}).status_code==422
    assert api.delete('/profiles/'+second['id'],headers=owner).status_code==204
    assert api.get('/documents',headers=b).status_code==404
    assert api.get('/documents/'+original,headers=a).status_code==200
    assert api.delete('/profiles/'+first['id'],headers=owner).status_code==409


def test_profile_names_and_scoped_conversation_creation(client):
    api,codes=client;owner=signup(api,codes,FIRST_EMAIL)
    assert api.post('/profiles',headers=owner,json={'display_name':'  '}).status_code==422
    second=api.post('/profiles',headers=owner,json={'display_name':'  Family member  '}).json()
    assert second['display_name']=='Family member'
    b={**owner,'X-Profile-ID':second['id']}
    path=conversation(api,b)
    assert len(api.get('/conversations',headers=b).json())==1
    assert api.get('/conversations',headers=owner).json()==[]
    assert api.get(path+'/messages',headers=owner).status_code==404
    assert api.patch('/profiles/'+second['id'],headers=owner,json={'display_name':'Dad'}).json()['display_name']=='Dad'
