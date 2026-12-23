"""Presupuestos para clientes: pedido, errores de Business, PDF y separación de lo interno."""
import json
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from tests.test_operacion_diaria import PID, Respuesta, USER, client  # noqa: F401  (fixture)

PdfReader = pytest.importorskip('pypdf').PdfReader
HEADERS = {'X-DPIA-Action': 'quote'}
PEDIDO = {'items': [{'producto_id': 4, 'cantidad': '34'}, {'producto_id': 5, 'cantidad': '1.5', 'precio_unitario': '38.50'}]}
DATOS = {
    'publicacion_id': PID, 'moneda': 'MXN', 'completa': True, 'pendientes': [],
    'cliente': {'items': [{'producto_id': 4, 'producto': 'Res <b>& cebolla</b> 🥟', 'cantidad': '34', 'precio_unitario': '40.00', 'subtotal': '1360.00'}],
                'total': '1417.75'},
    'interno': {'lineas': [{'producto': 'Res', 'cantidad': '34', 'costo_total': '603.77', 'ingreso': '1360.00', 'ganancia': '756.23'}],
                'compras': [{'proveedor': {'nombre': 'Molino Centro', 'telefono': '555'}, 'subtotal': '603.77',
                             'insumos': [{'insumo': 'Harina', 'unidad': 'kg', 'cantidad': '2', 'costo': '603.77'}]}],
                'costo_total': '603.77', 'ingreso_total': '1417.75', 'ganancia_total': '813.98', 'margen_porcentual': '57.41'}}


@pytest.fixture()
def business(monkeypatch):
    estado = {'rutas': [], 'respuesta': None, 'datos': json.loads(json.dumps(DATOS))}

    def get(_self, url, headers=None, **_kwargs):
        partes = urlsplit(url)
        estado['rutas'].append(partes.path + '?' + partes.query)
        if partes.path.endswith('/negocios'):
            return Respuesta(200, {'negocios': [{'publicacion_id': PID, 'titulo': 'Empanadas'}]})
        return estado['respuesta'] or Respuesta(200, {'contrato': 'b2b.v1', 'owner_id': USER, 'publicacion_id': PID,
                                                      'disponibilidad': 'disponible', 'datos': estado['datos']})
    monkeypatch.setattr(requests.Session, 'get', get)
    return estado


def pedir(client, cuerpo=PEDIDO, pid=PID, ruta='cotizacion', headers=HEADERS):  # noqa: F811
    return client.post(f'/api/oficina/negocios/{pid}/{ruta}', json=cuerpo, headers=headers)


def texto(respuesta):
    assert respuesta.status_code == 200, respuesta.get_json()
    assert respuesta.mimetype == 'application/pdf'
    return '\n'.join(p.extract_text() for p in PdfReader(BytesIO(respuesta.data)).pages)


def test_calcula_en_business_con_el_propietario_de_la_sesion(client, business):  # noqa: F811
    cuerpo = pedir(client).get_json()
    assert cuerpo['success'] and cuerpo['cotizacion']['cliente']['total'] == '1417.75'
    consulta = parse_qs(urlsplit(business['rutas'][-1]).query)
    assert consulta == {'owner_id': [str(USER)], 'item': ['4:34', '5:1.5:38.50']}


def test_pdf_del_cliente_no_tiene_costos_ni_ganancias(client, business):  # noqa: F811
    contenido = texto(pedir(client, {**PEDIDO, 'cliente': 'Panadería López', 'validez_dias': 10, 'nota': 'Seña del 50 %'}, ruta='cotizacion.pdf'))
    for esperado in ('Empanadas', 'Panadería López', 'Seña del 50 %', '1.360,00', 'Total: 1.417,75 MXN', 'Res <b>& cebolla</b>'):
        assert esperado in contenido
    for privado in ('603,77', '813,98', '57,41', 'Ganancia', 'Costo', 'Molino', 'Harina'):
        assert privado not in contenido
    # El nombre del cliente no viaja a Business.
    assert not any('L%C3%B3pez' in r or 'cliente' in r for r in business['rutas'])


