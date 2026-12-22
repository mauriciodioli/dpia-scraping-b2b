"""Oficina IA: catálogo de roles y skills, validación y persistencia de la oficina de cada usuario."""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from model.office import OfficeEvent, OfficeLayout, ensure_tables
from utils.db import db
from utils.db_session import get_db_session

MAX_ROOMS = 8
MAX_SKILLS_PER_ROOM = 6
MAX_AGENT_NAME = 24

BUSINESS_TYPES = {
    'call_center': 'Call center',
    'tienda': 'Tienda o comercio',
    'servicios': 'Servicios profesionales',
    'negocio': 'Negocio con catálogo',
}

ROLES = {
    'recepcion': {'label': 'Recepción', 'color': '#40b7d8', 'desc': 'Atiende los mensajes que entran y deriva cada consulta.'},
    'ventas': {'label': 'Ventas', 'color': '#5c30e9', 'desc': 'Califica al interesado y le pasa la venta a un humano.'},
    'cobranzas': {'label': 'Cobranzas', 'color': '#ffbb29', 'desc': 'Envía links de pago y recuerda cuotas.'},
    'auditoria': {'label': 'Auditoría', 'color': '#e5527a', 'desc': 'Revisa llamadas y marca errores de guion.'},
    'pedidos': {'label': 'Pedidos', 'color': '#2fb67c', 'desc': 'Toma pedidos y confirma entregas.'},
    'soporte': {'label': 'Soporte', 'color': '#8a7cf2', 'desc': 'Responde dudas y problemas de clientes.'},
    'agenda': {'label': 'Agenda', 'color': '#f08a3c', 'desc': 'Coordina turnos y citas.'},
    'diseno': {'label': 'Diseño', 'color': '#e5527a', 'desc': 'Cuida el micrositio: lo muestra y abre el editor.'},
    'gerencia': {'label': 'Gerencia', 'color': '#17132e', 'desc': 'Pizarra con los números del día.'},
    'compras': {'label': 'Compras', 'color': '#148571', 'desc': 'Sigue insumos, proveedores y precios.'},
    'presupuestos': {'label': 'Presupuestos', 'color': '#cb6244', 'desc': 'Muestra las proyecciones comerciales guardadas.'},
    'marketing': {'label': 'Marketing', 'color': '#c2489b', 'desc': 'Reúne las promociones y los contenidos publicados.'},
}

SKILLS = {
    'atender_whatsapp': {'label': 'Atender WhatsApp', 'roles': ['recepcion', 'soporte', 'ventas', 'pedidos']},
    'responder_faq': {'label': 'Responder preguntas frecuentes', 'roles': ['recepcion', 'soporte']},
    'calificar_interesado': {'label': 'Calificar interesados', 'roles': ['ventas', 'recepcion']},
    'derivar_humano': {'label': 'Derivar a un humano', 'roles': ['ventas', 'recepcion', 'soporte']},
    'link_pago': {'label': 'Enviar link de pago (micrositio)', 'roles': ['cobranzas', 'ventas', 'pedidos']},
    'recordar_cuotas': {'label': 'Recordar cuotas', 'roles': ['cobranzas']},
    'tomar_pedidos': {'label': 'Tomar pedidos', 'roles': ['pedidos', 'ventas']},
    'agendar': {'label': 'Agendar turnos', 'roles': ['agenda', 'ventas', 'soporte']},
    'revisar_llamadas': {'label': 'Revisar llamadas contra el guion', 'roles': ['auditoria']},
    'editar_micrositio': {'label': 'Ver y editar el micrositio', 'roles': ['diseno']},
    'reporte_diario': {'label': 'Reporte diario', 'roles': ['gerencia', 'auditoria']},
}

