"""Pide a DPIA Agents el borrador de un presupuesto: qué productos del catálogo y cuántos.

Agents solo propone. El catálogo sale de Business en el servidor, nunca del navegador, y los precios y el
total los calcula Business después. El nombre del cliente no se envía.
"""
import hashlib
import hmac
import json
import re
import time
import unicodedata
from collections import Counter
from urllib.parse import urlsplit
from uuid import UUID

import requests
from flask import current_app

PATH = '/api/agents/v1/internal/pwa-activations'
MAX_CATALOGO = 200
MENSAJES = {
    'quote_draft_pending': ('Ya hay un pedido en curso para este negocio. Esperá a que termine.', 409),
    'agent_not_found': ('Todavía no tenés un agente activo en DPIA Agents. Podés armar el presupuesto a mano.', 409),
    'agent_paused': ('Tu agente está en pausa. Reanudalo o armá el presupuesto a mano.', 409),
    'provider_not_authorized': ('Tu agente no tiene habilitada la IA para esta tarea.', 409),
    'quote_draft_not_found': ('Ese pedido ya no está disponible. Volvé a pedirlo.', 404),
}


class AsistenteError(Exception):
    def __init__(self, mensaje, status=503):
        super().__init__(mensaje)
        self.status = status


# Por qué Agents no pudo terminar el borrador.
MOTIVOS = {
    'planificacion': 'Agents no pudo planificar este pedido. Probá decirlo de otra forma o seguí a mano.',
    'respuesta_invalida': 'La propuesta no coincidía con tu catálogo y se descartó. Probá decirlo de otra forma o seguí a mano.',
    'sin_respuesta': 'La IA no respondió a tiempo. Probá de nuevo o seguí a mano.',
}
NO_DISPONIBLE = 'El asistente no respondió. Probá de nuevo o seguí a mano.'


def _palabras(texto):
    plano = unicodedata.normalize('NFKD', texto.lower()).encode('ascii', 'ignore').decode()
    return {p.rstrip('s') for p in re.findall(r'[a-z0-9]{3,}', plano)}


def catalogo(datos, pedido, en_borrador):
    """Productos de una sola moneda. Si no entran todos, primero los del borrador y los que nombra el pedido."""
    filas = [{'ref': f"p{p['producto_id']}", 'nombre': p['nombre'], 'precio': p['precio'], 'moneda': p['moneda']}
             for p in datos.get('catalogo') or []]
    filas += [{'ref': f"r{r['recurso_id']}", 'nombre': r['nombre'], 'precio': r['precio'], 'moneda': r['moneda']}
              for r in datos.get('reventa') or []]
    if not filas:
        raise AsistenteError('Cargá productos en tu catálogo para poder presupuestar.', 409)
    # Un presupuesto no mezcla monedas: manda la del borrador y, si está vacío, la más usada.
    moneda = next((f['moneda'] for f in filas if f['ref'] in en_borrador), None) or Counter(
        f['moneda'] for f in filas).most_common(1)[0][0]
    buscadas = _palabras(pedido)
    filas = sorted((f for f in filas if f['moneda'] == moneda),
                   key=lambda f: (f['ref'] not in en_borrador, -len(buscadas & _palabras(f['nombre']))))
    return [{'ref': f['ref'], 'nombre': f['nombre'][:100], 'precio': f['precio']} for f in filas[:MAX_CATALOGO] if f['nombre']]


def _enviar(payload):
    base = (current_app.config.get('AGENTS_INTERNAL_URL') or '').rstrip('/')
    secret = current_app.config.get('PWA_ACTIVATION_SECRET') or ''
    parsed = urlsplit(base)
    if (not secret or parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username
            or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise AsistenteError('El asistente no está configurado. Podés armar el presupuesto a mano.')
    raw = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), stamp.encode() + b'\n' + PATH.encode() + b'\n' + raw, hashlib.sha256).hexdigest()
    try:
        response = requests.post(base + PATH, data=raw, timeout=(3.05, 15), allow_redirects=False, headers={
            'Content-Type': 'application/json', 'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': signature})
        data = response.json()
    except (requests.RequestException, ValueError):
        raise AsistenteError(NO_DISPONIBLE) from None
    if response.status_code == 200 and isinstance(data, dict):
        return data
    error = data.get('error') if isinstance(data, dict) else None
    code = error.get('code') if isinstance(error, dict) else error
    current_app.logger.warning('Asistente de presupuestos: Agents respondió %s %s', response.status_code, code)
    raise AsistenteError(*MENSAJES.get(code, (NO_DISPONIBLE, 503)))


def pedir(owner, publicacion_id, request_id, pedido, borrador, datos):
    """(número del pedido, lo que Agents recibió del borrador)."""
    productos = catalogo(datos, pedido, {fila['ref'] for fila in borrador})
    refs = {p['ref'] for p in productos}
    borrador = [fila for fila in borrador if fila['ref'] in refs]
    respuesta = _enviar({'operation': 'quote_draft', 'owner_id': owner, 'publicacion_id': publicacion_id,
                         'request_id': request_id, 'pedido': pedido, 'catalogo': productos, 'borrador': borrador})
    try:
        return str(UUID(respuesta['draft_id'])), borrador
    except (KeyError, ValueError, TypeError, AttributeError):
        raise AsistenteError(NO_DISPONIBLE) from None


def estado(owner, publicacion_id, draft_id):
    respuesta = _enviar({'operation': 'quote_draft_status', 'owner_id': owner, 'publicacion_id': publicacion_id,
                         'draft_id': draft_id})
    borrador = respuesta.get('borrador')
    if respuesta.get('estado') not in ('en_curso', 'listo', 'fallido') or (
            respuesta['estado'] == 'listo' and not isinstance(borrador, dict)):
        raise AsistenteError(NO_DISPONIBLE)
    if respuesta['estado'] == 'listo':
        return {'estado': 'listo', 'borrador': borrador}
    if respuesta['estado'] == 'fallido':
        return {'estado': 'fallido', 'mensaje': MOTIVOS.get(respuesta.get('motivo'), MOTIVOS['sin_respuesta'])}
    return {'estado': 'en_curso'}