def test_hoja_interna_es_otro_documento(client, business):  # noqa: F811
    respuesta = pedir(client, {**PEDIDO, 'parte': 'interno'}, ruta='cotizacion.pdf')
    assert 'hoja-interna' in respuesta.headers['Content-Disposition']
    contenido = texto(respuesta)
    assert 'no la envíes al cliente' in contenido and '813,98' in contenido and 'Molino Centro' in contenido


def test_no_entrega_un_presupuesto_sin_precio(client, business):  # noqa: F811
    business['datos']['cliente']['items'][0]['precio_unitario'] = None
    respuesta = pedir(client, ruta='cotizacion.pdf')
    assert respuesta.status_code == 400 and 'precio' in respuesta.get_json()['mensaje']


@pytest.mark.parametrize('cuerpo', [
    None, [], {}, {'items': []}, {'items': [{'producto_id': '4', 'cantidad': '1'}]}, {'items': [{'producto_id': 4, 'cantidad': 1}]},
    {'items': [{'producto_id': 4, 'cantidad': '1&owner_id=9'}]}, {'items': [{'producto_id': 4, 'cantidad': '1', 'precio_unitario': '-1'}]},
    {'items': [{'producto_id': 4, 'cantidad': '1'}] * 51}])
def test_pedido_invalido_no_llega_a_business(client, business, cuerpo):  # noqa: F811
    assert pedir(client, cuerpo).status_code == 400 and business['rutas'] == []


@pytest.mark.parametrize('extra', [{'validez_dias': 0}, {'validez_dias': '5'}, {'cliente': 'x' * 121}, {'nota': 5}, {'parte': 'otra'}])
def test_datos_del_documento_invalidos(client, business, extra):  # noqa: F811
    assert pedir(client, {**PEDIDO, **extra}, ruta='cotizacion.pdf').status_code == 400


def test_explica_por_que_business_rechaza_el_pedido(client, business):  # noqa: F811
    business['respuesta'] = Respuesta(400, {'error': 'invalid_request', 'mensaje': 'Los productos tienen monedas distintas'})
    respuesta = pedir(client)
    assert respuesta.status_code == 400 and respuesta.get_json()['mensaje'] == 'Los productos tienen monedas distintas'


def test_accesos_rechazados(client, business):  # noqa: F811
    assert pedir(client, headers={}).status_code == 403
    assert pedir(client, headers={**HEADERS, 'Origin': 'https://otro.test'}).status_code == 403
    assert pedir(client, pid=999).status_code == 404
    business['respuesta'] = Respuesta(500, None)
    assert pedir(client).status_code == 503
    with client.session_transaction() as s:
        s.clear()
    assert pedir(client).status_code == 401


# --- Productos fuera del catálogo y asistente ---
UID = '11111111-1111-4111-8111-111111111111'
CATALOGO = {'catalogo': [{'producto_id': 4, 'nombre': 'Docena de carne', 'precio': '180.00', 'moneda': 'MXN'},
                         {'producto_id': 5, 'nombre': 'Docena de pollo', 'precio': '170.00', 'moneda': 'MXN'},
                         {'producto_id': 11, 'nombre': 'Prueba', 'precio': '1.00', 'moneda': 'USD'}],
            'reventa': [{'recurso_id': 40, 'nombre': 'Hielo', 'precio': None, 'moneda': 'MXN'}]}


@pytest.fixture()
def agents(client, monkeypatch):  # noqa: F811
    estado = {'enviado': [], 'respuesta': Respuesta(200, {'draft_id': UID})}
    client.application.config.update(AGENTS_INTERNAL_URL='http://agents.test', PWA_ACTIVATION_SECRET='z' * 40)

    def post(url, data=None, headers=None, **_kwargs):
        assert url == 'http://agents.test/api/agents/v1/internal/pwa-activations' and len(headers['X-DPIA-Signature']) == 64
        estado['enviado'].append(json.loads(data))
        return estado['respuesta']
    monkeypatch.setattr(requests, 'post', post)
    return estado


