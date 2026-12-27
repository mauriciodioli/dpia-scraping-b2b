import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from flask import Flask
from routes.intent_routes import intent_bp
from services.agent_activation import PATH

SECRET = 'business-integration-test-key'
SCHEDULE = 'fd837840-4c8c-41d0-9062-18e9f36233ac'


def client_for_owner():
    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', AGENTS_INTERNAL_URL='http://agents.test',
                      PWA_ACTIVATION_SECRET=SECRET)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    with client.session_transaction() as state:
        state['user_id'] = 7
    return client


def body(**changes):
    base = {'schedule_id': SCHEDULE, 'operation_id': 30, 'authorization_id': str(uuid4()), 'expected_revision': 3}
    base.update(changes)
    return base


def post(client, payload):
    return client.post('/api/consultas/negocio/progreso', json=payload,
                       headers={'X-DPIA-Action': 'authorize-operation'})


def test_owner_authorization_is_relayed_with_exactly_the_declared_fields():
    client = client_for_owner()
    sent = []

    def agents(url, *, data, headers, **options):
        sent.append(json.loads(data))
        return SimpleNamespace(status_code=200, json=lambda: {'owner_id': 7, 'business': {'schedule': {'id': SCHEDULE}}})

    with patch('services.business_progress.requests.post', side_effect=agents):
        response = post(client, body())
    assert response.status_code == 200
    assert response.json['business']['schedule']['id'] == SCHEDULE
    assert sent == [{'operation': 'authorize_business_operation', 'owner_id': 7, 'schedule_id': SCHEDULE,
                     'operation_id': 30, 'authorization_id': sent[0]['authorization_id'], 'expected_revision': 3}]


def test_extra_fields_such_as_a_timetable_or_a_limit_are_refused_before_relay():
    client = client_for_owner()
    with patch('services.business_progress.requests.post') as transport:
        for extra in ({'timing': {'frequency': 'DAILY'}}, {'limit_points': 1000}):
            response = post(client, {**body(), **extra})
            assert response.status_code == 400
    transport.assert_not_called()


def test_only_operation_30_can_be_authorized_from_the_browser():
    client = client_for_owner()
    with patch('services.business_progress.requests.post') as transport:
        response = post(client, body(operation_id=26))
    assert response.status_code == 400
    transport.assert_not_called()


def test_ids_and_revision_must_be_well_formed():
    client = client_for_owner()
    with patch('services.business_progress.requests.post') as transport:
        for changes in ({'schedule_id': 'nope'}, {'authorization_id': 'nope'}, {'expected_revision': 0},
                        {'expected_revision': '3'}):
            assert post(client, body(**changes)).status_code == 400
    transport.assert_not_called()


def test_authorization_requires_a_session():
    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', AGENTS_INTERNAL_URL='http://agents.test',
                      PWA_ACTIVATION_SECRET=SECRET)
    app.register_blueprint(intent_bp)
    response = app.test_client().post('/api/consultas/negocio/progreso', json=body(),
                                      headers={'X-DPIA-Action': 'authorize-operation'})
    assert response.status_code == 401
