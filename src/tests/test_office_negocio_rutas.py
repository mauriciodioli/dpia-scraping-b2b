"""PR E: las rutas de oficina aíslan por publicacion_id y verifican pertenencia antes de leer o escribir."""
import hashlib
import hmac
import json
import time

import pytest
from flask import Flask

from routes.office_routes import EVENTS_PATH, office_bp
from services import business_client
from services.business_client import BusinessUnavailable
from services.office import PRESETS
from utils.db import db

SECRET = 'office-test-key'
USER = 7
A, B = 101, 102
ACTION = {'X-DPIA-Action': 'configure-office'}


@pytest.fixture()
def app(tmp_path, monkeypatch):
    app = Flask(__name__, template_folder='../templates', static_folder='../static')
    app.config.update(TESTING=True, SECRET_KEY='test-session', PWA_ACTIVATION_SECRET=SECRET,
                      BUSINESS_INTERNAL_URL='https://business.test', DPIA_BUSINESS_HMAC_SECRET='b' * 40,
                      SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'rutas.sqlite'))
    db.init_app(app)
    app.register_blueprint(office_bp)
    state = {'negocios': [{'publicacion_id': A, 'titulo': 'A'}, {'publicacion_id': B, 'titulo': 'B'}], 'calls': 0, 'fail': False}

    def listar(owner_id):
        state['calls'] += 1
        if state['fail']:
            raise BusinessUnavailable('business_unavailable')
        assert owner_id == USER
        return {'negocios': state['negocios']}

    monkeypatch.setattr(business_client, 'listar_negocios', listar)
    app.test_state = state
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.engine.dispose()


def login(client):
    with client.session_transaction() as s:
        s['user_id'] = USER


def layout(tipo='tienda'):
    return {'business_type': tipo, 'rooms': [dict(r, skills=list(r['skills'])) for r in PRESETS[tipo]]}


def put(client, pid, tipo='tienda', revision=0):
    body = {**layout(tipo), 'expected_revision': revision}
    if pid is not None:
        body['publicacion_id'] = pid
    return client.put('/api/oficina/configuracion', json=body, headers=ACTION)


def get_office(client, pid=None):
    url = '/api/oficina/configuracion' + (f'?publicacion_id={pid}' if pid is not None else '')
    return client.get(url).get_json()['office']


def signed(client, body):
    raw = json.dumps(body).encode()
    stamp = str(int(time.time()))
    sig = hmac.new(SECRET.encode(), stamp.encode() + b'\n' + EVENTS_PATH.encode() + b'\n' + raw, hashlib.sha256).hexdigest()
    return client.post(EVENTS_PATH, data=raw, headers={'Content-Type': 'application/json',
                                                        'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': sig})


def test_dos_negocios_del_mismo_usuario_tienen_oficinas_separadas(app):
    client = app.test_client(); login(client)
    assert put(client, A, 'tienda').status_code == 200
    assert put(client, B, 'servicios').status_code == 200
    assert get_office(client, A)['business_type'] == 'tienda'
    assert get_office(client, B)['business_type'] == 'servicios'


def test_pid_ajeno_responde_404_y_no_escribe(app):
    client = app.test_client(); login(client)
    response = put(client, 999, 'tienda')
    assert response.status_code == 404
    assert client.get('/api/oficina/configuracion', query_string={'publicacion_id': 999}).status_code == 404
    from model.office import OfficeLayout
    assert db.session.query(OfficeLayout).filter_by(user_id=USER, publicacion_id=999).count() == 0


def test_sin_publicacion_se_mantiene_la_oficina_del_usuario(app):
    client = app.test_client(); login(client)
    before_calls = app.test_state['calls']
    assert put(client, None, 'call_center').status_code == 200
    assert get_office(client)['business_type'] == 'call_center'
    assert app.test_state['calls'] == before_calls  # sin negocio: no se consulta Business