def test_cotiza_un_producto_fuera_del_catalogo(client, business):  # noqa: F811
    assert pedir(client, {'items': [{'producto_id': 4, 'cantidad': '3'}, {'recurso_id': 40, 'cantidad': '10'}]}).status_code == 200
    assert parse_qs(urlsplit(business['rutas'][-1]).query)['item'] == ['4:3', 'r40:10']


def test_recuerda_un_producto_firmando_el_cuerpo(client, business, monkeypatch):  # noqa: F811
    from services.business_client import firma
    producto, enviados = {'nombre': 'Gaseosa', 'costo': '18.50', 'precio': '30', 'moneda': 'MXN'}, []

    def post(_self, url, data=None, headers=None, **_kwargs):
        partes = urlsplit(url)
        enviados.append((partes.path, json.loads(data)))
        assert headers['X-DPIA-Signature'] == firma(client.application.config['DPIA_BUSINESS_HMAC_SECRET'].encode(),
            partes.path + '?' + partes.query, headers['X-DPIA-Timestamp'], headers['X-DPIA-Nonce'], data, 'POST')
        return Respuesta(200, {'contrato': 'b2b.v1', 'owner_id': USER, 'publicacion_id': PID, 'disponibilidad': 'disponible',
                               'datos': {'recurso_id': 41, **producto}})
    monkeypatch.setattr(requests.Session, 'post', post, raising=False)
    respuesta = pedir(client, producto, ruta='reventa')
    assert respuesta.status_code == 200 and respuesta.get_json()['producto']['recurso_id'] == 41
    assert enviados == [(f'/api/internal/b2b/v1/negocios/{PID}/reventa', producto)]
    assert pedir(client, {**producto, 'publicado': True}, ruta='reventa').status_code == 400
    assert pedir(client, producto, pid=999, ruta='reventa').status_code == 404
    assert pedir(client, producto, ruta='reventa', headers={}).status_code == 403


def test_encarga_el_borrador_con_el_catalogo_de_business(client, business, agents):  # noqa: F811
    business['datos'] = CATALOGO
    pedido = {'pedido': '3 docenas de pollo', 'borrador': [{'ref': 'p4', 'cantidad': '1'}, {'ref': 'p99', 'cantidad': '1'}], 'request_id': UID}
    respuesta = pedir(client, pedido, ruta='asistente')
    assert respuesta.status_code == 202 and respuesta.get_json()['draft_id'] == UID
    enviado, = agents['enviado']
    assert (enviado['operation'], enviado['owner_id'], enviado['publicacion_id']) == ('quote_draft', USER, PID)
    # Primero lo que ya está en el borrador y lo que nombra el pedido; nunca otra moneda ni un producto que ya no existe.
    assert [p['ref'] for p in enviado['catalogo']] == ['p4', 'p5', 'r40'] and enviado['borrador'] == [{'ref': 'p4', 'cantidad': '1'}]
    for mal in ({**pedido, 'pedido': ' '}, {**pedido, 'request_id': 'x'}, {**pedido, 'borrador': [{'ref': '4', 'cantidad': '1'}]},
                {**pedido, 'catalogo': []}, {**pedido, 'borrador': [{'ref': 'p4', 'cantidad': '0;1'}]}):
        assert pedir(client, mal, ruta='asistente').status_code == 400
    assert pedir(client, pedido, pid=999, ruta='asistente').status_code == 404
    assert len(agents['enviado']) == 1


