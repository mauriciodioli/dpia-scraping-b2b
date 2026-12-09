"""Mapping for the existing publication idempotency table."""
from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.dialects import mysql
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import relationship
from sqlalchemy.sql.functions import GenericFunction

from utils.db import db


class _CreatedAt(GenericFunction):
    type = DateTime()
    inherit_cache = True
    name = 'publicacion_idempotencia_created_at'


@compiles(_CreatedAt, 'mysql')
@compiles(_CreatedAt, 'mariadb')
def _compile_mysql_created_at(element, compiler, **kwargs):
    return 'CURRENT_TIMESTAMP(6)'


@compiles(_CreatedAt)
def _compile_created_at(element, compiler, **kwargs):
    return compiler.process(func.now(), **kwargs)


class PublicacionIdempotencia(db.Model):
    __tablename__ = 'publicacion_idempotencia'
    __table_args__ = (
        db.ForeignKeyConstraint(['publicacion_id'], ['publicacion.id'],
                                name='fk_idempotencia_publicacion', ondelete='CASCADE', onupdate='RESTRICT'),
        db.UniqueConstraint('clave_idempotencia', name='uq_publicacion_idempotencia'),
        db.Index('idx_idempotencia_publicacion', 'publicacion_id'),
        {'mysql_engine': 'InnoDB', 'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_0900_ai_ci'},
    )

    id = db.Column(mysql.BIGINT(unsigned=True).with_variant(Integer(), 'sqlite'),
                   primary_key=True, autoincrement=True, nullable=False)
    publicacion_id = db.Column(Integer, nullable=False)
    origen = db.Column(String(20), nullable=False)
    clave_idempotencia = db.Column(String(128).with_variant(
        mysql.VARCHAR(128, charset='ascii', collation='ascii_bin'), 'mysql', 'mariadb'), nullable=False)
    fecha_creacion = db.Column(DateTime().with_variant(mysql.DATETIME(fsp=6), 'mysql', 'mariadb'),
                              nullable=False, server_default=_CreatedAt())

    publicacion = relationship('Publicacion', back_populates='idempotencias')
