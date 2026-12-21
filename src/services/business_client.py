"""Cliente interno de DPIA Business (solo lectura).

Contrato: BUSINESS.md de dpia-business, sección «Contrato interno Business → B2B».
Cada solicitud va firmada con HMAC-SHA256 y un nonce de un solo uso. La cadena
firmada es exactamente la que valida Business: versión, método, ruta con query,
marca de tiempo, nonce y SHA-256 del cuerpo (vacío en GET).

Nunca se reenvía la sesión del navegador ni se confía en datos del cliente: el
owner_id sale siempre de la sesión de DPIA B2B.
"""

import hashlib
import hmac
import secrets
import time
from urllib.parse import urlencode, urlsplit

import requests
from flask import current_app

BASE_PATH = '/api/internal/b2b/v1'
CONNECT_TIMEOUT = 3.05
READ_TIMEOUT = 10
MIN_SECRET_BYTES = 32
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


class BusinessError(Exception):
    """Base de los errores del cliente. El mensaje nunca expone detalles internos."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class BusinessUnavailable(BusinessError):
    """Business no responde, devuelve un error de servidor o no está configurado."""


class BusinessNotFound(BusinessError):
    """El negocio no existe o no pertenece al propietario."""


class BusinessForbidden(BusinessError):
    """El propietario está inactivo o no tiene permisos."""


class BusinessInvalid(BusinessError):
    """Business rechazó los parámetros (400)."""


def firma(secret, path_and_query, stamp, nonce, body=b''):
    """Firma de la cadena canónica. Debe coincidir con services/internal_auth.py de Business."""
    digest = hashlib.sha256(body).hexdigest()
    payload = '\n'.join(['v1', 'GET', path_and_query, stamp, nonce, digest]).encode('utf-8')
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def _base_url():
    base = (current_app.config.get('BUSINESS_INTERNAL_URL') or '').strip().rstrip('/')
    parsed = urlsplit(base)
    local_http = parsed.scheme == 'http' and parsed.hostname in LOCAL_HOSTS
    if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ('', '/') or not (parsed.scheme == 'https' or local_http)):
        raise BusinessUnavailable('business_integration_unavailable')
    return base


def _secret():
    raw = (current_app.config.get('DPIA_BUSINESS_HMAC_SECRET') or '').encode('utf-8')
    if len(raw) < MIN_SECRET_BYTES:
        raise BusinessUnavailable('business_integration_unavailable')
    return raw


def _get(path, owner_id, params=()):
    query = urlencode([('owner_id', str(owner_id))] + [(k, str(v)) for k, v in params if v not in (None, '')])
    path_and_query = f'{BASE_PATH}{path}?{query}'
    base = _base_url()
    secret = _secret()
    stamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    headers = {
        'X-DPIA-Timestamp': stamp,
        'X-DPIA-Nonce': nonce,
        'X-DPIA-Signature': firma(secret, path_and_query, stamp, nonce),
    }
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(base + path_and_query, headers=headers,
                                   timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), allow_redirects=False)
    except requests.RequestException:
        raise BusinessUnavailable('business_unavailable') from None

    if response.status_code == 200:
        try:
            data = response.json()
        except ValueError:
            raise BusinessUnavailable('business_unavailable') from None
        if not isinstance(data, dict):
            raise BusinessUnavailable('business_unavailable')
        return data
    if response.status_code == 404:
        raise BusinessNotFound('negocio_no_encontrado')
    if response.status_code == 403:
        raise BusinessForbidden('forbidden')
    if response.status_code == 400:
        raise BusinessInvalid('invalid_request')
    # 401 indica una firma o configuración que no coincide: no se revela al navegador.
    raise BusinessUnavailable('business_unavailable')


def listar_negocios(owner_id):
    return _get('/negocios', owner_id)


def capacidades(owner_id, publicacion_id):
    return _get(f'/negocios/{publicacion_id}/capacidades', owner_id)


def alertas(owner_id, publicacion_id, **filtros):
    return _get(f'/negocios/{publicacion_id}/alertas', owner_id, filtros.items())


def operaciones(owner_id, publicacion_id, **filtros):
    return _get(f'/negocios/{publicacion_id}/operaciones', owner_id, filtros.items())
