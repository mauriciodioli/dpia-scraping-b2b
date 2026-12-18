"""Operación 11 — recepción del catálogo en B2B (dpia.business.catalog).

Simulated tests, no real credits, no live Bot421/Agents: the Agents→B2B channel
is exercised through the real HMAC endpoint with the exact payload shape
Agents build_payload sends, against a local SQLite database with the real
Bot421 table/column names. The response shape is checked against the same
rules Agents catalog_finding / verify_persisted applies.
"""
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import Boolean, Column, DateTime, Integer, Numeric, String, Table, Text, inspect, text

from model.publicaciones.publicacion_idempotencia import PublicacionIdempotencia
from model.publicaciones.publicaciones import Publicacion
from model.image import Image
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.usuario import Usuario
from services import business_catalog
from services.agents_commercial import PATH, execute
from services.query_preparation import PreparationError
from utils.db import db
from utils.db_session import get_db_session

SECRET = 'test-pwa-activation-secret'
CATALOG_URL = 'https://storage.googleapis.com/bucket_202404/business/1/img.png'

CATALOG_TABLE = Table(
    'micrositio_catalogo_elemento', db.metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('publicacion_id', Integer, nullable=False),
    Column('categoria_id', Integer, nullable=True),
    Column('tipo', String(20), nullable=False),
    Column('estado', String(20), nullable=False),
    Column('nombre', String(150), nullable=False),
    Column('descripcion', Text, nullable=False, default=''),
    Column('precio', Numeric(14, 2), nullable=False),
    Column('precio_promocional', Numeric(14, 2), nullable=True),
    Column('moneda', String(3), nullable=False),
    Column('sku', String(100), nullable=False, default=''),
    Column('imagenes', Text, nullable=False, default='[]'),
    Column('destacado', Boolean, nullable=False, default=False),
    Column('created_at', DateTime, nullable=False, default=datetime.utcnow),
)

SUBSCRIPTION_TABLE = Table(
    'suscripcionPlanUsuario', db.metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('user_id', Integer, nullable=True),
    Column('status', String(50), nullable=True),
    Column('preapproval_plan_id', String(255), nullable=True),
    Column('end_date', String(50), nullable=True),
)

CATALOG_CATEGORY_TABLE = Table(
    'micrositio_catalogo_categoria', db.metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('publicacion_id', Integer, nullable=False),
    Column('nombre', String(100), nullable=False),
)


BUSINESS_ID = str(uuid4())


def _publication(owner, publication_id, title='Micrositio de prueba'):
    return Publicacion(user_id=owner, titulo=title, texto='', correo_electronico='owner@example.com',
                       descripcion='Descripción.', color_texto='black', color_titulo='black',
                       fecha_creacion=datetime.now(timezone.utc).replace(tzinfo=None), estado='ACTIVO',
                       pagoOnline=False, afiliado_link='')


def _idempotency_key(business_id, publication_id, elementos):
    """Mirror of Agents catalog_idempotency_key (same canonical JSON)."""
    canonical = {'business_id': business_id, 'publication_id': publication_id,
                 'elementos': [{'sku': element['sku'], 'nombre': element['nombre'],
                               'precio': str(element['precio']), 'moneda': element['moneda']}
                              for element in elementos]}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False).encode()).hexdigest()


def _element(sku='SKU-1', **changes):
    element = {'tipo': 'servicio', 'estado': 'publicado', 'nombre': 'Poda de árboles',
               'descripcion': 'Poda y limpieza.', 'precio': '45.00',
               'precio_promocional': None, 'moneda': 'EUR', 'sku': sku,
               'imagenes': [CATALOG_URL], 'destacado': False}
    element.update(changes)
    return element


def _payload(publication_id=9, elementos=None, owner_id=1, business_id=None):
    elementos = elementos if elementos is not None else [_element()]
    business_id = business_id or BUSINESS_ID
    return {'owner_id': owner_id, 'business_id': business_id,
            'publication_id': publication_id,
            'idempotency_key': _idempotency_key(business_id, publication_id, elementos),
            'content': {'codigo_postal_id': 12, 'ambito_id': 7, 'categoria_id': 11,
                        'language': 'es', 'title': 'Micrositio de prueba',
                        'description': 'Descripción.'},
            'elementos': elementos}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv('DPIA_MICROSITIO_PLAN_NEGOCIO_ID', '')
    monkeypatch.setenv('DPIA_MICROSITIO_PLAN_PRO_ID', '')
    mysql_url = os.getenv('B2B_TEST_MYSQL_URL')
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=mysql_url or 'sqlite://',
                      PWA_ACTIVATION_SECRET=SECRET)
    db.init_app(app)
    app.add_url_rule(PATH, view_func=execute, methods=['POST'])
    with app.app_context():
        if inspect(db.engine).get_table_names():
            pytest.fail('Use an empty database dedicated to these tests')
        db.metadata.create_all(db.engine, tables=[Usuario.__table__, Publicacion.__table__,
                                                  CATALOG_TABLE, CATALOG_CATEGORY_TABLE, SUBSCRIPTION_TABLE,
                                                  Image.__table__, Public_imagen_video.__table__, PublicacionIdempotencia.__table__])
        with get_db_session() as session:
            owner = Usuario('owner@example.com')
            owner.id = 1
            other = Usuario('other@example.com')
            other.id = 2
            inactive = Usuario('inactive@example.com', activo=False)
            inactive.id = 3
            publication = _publication(1, 9)
            publication.id = 9
            foreign = _publication(2, 10, 'Micrositio ajeno')
            foreign.id = 10
            for post in (publication, foreign):
                post.idempotencias.append(PublicacionIdempotencia(
                    origen='B2B',
                    clave_idempotencia='business-' + hashlib.sha256(f'{post.user_id}:{BUSINESS_ID}'.encode()).hexdigest(),
                ))
            session.add_all([owner, other, inactive, publication, foreign])
    yield app
    with app.app_context():
        db.metadata.drop_all(db.engine, tables=[Usuario.__table__, Publicacion.__table__,
                                                CATALOG_TABLE, CATALOG_CATEGORY_TABLE, SUBSCRIPTION_TABLE,
                                                  Image.__table__, Public_imagen_video.__table__, PublicacionIdempotencia.__table__])