def test_consulta_el_borrador_y_explica_los_errores(client, business, agents):  # noqa: F811
    borrador = {'items': [], 'faltantes': [], 'preguntas': [], 'mensaje': 'Listo'}
    agents['respuesta'] = Respuesta(200, {'estado': 'listo', 'borrador': borrador})
    assert pedir(client, {'draft_id': UID}, ruta='asistente/estado').get_json() == {'success': True, 'estado': 'listo', 'borrador': borrador}
    agents['respuesta'] = Respuesta(200, {'estado': 'fallido', 'motivo': 'respuesta_invalida'})
    fallo = pedir(client, {'draft_id': UID}, ruta='asistente/estado').get_json()
    assert fallo['estado'] == 'fallido' and 'catálogo' in fallo['mensaje']
    agents['respuesta'] = Respuesta(409, {'error': {'code': 'quote_draft_pending'}})
    respuesta = pedir(client, {'draft_id': UID}, ruta='asistente/estado')
    assert respuesta.status_code == 409 and 'en curso' in respuesta.get_json()['mensaje']
    agents['respuesta'] = Respuesta(500, {'error': 'interno: secreto'})
    respuesta = pedir(client, {'draft_id': UID}, ruta='asistente/estado')
    assert respuesta.status_code == 503 and 'secreto' not in respuesta.get_json()['mensaje']


def firmado(client, cuerpo, owner=USER, pid=PID, ruta='asistente', cambiar=None, **headers):  # noqa: F811
    """Lo que manda Business: sin sesión ni origen de navegador."""
    import time
    from services.business_client import firma
    camino = f'/api/oficina/negocios/{pid}/{ruta}?owner_id={owner}'
    crudo, marca = json.dumps(cuerpo).encode(), str(int(time.time()) - headers.pop('atraso', 0))
    clave = headers.pop('clave', client.application.config['DPIA_BUSINESS_HMAC_SECRET']).encode()
    cabeceras = {'X-DPIA-Timestamp': marca, 'X-DPIA-Nonce': 'a' * 32, 'X-DPIA-Signature': firma(clave, camino, marca, 'a' * 32, crudo, 'POST')}
    limpio = client.application.test_client()
    return limpio.post((cambiar or (lambda x: x))(camino), data=crudo, content_type='application/json', headers={**cabeceras, **headers})


def test_business_usa_el_mismo_asistente_con_su_firma(client, business, agents):  # noqa: F811
    business['datos'] = CATALOGO
    pedido = {'pedido': '3 docenas de pollo', 'borrador': [{'ref': 'p4', 'cantidad': '1'}, {'ref': 'p11', 'cantidad': '1'}], 'request_id': UID}
    r = firmado(client, pedido)
    assert r.status_code == 202 and r.get_json() == {'success': True, 'draft_id': UID, 'borrador': [{'ref': 'p4', 'cantidad': '1'}]}
    assert (agents['enviado'][0]['owner_id'], agents['enviado'][0]['publicacion_id']) == (USER, PID)
    agents['respuesta'] = Respuesta(200, {'estado': 'en_curso'})
    assert firmado(client, {'draft_id': UID}, ruta='asistente/estado').get_json() == {'success': True, 'estado': 'en_curso'}
    assert firmado(client, pedido, pid=999).status_code == 404  # Business dice qué negocios son de ese usuario.


def test_una_firma_que_no_vale_no_entra_ni_con_sesion(client, business, agents):  # noqa: F811
    pedido = {'draft_id': UID}
    malos = [dict(clave='otra-clave-' * 5), dict(atraso=61), dict(atraso=-61), dict(Origin='https://s.dpia.site'),
             dict(cambiar=lambda c: c.replace(f'owner_id={USER}', 'owner_id=999')), dict(cambiar=lambda c: c + '&owner_id=999'),
             dict(cambiar=lambda c: c.replace(f'/{PID}/', '/999/'))]
    assert [firmado(client, pedido, ruta='asistente/estado', **m).status_code for m in malos] == [401] * len(malos)
    assert pedir(client, pedido, ruta='asistente/estado', headers={**HEADERS, 'X-DPIA-Signature': 'x'}).status_code == 401
    # La firma abre solo el asistente, y sin firma sigue haciendo falta la sesión.
    assert firmado(client, PEDIDO, ruta='cotizacion').status_code == 401
    assert client.application.test_client().post(f'/api/oficina/negocios/{PID}/asistente', json={}, headers=HEADERS).status_code == 401
    client.application.config['DPIA_BUSINESS_HMAC_SECRET'] = ''
    assert firmado(client, pedido, ruta='asistente/estado', clave='x' * 40).status_code == 503
    assert not agents['enviado']
