"""Resumen diario y auditoría de eventos de ventas, aislados por dueño."""
import re
from datetime import datetime, time, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError

from model.office import OfficeEvent as Event, SalesBox, SalesHours, ensure_tables
from services.office import OfficeError, _publicacion
from utils.db_session import get_db_session


def create_box(owner, body, publicacion_id=0):
    """Crea un box. El gestor confirma o revierte; un vendedor repetido en el punto responde 409."""
    pid = _publicacion(publicacion_id)
    ensure_tables()  # DDL en su propia transacción, antes de abrir la de trabajo
    try:
        with get_db_session() as session:
            return _create_box(session, owner, body, pid)
    except IntegrityError:
        raise OfficeError('Ese vendedor ya tiene un box en este punto.', 409) from None


def _create_box(session, owner, body, pid):
    values = {}
    for field in ('point', 'seller'):
        raw = body.get(field)
        name = ' '.join(raw.split()) if isinstance(raw, str) else ''
        if not 1 <= len(name) <= 60 or '\x00' in name:
            raise OfficeError('Completá el punto y el vendedor con hasta 60 caracteres.')
        values[field] = name
    key = 'box_' + uuid4().hex
    session.add(SalesBox(key=key, owner_id=owner, publicacion_id=pid, **values))
    session.flush()
    return dict(key=key, **values)


def validate_schedule(schedule):
    if schedule is None:
        return None
    if not isinstance(schedule, dict):
        raise OfficeError('Horario inválido.')
    zone, days = schedule.get('zone'), schedule.get('days')
    if not isinstance(zone, str) or len(zone) > 100:
        raise OfficeError('Zona horaria inválida.')
    try:
        ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise OfficeError('Zona horaria inválida.')
    if not isinstance(days, list) or len(days) != 7:
        raise OfficeError('Completá la semana de lunes a domingo.')
    for shift in days:
        if shift is None:
            continue
        if not isinstance(shift, list) or len(shift) != 2 or not all(
            isinstance(t, str) and re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', t)
            for t in shift
        ) or shift[0] == shift[1]:
            raise OfficeError('Revisá la hora de apertura y cierre.')
    return dict(zone=zone, days=days)


def rename_box(owner, body, publicacion_id=0):
    """Renombra un box y guarda su horario. Todo ocurre en una transacción del gestor."""
    pid = _publicacion(publicacion_id)
    ensure_tables()  # DDL en su propia transacción, antes de abrir la de trabajo
    try:
        with get_db_session() as session:
            return _rename_box(session, owner, body, pid)
    except IntegrityError:
        raise OfficeError('Ese vendedor ya tiene un box en este punto.', 409) from None


def _rename_box(session, owner, body, pid):
    key, name = body.get('key'), body.get('seller')
    if not isinstance(key, str) or not isinstance(name, str):
        raise OfficeError('Revisá el box y el nombre.')
    name = ' '.join(name.split())
    if not 1 <= len(name) <= 60 or chr(0) in name:
        raise OfficeError('Ingresá un nombre de hasta 60 caracteres.')
    box = session.scalar(select(SalesBox).where(SalesBox.owner_id == owner, SalesBox.publicacion_id == pid,
                                                SalesBox.key == key))
    if box is None:
        raise OfficeError('Box no encontrado.', 404)
    if 'schedule' in body:
        schedule = validate_schedule(body['schedule'])
        hours = session.get(SalesHours, key)
        if schedule is not None:
            session.merge(SalesHours(box_key=key, schedule=schedule))
        elif hours is not None:
            session.delete(hours)
    box.seller = name
    session.flush()
    return dict(key=key, seller=name)


def daily_sales(owner, zone, key=None, before=None, publicacion_id=0):
    """Resumen del día en una sola lectura consistente; la sesión la abre y cierra el gestor."""
    pid = _publicacion(publicacion_id)
    ensure_tables()  # DDL en su propia transacción, antes de abrir la de trabajo
    with get_db_session() as session:
        return _daily_sales(session, owner, zone, key=key, before=before, pid=pid)


def _daily_sales(session, owner, zone, key=None, before=None, pid=0):
    try:
        tz = ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise OfficeError('Zona horaria inválida.')
    now = datetime.now(timezone.utc)
    day = now.astimezone(tz).date()
    start = datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc)
    filters = [Event.owner_id == owner, Event.publicacion_id == pid, Event.created_at >= start.replace(tzinfo=None),
               Event.created_at <= now.replace(tzinfo=None)]
    boxes = session.execute(select(SalesBox).where(SalesBox.owner_id == owner, SalesBox.publicacion_id == pid)
                            .order_by(SalesBox.point, SalesBox.seller)).scalars().all()
    if key and not any(box.key == key for box in boxes):
        raise OfficeError('Box no encontrado.', 404)
    # Los pedidos, cobros y contactos no se suman como ventas cerradas.
    sale = Event.kind == 'venta'
    rows = session.execute(select(
        Event.room_key, func.count(), func.count(case((sale, 1))),
        func.sum(case((sale, Event.amount))), func.count(case((sale, Event.amount)))
    ).where(*filters).group_by(Event.room_key))
    stats = {room: dict(actions=n, sales=sales, amount=int(amount or 0), priced=priced)
             for room, n, sales, amount, priced in rows}
    empty = dict(actions=0, sales=0, amount=0, priced=0)
    roster = [dict(key=b.key, point=b.point, seller=b.seller, **stats.get(b.key, empty)) for b in boxes]
    schedules = dict(session.execute(select(SalesHours.box_key, SalesHours.schedule)
                     .join(SalesBox, SalesBox.key == SalesHours.box_key)
                     .where(SalesBox.owner_id == owner, SalesBox.publicacion_id == pid)).all())
    for item in roster:
        if item['key'] in schedules:
            item['schedule'] = schedules[item['key']]
    totals = {k: sum(row[k] for row in stats.values()) for k in ('sales','amount','priced')}
    totals['unassigned'] = totals['sales'] - sum(b['sales'] for b in roster)
    if key:
        filters.append(Event.room_key == key)
    else:
        filters.append(sale)
    if before:
        filters.append(Event.id < before)
    events = session.execute(select(Event).where(*filters).order_by(Event.id.desc()).limit(51)).scalars().all()
    return dict(day=day.isoformat(), zone=zone, boxes=roster, totals=totals,
                next_before=events[49].id if len(events)>50 else None,
                events=[dict(id=e.id, key=e.room_key, kind=e.kind, summary=e.summary,
                             amount=e.amount, at=e.created_at.isoformat()+'Z') for e in events[:50]])