def send(app, body, *, signed=True, content_type=None):
    raw = json.dumps(body).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(SECRET.encode(), stamp.encode() + b'\n' + PATH.encode() + b'\n' + raw,
                         hashlib.sha256).hexdigest()
    return app.test_client().post(
        PATH, data=raw,
        content_type=content_type or 'application/vnd.dpia.business-catalog+json',
        headers={'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': signature if signed else 'invalid'},
    )


def catalog_rows(app, publication_id=9):
    with app.app_context():
        with get_db_session() as session:
            return session.execute(text(
                'SELECT * FROM micrositio_catalogo_elemento WHERE publicacion_id = :pid'
                ' ORDER BY id'), {'pid': publication_id}).mappings().all()


def assert_agents_finding(payload):
    """Mirror of Agents catalog_finding: the response must let Agents verify it."""
    assert type(payload['publication_id']) is int and payload['publication_id'] > 0
    elementos = payload['elementos']
    assert isinstance(elementos, list) and 1 <= len(elementos) <= 10
    for item in elementos:
        assert type(item['id']) is int and item['id'] > 0
        assert item['tipo'] in ('fisico', 'digital', 'servicio')
        assert item['estado'] in ('borrador', 'publicado')
        assert isinstance(item['nombre'], str) and item['nombre'].strip()
        assert isinstance(item['precio'], str) and float(item['precio']) >= 0
        assert item['moneda'] in ('EUR', 'USD', 'MXN', 'ARS', 'COP', 'CLP', 'PEN', 'BRL')
        assert isinstance(item['sku'], str) and item['sku'].strip()
        assert isinstance(item['imagenes'], list) and 1 <= len(item['imagenes']) <= 5
        assert all(url.startswith('https://') for url in item['imagenes'])
        assert type(item['destacado']) is bool


def test_valid_catalog_persists_and_matches_agents_contract(app):
    body = _payload(elementos=[_element(), _element('SKU-2', nombre='Riego', precio='12.50',
                                                    moneda='EUR', destacado=True)])
    response = send(app, body)
    assert response.status_code == 200, response.get_json()
    data = response.get_json()
    assert data['publication_id'] == 9
    assert [item['sku'] for item in data['elementos']] == ['SKU-1', 'SKU-2']
    assert all(item['categoria_id'] is None for item in data['elementos'])
    assert all(item['precio_promocional'] is None for item in data['elementos'])
    assert data['elementos'][0]['precio'] == '45.00'
    assert data['elementos'][1]['destacado'] is True
    assert_agents_finding(data)
    rows = catalog_rows(app)
    assert len(rows) == 2
    assert rows[0]['nombre'] == 'Poda de árboles' and rows[0]['categoria_id'] is None
    assert rows[0]['created_at'] is not None


def test_invalid_element_rejected_and_nothing_persisted(app):
    body = _payload(elementos=[_element(), _element('SKU-2', moneda='BTC')])
    body['idempotency_key'] = _idempotency_key(body['business_id'], 9, body['elementos'])
    response = send(app, body)
    assert response.status_code == 400
    assert response.get_json()['error'] == 'invalid_business_catalog'
    assert catalog_rows(app) == []


def test_extra_field_and_wrong_idempotency_key_rejected(app):
    body = _payload(elementos=[_element(categoria_id=3)])
    response = send(app, body)
    assert response.status_code == 400
    body = _payload()
    body['idempotency_key'] = '0' * 64
    assert send(app, body).status_code == 400
    assert catalog_rows(app) == []


def test_wrong_owner_microsite_rejected(app):
    assert send(app, _payload(publication_id=10)).status_code == 403
    assert send(app, _payload(publication_id=10)).get_json()['error'] == 'business_catalog_owner_mismatch'
    assert send(app, _payload(publication_id=999)).status_code == 403
    assert send(app, _payload(owner_id=3)).status_code == 403
    assert catalog_rows(app) == [] and catalog_rows(app, 10) == []


