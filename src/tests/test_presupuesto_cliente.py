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
