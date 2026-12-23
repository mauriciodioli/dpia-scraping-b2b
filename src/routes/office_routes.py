"""Oficina IA: vista isométrica de los agentes de cada usuario, su configuración y su actividad."""
import hashlib
import hmac
import json
import re
import time
from urllib.parse import urlsplit
from uuid import UUID

from flask import Blueprint, current_app, g, jsonify, render_template, request, session
from sqlalchemy.exc import SQLAlchemyError

from services import business_client, operacion_diaria, presupuesto_agents
from services.business_client import BusinessError, BusinessForbidden, BusinessInvalid, BusinessNotFound
from services.presupuesto_agents import AsistenteError
from services.office import OfficeError, OfficeStore, catalog, validate_layout
from utils.db_session import get_db_session

office_bp = Blueprint('office', __name__)
EVENTS_PATH = '/api/oficina/interno/eventos'
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')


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


def _publicacion_pedida(raw, owner):
    """Negocio de la petición. Vacío o 0 = oficina sin negocio. Un negocio real debe pertenecer al usuario.

    Lanza OfficeError (formato) o BusinessError (Business no disponible / no pertenece).
    """
    if raw is None or raw == '' or (type(raw) is int and raw == 0):
        return 0
    if isinstance(raw, str):
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 18:
            raise OfficeError('Negocio inválido.', 400)
        raw = int(raw)
    if type(raw) is not int or raw <= 0:
        raise OfficeError('Negocio inválido.', 400)
    _negocio_autorizado(owner, raw)
    return raw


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
            pid = _publicacion_pedida(request.args.get('publicacion_id'), user_id)
            return jsonify(success=True, office=store.get(user_id, pid))
        if not _same_origin_action('configure-office'):
            return jsonify(success=False, error='Solicitud no autorizada.'), 403
        if not request.is_json or (request.content_length or 0) > 16384:
            return jsonify(success=False, error='Revisá la configuración de la oficina.'), 400
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(success=False, error='Revisá la configuración de la oficina.'), 400
        layout = validate_layout(body)
        pid = _publicacion_pedida(body.get('publicacion_id'), user_id)
        return jsonify(success=True, office=store.save(user_id, layout, body.get('expected_revision'), pid))
    except OfficeError as exc:
        return jsonify(success=False, error=str(exc)), exc.status
    except BusinessError as exc:
        return _business_error(exc)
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
        pid = _publicacion_pedida(request.args.get('publicacion_id'), user_id)
        return jsonify(success=True, **_store().activity(user_id, int(after), publicacion_id=pid))
    except OfficeError as exc:
        return jsonify(success=False, error=str(exc)), exc.status
    except BusinessError as exc:
        return _business_error(exc)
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
                                      body.get('summary'), body.get('amount'),
                                      publicacion_id=body.get('publicacion_id', 0))
    except (ValueError, TypeError):
        return jsonify(success=False, error='invalid_request'), 400
    except OfficeError as exc:
        return jsonify(success=False, error=str(exc)), exc.status
    except SQLAlchemyError:
        current_app.logger.warning('Office event unavailable')
        return jsonify(success=False, error='storage_unavailable'), 503
    return jsonify(success=True, id=event_id), 201


def _slug_del_negocio(session, publicacion_id, user_id):
    """(existe, slug) de una publicación del usuario. Ajena e inexistente dan el mismo resultado."""
    from sqlalchemy import inspect
    from model.publicaciones.micrositio_perfil import MicrositioPerfil
    from model.publicaciones.publicaciones import Publicacion

    propia = session.query(Publicacion.id).filter(Publicacion.id == publicacion_id, Publicacion.user_id == user_id).first()
    if propia is None:
        return False, None
    if not inspect(session.connection()).has_table(MicrositioPerfil.__tablename__):
        return True, None
    slug = session.query(MicrositioPerfil.slug).filter(MicrositioPerfil.publicacion_id == publicacion_id).scalar()
    return True, slug if isinstance(slug, str) and SLUG.fullmatch(slug) else None


