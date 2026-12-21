"""Resumen diario y auditoría de eventos de ventas, aislados por dueño."""
from datetime import datetime, time, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError

from model.office import OfficeEvent as Event, SalesBox
from services.office import OfficeError


def create_box(session, owner, body):
    values = {}
    for field in ('point', 'seller'):
        raw = body.get(field)
        name = ' '.join(raw.split()) if isinstance(raw, str) else ''
        if not 1 <= len(name) <= 60 or '\x00' in name:
            raise OfficeError('Completá el punto y el vendedor con hasta 60 caracteres.')
        values[field] = name
    key = 'box_' + uuid4().hex
    session.add(SalesBox(key=key, owner_id=owner, **values))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise OfficeError('Ese vendedor ya tiene un box en este punto.', 409)
    return dict(key=key, **values)


def rename_box(session, owner, body):
    key, name = body.get('key'), body.get('seller')
    if not isinstance(key, str) or not isinstance(name, str):
        raise OfficeError('Revisá el box y el nombre.')
    name = ' '.join(name.split())
    if not 1 <= len(name) <= 60 or chr(0) in name:
        raise OfficeError('Ingresá un nombre de hasta 60 caracteres.')
    box = session.scalar(select(SalesBox).where(SalesBox.owner_id == owner, SalesBox.key == key))
    if box is None:
        raise OfficeError('Box no encontrado.', 404)
    box.seller = name
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise OfficeError('Ese vendedor ya tiene un box en este punto.', 409)
    return dict(key=key, seller=name)


def daily_sales(session, owner, zone, key=None, before=None):
    try:
        tz = ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise OfficeError('Zona horaria inválida.')
    now = datetime.now(timezone.utc)
    day = now.astimezone(tz).date()
    start = datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc)
    filters = [Event.owner_id == owner, Event.created_at >= start.replace(tzinfo=None),
               Event.created_at <= now.replace(tzinfo=None)]
    boxes = session.execute(select(SalesBox).where(SalesBox.owner_id == owner)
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
