"""Salas con datos reales: combinación de Business y Bot421, aislamiento y fallas parciales."""
import hashlib
import hmac
from urllib.parse import urlsplit

import pytest
import requests
from flask import Flask

from routes.office_routes import office_bp
from model.office import _READY
from services.operacion_diaria import FUENTES
from services.office import OfficeStore, default_layout
from utils.db import db

USER, PID, OTRO, AJENO = 7, 101, 102, 201
SECRETO_BOT = 'b' * 40


class Respuesta:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        if self.body is None:
            raise ValueError
        return self.body


@pytest.fixture()
def servicios(monkeypatch):
    estado = {'business': None, 'bot421': None, 'llamadas': [], 'alterar': {}}

    def get(_self, url, headers=None, **_kwargs):
        partes = urlsplit(url)
        fuente = 'business' if partes.hostname == 'business.test' else 'bot421'
        estado['llamadas'].append((fuente, partes.path + '?' + partes.query, headers))
        falla = estado[fuente]
        if isinstance(falla, Exception):
            raise falla
        if falla:
            return Respuesta(falla, {'error': 'x'})
        if partes.path.endswith('/negocios'):
            return Respuesta(200, {'owner_id': USER, 'negocios': [{'publicacion_id': PID}, {'publicacion_id': OTRO}]})
        pid = int(partes.path.split('/negocios/')[1].split('/')[0])
        if pid == AJENO:
            return Respuesta(404, {'error': 'not_found'})
        return Respuesta(200, {'contrato': 'b2b.v1' if fuente == 'business' else 'bot421-b2b.v1', 'owner_id': USER,
                               'publicacion_id': pid, 'disponibilidad': 'disponible', 'monedas': ['MXN'],
                               'actualizado_en': '2026-12-22T08:00:00Z', 'datos': {'de': pid}, **estado['alterar']})

    monkeypatch.setattr(requests.Session, 'get', get)
    monkeypatch.setenv('DPIA_BOT421_B2B_HMAC_SECRET', SECRETO_BOT)
    return estado


@pytest.fixture()
def client(tmp_path):
    app = Flask(__name__, template_folder='../templates', static_folder='../static')
    app.config.update(TESTING=True, SECRET_KEY='t', BUSINESS_INTERNAL_URL='https://business.test',
                      BOT421_INTERNAL_URL='https://bot421.test', DPIA_BUSINESS_HMAC_SECRET='s' * 40,
                      SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'o.sqlite'))
    db.init_app(app)
    app.register_blueprint(office_bp)
    # El registro de tablas creadas usa id(motor), que Python puede repetir entre pruebas.
    _READY.clear()
    with app.app_context():
        client = app.test_client()
        with client.session_transaction() as s:
            s['user_id'] = USER
        yield client
        db.engine.dispose()


def sala(client, nombre, pid=PID):
    return client.get(f'/api/oficina/negocios/{pid}/salas/{nombre}?owner_id=999')


def test_ventas_combina_catalogo_de_business_y_pedidos_de_bot421(client, servicios):
    body = sala(client, 'ventas').get_json()
    assert body['success'] and set(body['fuentes']) == {'business', 'bot421'}
    assert [r for _, r, _ in servicios['llamadas']] == [
        f'/api/internal/b2b/v1/negocios/{PID}/detalle/ventas?owner_id={USER}',
        f'/api/internal/b2b/v1/negocios/{PID}/ventas?owner_id={USER}']


def test_firma_de_bot421_cubre_metodo_ruta_y_propietario(client, servicios):
    sala(client, 'diseno')
    ruta, h = next((r, h) for fuente, r, h in servicios['llamadas'] if fuente == 'bot421')
    cadena = '\n'.join(('GET', ruta, h['X-DPIA-Timestamp'], h['X-DPIA-Request-ID'])).encode() + b'\n'
    assert h['X-DPIA-Signature'] == hmac.new(SECRETO_BOT.encode(), cadena, hashlib.sha256).hexdigest()


def test_una_fuente_caida_no_oculta_la_otra_ni_se_informa_como_cero(client, servicios):
    servicios['bot421'] = requests.ConnectTimeout()
    response = sala(client, 'ventas')
    fuentes = response.get_json()['fuentes']
    assert response.status_code == 200 and fuentes['business']['estado'] == 'disponible'
    assert fuentes['bot421'] == {'estado': 'error', 'error': 'bot421_unavailable'}


def test_todas_las_fuentes_caidas_responden_503(client, servicios):
    servicios['business'] = 500
    response = sala(client, 'compras')
    assert response.status_code == 503 and response.get_json()['success'] is False


