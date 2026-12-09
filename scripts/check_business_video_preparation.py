"""Exercise the existing B2B video contract without contacting Agents or HeyGen."""
from contextlib import contextmanager
import json
from unittest.mock import Mock, patch
from uuid import uuid4

from flask import Flask
import pytest
from sqlalchemy import JSON, Column, Integer, MetaData, Table

from services import bot421_video
from services.business_video_preparation import prepare_business_video
from services.query_preparation import PreparationError

QUOTE = {'amount': '1.00', 'estimated_usd': '0.95', 'required_credits': 10, 'currency': 'USD',
         'usd_per_credit': '0.10', 'policy_revision': 2, 'provisional': True, 'valid_until': 'fixture'}
TASK = {'id': 59, 'agent_id': 25}


def project():
    return {
        'schedule': {'id': str(uuid4())},
        'operations': {
            '10': {'state': 'COMPLETED', 'publication': {'publication_id': 17, 'microsite_id': 17}},
            '34': {'state': 'COMPLETED', 'content': {'language': 'es-AR', 'title': 'Empanadas',
                   'description': 'Al horno', 'identity': 'La Esquina', 'city': 'Córdoba',
                   'video_script': 'Probá nuestras empanadas.'}},
            '35': {'state': 'COMPLETED', 'images': [{'url': 'https://example.test/unused.png'}]},
        },
    }


@pytest.fixture
def application():
    app = Flask(__name__)
    app.config.update(AGENTS_INTERNAL_URL='http://agents.test', PWA_ACTIVATION_SECRET='fixture')
    app.extensions['agent_configuration_store'] = Mock()
    app.extensions['agent_configuration_store'].prepare_publication_video.return_value = TASK
    with app.app_context():
        yield app


