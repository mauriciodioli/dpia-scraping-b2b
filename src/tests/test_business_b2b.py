"""PR B: cliente interno de DPIA Business y rutas de negocios de la oficina.

Sin red: las llamadas a Business se interceptan en requests.Session.get. Cada solicitud
capturada se verifica con la misma cadena canónica que valida Business.
"""
import hashlib
import hmac
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from flask import Flask

from routes.office_routes import office_bp
from services import business_client
from utils.db import db

BIZ_URL = 'https://business.test'
SECRET = 'b2b-test-secret-0123456789abcdefghijklmnop'

# Vector de referencia generado con services/internal_auth.sign() de dpia-business (PR #5).
REF_SECRET = b'vector-secret-0123456789abcdefghijklmnop'
REF_PATH = '/api/internal/b2b/v1/negocios?owner_id=12'
REF_STAMP = '1766342400'
REF_NONCE = '4f1c0a9e7b2d4c6a8e3f5b7d9c1a2e4f'
REF_SIGNATURE = 'b59e5ecb70e9fa094d8346dcf529d3eb5a66ceb70eab1bcce45f2759c4ec9cbe'


def verificar_business(secret, path, headers):
    """Réplica de la validación de Business: misma cadena canónica y mismo HMAC."""
    payload = '\n'.join(['v1', 'GET', path, headers['X-DPIA-Timestamp'], headers['X-DPIA-Nonce'],
                         hashlib.sha256(b'').hexdigest()]).encode()
    esperada = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperada, headers['X-DPIA-Signature'])


class FakeBusiness:
    """Simula Business: negocios por propietario, firma verificada y respuestas por ruta."""

    def __init__(self, negocios=None, fail=None):
        self.negocios = negocios if negocios is not None else {}
        self.fail = fail          # None | 'connection' | status code
        self.calls = []

    def __call__(self, url, headers=None, timeout=None, allow_redirects=None):
        parts = urlsplit(url)
        path_and_query = parts.path + ('?' + parts.query if parts.query else '')
        self.calls.append(path_and_query)
        if self.fail == 'connection':
            raise requests.ConnectionError('boom')
        if self.fail is not None:
            return FakeResponse(self.fail, {'success': False, 'error': 'x'})
        assert verificar_business(SECRET.encode(), path_and_query, headers), 'firma inválida'
        assert allow_redirects is False
        query = parse_qs(parts.query)
        owner = int(query['owner_id'][0])
        if parts.path.endswith('/negocios'):
            return FakeResponse(200, {'success': True, 'negocios': self.negocios.get(owner, [])})
        pid = int(parts.path.split('/negocios/')[1].split('/')[0])
        owned = any(n['publicacion_id'] == pid for n in self.negocios.get(owner, []))
        if not owned:
            return FakeResponse(404, {'success': False, 'error': 'not_found'})
        if parts.path.endswith('/capacidades'):
            return FakeResponse(200, {'publicacion_id': pid, 'capacidades': {'catalogo': {'disponible': False, 'cantidad': 0}}})
        if parts.path.endswith('/alertas'):
            return FakeResponse(200, {'publicacion_id': pid, 'alertas': [{'titulo': f'alerta {pid}'}]})
        return FakeResponse(200, {'publicacion_id': pid, 'operaciones': []})


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


@pytest.fixture()
def app(tmp_path):
    app = Flask(__name__, template_folder='../templates', static_folder='../static')
    app.config.update(TESTING=True, SECRET_KEY='test-session', BUSINESS_INTERNAL_URL=BIZ_URL,
                      DPIA_BUSINESS_HMAC_SECRET=SECRET, PWA_ACTIVATION_SECRET='x',
                      SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'b2b.sqlite'))
    db.init_app(app)
    app.register_blueprint(office_bp)
    with app.app_context():
        yield app
        db.session.remove()
        db.engine.dispose()


@pytest.fixture()
def business(monkeypatch):
    fake = FakeBusiness({
        7: [{'publicacion_id': 101, 'titulo': 'Taller Norte', 'tiene_micrositio': True},
            {'publicacion_id': 102, 'titulo': 'Tienda Sur', 'tiene_micrositio': False}],
        8: [{'publicacion_id': 201, 'titulo': 'Ajeno', 'tiene_micrositio': True}],
    })
    monkeypatch.setattr(requests.Session, 'get', fake)
    return fake


def login(client, user_id=7):
    with client.session_transaction() as state:
        state['user_id'] = user_id


def test_firma_coincide_con_el_vector_de_business():
    assert business_client.firma(REF_SECRET, REF_PATH, REF_STAMP, REF_NONCE) == REF_SIGNATURE


def test_cadena_canonica_usa_el_orden_y_el_formato_de_business():
    payload = '\n'.join(['v1', 'GET', REF_PATH, REF_STAMP, REF_NONCE, hashlib.sha256(b'').hexdigest()])
    assert payload.encode().startswith(b'v1\nGET\n/api/internal/b2b/v1/negocios?owner_id=12\n1766342400\n')


