"""Receive a validated Agents catalog and persist it in the shared Bot421 tables.

Why this module writes to the database instead of calling Bot421 over HTTP:
Bot421 POST /api/micrositios/<pid>/catalogo requires a Bot421 JWT
(JWT_SECRET_KEY, see bot421 src/social/media/micrositio_catalogo.py _owner),
and B2B never holds that secret nor any owner JWT — the Agents→B2B channel
carries only owner_id. B2B and Bot421 share the same MySQL database, and the
existing publication persistence (business_publication.persist_business)
already writes Publicacion rows directly through get_db_session(); this module
does the same for micrositio_catalogo_elemento, replicating every check that
Bot421 elementos() applies on creation, inside a single transaction:

- owner-microsite correspondence (owner row locked, like persist_business, so
  concurrent replays for the same owner serialize);
- the exact element contract (tipo/estado, nombre <= 150, descripcion <= 4000,
  precio Decimal >= 0 with at most 2 decimals, precio_promocional <= precio,
  moneda in the 8 codes, sku <= 100, imagenes <= 5 HTTPS URLs, destacado bool);
- categoria_id and created_at are never sent by Agents and never written here
  (Bot421 forces categoria_id to None on creation and sets created_at itself);
- the per-plan element limit (PLANS from bot421
  src/social/media/micrositio_account.py: esencial 10, negocio 100, pro None),
  resolved from the same suscripcionPlanUsuario table and the same
  DPIA_MICROSITIO_PLAN_*_ID environment variables Bot421 reads;
- atomic all-or-nothing: get_db_session() commits only when every element was
  inserted; any failure rolls the whole catalog back.

Deduplication without a new table: Agents' idempotency_key is a deterministic
hash of business_id + publication_id + (sku, nombre, precio, moneda) per
element, so the same key means the same catalog content. A replay is detected
by (publicacion_id, sku): rows already stored with byte-identical content are
returned with their Bot421 ids instead of being inserted again; the same sku
with different content is a 409 business_catalog_conflict. No new tables,
workers, containers or Bot421 endpoints are created.

The response is exactly what Agents verify_persisted / catalog_finding expects:
{'publication_id': <id>, 'elementos': [{id, tipo, estado, nombre, descripcion,
precio (str), precio_promocional (str|null), moneda, categoria_id (None), sku,
imagenes ([https, ...]), destacado (bool)}]}, mirroring Bot421 _serialize.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse
from uuid import UUID

from flask import jsonify
from sqlalchemy import bindparam, inspect, select, text

from model.publicaciones.publicaciones import Publicacion
from model.usuario import Usuario
from services.business_publication import business_slug, find_business_publication
from services.query_preparation import PreparationError
from utils.db_session import get_db_session

CATALOG_CONTENT_TYPE = 'application/vnd.dpia.business-catalog+json'
MAX_ELEMENTS = 10
CURRENCIES = frozenset({'EUR', 'USD', 'MXN', 'ARS', 'COP', 'CLP', 'PEN', 'BRL'})
TYPES = frozenset({'fisico', 'digital', 'servicio'})
STATES = frozenset({'borrador', 'publicado'})
PRICE_MAX = Decimal('999999999999.99')
# Same limits as bot421 src/social/media/micrositio_account.py PLANS.
PLANS = {'esencial': 10, 'negocio': 100, 'pro': None}
ELEMENT_FIELDS = frozenset({'tipo', 'estado', 'nombre', 'descripcion', 'precio',
                            'precio_promocional', 'moneda', 'sku', 'imagenes', 'destacado'})
BODY_FIELDS = frozenset({'owner_id', 'business_id', 'publication_id',
                         'idempotency_key', 'content', 'elementos'})
_SHA256_HEX = re.compile(r'[0-9a-f]{64}')


def _price(value):
    """Bot421 price: Decimal finite, >= 0, <= PRICE_MAX, at most 2 decimals."""
    if type(value) is bool or not isinstance(value, (int, float, str)):
        return None
    try:
        price = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None
    if not price.is_finite() or price < 0 or price > PRICE_MAX or price.as_tuple().exponent < -2:
        return None
    return price


def _https_url(value):
    if not isinstance(value, str) or len(value) > 1000:
        return False
    parsed = urlparse(value)
    return parsed.scheme == 'https' and bool(parsed.netloc)


def _validate_element(raw):
    """One element against the exact Bot421 creation contract. Normalized dict or None."""
    if not isinstance(raw, dict) or set(raw) != ELEMENT_FIELDS:
        return None
    if raw['tipo'] not in TYPES or raw['estado'] not in STATES:
        return None
    nombre = raw['nombre']
    if not isinstance(nombre, str) or not 1 <= len(nombre.strip()) <= 150:
        return None
    description = raw['descripcion']
    if not isinstance(description, str) or len(description) > 4000:
        return None
    price = _price(raw['precio'])
    if price is None:
        return None
    promo_raw = raw['precio_promocional']
    promo = None if promo_raw is None else _price(promo_raw)
    if promo_raw is not None and promo is None:
        return None
    if promo is not None and promo > price:
        return None
    if raw['moneda'] not in CURRENCIES:
        return None
    sku = raw['sku']
    if not isinstance(sku, str) or not 1 <= len(sku.strip()) <= 100:
        return None
    images = raw['imagenes']
    if (not isinstance(images, list) or not 1 <= len(images) <= 5
            or any(not _https_url(url) for url in images)):
        return None
    if type(raw['destacado']) is not bool:
        return None
    return {'tipo': raw['tipo'], 'estado': raw['estado'], 'nombre': nombre.strip(),
            'descripcion': description.strip(), 'precio': price,
            'precio_promocional': promo, 'moneda': raw['moneda'],
            'sku': sku.strip(), 'imagenes': list(images), 'destacado': raw['destacado']}


def _expected_idempotency_key(business_id, publication_id, elementos):
    """Same deterministic key Agents catalog_idempotency_key builds, so a key
    that does not match the catalog it claims to identify is rejected."""
    canonical = {'business_id': business_id, 'publication_id': publication_id,
                 'elementos': [{'sku': element['sku'], 'nombre': element['nombre'],
                               'precio': str(element['precio']), 'moneda': element['moneda']}
                              for element in elementos]}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False).encode()).hexdigest()


def validate_catalog_body(body):
    """The Agents build_payload shape, nothing else. Returns the normalized catalog."""
    if not isinstance(body, dict) or set(body) != BODY_FIELDS:
        raise PreparationError('invalid_business_catalog', 400)
    owner, root, publication_id = body['owner_id'], body['business_id'], body['publication_id']
    key, content, elementos = body['idempotency_key'], body['content'], body['elementos']
    if (type(owner) is not int or owner < 1 or not isinstance(root, str)
            or str(UUID(root)) != root or type(publication_id) is not int or publication_id < 1
            or not isinstance(key, str) or not _SHA256_HEX.fullmatch(key)
            or not isinstance(content, dict)
            or not isinstance(elementos, list) or not 1 <= len(elementos) <= MAX_ELEMENTS):
        raise PreparationError('invalid_business_catalog', 400)
    normalized, skus = [], set()
    for raw in elementos:
        element = _validate_element(raw)
        if element is None or element['sku'] in skus:
            raise PreparationError('invalid_business_catalog', 400)
        skus.add(element['sku'])
        normalized.append(element)
    if key != _expected_idempotency_key(root, publication_id, normalized):
        raise PreparationError('invalid_business_catalog', 400)
    return {'owner_id': owner, 'business_id': root, 'publication_id': publication_id,
            'idempotency_key': key, 'content': content, 'elementos': normalized}


def _current_plan_limit(session, owner):
    """Bot421 current_plan() + PLANS, read from the shared database: the paid
    plan ids come from DPIA_MICROSITIO_PLAN_NEGOCIO_ID / _PRO_ID, the latest
    authorized subscription row decides; without either, 'esencial' (10)."""
    ids = {plan_id: key for key in ('negocio', 'pro')
           if (plan_id := os.environ.get('DPIA_MICROSITIO_PLAN_' + key.upper() + '_ID'))}
    if ids and inspect(session.connection()).has_table('suscripcionPlanUsuario'):
        row = session.execute(text("""
            SELECT preapproval_plan_id, status, end_date FROM suscripcionPlanUsuario
            WHERE user_id = :owner AND preapproval_plan_id IN :ids
            ORDER BY id DESC LIMIT 1
        """).bindparams(bindparam('ids', expanding=True)),
            {'owner': owner, 'ids': tuple(ids)}).mappings().first()
        if row and row['preapproval_plan_id'] in ids:
            state = (row['status'] or '').lower()
            if state == 'authorized':
                try:
                    expiry = datetime.fromisoformat((row['end_date'] or '').replace('Z', '+00:00'))
                    if expiry.tzinfo is not None and expiry > datetime.now(timezone.utc):
                        return PLANS[ids[row['preapproval_plan_id']]]
                except ValueError:
                    pass
            return PLANS['esencial']
    return PLANS['esencial']


def _serialize(row):
    """Bot421 _serialize shape, so Agents catalog_finding accepts it verbatim.
    Prices are rendered with 2 decimals, as MySQL DECIMAL(14,2) does."""
    price = Decimal(str(row['precio'])).quantize(Decimal('0.01'))
    promo = row['precio_promocional']
    return {'id': row['id'], 'tipo': row['tipo'], 'estado': row['estado'],
            'nombre': row['nombre'], 'descripcion': row['descripcion'],
            'precio': str(price),
            'precio_promocional': (str(Decimal(str(promo)).quantize(Decimal('0.01')))
                                   if promo is not None else None),
            'moneda': row['moneda'], 'categoria_id': row['categoria_id'],
            'sku': row['sku'], 'imagenes': json.loads(row['imagenes'] or '[]'),
            'destacado': bool(row['destacado'])}


def _same_content(stored, element):
    return (stored['tipo'] == element['tipo'] and stored['estado'] == element['estado']
            and stored['nombre'] == element['nombre']
            and stored['descripcion'] == element['descripcion']
            and Decimal(str(stored['precio'])) == element['precio']
            and (None if stored['precio_promocional'] is None
                 else Decimal(str(stored['precio_promocional']))) == element['precio_promocional']
            and stored['moneda'] == element['moneda']
            and json.loads(stored['imagenes'] or '[]') == element['imagenes']
            and bool(stored['destacado']) == element['destacado'])


def _insert_element(session, publication_id, element):
    """One row, factored out so a failure mid-way can be simulated in tests.
    categoria_id stays NULL (Bot421 forces it on creation); created_at is set
    here because this insert bypasses the Bot421 model default."""
    session.execute(text("""
        INSERT INTO micrositio_catalogo_elemento
            (publicacion_id, categoria_id, tipo, estado, nombre, descripcion,
             precio, precio_promocional, moneda, sku, imagenes, destacado, created_at)
        VALUES (:publication_id, NULL, :tipo, :estado, :nombre, :descripcion,
                :precio, :precio_promocional, :moneda, :sku, :imagenes, :destacado, :created_at)
    """), {'publication_id': publication_id, 'tipo': element['tipo'], 'estado': element['estado'],
            'nombre': element['nombre'], 'descripcion': element['descripcion'],
            # Prices as strings: MySQL DECIMAL accepts them, and raw text()
            # cannot bind Decimal on SQLite.
            'precio': str(element['precio']),
            'precio_promocional': (str(element['precio_promocional'])
                                   if element['precio_promocional'] is not None else None),
            'moneda': element['moneda'], 'sku': element['sku'],
            'imagenes': json.dumps(element['imagenes'], ensure_ascii=False),
            'destacado': element['destacado'],
            'created_at': datetime.now(timezone.utc).replace(tzinfo=None)})


def _stored_elements(session, publication_id):
    return session.execute(text("""
        SELECT id, tipo, estado, nombre, descripcion, precio, precio_promocional,
               moneda, categoria_id, sku, imagenes, destacado
        FROM micrositio_catalogo_elemento WHERE publicacion_id = :publication_id
    """), {'publication_id': publication_id}).mappings().all()


def persist_catalog_in_session(session, catalog):
    """All-or-nothing persistence inside the caller's transaction. Returns the
    Agents-shaped response dict. Raises PreparationError on any rejection; the
    get_db_session() wrapper rolls back on any exception."""
    owner, publication_id = catalog['owner_id'], catalog['publication_id']
    # The owner lock serializes concurrent replays for the same owner.
    user = session.execute(select(Usuario.id).where(
        Usuario.id == owner, Usuario.activo.is_(True)).with_for_update()).scalar_one_or_none()
    if user is None:
        raise PreparationError('business_owner_unavailable', 403)
    owner_id = session.execute(select(Publicacion.user_id).where(
        Publicacion.id == publication_id)).scalar_one_or_none()
    if owner_id is None or owner_id != owner:
        raise PreparationError('business_catalog_owner_mismatch', 403)
    if find_business_publication(session, owner, business_slug(owner, catalog['business_id'])) != publication_id:
        raise PreparationError('business_catalog_microsite_mismatch', 409)
    inspector = inspect(session.connection())
    if (not inspector.has_table('micrositio_catalogo_elemento')
            or not inspector.has_table('micrositio_catalogo_categoria')):
        raise PreparationError('business_catalog_unavailable', 503)

    expected = {element['sku']: element for element in catalog['elementos']}
    rows = _stored_elements(session, publication_id)
    matches = {}
    for row in rows:
        sku = row['sku']
        if sku in expected:
            if sku in matches or not _same_content(row, expected[sku]):
                raise PreparationError('business_catalog_conflict', 409)
            matches[sku] = row
    missing = [element for sku, element in expected.items() if sku not in matches]
    limit = _current_plan_limit(session, owner)
    if missing and limit is not None and len(rows) + len(missing) > limit:
        raise PreparationError('business_catalog_limit_exceeded', 409)
    if missing:
        for element in missing:
            _insert_element(session, publication_id, element)
        persisted = [row for row in _stored_elements(session, publication_id) if row['sku'] in expected]
        matches = {row['sku']: row for row in persisted}
        if (len(persisted) != len(expected) or matches.keys() != expected.keys()
                or any(not _same_content(matches[sku], element) for sku, element in expected.items())):
            raise PreparationError('business_catalog_unverified', 503)
    return {'publication_id': publication_id,
            'elementos': [_serialize(matches[sku]) for sku in expected]}


def persist_catalog(raw):
    """HMAC-verified Agents handler for application/vnd.dpia.business-catalog+json."""
    try:
        body = json.loads(raw)
        catalog = validate_catalog_body(body)
    except (ValueError, TypeError, AttributeError, PreparationError) as error:
        if isinstance(error, PreparationError):
            return jsonify(error=str(error)), error.status
        return jsonify(error='invalid_business_catalog'), 400
    try:
        with get_db_session() as session:
            result = persist_catalog_in_session(session, catalog)
        return jsonify(result)
    except PreparationError as error:
        return jsonify(error=str(error)), error.status
