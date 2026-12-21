"""PR D: aislamiento de la oficina por publicacion_id (dos negocios del mismo usuario)."""
import json
import os
import stat

import pytest
from flask import Flask
from sqlalchemy import text

from model.office import OfficeEvent, SalesBox
from services import office_publicacion_migration as mig
from services import office_sales
from services.office import OfficeError, OfficeStore, default_layout, validate_layout, PRESETS
from utils.db import db
from utils.db_session import get_db_session

USER = 7
A, B = 101, 102


@pytest.fixture()
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'iso.sqlite'))
    db.init_app(app)
    with app.app_context():
        db.create_all()
        yield app
        db.engine.dispose()


def layout(business_type='tienda'):
    return validate_layout({'business_type': business_type,
                            'rooms': [dict(r, skills=list(r['skills'])) for r in PRESETS[business_type]]})


def test_mismo_usuario_dos_negocios_guardan_oficinas_separadas(app):
    store = OfficeStore()
    store.save(USER, layout('tienda'), 0, publicacion_id=A)
    store.save(USER, layout('servicios'), 0, publicacion_id=B)
    assert store.get(USER, A)['business_type'] == 'tienda'
    assert store.get(USER, B)['business_type'] == 'servicios'


def test_revision_es_independiente_por_negocio(app):
    store = OfficeStore()
    store.save(USER, layout('tienda'), 0, publicacion_id=A)
    assert store.get(USER, A)['revision'] == 1
    # El negocio B sigue en revisión 0: guardar con 0 no conflictúa con A.
    result = store.save(USER, layout('servicios'), 0, publicacion_id=B)
    assert result['revision'] == 1
    with pytest.raises(OfficeError) as exc:
        store.save(USER, layout('servicios'), 0, publicacion_id=B)
    assert exc.value.status == 409


def test_sin_negocio_no_ve_ni_altera_la_oficina_de_un_negocio(app):
    store = OfficeStore()
    store.save(USER, layout('tienda'), 0, publicacion_id=A)
    assert store.get(USER)['saved'] is False
    assert store.get(USER) == default_layout()


def test_eventos_y_actividad_no_se_mezclan_entre_negocios(app):
    store = OfficeStore()
    store.add_event(USER, 'ventas', 'venta', 'Venta en A', 1200, publicacion_id=A)
    store.add_event(USER, 'ventas', 'venta', 'Venta en B', 800, publicacion_id=B)
    store.add_event(USER, 'ventas', 'venta', 'Venta sin negocio', 50)
    activity_a = store.activity(USER, publicacion_id=A)
    assert [e['summary'] for e in activity_a['events']] == ['Venta en A']
    assert activity_a['totals_24h']['venta'] == 1
    assert store.activity(USER, publicacion_id=B)['totals_24h']['venta'] == 1
    assert [e['summary'] for e in store.activity(USER)['events']] == ['Venta sin negocio']


def test_cursor_de_actividad_no_salta_eventos_de_otro_negocio(app):
    store = OfficeStore()
    first_b = store.add_event(USER, 'ventas', 'venta', 'B1', publicacion_id=B)
    store.add_event(USER, 'ventas', 'venta', 'A1', publicacion_id=A)
    assert [e['summary'] for e in store.activity(USER, after_id=0, publicacion_id=A)['events']] == ['A1']
    assert first_b < store.activity(USER, publicacion_id=A)['events'][0]['id']


def test_mismo_punto_y_vendedor_pueden_existir_en_dos_negocios(app):
    box_a = office_sales.create_box(db.session, USER, {'point': 'Centro', 'seller': 'Ana'}, publicacion_id=A)
    box_b = office_sales.create_box(db.session, USER, {'point': 'Centro', 'seller': 'Ana'}, publicacion_id=B)
    assert box_a['key'] != box_b['key']
    with pytest.raises(OfficeError) as exc:
        office_sales.create_box(db.session, USER, {'point': 'Centro', 'seller': 'Ana'}, publicacion_id=A)
    assert exc.value.status == 409


def test_resumen_de_ventas_solo_incluye_boxes_y_eventos_del_negocio(app):
    box_a = office_sales.create_box(db.session, USER, {'point': 'Centro', 'seller': 'Ana'}, publicacion_id=A)
    box_b = office_sales.create_box(db.session, USER, {'point': 'Sur', 'seller': 'Luis'}, publicacion_id=B)
    store = OfficeStore()
    store.add_event(USER, box_a['key'], 'venta', 'Venta A', 1000, publicacion_id=A)
    store.add_event(USER, box_b['key'], 'venta', 'Venta B', 500, publicacion_id=B)
    summary_a = office_sales.daily_sales(db.session, USER, 'UTC', publicacion_id=A)
    assert [b['key'] for b in summary_a['boxes']] == [box_a['key']]
    assert summary_a['totals']['sales'] == 1 and summary_a['totals']['amount'] == 1000
    assert all(e['key'] == box_a['key'] for e in summary_a['events'])


