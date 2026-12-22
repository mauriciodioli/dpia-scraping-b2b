"""Cliente interno de Bot421 para la operación diaria (solo lectura).

Reutiliza el canal firmado que ya comparten B2B y Bot421 (DPIA_BOT421_B2B_HMAC_SECRET). La ruta firmada
incluye la consulta, así que `owner_id` no puede alterarse; siempre sale de la sesión de B2B.
Traduce los errores a las mismas clases que el cliente de Business.
"""
import hashlib
import hmac
import os
import time
from urllib.parse import urlencode
from uuid import uuid4

from flask import current_app

from services.business_client import MIN_SECRET_BYTES, BusinessUnavailable, consultar, url_base, validar_sobre

BASE_PATH = '/api/internal/b2b/v1'
CONTRATO = 'bot421-b2b.v1'


def area(owner_id, publicacion_id, nombre):
    secreto = os.environ.get('DPIA_BOT421_B2B_HMAC_SECRET', '').encode()
    if len(secreto) < MIN_SECRET_BYTES:
        raise BusinessUnavailable('bot421_unavailable', 'secreto_sin_configurar')
    base = url_base(current_app.config.get('BOT421_INTERNAL_URL') or 'https://dpia.site', 'bot421_unavailable')
    ruta = f'{BASE_PATH}/negocios/{publicacion_id}/{nombre}?' + urlencode({'owner_id': owner_id})
    marca, identificador = str(int(time.time())), str(uuid4())
    firmado = '\n'.join(('GET', ruta, marca, identificador)).encode() + b'\n'
    datos = consultar(base + ruta, {
        'X-DPIA-Timestamp': marca,
        'X-DPIA-Request-ID': identificador,
        'X-DPIA-Signature': hmac.new(secreto, firmado, hashlib.sha256).hexdigest(),
    }, 'bot421_unavailable')
    return validar_sobre(datos, CONTRATO, owner_id, publicacion_id, 'bot421_unavailable')