@pytest.mark.parametrize('language,confirmed_language', [
    ('es-AR', None), ('Español', 'es'), ('ES_AR', None), (None, 'es'),
])
def test_prepares_existing_generate_contract_and_never_schedules(application, language, confirmed_language):
    business = project()
    business['operations']['34']['content']['language'] = language
    if confirmed_language:
        business['operations']['10']['confirmed_context'] = {'language': confirmed_language}
    catalog = {'ready': True, 'errors': [],
               'avatars': [{'id': 'wrong_locale', 'gender': 'male', 'language': 'en'},
                           {'id': 'avatar_matching', 'gender': 'female'}, {'id': 'avatar_wrong', 'gender': 'male'}],
               'voices': [{'id': 'voice_wrong', 'gender': 'male', 'language': 'it'},
                          {'id': 'voice_matching', 'gender': 'female', 'language': 'Spanish'}]}
    requests = []

    def respond(url, *, data, **kwargs):
        assert url == 'http://agents.test/api/agents/v1/internal/pwa-activations'
        assert kwargs['headers']['X-DPIA-Signature']
        payload = json.loads(data)
        requests.append(payload)
        assert payload['operation'] in ('video_resources', 'video_quote')
        response = Mock(status_code=200)
        response.json.return_value = catalog if payload['operation'] == 'video_resources' else QUOTE
        return response

    settings = {'revision': 7, 'values': {'format': '9:16'}}
    with patch('services.business_video_preparation.VideoTaskPreferences') as prefs, \
            patch('services.agent_activation.requests.post', side_effect=respond), \
            patch('services.bot421_video.schedule_immediate_task') as schedule:
        prefs.return_value.section.return_value = settings
        first = prepare_business_video(42, business)
        second = prepare_business_video(42, business)
        prefs.return_value.section.assert_called_with(42, 25, 59, 'production')
        schedule.assert_not_called()
    assert first == second
    assert (first['owner_id'], first['publication_id'], first['agent_id'], first['task_id']) == (42, 17, 25, 59)
    assert first['business_content_parent'] == business['schedule']['id']
    assert first['business_operation_id'] == 36
    application.extensions['agent_configuration_store'].prepare_publication_video.assert_called_with(42, 17)
    body = first['generation_body']
    assert set(body) == {'duration', 'format', 'language', 'avatar_id', 'voice_id', 'background',
                         'expected_revision', 'custom_script', 'instructions', 'idempotency_key'}
    assert body['duration'] == 15 and body['expected_revision'] == 7
    assert body['background'] == {'type': 'auto'}
    assert body['custom_script'] == 'Probá nuestras empanadas.'
    assert json.loads(body['instructions']) == {'identity': 'La Esquina', 'title': 'Empanadas',
                                                'description': 'Al horno', 'city': 'Córdoba'}
    assert requests == [
        {'operation': 'video_resources', 'owner_id': 42, 'source_agent_id': 25, 'task_id': 59, 'language': 'es'},
        {'operation': 'video_quote', 'owner_id': 42, 'source_agent_id': 25, 'task_id': 59, 'language': 'es',
         'duration': 15, 'format': '9:16', 'avatar_id': 'avatar_matching', 'voice_id': 'voice_matching'},
    ] * 2
    assert first['indicative_quote']['provisional'] is True

    # Exercise the unchanged generate service with a sandboxed scheduler and no provider.
    metadata = MetaData()
    tasks = Table('agente_tareas', metadata, Column('id', Integer), Column('parametros', JSON),
                  Column('habilitada', Integer), Column('actualizado_en', Integer))
    conn = Mock()
    quota = application.extensions['scraping_quota'] = Mock()
    quota.credits.return_value = {'available': 20}

    @contextmanager
    def transaction(owner, agent_id):
        assert (owner, agent_id) == (42, 25)
        yield conn, {'agente_tareas': tasks}, {}

    key = body['idempotency_key']
    scheduled = Mock(status_code=200)
    schedule = {'id': 'simulated', 'legacy_task_id': 59}
    scheduled.json.return_value = {'api_version': 'agents.v1', 'owner_id': 42, 'source_agent_id': 25,
        'task_id': 59, 'request_id': key, 'schedule': schedule, 'replayed': False,
        'agent': {'configuration_state': 'ENABLED'}}
    with patch.object(bot421_video, 'VideoTaskPreferences') as preferences, \
            patch.object(bot421_video, 'video_quote', return_value=QUOTE), \
            patch('services.agent_activation.requests.post', return_value=scheduled) as scheduler:
        repository = preferences.return_value.repository
        repository.transaction.side_effect = transaction
        repository.tasks.return_value = [{'id': 59, 'tipo': 'VIDEO_GENERAR',
                                          'parametros': {'_configuration_revision': 7}}]
        result = bot421_video.dispatch('generate', 42, 17, body)
        assert result == {'state': 'SCHEDULED', 'task_id': 59, 'schedule': schedule, 'replayed': False}
        scheduler.assert_called_once()
        assert scheduler.call_args.args[0] == 'http://agents.test/api/agents/v1/internal/pwa-activations'
        assert scheduler.call_args.kwargs['headers']['X-DPIA-Signature']
        assert json.loads(scheduler.call_args.kwargs['data']) == {
            'operation': 'run_existing_task_now', 'owner_id': 42, 'source_agent_id': 25,
            'task_id': 59, 'request_id': key}
        persisted = conn.execute.call_args.args[0].compile().params['parametros']
        assert persisted['video']['script']['custom_script'] == body['custom_script']
        assert persisted['_publication_execution']['key'] == key
        assert 'commercial' not in persisted['_publication_execution']


def test_rejects_pair_without_matching_gender_and_language(application):
    catalog = {'ready': True, 'errors': [], 'avatars': [{'id': 'avatar', 'gender': 'male'}],
               'voices': [{'id': 'voice', 'gender': 'female', 'language': 'es'}]}
    with patch('services.business_video_preparation.VideoTaskPreferences') as prefs, \
            patch('services.business_video_preparation.video_resources', return_value=catalog), \
            patch('services.business_video_preparation.video_quote') as quote:
        with pytest.raises(PreparationError, match='mismo género') as error:
            prepare_business_video(42, project())
        assert error.value.status == 409
        quote.assert_not_called()
        prefs.return_value.section.assert_called_once()


def test_stops_before_catalog_when_publication_owner_is_rejected(application):
    store = application.extensions['agent_configuration_store']
    store.prepare_publication_video.side_effect = PreparationError('Publicación no disponible.', 404)
    with patch('services.business_video_preparation.video_resources') as resources:
        with pytest.raises(PreparationError) as error:
            prepare_business_video(42, project())
        assert error.value.status == 404
        resources.assert_not_called()


@pytest.mark.parametrize('operation', ['10', '34'])
def test_requires_both_dependencies(application, operation):
    business = project()
    business['operations'][operation]['state'] = 'RUNNING'
    with pytest.raises(PreparationError, match='deben estar completados') as error:
        prepare_business_video(42, business)
    assert error.value.status == 409
    application.extensions['agent_configuration_store'].prepare_publication_video.assert_not_called()