@office_bp.get('/api/oficina/micrositio')
def office_microsite():
    """Datos para la sala de Diseño: el micrositio del dueño en Bot 421.

    Devuelve la vista embebible (sin sesión, la que Bot 421 permite mostrar en
    un iframe), el editor y el sitio público. Solo para publicaciones del usuario.
    """
    user_id = _user_id()
    if user_id is None:
        return jsonify(success=False, error='session_required'), 401
    raw = request.args.get('publicacion_id', '')
    if not raw.isdigit() or not 0 < int(raw) < 2 ** 31:
        return jsonify(success=False, error='invalid_publication'), 400
    publication_id = int(raw)
    base = current_app.config.get('BOT421_PUBLIC_URL', 'https://dpia.site').rstrip('/')
    try:
        with get_db_session() as session:
            propia, slug = _slug_del_negocio(session, publication_id, user_id)
    except SQLAlchemyError:
        current_app.logger.exception('office microsite lookup failed')
        return jsonify(success=False, error='microsite_unavailable'), 503
    if not propia:
        return jsonify(success=False, error='publication_not_found'), 404
    if slug:
        return jsonify(success=True, publication_id=publication_id, slug=slug,
                       embed_url=f'{base}/p/{slug}?embed=1', editor_url=f'{base}/p/{slug}/administrar',
                       public_url=f'{base}/p/{slug}')
    # Sin slug todavía: no hay vista embebible, pero sí la publicación.
    return jsonify(success=True, publication_id=publication_id, slug=None, embed_url=None,
                   editor_url=None, public_url=f'{base}/publicacion/{publication_id}')


@office_bp.get('/api/oficina/visitas')
def office_visitas():
    """Visitas recientes al micrositio para la sala de Ventas.

    Cuenta IPs distintas que pidieron una vista pública del micrositio del
    usuario en los últimos 5 minutos, usando la misma tabla «logs» que ya
    registra cada request (compartida con Bot 421). Descarta al propio dueño
    navegando su panel, bots, tráfico sospechoso y respuestas con error. Es una
    foto de actividad reciente, no una cuenta de presencia en vivo al segundo.
    """
    from datetime import datetime, timedelta
    from model.logs import Logs
    from sqlalchemy import or_

    user_id = _user_id()
    if user_id is None:
        return jsonify(success=False, error='session_required'), 401
    raw = request.args.get('publicacion_id', '')
    if not raw.isdigit() or not 0 < int(raw) < 2 ** 31:
        return jsonify(success=False, error='invalid_publication'), 400
    publication_id = int(raw)
    window_minutes = 5
    try:
        with get_db_session() as session:
            propia, slug = _slug_del_negocio(session, publication_id, user_id)
            if not propia:
                return jsonify(success=False, error='publication_not_found'), 404
            cutoff = datetime.utcnow() - timedelta(minutes=window_minutes)
            pid = str(publication_id)
            like_terms = ['/' + pid, '/publicacion/' + pid, '/catalogo/' + pid]
            if slug:
                like_terms.append('/p/' + slug)
            # Columnas sueltas, no objetos ORM: se pueden recorrer después de cerrar la sesión.
            rows = (session.query(Logs.ip, Logs.path, Logs.user_id, Logs.es_bot, Logs.trafico_sospechoso, Logs.status_code)
                    .filter(Logs.fecha_log >= cutoff, or_(*[Logs.path.like(term + '%') for term in like_terms]))
                    .limit(2000).all())
        layouts = r'(?:layout_dpi|vista-publica|layout_home|layout_detalle_productos|layout)'
        parts = [r'^/(?:publicacion/)?' + pid + r'(?:/' + layouts + r'(?:/\d+)?)?/?$',
                 r'^/catalogo/' + pid + r'/item/[1-9]\d*/?$']
        if slug:
            parts.append(r'^/p/' + re.escape(slug) + r'(?:/item/[1-9]\d*)?/?$')
        pattern = re.compile('|'.join(parts))
        visitors = set()
        for ip, path, row_user_id, es_bot, sospechoso, status_code in rows:
            if row_user_id == user_id or es_bot or sospechoso:
                continue
            if status_code and status_code >= 400:
                continue
            if not path or not pattern.match(path):
                continue
            if ip:
                visitors.add(ip)
        return jsonify(success=True, publicacion_id=publication_id, visitas_recientes=len(visitors),
                       ventana_minutos=window_minutes)
    except SQLAlchemyError:
        current_app.logger.exception('office visitas lookup failed')
        # Sin registro de visitas no hay dato: un 0 se leería como «nadie entró».
        return jsonify(success=False, error='visitas_no_disponibles'), 503