@pytest.mark.parametrize('pid', ['abc', '-1', '1.5', 1.5, True, '9' * 19])
def test_publicacion_mal_formada_se_rechaza_sin_llamar_a_business(app, pid):
    client = app.test_client(); login(client)
    calls = app.test_state['calls']
    response = client.get('/api/oficina/configuracion', query_string={'publicacion_id': pid})
    assert response.status_code == 400
    assert app.test_state['calls'] == calls


def test_business_caido_bloquea_negocios_pero_no_la_oficina_propia(app):
    client = app.test_client(); login(client)
    app.test_state['fail'] = True
    assert client.get('/api/oficina/configuracion', query_string={'publicacion_id': A}).status_code == 503
    assert client.get('/api/oficina/configuracion').status_code == 200


def test_actividad_separa_eventos_por_negocio(app):
    client = app.test_client(); login(client)
    base = {'owner_id': USER, 'room_key': 'ventas', 'kind': 'venta', 'summary': 'Venta', 'amount': 100}
    assert signed(client, {**base, 'publicacion_id': A, 'summary': 'Venta A'}).status_code == 201
    assert signed(client, {**base, 'publicacion_id': B, 'summary': 'Venta B'}).status_code == 201
    assert signed(client, {**base, 'summary': 'Sin negocio'}).status_code == 201
    a = client.get('/api/oficina/actividad', query_string={'publicacion_id': A}).get_json()
    b = client.get('/api/oficina/actividad', query_string={'publicacion_id': B}).get_json()
    sin = client.get('/api/oficina/actividad').get_json()
    assert [e['summary'] for e in a['events']] == ['Venta A']
    assert [e['summary'] for e in b['events']] == ['Venta B']
    assert [e['summary'] for e in sin['events']] == ['Sin negocio']


def test_actividad_de_negocio_ajeno_se_rechaza(app):
    client = app.test_client(); login(client)
    assert client.get('/api/oficina/actividad', query_string={'publicacion_id': 999}).status_code == 404


def test_ventas_de_un_negocio_no_aparecen_en_otro(app):
    client = app.test_client(); login(client)
    headers = {'X-DPIA-Action': 'create-sales-box'}
    box_a = client.post('/api/oficina/ventas', json={'point': 'Centro', 'seller': 'Ana', 'publicacion_id': A}, headers=headers)
    box_b = client.post('/api/oficina/ventas', json={'point': 'Centro', 'seller': 'Ana', 'publicacion_id': B}, headers=headers)
    assert box_a.status_code == 201 and box_b.status_code == 201
    key_a = box_a.get_json()['box']['key']
    resumen_a = client.get('/api/oficina/ventas', query_string={'publicacion_id': A, 'tz': 'UTC'}).get_json()
    resumen_b = client.get('/api/oficina/ventas', query_string={'publicacion_id': B, 'tz': 'UTC'}).get_json()
    assert [b['key'] for b in resumen_a['boxes']] == [key_a]
    assert len(resumen_b['boxes']) == 1 and resumen_b['boxes'][0]['key'] != key_a
    assert client.get('/api/oficina/ventas', query_string={'publicacion_id': A, 'box': resumen_b['boxes'][0]['key'],
                                                           'tz': 'UTC'}).status_code == 404


def test_renombrar_box_de_otro_negocio_responde_404(app):
    client = app.test_client(); login(client)
    headers = {'X-DPIA-Action': 'create-sales-box'}
    key_b = client.post('/api/oficina/ventas', json={'point': 'Sur', 'seller': 'Luis', 'publicacion_id': B},
                        headers=headers).get_json()['box']['key']
    response = client.patch('/api/oficina/ventas', json={'key': key_b, 'seller': 'Otro', 'publicacion_id': A},
                            headers={'X-DPIA-Action': 'rename-sales-box'})
    assert response.status_code == 404


def test_presets_sin_negocio_no_cambian(app):
    client = app.test_client(); login(client)
    assert get_office(client)['saved'] is False