PRESETS = {
    'call_center': [
        {'key': 'recepcion', 'name': 'Recepción', 'role': 'recepcion', 'skills': ['atender_whatsapp', 'responder_faq', 'derivar_humano']},
        {'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': ['calificar_interesado', 'derivar_humano']},
        {'key': 'cobranzas', 'name': 'Cobranzas', 'role': 'cobranzas', 'skills': ['link_pago', 'recordar_cuotas']},
        {'key': 'auditoria', 'name': 'Auditoría', 'role': 'auditoria', 'skills': ['revisar_llamadas', 'reporte_diario']},
        {'key': 'gerencia', 'name': 'Gerencia', 'role': 'gerencia', 'skills': ['reporte_diario']},
    ],
    'tienda': [
        {'key': 'recepcion', 'name': 'Atención', 'role': 'recepcion', 'skills': ['atender_whatsapp', 'responder_faq']},
        {'key': 'pedidos', 'name': 'Pedidos', 'role': 'pedidos', 'skills': ['tomar_pedidos', 'link_pago']},
        {'key': 'soporte', 'name': 'Postventa', 'role': 'soporte', 'skills': ['responder_faq', 'derivar_humano']},
        {'key': 'diseno', 'name': 'Diseño', 'role': 'diseno', 'skills': ['editar_micrositio']},
        {'key': 'gerencia', 'name': 'Gerencia', 'role': 'gerencia', 'skills': ['reporte_diario']},
    ],
    'servicios': [
        {'key': 'recepcion', 'name': 'Recepción', 'role': 'recepcion', 'skills': ['atender_whatsapp', 'responder_faq']},
        {'key': 'agenda', 'name': 'Agenda', 'role': 'agenda', 'skills': ['agendar']},
        {'key': 'cobranzas', 'name': 'Cobros', 'role': 'cobranzas', 'skills': ['link_pago']},
        {'key': 'gerencia', 'name': 'Gerencia', 'role': 'gerencia', 'skills': ['reporte_diario']},
    ],
    # Punto de partida de un negocio real: una sala por área que ya tiene datos en Business o Bot421.
    'negocio': [
        {'key': 'recepcion', 'name': 'Recepción', 'role': 'recepcion', 'skills': ['atender_whatsapp', 'responder_faq']},
        {'key': 'gerencia', 'name': 'Gerencia', 'role': 'gerencia', 'skills': ['reporte_diario']},
        {'key': 'presupuestos', 'name': 'Presupuestos', 'role': 'presupuestos', 'skills': []},
        {'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': ['tomar_pedidos', 'link_pago']},
        {'key': 'diseno', 'name': 'Diseño', 'role': 'diseno', 'skills': ['editar_micrositio']},
        {'key': 'marketing', 'name': 'Marketing', 'role': 'marketing', 'skills': []},
        {'key': 'compras', 'name': 'Compras', 'role': 'compras', 'skills': []},
    ],
}

EVENT_KINDS = {
    'atencion': 'Atendió un mensaje',
    'calificacion': 'Calificó un interesado',
    'derivacion': 'Derivó a un humano',
    'presupuesto': 'Envió un presupuesto',
    'venta': 'Cerró una venta',
    'link_pago': 'Envió un link de pago',
    'cobro': 'Registró un cobro',
    'pedido': 'Tomó un pedido',
    'turno': 'Agendó un turno',
    'auditoria': 'Revisó una llamada',
    'alerta': 'Marcó una alerta',
}

KEY_RE = re.compile(r'^[a-z0-9_]{2,40}$')


class OfficeError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def catalog():
    return {
        'business_types': BUSINESS_TYPES,
        'roles': ROLES,
        'skills': SKILLS,
        'presets': PRESETS,
        'event_kinds': EVENT_KINDS,
        'limits': {'rooms': MAX_ROOMS, 'skills_per_room': MAX_SKILLS_PER_ROOM, 'agent_name': MAX_AGENT_NAME},
    }


def default_layout(business_type='call_center'):
    return {'business_type': business_type, 'rooms': [dict(room, skills=list(room['skills'])) for room in PRESETS[business_type]],
            'revision': 0, 'saved': False}


def validate_layout(body):
    if not isinstance(body, dict):
        raise OfficeError('Revisá la configuración de la oficina.')
    business_type = body.get('business_type')
    if business_type not in BUSINESS_TYPES:
        raise OfficeError('Elegí un tipo de negocio válido.')
    rooms = body.get('rooms')
    if not isinstance(rooms, list) or not 1 <= len(rooms) <= MAX_ROOMS:
        raise OfficeError(f'La oficina tiene que tener entre 1 y {MAX_ROOMS} salas.')
    clean, keys = [], set()
    for room in rooms:
        if not isinstance(room, dict):
            raise OfficeError('Revisá las salas.')
        key, name, role, skills = room.get('key'), room.get('name'), room.get('role'), room.get('skills')
        if not isinstance(key, str) or not KEY_RE.match(key) or key in keys:
            raise OfficeError('Cada sala necesita un identificador único.')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40 or '\x00' in name:
            raise OfficeError('Cada sala necesita un nombre de hasta 40 caracteres.')
        if role not in ROLES:
            raise OfficeError('Elegí un rol válido para cada sala.')
        if (not isinstance(skills, list) or len(skills) > MAX_SKILLS_PER_ROOM
                or any(not isinstance(skill, str) or skill not in SKILLS for skill in skills)):
            raise OfficeError('Revisá los skills de cada sala.')
        agent = room.get('agent', '')
        if agent is None:
            agent = ''
        if not isinstance(agent, str) or len(agent.strip()) > MAX_AGENT_NAME or any(ord(ch) < 32 for ch in agent):
            raise OfficeError(f'El nombre del agente puede tener hasta {MAX_AGENT_NAME} caracteres.')
        keys.add(key)
        item = {'key': key, 'name': name.strip(), 'role': role, 'skills': list(dict.fromkeys(skills))}
        if agent.strip():
            item['agent'] = agent.strip()
        clean.append(item)
    return {'business_type': business_type, 'rooms': clean}