@office_bp.route('/api/oficina/ventas', methods=['GET', 'POST', 'PATCH'])
def office_sales():
    from services.office_sales import create_box, daily_sales, rename_box

    owner = _user_id()
    if owner is None:
        return jsonify(success=False, error='Iniciá sesión.'), 401
    action = {'POST': 'create-sales-box', 'PATCH': 'rename-sales-box'}.get(request.method)
    if action and not _same_origin_action(action):
        return jsonify(success=False, error='Solicitud no autorizada.'), 403
    try:
        if action:
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                raise OfficeError('Revisá los datos del box.')
            pid = _publicacion_pedida(body.get('publicacion_id'), owner)
            if request.method == 'PATCH':
                return jsonify(success=True, box=rename_box(owner, body, publicacion_id=pid))
            return jsonify(success=True, box=create_box(owner, body, publicacion_id=pid)), 201
        before = request.args.get('before', '')
        if before and (not before.isascii() or not before.isdecimal() or len(before)>18):
            raise OfficeError('Cursor inválido.')
        pid = _publicacion_pedida(request.args.get('publicacion_id'), owner)
        return jsonify(success=True, **daily_sales(owner, request.args.get('tz', 'UTC'),
                                                    request.args.get('box'), int(before) if before else None,
                                                    publicacion_id=pid))
    except OfficeError as exc:
        return jsonify(success=False, error=str(exc)), exc.status
    except BusinessError as exc:
        return _business_error(exc)
    except SQLAlchemyError:
        # El gestor ya revirtió la transacción al propagarse el error.
        return jsonify(success=False, error='No se pudieron consultar los puntos de venta.'), 503


# --- Negocios de DPIA Business (Operación diaria) -----------------------------
# El owner_id sale siempre de la sesión. Antes de consultar Business se confirma
# que el negocio pedido pertenece a ese propietario; si no, responde 404 sin
# llamar a las capacidades. Nunca se reutiliza una oficina ni actividad de otro negocio.
NUMERO = re.compile(r'[0-9]{1,9}')
TEXTO_FILTRO = re.compile(r'[a-z_]{1,40}')


def _business_error(exc):
    if isinstance(exc, BusinessNotFound):
        return jsonify(success=False, error='negocio_no_encontrado'), 404
    if isinstance(exc, BusinessForbidden):
        return jsonify(success=False, error='forbidden'), 403
    if isinstance(exc, BusinessInvalid):
        return jsonify(success=False, error='invalid_request'), 400
    current_app.logger.warning('Business integration unavailable: %s (%s)', exc.code, exc.detalle)
    return jsonify(success=False, error='business_unavailable'), 503


def _business_owner():
    owner = _user_id()
    if owner is None:
        return None, (jsonify(success=False, error='session_required'), 401)
    return owner, None


def _negocio_autorizado(owner, publicacion_id):
    negocios = business_client.listar_negocios(owner).get('negocios', [])
    for negocio in negocios:
        if negocio.get('publicacion_id') == publicacion_id:
            return negocio
    raise BusinessNotFound('negocio_no_encontrado')


@office_bp.get('/api/oficina/negocios')
def office_businesses():
    owner, failure = _business_owner()
    if failure:
        return failure
    try:
        data = business_client.listar_negocios(owner)
    except BusinessError as exc:
        return _business_error(exc)
    return jsonify(success=True, negocios=data.get('negocios', []))


