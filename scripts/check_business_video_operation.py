"""Operation 36 tests with an offline scheduler and simulated Agents responses."""
from contextlib import contextmanager
from unittest.mock import Mock, patch
from uuid import uuid4

from flask import Flask
import pytest
from sqlalchemy import JSON, Column, Integer, MetaData, Table

from check_business_video_preparation import QUOTE, TASK, project
from routes.intent_routes import intent_bp
from services import bot421_video
from services.business_video_operation import project_business_video
from services.query_preparation import PreparationError


def body():
    return dict(duration=15, format='16:9', language='es', avatar_id='avatar', voice_id='voice',
                background={'type':'auto'}, expected_revision=7, custom_script='Guion',
                instructions='', idempotency_key=str(uuid4()))


@pytest.mark.parametrize('approved,budget,available,expected', [
    (True, 15, 20, None), (False, 15, 20, 'VIDEO_PRODUCTION_APPROVAL_REQUIRED'),
    (True, 0, 20, 'VIDEO_PRODUCTION_APPROVAL_REQUIRED'), (True, 5, 20, 'VIDEO_BUDGET_INSUFFICIENT'),
    (True, 15, 5, 'INSUFFICIENT_POINTS'),
])
def test_configured_authorization_and_replay(approved, budget, available, expected):
    app = Flask(__name__)
    app.extensions['agent_configuration_store'] = Mock()
    app.extensions['agent_configuration_store'].prepare_publication_video.return_value = TASK
    app.extensions['scraping_quota'] = quota = Mock()
    quota.credits.return_value = {'available': available}
    params = {'_configuration_revision': 7, 'video': {'production': {
        'automatic_production': True, 'commercial_approval': approved, 'budget_credits': budget}}}
    tasks = Table('agente_tareas', MetaData(), Column('id', Integer), Column('parametros', JSON),
                  Column('habilitada', Integer), Column('actualizado_en', Integer))
    conn = Mock()
    def save(statement):
        updated = statement.compile().params['parametros']
        params.clear()
        params.update(updated)
    conn.execute.side_effect = save

    @contextmanager
    def transaction(owner, agent_id):
        yield conn, {'agente_tareas': tasks}, {}

    request = body()
    with app.app_context(), patch.object(bot421_video, 'VideoTaskPreferences') as prefs, \
            patch.object(bot421_video, 'video_quote', return_value=QUOTE), \
            patch.object(bot421_video, 'schedule_immediate_task') as scheduler:
        repo = prefs.return_value.repository
        repo.transaction.side_effect = transaction
        repo.tasks.return_value = [{'id': TASK['id'], 'tipo': 'VIDEO_GENERAR', 'parametros': params}]
        scheduler.return_value = {'schedule': {'id': 'same-schedule'}, 'replayed': False}
        first = bot421_video.dispatch('generate', 42, 17, request, business=True)
        if expected:
            assert first[0]['error'] == expected
            scheduler.assert_not_called()
            conn.execute.assert_not_called()
        else:
            assert first['schedule']['id'] == 'same-schedule'
            scheduler.return_value['replayed'] = True
            repeated = bot421_video.dispatch('generate', 42, 17, request, business=True)
            assert repeated['replayed']
            assert 'commercial' not in params['_publication_execution']
            assert params['video']['production']['commercial_approval'] is True
            assert params['video']['production']['budget_credits'] == 15
            conn.execute.assert_called_once()
            assert scheduler.call_args_list[0] == scheduler.call_args_list[1]


def test_route_projects_errors_and_then_schedules_without_repeating_dependencies():
    app = Flask(__name__)
    app.secret_key = 'test'
    app.register_blueprint(intent_bp)
    business = project()
    client = app.test_client()
    with client.session_transaction() as session:
        session['user_id'] = 42
    path = '/api/consultas/negocio/progreso'
    payload = {'schedule_id': business['schedule']['id'], 'operation_id': 36}
    with patch('services.business_progress.relay_business', return_value=business) as relay, \
            patch.object(bot421_video, 'generation_status', side_effect=[
                {'state': 'IDLE'}, {'state': 'IDLE'}, {'state': 'IDLE'},
                {'state': 'UNCONFIRMED', 'schedule_id': 'same-schedule'}]), \
            patch('services.business_video_operation.prepare_business_video') as prepare, \
            patch.object(bot421_video, 'dispatch') as dispatch:
        request = body()
        prepare.side_effect = [PreparationError('Catalogo sin voz.', 409), {'generation_body': request},
                               {'generation_body': request}]
        dispatch.side_effect = [({'error': 'agent_paused', 'message': 'Agente pausado.'}, 409),
                                {'state': 'SCHEDULED', 'schedule': {'id': 'same-schedule'}}]
        assert client.get(path).json['business']['operations']['36']['can_start_automatically']
        for reason in ('business_video_preparation_failed', 'agent_paused'):
            response = client.post(path, json=payload, headers={'X-DPIA-Action': 'continue-operation'})
            assert response.status_code == 409 and response.json['error'] == reason
        response = client.post(path, json=payload, headers={'X-DPIA-Action': 'continue-operation'})
        assert response.json['business']['operations']['36']['state'] == 'SCHEDULED'
        assert dispatch.call_args_list[0] == dispatch.call_args_list[1]
        assert all(not call.kwargs.get('resume') for call in relay.call_args_list)


def test_delivered_result_and_assessment_come_from_agents():
    business = project()
    job = str(uuid4())
    url = 'https://storage.example/video.mp4'
    history = {'result': {'video': {'url': url}}, 'result_id': 'actual-result',
               'manager_decision': 'ACCEPT', 'result_classification': 'SATISFIED'}
    with Flask(__name__).app_context(), \
            patch.object(bot421_video, 'generation_status', return_value={
                'state': 'COMPLETED', 'job_id': job, 'schedule_id': 'actual-schedule'}), \
            patch('services.business_video_operation.read_agent_history', return_value=history) as read, \
            patch('services.business_video_operation.prepare_business_video') as prepare:
        project_business_video(42, business, start=True)
        prepare.assert_not_called()
        read.assert_called_once_with(42, job_id=job)
    video = business['operations']['36']
    assert video['text'] == url and video['result_id'] == 'actual-result'
    assert video['assessment']['manager_decision'] == 'ACCEPT'
    assert 'tasks' not in video