@pytest.mark.parametrize('alterar', [{'publicacion_id': OTRO}, {'owner_id': 8}, {'contrato': 'b2b.v9'}, {'datos': None}])
def test_respuesta_de_otro_negocio_o_contrato_se_descarta(client, servicios, alterar):
    servicios['alterar'] = alterar
    assert sala(client, 'compras').status_code == 503


@pytest.mark.parametrize('sala_pedida', sorted(FUENTES))
@pytest.mark.parametrize('rechaza', ['business', 'bot421'])
@pytest.mark.parametrize('codigo', [403, 404])
def test_un_rechazo_descarta_el_200_de_la_otra_fuente(client, servicios, sala_pedida, rechaza, codigo):
    servicios[rechaza] = codigo
    response = sala(client, sala_pedida)
    body = response.get_json()
    assert response.status_code == codigo and body['success'] is False
    # Ni los datos ni el nombre de la fuente que sí respondió.
    assert set(body) == {'success', 'error'}


@pytest.mark.parametrize('codigo', [403, 404])
@pytest.mark.parametrize('rechaza, caida', [('business', 'bot421'), ('bot421', 'business')])
def test_un_rechazo_prevalece_sobre_una_caida(client, servicios, codigo, rechaza, caida):
    servicios[rechaza], servicios[caida] = codigo, requests.ConnectionError()
    response = sala(client, 'ventas')
    assert response.status_code == codigo and 'fuentes' not in response.get_json()


@pytest.mark.parametrize('primero, segundo, esperado', [(403, 404, 403), (404, 403, 404), (403, 403, 403), (404, 404, 404)])
def test_rechazos_distintos_nunca_devuelven_datos(client, servicios, primero, segundo, esperado):
    servicios['business'], servicios['bot421'] = primero, segundo
    response = sala(client, 'ventas')
    assert response.status_code == esperado and 'fuentes' not in response.get_json()


def test_tras_un_rechazo_no_se_consulta_la_otra_fuente(client, servicios):
    servicios['business'] = 404
    sala(client, 'ventas')
    assert [fuente for fuente, _, _ in servicios['llamadas']] == ['business']


def test_negocio_ajeno_y_sala_desconocida_responden_404(client, servicios):
    assert sala(client, 'ventas', AJENO).status_code == 404
    antes = len(servicios['llamadas'])
    assert sala(client, 'pagos').status_code == sala(client, 'ventas', 0).status_code == 404
    assert len(servicios['llamadas']) == antes


def test_sin_sesion_no_consulta(client, servicios):
    with client.session_transaction() as s:
        s.clear()
    assert sala(client, 'ventas').status_code == 401 and servicios['llamadas'] == []


def test_el_log_distingue_la_causa_sin_mostrar_secretos(client, servicios, caplog, monkeypatch):
    servicios['business'] = 401
    sala(client, 'compras')
    client.application.config['BUSINESS_INTERNAL_URL'] = ''
    sala(client, 'compras')
    monkeypatch.setenv('DPIA_BOT421_B2B_HMAC_SECRET', '')
    sala(client, 'diseno')
    assert all(c in caplog.text for c in ('http_401', 'url_sin_configurar', 'secreto_sin_configurar'))
    assert 's' * 40 not in caplog.text


def test_negocio_sin_oficina_recibe_propuesta_propia_y_no_la_historica(client):
    store = OfficeStore()
    store.save(USER, {k: default_layout()[k] for k in ('business_type', 'rooms')}, 0)
    propuesta = store.get(USER, PID)
    assert propuesta['saved'] is False and propuesta['business_type'] == 'negocio'
    assert [r['key'] for r in propuesta['rooms']] == ['recepcion', 'gerencia', 'presupuestos', 'ventas', 'diseno', 'marketing', 'compras']
    assert store.get(USER)['business_type'] == 'call_center' and store.get(USER)['saved'] is True


@pytest.mark.parametrize('ruta', ['capacidades', 'alertas', 'operaciones'])
@pytest.mark.parametrize('codigo', [403, 404])
def test_las_lecturas_de_business_tambien_respetan_el_rechazo_de_bot421(client, servicios, ruta, codigo):
    servicios['bot421'] = codigo
    response = client.get(f'/api/oficina/negocios/{PID}/{ruta}')
    assert response.status_code == codigo and set(response.get_json()) == {'success', 'error'}


def test_bot421_caido_no_bloquea_una_sala_que_es_solo_de_business(client, servicios):
    servicios['bot421'] = requests.ConnectionError()
    response = sala(client, 'compras')
    assert response.status_code == 200 and set(response.get_json()['fuentes']) == {'business'}
