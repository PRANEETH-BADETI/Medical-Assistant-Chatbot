from time import time
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select

from server.foundation.assistant_models import Conversation
from server.foundation.demo import DATA_SOURCE, DEMO_SECONDS, clean_demo_sessions
from server.foundation.models import BrowserSession, PatientProfile, Document
from server.tests.test_foundation import FIRST_EMAIL, TEST_PASSWORD, client, database, signup
from server.tests.test_assistant import seed_document


def prepare(api, codes):
    owner = signup(api, codes, FIRST_EMAIL)
    document_id = seed_document(api, FIRST_EMAIL)
    profile = api.get('/profiles', headers=owner).json()[0]
    other = api.post('/profiles', headers=owner, json={'display_name': 'Private family'}).json()
    with api.app.state.sessions.begin() as db:
        db.get(PatientProfile, UUID(profile['id'])).data_source = DATA_SOURCE
    private_chat = api.post('/conversations', headers=owner).json()['id']
    return owner, document_id, profile['id'], other['id'], private_chat


def visitor(api):
    return TestClient(api.app, headers={'Origin': 'http://localhost:5173'})


def test_demo_reports_are_read_only_and_other_profiles_are_inaccessible(client):
    api, codes = client
    assert api.get('/auth/demo').json() == {'available': False}
    owner, document_id, profile_id, private_id, private_chat = prepare(api, codes)
    assert api.get('/auth/demo').json() == {'available': True}
    with visitor(api) as demo:
        assert demo.post('/auth/demo-session').status_code == 200
        assert demo.get('/auth/me').json() == {'id': 'demo', 'email': 'Demo visitor', 'demo': True}
        assert [p['id'] for p in demo.get('/profiles').json()] == [profile_id]
        assert demo.get('/overview').json()['reports'] == 1
        assert demo.get('/documents/' + document_id).status_code == 200
        assert demo.get('/conversations').json() == []
        assert demo.get('/conversations/' + private_chat + '/messages').status_code == 404
        assert demo.get('/documents', headers={'X-Profile-ID': private_id}).status_code == 404
        assert demo.post('/profiles', json={'display_name': 'Overwrite'}).status_code == 403
        assert demo.patch('/profiles/' + profile_id, json={'display_name': 'Overwrite'}).status_code == 403
        assert demo.delete('/documents/' + document_id).status_code == 403
        assert demo.post('/documents', files={'file': ('test.txt', b'synthetic', 'text/plain')}).status_code == 403
        assert demo.post('/visit-briefs', json={'questions': 'private'}).status_code == 403
    assert api.get('/documents/' + document_id, headers=owner).status_code == 200
    assert api.post('/documents', headers=owner,
                    files={'file': ('private.txt', b'private upload', 'text/plain')}).status_code == 403


def test_demo_chats_are_browser_isolated_and_deleted_on_logout(client):
    api, codes = client
    owner, _, _, _, private_chat = prepare(api, codes)
    with visitor(api) as first, visitor(api) as second:
        assert first.post('/auth/demo-session').status_code == 200
        assert second.post('/auth/demo-session').status_code == 200
        first_id = first.post('/conversations').json()['id']
        second_id = second.post('/conversations').json()['id']
        result = first.post('/conversations/' + first_id + '/messages', json={'question': 'Hi'})
        assert result.status_code == 201, result.text
        assert len(first.get('/conversations/' + first_id + '/messages').json()) == 2
        assert [c['id'] for c in first.get('/conversations').json()] == [first_id]
        assert [c['id'] for c in second.get('/conversations').json()] == [second_id]
        assert second.get('/conversations/' + first_id + '/messages').status_code == 404
        assert second.delete('/conversations/' + first_id).status_code == 404
        assert [c['id'] for c in api.get('/conversations', headers=owner).json()] == [private_chat]
        assert first.post('/auth/logout').status_code == 204
        assert first.get('/overview').status_code == 401
        with api.app.state.sessions() as db:
            assert db.scalar(select(Conversation.__table__.c.id).where(Conversation.__table__.c.id == UUID(first_id))) is None
        assert second.get('/conversations/' + second_id + '/messages').status_code == 200


def test_expired_demo_sessions_are_pruned_without_expiring_normal_sessions(client):
    api, codes = client
    prepare(api, codes)
    assert api.post('/auth/browser-session', headers={'Origin': 'http://localhost:5173'},
                    data={'username': FIRST_EMAIL, 'password': TEST_PASSWORD}).status_code == 200
    with api.app.state.sessions.begin() as db:
        normal = db.scalar(select(BrowserSession).where(BrowserSession.demo_profile_id.is_(None)))
        normal.created_at = int(time()) - DEMO_SECONDS - 1
    with visitor(api) as demo:
        assert demo.post('/auth/demo-session').status_code == 200
        chat_id = demo.post('/conversations').json()['id']
        with api.app.state.sessions.begin() as db:
            session = db.scalar(select(BrowserSession).where(BrowserSession.demo_profile_id.is_not(None)))
            session.created_at = int(time()) - DEMO_SECONDS - 1
        assert demo.get('/overview').status_code == 401
        with api.app.state.sessions() as db:
            clean_demo_sessions(db)
            assert db.scalar(select(Conversation.__table__.c.id).where(Conversation.__table__.c.id == UUID(chat_id))) is None
    assert api.get('/auth/me').json()['demo'] is False


def test_demo_requires_trusted_origin_and_unique_source_profile(client):
    api, codes = client
    _, document_id, _, private_id, _ = prepare(api, codes)
    assert api.post('/auth/demo-session').status_code == 403
    with api.app.state.sessions.begin() as db:
        # Ambiguity only counts profiles containing eligible sample documents.
        profile = db.get(PatientProfile, UUID(private_id))
        profile.data_source = DATA_SOURCE
    with visitor(api) as demo:
        assert demo.post('/auth/demo-session').status_code == 200
    with api.app.state.sessions.begin() as db:
        db.add(Document(patient_id=UUID(private_id), filename='synthetic-demo.txt',
                        status='ready', media_type='text/plain', sha256='f' * 64))
    assert api.get('/auth/demo').json() == {'available': False}
    with visitor(api) as demo:
        assert demo.post('/auth/demo-session').status_code == 503