def _registrar_falla(fuente, exc):
    current_app.logger.warning('Operación diaria: %s: %s (%s)', fuente, exc.code, exc.detalle)


def _negocio_lectura(publicacion_id, leer):
    owner, failure = _business_owner()
    if failure:
        return failure
    if publicacion_id <= 0:
        return jsonify(success=False, error='negocio_no_encontrado'), 404
    try:
        _negocio_autorizado(owner, publicacion_id)
        operacion_diaria.comprobar_acceso(['bot421'], owner, publicacion_id, _registrar_falla)
        return jsonify(success=True, **leer(owner, publicacion_id))
    except BusinessError as exc:
        return _business_error(exc)


def _numero_arg(nombre, default):
    valor = request.args.get(nombre)
    if valor in (None, ''):
        return default
    if not NUMERO.fullmatch(valor):
        raise ValueError(nombre)
    return int(valor)


def _texto_arg(nombre):
    valor = request.args.get(nombre) or None
    if valor is not None and not TEXTO_FILTRO.fullmatch(valor):
        raise ValueError(nombre)
    return valor


@office_bp.get('/api/oficina/negocios/<int:publicacion_id>/capacidades')
def office_business_capabilities(publicacion_id):
    return _negocio_lectura(publicacion_id, lambda owner, pid: business_client.capacidades(owner, pid))


@office_bp.get('/api/oficina/negocios/<int:publicacion_id>/alertas')
def office_business_alerts(publicacion_id):
    try:
        filtros = dict(estado=_texto_arg('estado'), gravedad=_texto_arg('gravedad'), tipo=_texto_arg('tipo'),
                       limite=_numero_arg('limite', 20), desplazamiento=_numero_arg('desplazamiento', 0))
    except ValueError:
        return jsonify(success=False, error='invalid_request'), 400
    return _negocio_lectura(publicacion_id, lambda owner, pid: business_client.alertas(owner, pid, **filtros))


@office_bp.get('/api/oficina/negocios/<int:publicacion_id>/operaciones')
def office_business_operations(publicacion_id):
    try:
        filtros = dict(tipo=_texto_arg('tipo'), limite=_numero_arg('limite', 20),
                       desplazamiento=_numero_arg('desplazamiento', 0))
    except ValueError:
        return jsonify(success=False, error='invalid_request'), 400
    return _negocio_lectura(publicacion_id, lambda owner, pid: business_client.operaciones(owner, pid, **filtros))


@office_bp.get('/api/oficina/negocios/<int:publicacion_id>/salas/<sala>')
def office_business_room(publicacion_id, sala):
    """Datos reales de una sala (o `resumen` para la carga inicial), por fuente.

    Cada servicio valida por su cuenta que el negocio pertenece al propietario de la sesión.
    """
    owner, failure = _business_owner()
    if failure:
        return failure
    if publicacion_id <= 0 or sala not in operacion_diaria.FUENTES:
        return jsonify(success=False, error='negocio_no_encontrado'), 404

    try:
        fuentes = operacion_diaria.consultar(sala, owner, publicacion_id, _registrar_falla)
    except BusinessError as exc:
        return _business_error(exc)
    disponible = any(f['estado'] != 'error' for f in fuentes.values())
    return jsonify(success=disponible, publicacion_id=publicacion_id, sala=sala, fuentes=fuentes), 200 if disponible else 503


# --- Presupuestos para clientes -------------------------------------------------
# Business calcula; acá se valida el pedido y se arma el documento. El nombre del cliente no sale de B2B
# ni queda guardado, y viaja en el cuerpo para que no aparezca en los registros de acceso.
CANTIDAD = re.compile(r'[0-9]{1,7}(?:\.[0-9]{1,3})?')
PRECIO = re.compile(r'[0-9]{1,9}(?:\.[0-9]{1,2})?')
MAX_ITEMS = 50


