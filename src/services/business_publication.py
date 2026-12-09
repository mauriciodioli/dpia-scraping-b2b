"""Publish an approved business using the existing publication persistence."""
import hashlib
import json
import re
from datetime import datetime, timezone
from uuid import UUID

import requests
from flask import jsonify, request
from sqlalchemy import inspect, select, text

from controllers.publicaciones import (
    cargar_imagen_s, completar_publicaciones, machear_categoria_codigoPostal_s,
    registrar_ambito_usuario_s,
    registrar_categoria_publicacion_s, registrar_codigo_postal_s,
)
from model.codigoPostal import CodigoPostal
from model.publicaciones.categoria_general import normalizar_slug
from model.publicaciones.publicacion_idempotencia import PublicacionIdempotencia
from model.publicaciones.publicaciones import Publicacion
from model.usuario import Usuario
from services.locations import city_key, postal_ids_for_city
from services.query_preparation import PreparationError
from utils.db_session import get_db_session


def site_url(publication_id):
    return f'https://dpia.site/publicacion/{publication_id}'


def verify_site(url):
    try:
        with requests.get(url, timeout=(3, 10), allow_redirects=False, stream=True) as response:
            if response.status_code == 200 and 'text/html' in response.headers.get('Content-Type', ''):
                return
    except requests.RequestException:
        pass
    raise PreparationError('business_microsite_unavailable', 503)


