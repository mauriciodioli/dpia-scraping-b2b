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


def _sqlite_app():
    """App mínima ligada a SQLite en memoria: el gestor autorizado administra sus transacciones."""
    from utils.db import db
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite://', SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    return app


def _persisted_schedule_body(engine, app_db):
    import json
    from types import SimpleNamespace
    from uuid import NAMESPACE_URL, uuid5

    from sqlalchemy import event, text

    from services.business_video_preparation import business_video_request_id
    from utils.db_session import get_db_session

    business = project()
    key = business_video_request_id(42, business['schedule']['id'], 17)
    schedule = str(uuid5(NAMESPACE_URL, f'immediate-task:42:{key}'))

    @event.listens_for(engine, 'connect')
    def sql_fixture(connection, _):
        connection.create_function('JSON_UNQUOTE', 1, lambda value: 'true' if value == 1 else value)

    schema = (
        'CREATE TABLE agentes (id INTEGER, usuario_id INTEGER)',
        'CREATE TABLE agente_tareas (id INTEGER, agente_id INTEGER, tipo TEXT, parametros JSON)',
        'CREATE TABLE publicacion (id INTEGER, user_id INTEGER, estado TEXT)',
        'CREATE TABLE estado_publi_usu (publicacion_id INTEGER, estado TEXT)',
        'CREATE TABLE ae_schedules (id TEXT, owner_id INTEGER, agent_id TEXT, legacy_task_id INTEGER, enabled INTEGER)',
        'CREATE TABLE ae_jobs (id TEXT, owner_id INTEGER, agent_id TEXT, schedule_id TEXT, legacy_task_id INTEGER, state TEXT, error_code TEXT, created_at TEXT, finished_at TEXT)',
        'CREATE TABLE ae_results (owner_id INTEGER, job_id TEXT, version INTEGER, payload JSON)',
        'CREATE TABLE ae_agent_events (owner_id INTEGER, agent_id TEXT, action TEXT, details JSON, created_at TEXT)',
        'CREATE TABLE ae_tasks (id TEXT, owner_id INTEGER, job_id TEXT, position INTEGER, tool_id TEXT, state TEXT)',
        'CREATE TABLE ae_attempts (id TEXT, owner_id INTEGER, task_id TEXT, number INTEGER, worker_id TEXT, provider_id TEXT, state TEXT, error_code TEXT, started_at TEXT, finished_at TEXT)',
    )
    with get_db_session() as _tx:
        conn = _tx.connection()
        for ddl in schema:
            conn.exec_driver_sql(ddl)
        conn.execute(text('INSERT INTO agentes VALUES (25, 42)'))
        conn.execute(text('INSERT INTO publicacion VALUES (17, 42, :state), (18, 42, :state)'), {'state': 'activo'})
        params = {'source': {'type': 'publication', 'application': 'bot421', 'publication_id': 17},
                  '_publication_execution': {'key': key}}
        conn.execute(text("INSERT INTO agente_tareas VALUES (59, 25, 'VIDEO_GENERAR', :params)"),
                     {'params': json.dumps(params)})
        conn.execute(text("INSERT INTO ae_schedules VALUES (:schedule, 42, 'agent', 59, 1)"), {'schedule': schedule})
        conn.execute(text("INSERT INTO ae_agent_events VALUES (42, 'agent', 'TASK_SCHEDULE_CREATED', :event, '2026-01-01')"),
                     {'event': json.dumps({'immediate': True, 'schedule_id': schedule})})
    url = 'https://storage.example/cover.mp4'
    if True:
        with app_db.app_context():
            project_business_video(42, business)
            assert business['operations']['36']['state'] == 'SCHEDULED'
        # No request from the panel drives these persisted Agents transitions.
        with get_db_session() as _tx:
            conn = _tx.connection()
            conn.execute(text("INSERT INTO ae_jobs VALUES ('job', 42, 'agent', :schedule, 59, 'RUNNING', NULL, '2026-01-01', NULL)"),
                         {'schedule': schedule})
            conn.execute(text("INSERT INTO ae_tasks VALUES ('task', 42, 'job', 0, 'dpia.video.produce', 'RUNNING')"))
            conn.execute(text("INSERT INTO ae_attempts VALUES ('attempt', 42, 'task', 1, 'worker', 'heygen', 'RUNNING', NULL, '2026-01-01 10:00:00', NULL)"))
            conn.execute(text("INSERT INTO ae_attempts VALUES ('other-owner', 43, 'task', 1, 'worker', 'heygen', 'RUNNING', NULL, '2026-01-01 10:00:00', NULL)"))
        running = bot421_video.generation_status(42, 17, request_id=key)
        assert running['state'] == 'RUNNING'
        assert [row['id'] for row in running['tasks'][0]['attempts']] == ['attempt']
        assert bot421_video.generation_notifications(publications=[17, 18]) == {}
        with get_db_session() as _tx:
            conn = _tx.connection()
            conn.execute(text("UPDATE ae_jobs SET state='DELIVERED', finished_at='2026-01-01 10:00:15' WHERE id='job'"))
            conn.execute(text("UPDATE ae_tasks SET state='COMPLETED' WHERE id='task'"))
            conn.execute(text("UPDATE ae_attempts SET state='COMPLETED', finished_at='2026-01-01 10:00:15' WHERE id='attempt'"))
            conn.execute(text("INSERT INTO ae_results VALUES (42, 'job', 1, :payload)"),
                         {'payload': json.dumps({'video': {'state': 'COMPLETED', 'url': url}})})
        # This is the existing public notification read used by Bot421 for the cover.
        assert bot421_video.generation_notifications(publications=[17, 18]) == {
            17: {'url': url, 'expires_at': None}}
        terminal = bot421_video.generation_status(42, 17, request_id=key)
        assert terminal['state'] == 'COMPLETED'
        assert terminal['tasks'][0]['attempts'][0]['duration_seconds'] == 15
        with app_db.app_context(), patch(
                'services.business_video_operation.read_agent_history', return_value={
                    'result': {'video': {'url': url}}, 'manager_decision': 'ACCEPT'}):
            project_business_video(42, business)
        assert business['operations']['36']['text'] == url
        assert business['operations']['36']['assessment'] == {'manager_decision': 'ACCEPT'}
        assert business['tasks'][0]['attempts'][0]['id'] == 'attempt'


def test_persisted_schedule_tracks_attempts_and_serves_cover_without_panel():
    app_db = _sqlite_app()
    with app_db.app_context():
        from utils.db import db
        _persisted_schedule_body(db.engine, app_db)


def test_continue_reports_the_actual_unsupported_language():
    app = Flask(__name__)
    app.secret_key = 'test'
    app.register_blueprint(intent_bp)
    business = project()
    business['operations']['34']['content']['language'] = 'pl-PL'
    business['operations']['10']['confirmed_context'] = {'language': 'es'}
    client = app.test_client()
    with client.session_transaction() as session:
        session['user_id'] = 42
    with patch('services.business_progress.relay_business', return_value=business), \
            patch.object(bot421_video, 'generation_status', return_value={'state': 'IDLE'}), \
            patch.object(bot421_video, 'dispatch') as dispatch:
        response = client.post('/api/consultas/negocio/progreso',
                               json={'schedule_id': business['schedule']['id'], 'operation_id': 36},
                               headers={'X-DPIA-Action': 'continue-operation'})
    assert response.status_code == 422
    assert response.json['error'] == 'business_video_language_unsupported'
    assert 'pl-PL' in response.json['message']
    video = response.json['business']['operations']['36']
    assert video['state'] == 'PENDING' and video['can_continue']
    dispatch.assert_not_called()
