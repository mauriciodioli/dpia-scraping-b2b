"""Cliente interno de DPIA Business: lectura, y recordar un producto de reventa (`guardar_reventa`).

Contrato: BUSINESS.md de dpia-business, sección «Contrato interno Business → B2B».
Cada solicitud va firmada con HMAC-SHA256 y un nonce de un solo uso. La cadena
firmada es exactamente la que valida Business: versión, método, ruta con query,
marca de tiempo, nonce y SHA-256 del cuerpo (vacío en GET).

Nunca se reenvía la sesión del navegador ni se confía en datos del cliente: el
owner_id sale siempre de la sesión de DPIA B2B.
"""

import hashlib
import hmac
import json
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit

import requests
from flask import current_app

BASE_PATH = '/api/internal/b2b/v1'
CONTRATO = 'b2b.v1'
CONNECT_TIMEOUT = 3.05
READ_TIMEOUT = 10
MIN_SECRET_BYTES = 32
SIGNATURE_WINDOW = 60
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


class BusinessError(Exception):
    """Base de los errores del cliente. El mensaje nunca expone detalles internos.

    `detalle` es un código fijo para el log (qué falló), sin valores, URLs ni secretos.
    """

    def __init__(self, code, detalle=''):
        super().__init__(code)
        self.code = code
        self.detalle = detalle or code


class BusinessUnavailable(BusinessError):
    """Business no responde, devuelve un error de servidor o no está configurado."""


class BusinessNotFound(BusinessError):
    """El negocio no existe o no pertenece al propietario."""


class BusinessForbidden(BusinessError):
    """El propietario está inactivo o no tiene permisos."""


class BusinessInvalid(BusinessError):
    """Business rechazó los parámetros (400). `mensaje` es la explicación para el comerciante, si la hay."""

    mensaje = ''


def firma(secret, path_and_query, stamp, nonce, body=b'', metodo='GET'):
    """Firma de la cadena canónica. Debe coincidir con services/internal_auth.py de Business."""
    digest = hashlib.sha256(body).hexdigest()
    payload = '\n'.join(['v1', metodo, path_and_query, stamp, nonce, digest]).encode('utf-8')
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def pedido_de_business(peticion):
    """owner_id de un pedido que firmó Business, o None si la firma no vale. Misma cadena y clave que en sentido contrario.

    La firma cubre la ruta, owner_id y el cuerpo. Repetir un pedido no hace nada nuevo: Agents lo reconoce por su request_id.
    """
    stamp, nonce = peticion.headers.get('X-DPIA-Timestamp', ''), peticion.headers.get('X-DPIA-Nonce', '')
    if (not re.fullmatch(r'[0-9]{10}', stamp) or abs(time.time() - int(stamp)) > SIGNATURE_WINDOW
            or not re.fullmatch(r'[a-f0-9]{32}', nonce) or 'Origin' in peticion.headers
            or not 0 < (peticion.content_length or 0) <= 20000):
        return None
    owner = re.fullmatch(rb'owner_id=([1-9][0-9]{0,9})', peticion.query_string)
    if not owner:
        return None
    esperada = firma(_secret(), peticion.path + '?' + peticion.query_string.decode(), stamp, nonce,
                     peticion.get_data(cache=True), peticion.method)
    valida = hmac.compare_digest(esperada.encode(), peticion.headers.get('X-DPIA-Signature', '').encode())
    return int(owner[1]) if valida else None


def url_base(valor, codigo):
    base = (valor or '').strip().rstrip('/')
    if not base:
        raise BusinessUnavailable(codigo, 'url_sin_configurar')
    parsed = urlsplit(base)
    local_http = parsed.scheme == 'http' and parsed.hostname in LOCAL_HOSTS
    if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ('', '/') or not (parsed.scheme == 'https' or local_http)):
        raise BusinessUnavailable(codigo, 'url_no_permitida')
    return base


def _secret():
    raw = (current_app.config.get('DPIA_BUSINESS_HMAC_SECRET') or '').encode('utf-8')
    if len(raw) < MIN_SECRET_BYTES:
        raise BusinessUnavailable('business_integration_unavailable', 'secreto_sin_configurar')
    return raw


