import pytest
import subprocess
import sys

from server.foundation.answering import SelectionError
from server.foundation.intelligence import HistoryExplanation, Insight, synthesize
from server.foundation.patient_history import condition_mentions, readable_history, recorded_priority


def event(label, date='2026-01-01', **extra):
    return {'category': 'condition', 'label': label, 'value': 'Recorded condition',
            'date': date, 'document_id': 'synthetic-report', 'filename': 'synthetic.txt', **extra}


def test_history_keeps_latest_mention_and_source_based_priority():
    mentions = condition_mentions([event('Stage 5 kidney disease'),
        event('Stage 5 kidney disease', '2026-02-01'), event('Old injury', '2026-03-01')])
    assert len(mentions) == 2
    cards = readable_history([], mentions)
    assert cards[0]['title'] == 'Stage 5 kidney disease'
    assert cards[0]['date'] == '2026-02-01'
    assert cards[1]['date'] == '2026-03-01'
    assert recorded_priority([event('No urgent concern')])[0] == 0
    assert recorded_priority([event('Critical finding', uncertain=True)])[0] == 0
    assert recorded_priority([event('Urgent assessment recorded')])[0] == 2


def test_patient_explanation_keeps_original_sources_and_rejects_invented_details():
    mentions = condition_mentions([event('Stage 5 kidney disease')])
    item = HistoryExplanation(title='Kidney condition',
        explanation='Your records describe kidney disease.', event_sources=[1])
    card = readable_history([item], mentions)[0]
    assert card['basis'] == 'generated'
    assert card['events'][0]['label'] == 'Stage 5 kidney disease'
    for updates in ({'event_sources': [99]}, {'explanation': 'Your result is 9999.'},
                    {'explanation': 'You have severe disease.'},
                    {'explanation': 'Your records describe stage 3 disease.'}):
        with pytest.raises(SelectionError):
            readable_history([item.model_copy(update=updates)], mentions)


def test_rejects_overlapping_history_sources_and_keeps_uncovered_conditions():
    mentions = condition_mentions([event('Condition A'), event('Condition B')])
    item = HistoryExplanation(title='History', explanation='A condition is recorded.', event_sources=[1])
    cards = readable_history([item], mentions)
    assert len(cards) == 2 and cards[1]['basis'] == 'source_wording'
    with pytest.raises(SelectionError):
        readable_history([item, item], mentions)


def test_summary_keeps_valid_prose_when_one_sentence_has_unrecorded_severity():
    class Model:
        model = 'synthetic-test'

        def generate(self, instruction, parts, shape):
            assert 'three short paragraphs' in instruction
            return Insight(summary='These results indicate mild anemia. Your report records a low hemoglobin result.',
                changes=['Hemoglobin is 11.0 g/dL.'], questions=[], sources=[1])
    snapshot = {'records': [{'id': 'synthetic', 'filename': 'synthetic.txt', 'date': '2026-01-01',
        'recorded_results': [{'name': 'Hemoglobin', 'value': '11.0', 'unit': 'g/dL', 'range_flag': 'below'}]}], 'events': []}
    result = synthesize(Model(), snapshot, {'series': []}, 'health update')
    assert result['summary'] == 'Your report records a low hemoglobin result.'
    assert result['summary_basis'] == 'generated_overview_checked'
    assert result['prompt_version'] == 'patient-overview-v2'


def test_standalone_database_tools_enforce_profile_scope_without_api_import():
    script = '''
import sys
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from server.foundation.database import create_database_engine
engine = create_database_engine('sqlite:///:memory:')
from server.foundation.models import Base, Account, PatientProfile, Document
Base.metadata.create_all(engine)
with Session(engine) as db:
    owner = Account(id=uuid4(), email='synthetic@example.com', password_hash='test-only')
    db.add(owner); db.flush()
    a, b = PatientProfile(id=uuid4(), account_id=owner.id), PatientProfile(id=uuid4(), account_id=owner.id)
    db.add_all([a, b]); db.flush()
    first = Document(id=uuid4(), patient_id=a.id, filename='synthetic-a.txt', status='ready', sha256='a'*64)
    second = Document(id=uuid4(), patient_id=b.id, filename='synthetic-b.txt', status='ready', sha256='b'*64)
    db.add_all([first, second]); db.commit()
    identifier = first.id
    db.info['patient_id'] = a.id
    assert db.scalars(select(Document.id)).all() == [identifier]
assert 'server.main' not in sys.modules
'''
    subprocess.run([sys.executable, '-c', script], check=True, capture_output=True, text=True, timeout=20)