def _pedido(body):
    filas = body.get('items')
    if not isinstance(filas, list) or not 1 <= len(filas) <= MAX_ITEMS:
        raise OfficeError(f'Elegí entre 1 y {MAX_ITEMS} productos.', 400)
    items = []
    for fila in filas:
        fila = fila if isinstance(fila, dict) else {}
        reventa = 'recurso_id' in fila  # Producto que no está en el catálogo.
        producto = fila.get('recurso_id' if reventa else 'producto_id')
        cantidad, precio = fila.get('cantidad'), fila.get('precio_unitario') or None
        if (type(producto) is not int or producto <= 0 or not isinstance(cantidad, str) or not CANTIDAD.fullmatch(cantidad)
                or (precio is not None and (not isinstance(precio, str) or not PRECIO.fullmatch(precio)))):
            raise OfficeError('Revisá las cantidades y los precios.', 400)
        items.append((f'r{producto}' if reventa else producto, cantidad, precio))
    return items


def _cotizar(publicacion_id):
    """(negocio, datos calculados por Business, cuerpo). Lanza OfficeError o BusinessError."""
    body = request.get_json(silent=True) if (request.content_length or 0) <= 20000 else None
    if not isinstance(body, dict):
        raise OfficeError('Pedido inválido.', 400)
    items = _pedido(body)
    if publicacion_id <= 0:
        raise BusinessNotFound('negocio_no_encontrado')
    owner = _user_id()
    negocio = _negocio_autorizado(owner, publicacion_id)
    return negocio, business_client.cotizacion(owner, publicacion_id, items)['datos'], body


def _presupuestar(accion, desde_business=False):
    """Sesión, origen y traducción de errores comunes a todo lo que hace la sala Presupuestos.

    Con `desde_business` también vale un pedido firmado por Business en nombre del propietario, en vez de la sesión.
    """
    try:
        if desde_business and 'X-DPIA-Signature' in request.headers:
            g.propietario_business = business_client.pedido_de_business(request)
            if g.propietario_business is None:
                return jsonify(success=False, error='invalid_signature'), 401
        elif _user_id() is None:
            return jsonify(success=False, error='session_required'), 401
        elif not _same_origin_action('quote'):
            return jsonify(success=False, error='forbidden'), 403
        return accion()
    except AsistenteError as exc:
        return jsonify(success=False, error='assistant_unavailable', mensaje=str(exc)), exc.status
    except OfficeError as exc:
        return jsonify(success=False, error='invalid_request', mensaje=str(exc)), exc.status
    except BusinessInvalid as exc:
        return jsonify(success=False, error='invalid_request', mensaje=exc.mensaje or 'Revisá el pedido.'), 400
    except BusinessError as exc:
        return _business_error(exc)


def _respuesta_cotizacion(publicacion_id, armar):
    return _presupuestar(lambda: armar(*_cotizar(publicacion_id)))


def _cuerpo(publicacion_id, campos):
    """(propietario, cuerpo) de un negocio propio, con exactamente esos campos."""
    body = request.get_json(silent=True) if (request.content_length or 0) <= 20000 else None
    if not isinstance(body, dict) or set(body) != set(campos):
        raise OfficeError('Pedido inválido.', 400)
    if publicacion_id <= 0:
        raise BusinessNotFound('negocio_no_encontrado')
    owner = g.get('propietario_business') or _user_id()
    _negocio_autorizado(owner, publicacion_id)
    return owner, body


@office_bp.post('/api/oficina/negocios/<int:publicacion_id>/reventa')
def office_resale_product(publicacion_id):
    """Algo que el negocio vende sin tenerlo en el catálogo. Business valida y lo recuerda."""
    def guardar():
        owner, body = _cuerpo(publicacion_id, ('nombre', 'costo', 'precio', 'moneda'))
        return jsonify(success=True, producto=business_client.guardar_reventa(owner, publicacion_id, body)['datos'])
    return _presupuestar(guardar)


REF = re.compile(r'[pr][1-9][0-9]{0,9}')


