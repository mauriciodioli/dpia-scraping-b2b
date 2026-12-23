"""Oficina IA: distribución de salas por usuario y eventos de actividad de sus agentes."""
from datetime import datetime, timezone
from weakref import WeakSet

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String

from utils.db import db
from utils.db_session import get_db_session


def _now():
    # UTC sin zona: MySQL DATETIME no guarda zona horaria.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class OfficeLayout(db.Model):
    __tablename__ = 'oficina_layouts'

    user_id = db.Column(Integer, primary_key=True, autoincrement=False)
    # 0 = oficina del usuario sin negocio (filas existentes). Un negocio real usa su publicacion_id.
    publicacion_id = db.Column(BigInteger, primary_key=True, autoincrement=False, default=0, server_default='0')
    business_type = db.Column(String(30), nullable=False, default='call_center')
    rooms = db.Column(JSON, nullable=False)
    revision = db.Column(Integer, nullable=False, default=1)
    updated_at = db.Column(DateTime(), nullable=False, default=_now, onupdate=_now)


class OfficeEvent(db.Model):
    __tablename__ = 'oficina_eventos'

    id = db.Column(BigInteger().with_variant(Integer, 'sqlite'), primary_key=True, autoincrement=True)
    owner_id = db.Column(Integer, nullable=False, index=True)
    publicacion_id = db.Column(BigInteger, nullable=False, default=0, server_default='0', index=True)
    room_key = db.Column(String(40), nullable=False)
    kind = db.Column(String(30), nullable=False)
    summary = db.Column(String(160), nullable=False)
    amount = db.Column(Integer, nullable=True)
    created_at = db.Column(DateTime(), nullable=False, default=_now, index=True)


class SalesBox(db.Model):
    """El punto conserva una clave estable para recibir eventos de su vendedor."""
    __tablename__ = 'oficina_boxes_ventas'
    __table_args__ = (db.UniqueConstraint('owner_id', 'publicacion_id', 'point', 'seller'),)
    key = db.Column(String(40), primary_key=True)
    owner_id = db.Column(Integer, nullable=False, index=True)
    publicacion_id = db.Column(BigInteger, nullable=False, default=0, server_default='0')
    point = db.Column(String(60), nullable=False)
    seller = db.Column(String(60), nullable=False)


class SalesHours(db.Model):
    """Configuración opcional para boxes nuevos y existentes."""
    __tablename__ = 'oficina_horarios_ventas'
    box_key = db.Column(String(40), primary_key=True)
    schedule = db.Column(JSON, nullable=False)


_READY = WeakSet()  # Por motor vivo: un id() se reutiliza cuando el motor anterior ya no existe.


def ensure_tables():
    """Crea las tablas de la oficina si no existen (no toca otras tablas). Se verifica una vez por motor.

    Usa su propia transacción del gestor: hay que llamarla antes de abrir otra, porque MySQL confirma al crear tablas.
    """
    with get_db_session() as session:
        bind = session.get_bind()
        marker = getattr(bind, 'engine', bind)
        if marker in _READY:
            return
        conn = session.connection()
        for model in (OfficeLayout, OfficeEvent, SalesBox, SalesHours):
            model.__table__.create(bind=conn, checkfirst=True)
    _READY.add(marker)