def publication_locations(country=None):
    path = 'listar' if country else 'paises-por-idioma'
    try:
        response = requests.post(f'https://dpia.site/social-media-ambitos-codigosPostales-{path}/',
                                 json={'pais': country} if country else {}, timeout=(3, 10),
                                 allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if response.status_code == 200 and data.get('ok') is True and isinstance(data['data'], list):
            fields = ('id', 'pais', 'ciudad', 'codigoPostal', 'idioma') if country else ('pais', 'code', 'idiomas')
            return [{key: row.get(key) for key in fields} for row in data['data']
                    if isinstance(row, dict) and row.get('pais') and (
                        not country or (type(row.get('id')) is int and row.get('ciudad') and row.get('codigoPostal')))]
    except (requests.RequestException, ValueError, AttributeError, KeyError):
        pass
    raise PreparationError('business_locations_unavailable', 503)


def normalized_schema(session):
    columns = inspect(session.connection()).get_columns('codigo_postal')
    return any(column['name'] == 'pais_id' for column in columns)


def publication_postal(session, postal_id, *, city=None, normalized=False):
    if not normalized:
        return session.get(CodigoPostal, postal_id)
    rows = session.execute(text("""
        SELECT cp.id, cp.codigoPostal, p.nombre AS pais, c.nombre AS ciudad
        FROM codigo_postal cp
        JOIN geo_pais p ON p.id = cp.pais_id
        JOIN geo_ciudad_codigo_postal loc ON loc.codigo_postal_id = cp.id AND loc.pais_id = p.id
        JOIN geo_ciudad c ON c.id = loc.ciudad_id AND c.pais_id = p.id
        WHERE cp.id = :postal_id
        ORDER BY c.id
    """), {'postal_id': postal_id}).all()
    if city:
        rows = [row for row in rows if city_key(row.ciudad) == city_key(city)]
    if not rows or (not city and len({city_key(row.ciudad) for row in rows}) > 1):
        return None
    return rows[0]


def publication_catalog(postal_id, language, scope_id=None, *, session=None, postal=None):
    if (type(postal_id) is not int or not 0 < postal_id <= 2147483647
            or not isinstance(language, str) or not re.fullmatch(r'[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})?', language)
            or (scope_id is not None and (type(scope_id) is not int or not 0 < scope_id <= 2147483647))):
        raise PreparationError('invalid_business_publication')
    if session is None:
        with get_db_session() as session:
            return publication_catalog(postal_id, language, scope_id, session=session, postal=postal)
    if postal is None:
        postal = publication_postal(session, postal_id, normalized=normalized_schema(session))
    if not postal or not postal.pais or not postal.ciudad:
        raise PreparationError('invalid_business_publication')
    body = {'idioma': 'in' if language == 'en' else language, 'codigo_postal': postal.codigoPostal}
    path = '/social-media-publicaciones-obtener-ambitos-disponibles/'
    if scope_id is not None:
        path = '/dpiaAmbitosPrioridad/categorias/por-ambito'
        body.update(ambito_id=scope_id, pais=postal.pais)
    try:
        response = requests.post('https://dpia.site' + path, json=body, timeout=(3, 10),
                                 allow_redirects=False, headers={'Cache-Control': 'no-cache'})
        if response.status_code == 404:
            return []
        response.raise_for_status()
        data = response.json()
        rows = data.get('categorias') if scope_id is not None and data.get('success') is True else data
        if response.status_code == 200 and isinstance(rows, list):
            return [{'id': row['id'], 'nombre': row['nombre']} for row in rows
                    if isinstance(row, dict) and type(row.get('id')) is int and row['id'] > 0
                    and isinstance(row.get('nombre'), str) and row['nombre'].strip()]
    except (requests.RequestException, ValueError, AttributeError):
        pass
    raise PreparationError('business_catalog_unavailable', 503)


def confirm_publication(payload, owner, *, session=None):
    ids = ('codigo_postal_id', 'ambito_id', 'categoria_id')
    if (not isinstance(payload, dict) or set(payload) != {*ids, 'language', 'title', 'description'}
            or any(type(payload[key]) is not int or not 0 < payload[key] <= 2147483647 for key in ids)):
        raise PreparationError('invalid_business_publication')
    for key, limit in (('title', 120), ('description', 1000)):
        if not isinstance(payload[key], str) or not 1 <= len(payload[key].strip()) <= limit:
            raise PreparationError('invalid_business_publication')
    language = payload['language']
    if not isinstance(language, str) or not re.fullmatch(r'[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})?', language):
        raise PreparationError('invalid_business_publication')
    if session is None:
        with get_db_session() as session:
            return confirm_publication(payload, owner, session=session)
    if not session.query(Usuario.id).filter_by(id=owner, activo=True).first():
        raise PreparationError('business_owner_unavailable', 403)
    postal = publication_postal(session, payload['codigo_postal_id'], normalized=normalized_schema(session))
    if not postal or not postal.pais or not postal.ciudad:
        raise PreparationError('invalid_business_publication')
    scope = next((item for item in publication_catalog(postal.id, language, session=session, postal=postal)
                  if item['id'] == payload['ambito_id']), None)
    if not scope:
        raise PreparationError('invalid_business_publication')
    category = next((item for item in publication_catalog(postal.id, language, scope['id'], session=session, postal=postal)
                     if item['id'] == payload['categoria_id']), None)
    if not category:
        raise PreparationError('invalid_business_publication')
    return {**payload, 'title': payload['title'].strip(), 'description': payload['description'].strip(),
            'country': postal.pais, 'city': postal.ciudad, 'postal_code': postal.codigoPostal,
            'scope': scope['nombre'], 'category': category['nombre']}


def content_context(content, owner, *, session):
    if 'codigo_postal_id' in content:
        return verified_content_context(content, owner, session=session)

    fields = ('country', 'city', 'postal_code', 'language', 'scope', 'category')
    if not all(isinstance(content.get(key), str) and content[key].strip() for key in fields):
        raise PreparationError('business_publication_context_missing', 409)
    country, city, postal, language, scope, category = (content[key].strip() for key in fields)
    language = {'español': 'es', 'english': 'en', 'italiano': 'it', 'polski': 'pl'}.get(language.casefold(), language)
    if language not in ('es', 'en', 'it', 'pl') or len(category) > 255 or not 1 <= len(normalizar_slug(category)) <= 255:
        raise PreparationError('business_publication_context_missing', 409)
    rows = session.query(CodigoPostal).filter(
        CodigoPostal.id.in_(postal_ids_for_city(country, city, session=session)),
        CodigoPostal.codigoPostal == postal,
    ).all()
    if len(rows) != 1:
        raise PreparationError('business_publication_context_missing', 409)
    postal_row = rows[0]
    scopes = [item for item in publication_catalog(postal_row.id, language, session=session)
              if item['nombre'].strip().casefold() == scope.casefold()]
    if len(scopes) != 1:
        raise PreparationError('business_publication_context_missing', 409)
    scope_id = scopes[0]['id']
    categories = [item for item in publication_catalog(postal_row.id, language, scope_id, session=session)
                  if item['nombre'].strip().casefold() == category.casefold()]
    if len(categories) > 1:
        raise PreparationError('business_publication_context_missing', 409)
    return {
        'codigo_postal_id': postal_row.id, 'postal_code': postal_row.codigoPostal,
        'ambito_id': scope_id, 'scope': scopes[0]['nombre'],
        'categoria_id': categories[0]['id'] if categories else None,
        'category': categories[0]['nombre'] if categories else category,
        'language': language, 'categoria_sin_catalogo': not categories,
    }


def verified_content_context(content, owner, *, session):
    keys = ('codigo_postal_id', 'ambito_id', 'categoria_id', 'language', 'title', 'description')
    return confirm_publication({key: content.get(key) for key in keys}, owner, session=session)


def normalized_content_context(session, content):
    ids = ('codigo_postal_id', 'ambito_id', 'categoria_id')
    if (not isinstance(content, dict)
            or any(type(content.get(key)) is not int or not 0 < content[key] <= 2147483647 for key in ids)
            or any(not isinstance(content.get(key), str) or not 1 <= len(content[key].strip()) <= limit
                   for key, limit in (('title', 120), ('description', 1000), ('language', 20)))):
        raise PreparationError('business_publication_context_missing', 409)
    postal = publication_postal(session, content['codigo_postal_id'], city=content.get('city'), normalized=True)
    if postal is None or any(content.get(key) and (
            not isinstance(content[key], str) or city_key(content[key]) != city_key(actual))
            for key, actual in (('country', postal.pais), ('postal_code', postal.codigoPostal))):
        raise PreparationError('business_publication_context_missing', 409)
    taxonomy = session.execute(text("""
        SELECT a.id, i.id AS idioma_id, a.nombre AS scope_name, a.valor AS scope_slug,
               c.nombre AS category_name, c.valor AS category_slug
        FROM ambitos a
        JOIN ambitoCategoriaRelation r ON r.ambito_id = a.id
        JOIN ambitoCategoria c ON c.id = r.ambitoCategoria_id
        JOIN idiomas i ON i.codigo = :language
        WHERE a.id = :ambito_id AND c.id = :categoria_id
          AND UPPER(COALESCE(a.estado, 'ACTIVO')) = 'ACTIVO'
          AND UPPER(COALESCE(c.estado, 'ACTIVO')) = 'ACTIVO'
          AND UPPER(COALESCE(r.estado, 'ACTIVO')) = 'ACTIVO'
          AND (a.idioma_id IS NULL OR a.idioma_id = i.id)
          AND (c.idioma_id IS NULL OR c.idioma_id = i.id)
    """), {**{key: content[key] for key in ids[1:]}, 'language': content['language']}).first()
    if taxonomy is None or any(content.get(key) and (
            not isinstance(content[key], str)
            or normalizar_slug(content[key]) not in {normalizar_slug(item) for item in names if item})
            for key, names in (('scope', (taxonomy.scope_name, taxonomy.scope_slug)),
                               ('category', (taxonomy.category_name, taxonomy.category_slug)))):
        raise PreparationError('business_publication_context_missing', 409)
    return {
        **{key: content[key] for key in ids},
        'title': content['title'].strip(), 'description': content['description'].strip(),
        'language': content['language'], 'idioma_id': taxonomy.idioma_id,
        'country': postal.pais, 'city': postal.ciudad, 'postal_code': postal.codigoPostal,
        'scope': taxonomy.scope_slug or taxonomy.scope_name,
        'category': taxonomy.category_slug or taxonomy.category_name,
    }


def persist_normalized(session, owner, slug, content, photos, *, origen='B2B', price=None, currency=None):
    user = session.execute(select(Usuario.correo_electronico).where(Usuario.id == owner)).scalar_one()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    publication_id = session.execute(Publicacion.__table__.insert().values(
        user_id=owner, titulo=content['title'], texto=content.get('texto') or '', correo_electronico=user,
        descripcion=content['description'], color_texto='black', color_titulo='black',
        fecha_creacion=now, estado='ACTIVO', botonCompra=origen == 'PWA', pagoOnline=False,
        imagen=photos[0], afiliado_link='', precio=price, moneda=currency,
    )).inserted_primary_key[0]
    session.add(PublicacionIdempotencia(publicacion_id=publication_id, origen=origen, clave_idempotencia=slug))
    registrar_categoria_publicacion_s(session, content['categoria_id'], publication_id)
    registrar_ambito_usuario_s(session, owner, content['ambito_id'], publication_id)
    registrar_codigo_postal_s(session, publication_id, content['codigo_postal_id'])
    machear_categoria_codigoPostal_s(session, content['categoria_id'], content['codigo_postal_id'])
    session.execute(text("""
        INSERT INTO publicacion_idioma (publicacion_id, idioma_id, created_at)
        VALUES (:publication_id, :language_id, :created_at)
    """), {'publication_id': publication_id, 'language_id': content['idioma_id'], 'created_at': now})
    for index, url in enumerate(photos):
        cargar_imagen_s(session, request, f'{slug}-{index}.jpg', url, publication_id,
                        'black', content['title'], 'image/png' if origen == 'B2B' else None, owner, index)
    return publication_id


def business_slug(owner, root):
    return 'business-' + hashlib.sha256(f'{owner}:{root}'.encode()).hexdigest()


def find_business_publication(session, owner, slug):
    return session.execute(select(Publicacion.id).join(PublicacionIdempotencia).where(
        Publicacion.user_id == owner, PublicacionIdempotencia.origen == 'B2B',
        PublicacionIdempotencia.clave_idempotencia == slug,
    )).scalar_one_or_none()


def publication_result(publication_id):
    url = site_url(publication_id)
    verify_site(url)
    return {'publication_id': publication_id, 'microsite_id': publication_id, 'url': url}


def lookup(raw):
    try:
        body = json.loads(raw)
        if not isinstance(body, dict) or set(body) - {'content'} != {'owner_id', 'business_id'}:
            raise ValueError
        owner, root = body['owner_id'], body['business_id']
        if type(owner) is not int or owner < 1 or str(UUID(root)) != root:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return jsonify(error='invalid_business_publication'), 400
    try:
        with get_db_session() as session:
            active = session.execute(select(Usuario.id).where(
                Usuario.id == owner, Usuario.activo.is_(True))).scalar_one_or_none()
            if active is None:
                raise PreparationError('business_owner_unavailable', 403)
            publication_id = find_business_publication(session, owner, business_slug(owner, root))
            if publication_id is None and 'content' in body:
                if normalized_schema(session):
                    normalized_content_context(session, body['content'])
                else:
                    content_context(body['content'], owner, session=session)
        if publication_id is None:
            return jsonify(found=False)
        return jsonify(publication_result(publication_id))
    except PreparationError as error:
        return jsonify(error=str(error)), error.status


def persist_business(owner, root, content, photos):
    slug = business_slug(owner, root)
    with get_db_session() as session:
        # The owner lock serializes lookup and creation, including concurrent replays.
        user = session.execute(select(Usuario.id).where(
            Usuario.id == owner, Usuario.activo.is_(True)).with_for_update()).scalar_one_or_none()
        if user is None:
            raise PreparationError('business_owner_unavailable', 403)
        publication_id = find_business_publication(session, owner, slug)

        if publication_id is None:
            if session.execute(select(Publicacion.id).where(Publicacion.titulo == content['title'])).first():
                raise PreparationError('Ya existe una publicación con ese título. Elegí un título diferente.', 409)
            if normalized_schema(session):
                prepared = normalized_content_context(session, content)
                publication_id = persist_normalized(session, owner, slug, prepared, photos)
            else:
                prepared = content_context(content, owner, session=session)
                row = {
                    'usuario': owner, 'Producto': content['title'], 'descripcion': content['description'],
                    'ambito': prepared['scope'], 'ambito_id': prepared['ambito_id'],
                    'Categoría': prepared['category'], 'categoria_id': prepared['categoria_id'],
                    'categoria_sin_catalogo': prepared.get('categoria_sin_catalogo', False),
                    'codigoPostal': prepared['postal_code'], 'codigo_postal_id': prepared['codigo_postal_id'],
                    'idioma': prepared['language'], 'fecha': datetime.now(timezone.utc).replace(tzinfo=None),
                    'estado': 'ACTIVO', 'botonCompra': False, 'pagoOnline': False, 'afiliado_link': '',
                    'imagen': photos[0], 'imagen2': photos[1], 'imagen3': photos[2],
                }
                publication_id, = completar_publicaciones([row], session=session, micrositio_slug=slug)

    return publication_result(publication_id)


def publish(raw):
    try:
        body = json.loads(raw)
        if set(body) != {'owner_id', 'business_id', 'content', 'photos'}:
            raise ValueError
        owner, root, content, photos = (body[key] for key in ('owner_id', 'business_id', 'content', 'photos'))
        if (type(owner) is not int or owner < 1 or str(UUID(root)) != root or not isinstance(content, dict)
                or not isinstance(photos, list) or len(photos) != 3):
            raise ValueError
        for key, limit in (('title', 120), ('description', 1000)):
            if not isinstance(content.get(key), str) or not 1 <= len(content[key].strip()) <= limit:
                raise ValueError
        if any(not isinstance(url, str) or not re.fullmatch(
                r'https://storage\.googleapis\.com/bucket_202404/business/' + str(owner)
                + r'/[0-9a-f-]{36}-[0-9a-f]{64}\.png', url) for url in photos) or len(set(photos)) != 3:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        return jsonify(error='invalid_business_publication'), 400
    try:
        return jsonify(persist_business(owner, root, content, photos))
    except PreparationError as error:
        return jsonify(error=str(error)), error.status
