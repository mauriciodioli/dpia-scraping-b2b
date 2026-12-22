"""Migración PR D: aísla las tablas de oficina por publicacion_id (0 = sin negocio).

Diseño:
- Solo lectura por defecto. Cualquier cambio exige respaldo JSON previo (archivo nuevo, permisos 0600).
- Antes de tocar nada se verifica el estado: si la columna ya existe, la migración ya se aplicó y se aborta.
- En MySQL, cada sentencia DDL hace COMMIT implícito: no hay transacción atómica. Por eso el respaldo es obligatorio
  y la reversión tiene preflight propio.
- Las filas existentes quedan con publicacion_id = 0 (oficina del usuario sin negocio). No se reasignan a ningún negocio.
"""
import json
import os
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import inspect, text

TABLES = ('oficina_layouts', 'oficina_eventos', 'oficina_boxes_ventas')
OLD_BOX_COLUMNS = {'owner_id', 'point', 'seller'}
NEW_BOX_UNIQUE = 'uq_oficina_boxes_ventas_negocio'


class MigrationError(Exception):
    pass


def _columns(conn, table):
    return {c['name'] for c in inspect(conn).get_columns(table)}


def preflight(conn):
    """Lee el estado actual. No modifica nada."""
    insp = inspect(conn)
    missing = [t for t in TABLES if not insp.has_table(t)]
    if missing:
        raise MigrationError(f'Faltan tablas: {", ".join(missing)}')
    applied = ['publicacion_id' in _columns(conn, t) for t in TABLES]
    if all(applied):
        raise MigrationError('La migración ya está aplicada (publicacion_id existe en las tres tablas).')
    if any(applied):
        raise MigrationError('Estado parcial: publicacion_id existe solo en algunas tablas. Revisar antes de continuar.')
    uniques = [u for u in insp.get_unique_constraints('oficina_boxes_ventas')
               if set(u['column_names']) == OLD_BOX_COLUMNS]
    if len(uniques) != 1 or not uniques[0].get('name'):
        raise MigrationError('No se encontró de forma única la restricción UNIQUE(owner_id, point, seller).')
    counts = {t: conn.execute(text(f'SELECT COUNT(*) FROM {t}')).scalar_one() for t in TABLES}
    return {'counts': counts, 'old_unique': uniques[0]['name']}


def apply_statements(old_unique_name):
    """DDL MySQL en orden. Sin transacción atómica (COMMIT implícito por sentencia)."""
    return [
        'ALTER TABLE oficina_layouts ADD COLUMN publicacion_id BIGINT NOT NULL DEFAULT 0',
        'ALTER TABLE oficina_layouts DROP PRIMARY KEY, ADD PRIMARY KEY (user_id, publicacion_id)',
        'ALTER TABLE oficina_eventos ADD COLUMN publicacion_id BIGINT NOT NULL DEFAULT 0, '
        'ADD INDEX ix_oficina_eventos_publicacion_id (publicacion_id)',
        'ALTER TABLE oficina_boxes_ventas ADD COLUMN publicacion_id BIGINT NOT NULL DEFAULT 0',
        f'ALTER TABLE oficina_boxes_ventas DROP INDEX `{old_unique_name}`, '
        f'ADD UNIQUE KEY {NEW_BOX_UNIQUE} (owner_id, publicacion_id, point, seller)',
    ]


def revert_statements():
    return [
        f'ALTER TABLE oficina_boxes_ventas DROP INDEX {NEW_BOX_UNIQUE}, '
        'ADD UNIQUE KEY `owner_id` (owner_id, point, seller)',
        'ALTER TABLE oficina_eventos DROP INDEX ix_oficina_eventos_publicacion_id, DROP COLUMN publicacion_id',
        'ALTER TABLE oficina_boxes_ventas DROP COLUMN publicacion_id',
        'ALTER TABLE oficina_layouts DROP PRIMARY KEY, ADD PRIMARY KEY (user_id)',
        'ALTER TABLE oficina_layouts DROP COLUMN publicacion_id',
    ]


def revert_preflight(conn):
    """La reversión solo es segura si no hay dos filas por usuario/dueño que colapsen en una."""
    layouts = conn.execute(text(
        'SELECT user_id FROM oficina_layouts GROUP BY user_id HAVING COUNT(*) > 1')).fetchall()
    boxes = conn.execute(text(
        'SELECT owner_id, point, seller FROM oficina_boxes_ventas '
        'GROUP BY owner_id, point, seller HAVING COUNT(*) > 1')).fetchall()
    if layouts or boxes:
        raise MigrationError('La reversión colapsaría filas de distintos negocios. No se revierte sin decidir antes.')
    return True


def _jsonable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    return value


def backup(conn, path):
    """Respaldo JSON completo de las tres tablas. El archivo debe ser nuevo."""
    if os.path.exists(path):
        raise MigrationError('El archivo de respaldo ya existe. Elegí otra ruta.')
    data = {'tables': {}}
    for table in TABLES:
        result = conn.execute(text(f'SELECT * FROM {table}'))
        data['tables'][table] = [{k: _jsonable(v) for k, v in row._mapping.items()} for row in result]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    return {t: len(rows) for t, rows in data['tables'].items()}
