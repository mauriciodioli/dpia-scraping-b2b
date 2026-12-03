import hashlib
import hmac
import json
from unittest.mock import patch

from flask import Flask
from routes.intent_routes import intent_bp
from services.agent_activation import PATH

OBJECTIVE = 'Crear un negocio de elaboración y venta de empanadas en Córdoba, Argentina.'
SECRET = 'business-integration-test-key'


def test_business_chat_never_uses_b2b_openai():
    app = Flask(__name__)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    with patch('routes.intent_routes.interpret') as direct_openai:
        for confirmed in (False, True):
            result = client.post('/api/consultas/resolver-intencion', json={
                'situation': 'start', 'action': 'search', 'answers': [OBJECTIVE, 'También empanadas vegetarianas.'],
                'confirmed': confirmed, 'proposed_objective': 'Texto incompleto',
            })
            assert result.status_code == 200
            assert result.json['state'] == ('CONFIRMED' if confirmed else 'READY_TO_CONFIRM')
            assert result.json['objective'] == OBJECTIVE + '\nTambién empanadas vegetarianas.'
        direct_openai.assert_not_called()


def test_business_relay_is_owner_scoped_signed_and_recoverable():
    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', AGENTS_INTERNAL_URL='http://agents.test',
                      PWA_ACTIVATION_SECRET=SECRET)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    url = '/api/consultas/negocio/progreso'
    assert client.get(url).status_code == 401
    with client.session_transaction() as state:
        state['user_id'] = 7
    assert client.post(url, json={'objective': OBJECTIVE}).status_code == 403
    plan = {'schedule': {'id': 'fd837840-4c8c-41d0-9062-18e9f36233ac'}, 'operations': {}}

    def agents(url, *, data, headers, **options):
        assert url == 'http://agents.test' + PATH
        assert options['allow_redirects'] is False
        signed = headers['X-DPIA-Timestamp'].encode() + b'\n' + PATH.encode() + b'\n' + data
        assert headers['X-DPIA-Signature'] == hmac.new(SECRET.encode(), signed, hashlib.sha256).hexdigest()
        payload = json.loads(data)
        assert payload['owner_id'] == 7
        if payload['operation'] == 'start_business':
            assert payload == {'operation': 'start_business', 'owner_id': 7, 'objective': OBJECTIVE}
        else:
            assert payload['operation'] in ('business_progress', 'continue_business')
            assert payload['schedule_id'] == plan['schedule']['id']
        from types import SimpleNamespace
        return SimpleNamespace(status_code=200, json=lambda: {'owner_id': 7, 'business': plan})

    with patch('services.business_progress.requests.post', side_effect=agents) as transport:
        response = client.post(url, json={'objective': OBJECTIVE}, headers={'X-DPIA-Action': 'start-business'})
        assert response.status_code == 200 and response.json['business'] == plan
        response = client.get(url, query_string={'schedule_id': plan['schedule']['id']})
        assert response.status_code == 200 and response.json['business'] == plan
        assert 'no-store' in response.headers['Cache-Control']
        response = client.post(url, json={'schedule_id': plan['schedule']['id']},
                               headers={'X-DPIA-Action': 'continue-business'})
        assert response.status_code == 200 and response.json['business'] == plan
        assert transport.call_count == 3
