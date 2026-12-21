"""Oficina IA: vista isométrica de los agentes de cada usuario, su configuración y su actividad."""
import hashlib
import hmac
import json
import time
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, render_template, request, session
from sqlalchemy.exc import SQLAlchemyError

from services.office import OfficeError, OfficeStore, catalog, validate_layout

office_bp = Blueprint('office', __name__)
EVENTS_PATH = '/api/oficina/interno/eventos'


def _store():
    return current_app.extensions.get('office_store_factory', OfficeStore)()


def _user_id():
    user_id = session.get('user_id')
    return user_id if type(user_id) is int else None


def _same_origin_action(action):
    try:
        origin = request.headers.get('Origin')
        same_origin = not origin or urlsplit(origin).netloc == request.host
    except ValueError:
        same_origin = False
    return (request.headers.get('X-DPIA-Action') == action and same_origin
            and request.headers.get('Sec-Fetch-Site') != 'cross-site')


@office_bp.after_request
def no_cache(response):
    if request.path.startswith('/api/oficina'):
        response.headers['Cache-Control'] = 'no-store'
    return response


@office_bp.get('/oficina')
def office_page():
    return render_template('oficina.html')


@office_bp.get('/api/oficina/catalogo')
def office_catalog():
    return jsonify(success=True, **catalog())


@office_bp.route('/api/oficina/configuracion', methods=['GET', 'PUT'])
def office_configuration():
    user_id = _user_id()
    if user_id is None:
        return jsonify(success=False, error='Iniciá sesión para armar tu oficina.'), 401
    try:
        store = _store()
        if request.method == 'GET':
            return jsonify(success=True, office=store.get(user_id))
        if not _same_origin_action('configure-office'):
            return jsonify(success=False, error='Solicitud no autorizada.'), 403
        if not request.is_json or (request.content_length or 0) > 16384:
            return jsonify(success=False, error='Revisá la configuración de la oficina.'), 400
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(success=False, error='Revisá la configuración de la oficina.'), 400
        layout = validate_layout(body)
        return jsonify(success=True, office=store.save(user_id, layout, body.get('expected_revision')))
    except OfficeError as exc:
        return jsonify(success=False, error=str(exc)), exc.status
    except SQLAlchemyError:
        current_app.logger.warning('Office configuration unavailable')
        return jsonify(success=False, error='No se pudo acceder a la oficina. Reintentá.'), 503


@office_bp.get('/api/oficina/actividad')
def office_activity():
    user_id = _user_id()
    if user_id is None:
        return jsonify(success=False, error='Iniciá sesión.'), 401
    after = request.args.get('after', '0')
    if not after.isdecimal() or len(after) > 18:
        return jsonify(success=False, error='Parámetro inválido.'), 400
    try:
        return jsonify(success=True, **_store().activity(user_id, int(after)))
    except SQLAlchemyError:
        current_app.logger.warning('Office activity unavailable')
        return jsonify(success=False, error='No se pudo leer la actividad.'), 503


@office_bp.post(EVENTS_PATH)
def office_internal_event():
    """Recibe eventos de otros servicios DPIA (Agents, landings) firmados con HMAC.

    Firma: HMAC-SHA256(PWA_ACTIVATION_SECRET, timestamp + "\\n" + ruta + "\\n" + cuerpo).
    """
    key = current_app.config.get('PWA_ACTIVATION_SECRET', '')
    raw = request.get_data(cache=False)
    stamp = request.headers.get('X-DPIA-Timestamp', '')
    signature = request.headers.get('X-DPIA-Signature', '')
    if not key:
        return jsonify(success=False, error='not_configured'), 503
    if len(raw) > 4096 or not stamp.isdecimal() or abs(time.time() - int(stamp)) > 300:
        return jsonify(success=False, error='invalid_request'), 400
    expected = hmac.new(key.encode(), stamp.encode() + b'\n' + EVENTS_PATH.encode() + b'\n' + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return jsonify(success=False, error='invalid_signature'), 403
    try:
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError()
        event_id = _store().add_event(body.get('owner_id'), body.get('room_key'), body.get('kind'),
                                      body.get('summary'), body.get('amount'))
    except (ValueError, TypeError):
        return jsonify(success=False, error='invalid_request'), 400
    except OfficeError as exc:
        return jsonify(success=False, error=str(exc)), exc.status
    except SQLAlchemyError:
        current_app.logger.warning('Office event unavailable')
        return jsonify(success=False, error='storage_unavailable'), 503
    return jsonify(success=True, id=event_id), 201
