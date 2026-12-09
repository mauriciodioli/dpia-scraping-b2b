"""Publish an approved business using the existing publication persistence."""
import hashlib
import json
import re
from uuid import UUID

import requests
from flask import jsonify
from sqlalchemy import select

from model.codigoPostal import CodigoPostal
from model.image import Image
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.publicaciones.publicaciones import Publicacion
from model.usuario import Usuario
from services.locations import postal_ids_for_city
from services.query_preparation import PreparationError
from services.query_publication import persist_prepared_publication
from utils.db import db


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


def publication_catalog(postal_id, language, scope_id=None):
    if (type(postal_id) is not int or not 0 < postal_id <= 2147483647
            or not isinstance(language, str) or not re.fullmatch(r'[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})?', language)
            or (scope_id is not None and (type(scope_id) is not int or not 0 < scope_id <= 2147483647))):
        raise PreparationError('invalid_business_publication')
    postal = db.session.get(CodigoPostal, postal_id)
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


def confirm_publication(payload, owner):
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
    if not Usuario.query.filter_by(id=owner, activo=True).first():
        raise PreparationError('business_owner_unavailable', 403)
    postal = db.session.get(CodigoPostal, payload['codigo_postal_id'])
    if not postal or not postal.pais or not postal.ciudad:
        raise PreparationError('invalid_business_publication')
    scope = next((item for item in publication_catalog(postal.id, language)
                  if item['id'] == payload['ambito_id']), None)
    if not scope:
        raise PreparationError('invalid_business_publication')
    category = next((item for item in publication_catalog(postal.id, language, scope['id'])
                     if item['id'] == payload['categoria_id']), None)
    if not category:
        raise PreparationError('invalid_business_publication')
    return {**payload, 'title': payload['title'].strip(), 'description': payload['description'].strip(),
            'country': postal.pais, 'city': postal.ciudad, 'postal_code': postal.codigoPostal,
            'scope': scope['nombre'], 'category': category['nombre']}


def content_context(content, owner):
    if 'codigo_postal_id' in content:
        return verified_content_context(content, owner)

    fields = ('country', 'city', 'postal_code', 'language', 'scope', 'category')
    if not all(isinstance(content.get(key), str) and content[key].strip() for key in fields):
        raise PreparationError('business_publication_context_missing', 409)
    country, city, postal, language, scope, category = (content[key].strip() for key in fields)
    language = {'español': 'es', 'english': 'en', 'italiano': 'it', 'polski': 'pl'}.get(language.casefold(), language)
    if language not in ('es', 'en', 'it', 'pl'):
        raise PreparationError('business_publication_context_missing', 409)
    rows = CodigoPostal.query.filter(CodigoPostal.id.in_(postal_ids_for_city(country, city)),
                                    CodigoPostal.codigoPostal == postal).all()
    if len(rows) != 1:
        raise PreparationError('business_publication_context_missing', 409)
    postal_id = rows[0].id
    scopes = [item for item in publication_catalog(postal_id, language)
              if item['nombre'].strip().casefold() == scope.casefold()]
    if len(scopes) != 1:
        raise PreparationError('business_publication_context_missing', 409)
    scope_id = scopes[0]['id']
    categories = [item for item in publication_catalog(postal_id, language, scope_id)
                  if item['nombre'].strip().casefold() == category.casefold()]
    if len(categories) != 1:
        raise PreparationError('business_publication_context_missing', 409)
    return verified_content_context({**content, 'language': language, 'codigo_postal_id': postal_id,
        'ambito_id': scope_id, 'categoria_id': categories[0]['id']}, owner)


def verified_content_context(content, owner):
    ids = {key: content.get(key) for key in ('codigo_postal_id', 'ambito_id', 'categoria_id')}
    verified = confirm_publication({**ids, **{key: content.get(key)
        for key in ('language', 'title', 'description')}}, owner)
    return {'ids': ids, 'context': {'pais': verified['country'], 'ciudad': verified['city'],
        'codigoPostal': verified['postal_code'], 'idioma': verified['language'],
        'ambito': verified['scope'], 'categoria': verified['category']}}


def business_slug(owner, root):
    return 'business-' + hashlib.sha256(f'{owner}:{root}'.encode()).hexdigest()


def find_business_publication(conn, owner, slug):
    publication_id = conn.execute(select(Publicacion.id).where(
        Publicacion.user_id == owner, Publicacion.texto == slug)).scalar_one_or_none()
    if publication_id is None:
        publication_id = conn.execute(select(Publicacion.id).join(Public_imagen_video,
            Public_imagen_video.publicacion_id == Publicacion.id).join(Image,
            Image.id == Public_imagen_video.imagen_id).where(Publicacion.user_id == owner,
            Image.user_id == owner, Image.title == f'{slug}-0.jpg').distinct()).scalar_one_or_none()
    return publication_id


def publication_result(publication_id):
    url = site_url(publication_id)
    verify_site(url)
    return {'publication_id': publication_id, 'microsite_id': publication_id, 'url': url}


def lookup(raw):
    try:
        body = json.loads(raw)
        if set(body) != {'owner_id', 'business_id'}:
            raise ValueError
        owner, root = body['owner_id'], body['business_id']
        if type(owner) is not int or owner < 1 or str(UUID(root)) != root:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return jsonify(error='invalid_business_publication'), 400
    try:
        with db.engine.connect() as conn:
            active = conn.execute(select(Usuario.id).where(
                Usuario.id == owner, Usuario.activo.is_(True))).scalar_one_or_none()
            if active is None:
                raise PreparationError('business_owner_unavailable', 403)
            publication_id = find_business_publication(conn, owner, business_slug(owner, root))
        if publication_id is None:
            return jsonify(found=False)
        return jsonify(publication_result(publication_id))
    except PreparationError as error:
        return jsonify(error=str(error)), error.status


def persist_business(owner, root, content, photos):
    slug = business_slug(owner, root)
    publication_id = None
    prepared = None
    while publication_id is None:
        with db.engine.begin() as conn:
            user = conn.execute(select(Usuario.__table__).where(
                Usuario.id == owner, Usuario.activo.is_(True)).with_for_update()).mappings().first()
            if user is None:
                raise PreparationError('business_owner_unavailable', 403)
            publication_id = find_business_publication(conn, owner, slug)

            if publication_id is None and prepared is not None:
                publication_id = persist_prepared_publication(conn, user=user, slug=slug,
                    title=content['title'], description=content['description'], ids=prepared['ids'],
                    context=prepared['context'], scope=prepared['context']['ambito'], photos=photos,
                    price=None, currency=None, purchase_enabled=False)
        if publication_id is None:
            prepared = content_context(content, owner)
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