def _publicacion(value):
    """0 = oficina sin negocio; un negocio real es un entero positivo. Cualquier otro valor se rechaza."""
    if type(value) is not int or not 0 <= value <= 9_223_372_036_854_775_807:
        raise OfficeError('Negocio inválido.')
    return value


class OfficeStore:
    """Acceso a oficinas y eventos, aislados por publicacion_id. Cada método abre su transacción con get_db_session()."""

    def __init__(self):
        ensure_tables()

    def get(self, user_id, publicacion_id=0):
        pid = _publicacion(publicacion_id)
        with get_db_session() as session:
            row = session.get(OfficeLayout, (user_id, pid))
            if row is None:
                # Un negocio sin oficina guardada recibe una propuesta propia (saved=False), nunca la de otro.
                return default_layout('negocio' if pid else 'call_center')
            return {'business_type': row.business_type, 'rooms': row.rooms, 'revision': row.revision, 'saved': True}

    def save(self, user_id, layout, expected_revision, publicacion_id=0):
        if type(expected_revision) is not int or expected_revision < 0:
            raise OfficeError('Revisá la versión de la oficina.')
        pid = _publicacion(publicacion_id)
        with get_db_session() as session:
            row = session.get(OfficeLayout, (user_id, pid), with_for_update=True)
            current = row.revision if row else 0
            if current != expected_revision:
                # Lanzar la excepción hace que el gestor revierta la transacción.
                raise OfficeError('La oficina cambió en otra pestaña. Recargala antes de guardar.', 409)
            if row is None:
                row = OfficeLayout(user_id=user_id, publicacion_id=pid, revision=1, **layout)
                session.add(row)
            else:
                row.business_type, row.rooms, row.revision = layout['business_type'], layout['rooms'], current + 1
            session.flush()
            revision = row.revision
        return {**layout, 'revision': revision, 'saved': True}

    def add_event(self, owner_id, room_key, kind, summary, amount=None, publicacion_id=0):
        if type(owner_id) is not int or owner_id <= 0:
            raise OfficeError('Usuario inválido.')
        pid = _publicacion(publicacion_id)
        if not isinstance(room_key, str) or not KEY_RE.match(room_key):
            raise OfficeError('Sala inválida.')
        if kind not in EVENT_KINDS:
            raise OfficeError('Tipo de evento inválido.')
        if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= 160 or '\x00' in summary:
            raise OfficeError('El resumen tiene que tener entre 1 y 160 caracteres.')
        if amount is not None and (type(amount) is not int or not 0 <= amount <= 10**9):
            raise OfficeError('Monto inválido.')
        with get_db_session() as session:
            event = OfficeEvent(owner_id=owner_id, publicacion_id=pid, room_key=room_key, kind=kind,
                                summary=summary.strip(), amount=amount)
            session.add(event)
            session.flush()
            event_id = event.id
        return event_id

    def activity(self, owner_id, after_id=0, limit=30, publicacion_id=0):
        pid = _publicacion(publicacion_id)
        with get_db_session() as session:
            query = select(OfficeEvent).where(OfficeEvent.owner_id == owner_id, OfficeEvent.publicacion_id == pid,
                                              OfficeEvent.id > after_id)
            rows = session.execute(query.order_by(OfficeEvent.id.desc()).limit(limit)).scalars().all()
            since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
            totals = dict(session.execute(
                select(OfficeEvent.kind, func.count()).where(OfficeEvent.owner_id == owner_id,
                                                             OfficeEvent.publicacion_id == pid,
                                                             OfficeEvent.created_at >= since)
                .group_by(OfficeEvent.kind)).all())
            events = [{'id': row.id, 'room_key': row.room_key, 'kind': row.kind, 'summary': row.summary,
                       'amount': row.amount, 'created_at': row.created_at.isoformat() + 'Z' if row.created_at else None}
                      for row in reversed(rows)]
        return {
            'events': events,
            'totals_24h': {kind: int(totals.get(kind, 0)) for kind in EVENT_KINDS},
        }
