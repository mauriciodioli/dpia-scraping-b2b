"""Exercise the existing signed endpoint; no provider, GCS or database I/O."""
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from flask import Flask
from google.api_core.exceptions import PreconditionFailed

from services import business_media, business_publication
from services.agents_commercial import PATH, execute


def send(client, raw, media_type, signed=True):
    stamp = str(int(time.time()))
    signature = hmac.new(b'fixture', stamp.encode() + b'\n' + PATH.encode() + b'\n' + raw,
                         hashlib.sha256).hexdigest()
    return client.post(PATH, data=raw, content_type=media_type,
                       headers={'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': signature if signed else 'invalid'})


def application():
    app = Flask(__name__)
    app.config.update(PWA_ACTIVATION_SECRET='fixture', DPIA_BUSINESS_MEDIA_ENABLED='true',
                      MAX_CONTENT_LENGTH=10 * 1024 * 1024)
    app.add_url_rule(PATH, view_func=execute, methods=['POST'])
    return app.test_client()


def test_publication_returns_an_owner_and_agent_bound_order():
    agent_id, business_id = str(uuid4()), str(uuid4())
    body = {'owner_id': 42, 'business_id': business_id, 'agent_id': agent_id,
            'content': {'title': 'Empanadas', 'description': 'Artesanales.'},
            'photos': [f'https://storage.googleapis.com/bucket_202404/business/42/{uuid4()}-{"a"*64}.png'
                       for _ in range(3)]}
    result = {'publication_id': 17, 'microsite_id': 17, 'url': 'https://dpia.site/publicacion/17'}
    client = application()
    media_type = 'application/vnd.dpia.business-publication+json'
    with patch.object(business_publication, 'persist_business', side_effect=lambda *args: dict(result)) as persist:
        assert send(client, json.dumps(body).encode(), media_type, signed=False).status_code == 401
        persist.assert_not_called()
        for _ in range(2):
            assert send(client, json.dumps(body).encode(), media_type).json == {
                **result, 'video_order': {'owner_id': 42, 'agent_id': agent_id, 'publication_id': 17}}
        del body['agent_id']
        assert send(client, json.dumps(body).encode(), media_type).json == result


def test_signed_video_storage_reuses_the_existing_immutable_object():
    task = str(uuid4())
    data = b'\x00\x00\x00\x10ftypmp42\x00\x00\x00\x00' + bytes(12 * 1024 * 1024)
    digest = hashlib.sha256(data).hexdigest()
    raw = json.dumps({'owner_id': 42, 'task_id': task, 'sha256': digest}).encode() + b'\n' + data
    blob = Mock()
    blob.upload_from_string.side_effect = [None, PreconditionFailed('already uploaded')]
    storage = Mock()
    storage.bucket.return_value.blob.return_value = blob
    user = SimpleNamespace(query=Mock())
    user.query.filter_by.return_value.first.return_value = True
    client = application()
    with patch.object(business_media, 'Usuario', user), patch('google.cloud.storage.Client', return_value=storage):
        assert send(client, raw, 'application/vnd.dpia.business-video', signed=False).status_code == 401
        blob.upload_from_string.assert_not_called()
        for _ in range(2):
            result = send(client, raw, 'application/vnd.dpia.business-video')
            assert result.status_code == 200
            assert result.json['url'].endswith(f'/42/{task}-{digest}.mp4')
        assert send(client, raw + b'changed', 'application/vnd.dpia.business-video').status_code == 400
        png = business_media.PNG + bytes(8 * 1024 * 1024)
        image_header = json.dumps({'owner_id': 42, 'task_id': task, 'sha256': hashlib.sha256(png).hexdigest()})
        result = send(client, image_header.encode() + b'\n' + png, 'application/vnd.dpia.business-image')
        assert result.status_code == 400
        assert result.json['error'] == 'invalid_business_image'
    assert blob.upload_from_string.call_count == 2
    blob.upload_from_string.assert_called_with(data, content_type='video/mp4', if_generation_match=0, timeout=30)


def test_video_continue_exposes_the_agents_error_at_the_browser_endpoint():
    from routes.intent_routes import intent_bp

    app = Flask(__name__)
    app.config.update(AGENTS_INTERNAL_URL='http://agents.test', PWA_ACTIVATION_SECRET='fixture',
                      SECRET_KEY='session-fixture')
    app.register_blueprint(intent_bp)
    client = app.test_client()
    with client.session_transaction() as authenticated:
        authenticated['user_id'] = 42

    schedule_id = str(uuid4())
    for status, error in ((409, 'VIDEO_PRODUCTION_APPROVAL_REQUIRED'),
                          (403, 'VIDEO_PARENT_NOT_AUTHORIZED'),
                          (503, 'business_video_media_unavailable')):
        upstream = Mock(status_code=status)
        upstream.json.return_value = {'error': error}
        with patch('services.business_progress.requests.post', return_value=upstream) as post:
            response = client.post('/api/consultas/negocio/progreso',
                                   json={'schedule_id': schedule_id, 'operation_id': 36},
                                   headers={'X-DPIA-Action': 'continue-operation'})
        assert response.status_code == status
        assert response.json == {'error': error}
        assert post.call_args.args[0] == 'http://agents.test/api/agents/v1/internal/pwa-activations'
        assert json.loads(post.call_args.kwargs['data']) == {
            'operation': 'continue_business', 'owner_id': 42, 'schedule_id': schedule_id, 'operation_id': 36}

    legacy = Mock(status_code=200)
    legacy.json.return_value = {'owner_id': 42, 'business': {'operations': {'36': {
        'state': 'PENDING', 'error': 'business_video_order_missing'}}}}
    with patch('services.business_progress.requests.post', return_value=legacy):
        result = client.post('/api/consultas/negocio/progreso',
                             json={'schedule_id': schedule_id, 'operation_id': 36},
                             headers={'X-DPIA-Action': 'continue-operation'})
    assert result.status_code == 409
    assert result.json == {'error': 'business_video_order_missing'}
