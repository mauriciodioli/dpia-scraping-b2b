"""Exercise the existing signed endpoint; no provider, GCS or database I/O."""
import hashlib
import hmac
import json
import time
from unittest.mock import patch
from uuid import uuid4

from flask import Flask

from services import business_publication
from services.agents_commercial import PATH, execute


def send(client, raw, media_type, signed=True):
    stamp = str(int(time.time()))
    signature = hmac.new(b'fixture', stamp.encode() + b'\n' + PATH.encode() + b'\n' + raw,
                         hashlib.sha256).hexdigest()
    return client.post(PATH, data=raw, content_type=media_type,
                       headers={'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': signature if signed else 'invalid'})


def application():
    app = Flask(__name__)
    app.config.update(PWA_ACTIVATION_SECRET='fixture', DPIA_BUSINESS_MEDIA_ENABLED='true')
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