def test_box_de_otro_negocio_no_se_renombra_ni_se_consulta(app):
    box_b = office_sales.create_box(db.session, USER, {'point': 'Sur', 'seller': 'Luis'}, publicacion_id=B)
    with pytest.raises(OfficeError) as exc:
        office_sales.rename_box(db.session, USER, {'key': box_b['key'], 'seller': 'Otro'}, publicacion_id=A)
    assert exc.value.status == 404
    with pytest.raises(OfficeError) as exc:
        office_sales.daily_sales(db.session, USER, 'UTC', key=box_b['key'], publicacion_id=A)
    assert exc.value.status == 404


@pytest.mark.parametrize('invalido', [-1, '101', True, 1.5, None])
def test_publicacion_invalida_se_rechaza(app, invalido):
    with pytest.raises(OfficeError):
        OfficeStore().get(USER, invalido)


def test_filas_existentes_quedan_en_negocio_cero(app):
    # Filas con el esquema anterior: sin publicacion_id se leen como oficina sin negocio (0).
    with get_db_session() as session:
        session.execute(text("INSERT INTO oficina_layouts (user_id, business_type, rooms, revision, updated_at) "
                            "VALUES (7, 'tienda', '[]', 3, '2026-01-01 00:00:00')"))
    store = OfficeStore()
    assert store.get(USER)['revision'] == 3
    assert store.get(USER, A)['saved'] is False


# --- Migración (preflight, DDL, respaldo, reversión) ---------------------------------

OLD_SCHEMA = [
    'CREATE TABLE oficina_layouts (user_id INTEGER PRIMARY KEY, business_type TEXT, rooms TEXT, revision INTEGER, updated_at TEXT)',
    'CREATE TABLE oficina_eventos (id INTEGER PRIMARY KEY, owner_id INTEGER, room_key TEXT, kind TEXT, summary TEXT, amount INTEGER, created_at TEXT)',
    'CREATE TABLE oficina_boxes_ventas (key TEXT PRIMARY KEY, owner_id INTEGER, point TEXT, seller TEXT, '
    'CONSTRAINT owner_id UNIQUE (owner_id, point, seller))',
]


@pytest.fixture()
def old_app(tmp_path):
    """App Flask ligada a la base anterior; todas las conexiones salen de get_db_session()."""
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'old.sqlite'))
    db.init_app(app)
    with app.app_context():
        with get_db_session() as session:
            conn = session.connection()
            for stmt in OLD_SCHEMA:
                conn.execute(text(stmt))
            conn.execute(text("INSERT INTO oficina_boxes_ventas VALUES ('box_1', 7, 'Centro', 'Ana')"))
        yield app
        db.engine.dispose()


def test_preflight_lee_el_esquema_anterior_sin_modificar_nada(old_app):
    with get_db_session() as _tx:
        conn = _tx.connection()
        info = mig.preflight(conn)
    assert info == {'counts': {'oficina_layouts': 0, 'oficina_eventos': 0, 'oficina_boxes_ventas': 1},
                    'old_unique': 'owner_id'}
    with get_db_session() as _tx:
        conn = _tx.connection()
        assert 'publicacion_id' not in {c['name'] for c in mig.inspect(conn).get_columns('oficina_layouts')}


def test_preflight_rechaza_migracion_ya_aplicada(app):
    with get_db_session() as _tx:
        conn = _tx.connection()
        with pytest.raises(mig.MigrationError, match='ya está aplicada'):
            mig.preflight(conn)


def test_plan_de_aplicacion_usa_el_nombre_real_de_la_restriccion():
    statements = mig.apply_statements('owner_id')
    assert any('DROP INDEX `owner_id`' in s and 'UNIQUE KEY uq_oficina_boxes_ventas_negocio (owner_id, publicacion_id, point, seller)' in s
               for s in statements)
    assert any('PRIMARY KEY (user_id, publicacion_id)' in s for s in statements)
    assert len(statements) == 5 and 'ADD COLUMN publicacion_id BIGINT NOT NULL DEFAULT 0' in statements[0]


def test_respaldo_exige_archivo_nuevo_y_guarda_filas(old_app, tmp_path):
    path = str(tmp_path / 'respaldo.json')
    with get_db_session() as _tx:
        conn = _tx.connection()
        counts = mig.backup(conn, path)
        with pytest.raises(mig.MigrationError):
            mig.backup(conn, path)
    assert counts['oficina_boxes_ventas'] == 1
    data = json.loads(open(path, encoding='utf-8').read())
    assert data['tables']['oficina_boxes_ventas'][0]['key'] == 'box_1'
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_reversion_se_niega_si_colapsarian_negocios(app):
    store = OfficeStore()
    store.save(USER, layout('tienda'), 0, publicacion_id=A)
    store.save(USER, layout('servicios'), 0, publicacion_id=B)
    with get_db_session() as _tx:
        conn = _tx.connection()
        with pytest.raises(mig.MigrationError, match='colapsaría'):
            mig.revert_preflight(conn)


def test_reversion_permitida_sin_duplicados(app):
    store = OfficeStore()
    store.save(USER, layout('tienda'), 0)
    with get_db_session() as _tx:
        conn = _tx.connection()
        assert mig.revert_preflight(conn) is True