@office_bp.post('/api/oficina/negocios/<int:publicacion_id>/asistente')
def office_quote_assistant(publicacion_id):
    """Encarga a Agents el borrador. Responde enseguida; el resultado se consulta en /asistente/estado."""
    def encargar():
        owner, body = _cuerpo(publicacion_id, ('pedido', 'borrador', 'request_id'))
        pedido, borrador = body['pedido'], body['borrador']
        if not isinstance(pedido, str) or not pedido.strip() or len(pedido) > 2000:
            raise OfficeError('Contá qué necesita tu cliente, en hasta 2000 caracteres.', 400)
        if (not _es_uuid(body['request_id']) or not isinstance(borrador, list) or len(borrador) > MAX_ITEMS or any(
                not isinstance(f, dict) or set(f) != {'ref', 'cantidad'} or not isinstance(f['ref'], str) or not REF.fullmatch(f['ref'])
                or not isinstance(f['cantidad'], str) or not CANTIDAD.fullmatch(f['cantidad']) for f in borrador)):
            raise OfficeError('Revisá las cantidades.', 400)
        datos = business_client.area(owner, publicacion_id, 'presupuestos')['datos']
        draft_id, enviado = presupuesto_agents.pedir(owner, publicacion_id, body['request_id'], pedido.strip(), borrador, datos)
        # Business necesita saber qué recibió Agents para no quitar lo que no llegó a ver.
        extra = {'borrador': enviado} if g.get('propietario_business') else {}
        return jsonify(success=True, draft_id=draft_id, **extra), 202
    return _presupuestar(encargar, desde_business=True)


@office_bp.post('/api/oficina/negocios/<int:publicacion_id>/asistente/estado')
def office_quote_assistant_status(publicacion_id):
    def consultar():
        owner, body = _cuerpo(publicacion_id, ('draft_id',))
        if not _es_uuid(body['draft_id']):
            raise OfficeError('Pedido inválido.', 400)
        return jsonify(success=True, **presupuesto_agents.estado(owner, publicacion_id, body['draft_id']))
    return _presupuestar(consultar, desde_business=True)


def _es_uuid(valor):
    try:
        return isinstance(valor, str) and str(UUID(valor)) == valor
    except ValueError:
        return False


@office_bp.post('/api/oficina/negocios/<int:publicacion_id>/cotizacion')
def office_quote(publicacion_id):
    return _respuesta_cotizacion(publicacion_id, lambda negocio, datos, body: jsonify(
        success=True, publicacion_id=publicacion_id, cotizacion=datos))


@office_bp.post('/api/oficina/negocios/<int:publicacion_id>/cotizacion.pdf')
def office_quote_pdf(publicacion_id):
    def armar(negocio, datos, body):
        from services import presupuesto_pdf
        nombre, nota, dias = body.get('cliente') or '', body.get('nota') or '', body.get('validez_dias', 15)
        if (not isinstance(nombre, str) or len(nombre) > 120 or not isinstance(nota, str) or len(nota) > 1000
                or type(dias) is not int or not 1 <= dias <= 365 or body.get('parte', 'cliente') not in ('cliente', 'interno')):
            raise OfficeError('Revisá los datos del cliente.', 400)
        interno, titulo = body.get('parte') == 'interno', negocio.get('titulo') or 'Presupuesto'
        if not interno and any(i.get('precio_unitario') is None for i in datos['cliente']['items']):
            raise OfficeError('Falta el precio de un producto.', 400)
        pdf = (presupuesto_pdf.interno(titulo, datos, nombre.strip()) if interno
               else presupuesto_pdf.cliente(titulo, datos, nombre.strip(), dias, nota.strip()))
        archivo = ('hoja-interna' if interno else 'presupuesto') + f'-{publicacion_id}.pdf'
        return current_app.response_class(pdf, mimetype='application/pdf', headers={
            'Content-Disposition': f'attachment; filename="{archivo}"', 'X-Content-Type-Options': 'nosniff'})
    return _respuesta_cotizacion(publicacion_id, armar)