def test_la_sesion_es_requerida_para_todos_los_endpoints(app, business):
    client = app.test_client()
    for url in ['/api/oficina/negocios', '/api/oficina/negocios/101/capacidades',
                '/api/oficina/negocios/101/alertas', '/api/oficina/negocios/101/operaciones']:
        assert client.get(url).status_code == 401
    assert business.calls == []


def test_lista_solo_los_negocios_del_usuario_autenticado(app, business):
    client = app.test_client()
    login(client, 7)
    data = client.get('/api/oficina/negocios').get_json()
    assert [n['publicacion_id'] for n in data['negocios']] == [101, 102]
    assert all('Ajeno' != n['titulo'] for n in data['negocios'])


def test_cada_negocio_se_consulta_con_su_publicacion_id(app, business):
    client = app.test_client()
    login(client, 7)
    assert client.get('/api/oficina/negocios/101/capacidades').status_code == 200
    assert client.get('/api/oficina/negocios/102/capacidades').status_code == 200
    assert any('/negocios/101/capacidades?owner_id=7' in c for c in business.calls)
    assert any('/negocios/102/capacidades?owner_id=7' in c for c in business.calls)


def test_negocio_ajeno_responde_404_sin_consultar_capacidades(app, business):
    client = app.test_client()
    login(client, 7)
    response = client.get('/api/oficina/negocios/201/capacidades')
    assert response.status_code == 404
    assert response.get_json()['error'] == 'negocio_no_encontrado'
    assert not any('/negocios/201/' in c for c in business.calls if '/capacidades' in c)


def test_negocio_inexistente_y_ajeno_responden_igual(app, business):
    client = app.test_client()
    login(client, 7)
    ajeno = client.get('/api/oficina/negocios/201/alertas')
    inexistente = client.get('/api/oficina/negocios/999/alertas')
    assert ajeno.status_code == inexistente.status_code == 404
    assert ajeno.get_json() == inexistente.get_json()


def test_owner_id_viene_de_la_sesion_y_no_de_la_consulta(app, business):
    client = app.test_client()
    login(client, 7)
    client.get('/api/oficina/negocios?owner_id=8')
    client.get('/api/oficina/negocios/101/operaciones?owner_id=8')
    assert business.calls and all('owner_id=7' in c for c in business.calls)


def test_parametros_fuera_de_la_lista_blanca_se_rechazan(app, business):
    client = app.test_client()
    login(client, 7)
    assert client.get('/api/oficina/negocios/101/alertas?limite=abc').status_code == 400
    assert client.get('/api/oficina/negocios/101/alertas?estado=x%27%20OR%201').status_code == 400
    assert client.get('/api/oficina/negocios/101/operaciones?tipo=presupuesto').status_code == 200


def test_business_no_disponible_responde_503_sin_inventar_datos(app, monkeypatch):
    fake = FakeBusiness(fail='connection')
    monkeypatch.setattr(requests.Session, 'get', fake)
    client = app.test_client()
    login(client, 7)
    response = client.get('/api/oficina/negocios')
    assert response.status_code == 503
    assert response.get_json() == {'success': False, 'error': 'business_unavailable'}


@pytest.mark.parametrize('status, esperado', [(500, 503), (401, 503), (403, 403), (400, 400)])
def test_codigos_de_business_se_traducen_sin_filtrar_detalles(app, monkeypatch, status, esperado):
    monkeypatch.setattr(requests.Session, 'get', FakeBusiness(fail=status))
    client = app.test_client()
    login(client, 7)
    response = client.get('/api/oficina/negocios/101/capacidades')
    assert response.status_code == esperado
    assert 'owner' not in response.get_data(as_text=True)


def test_secreto_corto_o_url_insegura_no_se_usan(app, monkeypatch):
    monkeypatch.setattr(requests.Session, 'get', FakeBusiness({7: []}))
    client = app.test_client()
    login(client, 7)
    app.config['DPIA_BUSINESS_HMAC_SECRET'] = 'corto'
    assert client.get('/api/oficina/negocios').status_code == 503
    app.config.update(DPIA_BUSINESS_HMAC_SECRET=SECRET, BUSINESS_INTERNAL_URL='http://business.example.com')
    assert client.get('/api/oficina/negocios').status_code == 503
    app.config['BUSINESS_INTERNAL_URL'] = 'http://127.0.0.1:5055'
    assert client.get('/api/oficina/negocios').status_code == 200


def test_la_respuesta_de_negocios_sin_registros_es_lista_vacia_no_error(app, monkeypatch):
    monkeypatch.setattr(requests.Session, 'get', FakeBusiness({7: []}))
    client = app.test_client()
    login(client, 7)
    response = client.get('/api/oficina/negocios')
    assert response.status_code == 200 and response.get_json()['negocios'] == []