def test_replay_with_same_idempotency_key_does_not_duplicate(app):
    body = _payload(elementos=[_element(), _element('SKU-2', nombre='Riego')])
    first = send(app, body)
    assert first.status_code == 200
    second = send(app, body)
    assert second.status_code == 200
    assert second.get_json() == first.get_json()
    assert len(catalog_rows(app)) == 2


def test_same_sku_different_content_conflicts(app):
    body = _payload()
    assert send(app, body).status_code == 200
    changed = _payload(elementos=[_element(precio='99.00')])
    response = send(app, changed)
    assert response.status_code == 409
    assert response.get_json()['error'] == 'business_catalog_conflict'
    rows = catalog_rows(app)
    assert len(rows) == 1 and str(rows[0]['precio']) in ('45', '45.00')


def test_failure_midway_rolls_back(app, monkeypatch):
    calls = {'count': 0}
    original = business_catalog._insert_element

    def failing_insert(session, publication_id, element):
        calls['count'] += 1
        if calls['count'] == 2:
            raise PreparationError('business_catalog_unavailable', 503)
        return original(session, publication_id, element)

    monkeypatch.setattr(business_catalog, '_insert_element', failing_insert)
    body = _payload(elementos=[_element(), _element('SKU-2', nombre='Riego')])
    response = send(app, body)
    assert response.status_code == 503
    assert calls['count'] == 2
    assert catalog_rows(app) == []


def test_plan_limit_rejects_and_rolls_back(app):
    with app.app_context():
        with get_db_session() as session:
            for index in range(9):
                session.execute(text("""
                    INSERT INTO micrositio_catalogo_elemento
                        (publicacion_id, categoria_id, tipo, estado, nombre, descripcion,
                         precio, precio_promocional, moneda, sku, imagenes, destacado, created_at)
                    VALUES (:pid, NULL, 'servicio', 'publicado', :nombre, '', 1.00, NULL,
                            'EUR', :sku, '[]', 0, :now)
                """), {'pid': 9, 'nombre': f'Existente {index}', 'sku': f'OLD-{index}',
                       'now': datetime.now(timezone.utc).replace(tzinfo=None)})
    body = _payload(elementos=[_element(), _element('SKU-2', nombre='Riego')])
    response = send(app, body)
    assert response.status_code == 409
    assert response.get_json()['error'] == 'business_catalog_limit_exceeded'
    assert len(catalog_rows(app)) == 9


def test_paid_plan_raises_limit(app, monkeypatch):
    monkeypatch.setenv('DPIA_MICROSITIO_PLAN_NEGOCIO_ID', 'plan-negocio-1')
    with app.app_context():
        with get_db_session() as session:
            session.execute(text("""
                INSERT INTO suscripcionPlanUsuario (user_id, status, preapproval_plan_id, end_date)
                VALUES (1, 'authorized', 'plan-negocio-1', '2999-01-01T00:00:00+00:00')
            """))
            for index in range(9):
                session.execute(text("""
                    INSERT INTO micrositio_catalogo_elemento
                        (publicacion_id, categoria_id, tipo, estado, nombre, descripcion,
                         precio, precio_promocional, moneda, sku, imagenes, destacado, created_at)
                    VALUES (9, NULL, 'servicio', 'publicado', :nombre, '', 1.00, NULL,
                            'EUR', :sku, '[]', 0, :now)
                """), {'nombre': f'Existente {index}', 'sku': f'OLD-{index}',
                       'now': datetime.now(timezone.utc).replace(tzinfo=None)})
    body = _payload(elementos=[_element(), _element('SKU-2', nombre='Riego')])
    assert send(app, body).status_code == 200
    assert len(catalog_rows(app)) == 11


def test_missing_catalog_tables_returns_503(app):
    with app.app_context():
        db.metadata.drop_all(db.engine, tables=[CATALOG_TABLE])
    try:
        response = send(app, _payload())
        assert response.status_code == 503
        assert response.get_json()['error'] == 'business_catalog_unavailable'
    finally:
        with app.app_context():
            db.metadata.create_all(db.engine, tables=[CATALOG_TABLE])


def test_unsigned_request_rejected_before_catalog_branch(app):
    assert send(app, _payload(), signed=False).status_code == 401
    assert catalog_rows(app) == []


def test_other_mimetypes_untouched(app):
    body = _payload()
    assert send(app, body, content_type='application/vnd.dpia.business-publication+json').status_code == 400
    assert catalog_rows(app) == []


def test_rejects_another_business_even_for_same_owner(app):
    result = send(app, _payload(business_id=str(uuid4())))
    assert result.status_code == 409
    assert result.json['error'] == 'business_catalog_microsite_mismatch'
    assert catalog_rows(app) == []


def test_reports_only_rows_that_can_be_read_back(app, monkeypatch):
    monkeypatch.setattr(business_catalog, '_insert_element', lambda *args: None)
    result = send(app, _payload())
    assert result.status_code == 503
    assert result.json['error'] == 'business_catalog_unverified'
    assert catalog_rows(app) == []