def consultar(url, headers, codigo, cuerpo=None):
    """GET (o POST si hay cuerpo) entre servidores. Traduce toda falla a una clase de error, sin filtrar la respuesta ajena."""
    try:
        with requests.Session() as session:
            session.trust_env = False
            opciones = dict(headers=headers, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), allow_redirects=False)
            response = session.get(url, **opciones) if cuerpo is None else session.post(url, data=cuerpo, **opciones)
    except requests.Timeout:
        raise BusinessUnavailable(codigo, 'tiempo_agotado') from None
    except requests.RequestException:
        raise BusinessUnavailable(codigo, 'sin_conexion') from None

    if response.status_code == 200:
        try:
            data = response.json()
        except ValueError:
            raise BusinessUnavailable(codigo, 'respuesta_no_json') from None
        if not isinstance(data, dict):
            raise BusinessUnavailable(codigo, 'respuesta_invalida')
        return data
    if response.status_code == 404:
        raise BusinessNotFound('negocio_no_encontrado')
    if response.status_code == 403:
        raise BusinessForbidden('forbidden')
    if response.status_code == 400:
        exc = BusinessInvalid('invalid_request')
        try:
            mensaje = response.json().get('mensaje')
            exc.mensaje = mensaje[:200] if isinstance(mensaje, str) else ''
        except (ValueError, AttributeError):
            pass
        raise exc
    # 401: la firma no coincide (secretos distintos o reloj desfasado). 503: el otro servicio no está listo.
    raise BusinessUnavailable(codigo, f'http_{response.status_code}')


def validar_sobre(data, contrato, owner_id, publicacion_id, codigo):
    """La respuesta debe declarar el contrato y el negocio pedidos: nunca se muestra la de otro."""
    if (data.get('contrato') != contrato or data.get('owner_id') != owner_id
            or data.get('publicacion_id') != publicacion_id
            or data.get('disponibilidad') not in ('disponible', 'vacio') or not isinstance(data.get('datos'), dict)):
        raise BusinessUnavailable(codigo, 'respuesta_de_otro_contrato_o_negocio')
    return data


def _get(path, owner_id, params=(), cuerpo=None):
    query = urlencode([('owner_id', str(owner_id))] + [(k, str(v)) for k, v in params if v not in (None, '')])
    path_and_query = f'{BASE_PATH}{path}?{query}'
    base = url_base(current_app.config.get('BUSINESS_INTERNAL_URL'), 'business_integration_unavailable')
    secret = _secret()
    stamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    headers = {
        'X-DPIA-Timestamp': stamp,
        'X-DPIA-Nonce': nonce,
        'X-DPIA-Signature': firma(secret, path_and_query, stamp, nonce, cuerpo or b'', 'GET' if cuerpo is None else 'POST'),
        **({'Content-Type': 'application/json'} if cuerpo is not None else {}),
    }
    return consultar(base + path_and_query, headers, 'business_unavailable', cuerpo)


def listar_negocios(owner_id):
    return _get('/negocios', owner_id)


def capacidades(owner_id, publicacion_id):
    return _get(f'/negocios/{publicacion_id}/capacidades', owner_id)


def alertas(owner_id, publicacion_id, **filtros):
    return _get(f'/negocios/{publicacion_id}/alertas', owner_id, filtros.items())


def operaciones(owner_id, publicacion_id, **filtros):
    return _get(f'/negocios/{publicacion_id}/operaciones', owner_id, filtros.items())


def cotizacion(owner_id, publicacion_id, items):
    """Calcula un pedido en Business, sin guardarlo. `items`: [(producto_id o 'r<recurso_id>', cantidad, precio o None)]."""
    params = [('item', f'{producto}:{cantidad}' + (f':{precio}' if precio is not None else ''))
              for producto, cantidad, precio in items]
    return validar_sobre(_get(f'/negocios/{publicacion_id}/cotizacion', owner_id, params),
                         CONTRATO, owner_id, publicacion_id, 'business_unavailable')


def guardar_reventa(owner_id, publicacion_id, producto):
    """Recuerda en Business un producto que no está en el catálogo. No lo publica."""
    return validar_sobre(_get(f'/negocios/{publicacion_id}/reventa', owner_id, cuerpo=json.dumps(producto).encode()),
                         CONTRATO, owner_id, publicacion_id, 'business_unavailable')


def area(owner_id, publicacion_id, nombre):
    """Resumen operativo o detalle de un área comercial, con el sobre del contrato validado."""
    ruta = f'/negocios/{publicacion_id}/' + ('resumen' if nombre == 'resumen' else 'detalle/' + nombre)
    return validar_sobre(_get(ruta, owner_id), CONTRATO, owner_id, publicacion_id, 'business_unavailable')
