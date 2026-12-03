"""Publish an approved business using the existing publication persistence."""
import hashlib
import json
import re
from uuid import UUID

import requests
from flask import current_app, jsonify
from sqlalchemy import select

from model.codigoPostal import CodigoPostal
from model.image import Image
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.publicaciones.publicaciones import Publicacion
from model.usuario import Usuario
from services.locations import postal_ids_for_city
from services.dpia_client import DPIAClient
from services.query_preparation import PreparationError, prepare_context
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


def content_context(content, owner):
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
    client = DPIAClient(current_app.config.get('SCRAPEADOR_SERVICE_KEY', ''), timeout=(3, 10))
    filters = {'idioma': 'in' if language == 'en' else language, 'codigo_postal_id': rows[0].id}
    scopes = [item for item in client.catalog('ambitos', filters)['ambitos']
              if item['nombre'].strip().casefold() == scope.casefold()]
    if len(scopes) != 1:
        raise PreparationError('business_publication_context_missing', 409)
    scope_id = scopes[0]['ambito_id']
    categories = [item for item in client.catalog('categorias', {**filters, 'ambito_id': scope_id})['categorias']
                  if scope_id in item['ambito_ids'] and item['nombre'].strip().casefold() == category.casefold()]
    if len(categories) != 1:
        raise PreparationError('business_publication_context_missing', 409)
    return prepare_context(dict(pais=country, ciudad=city, codigo_postal_id=rows[0].id, idioma=language,
        ambito_id=scope_id, categoria_id=categories[0]['categoria_id'], user_message=content['title'],
        mode='explorar', situation='start'), owner)


def persist_business(owner, root, content, photos):
    slug = 'business-' + hashlib.sha256(f'{owner}:{root}'.encode()).hexdigest()
    publication_id = None
    prepared = None
    while publication_id is None:
        with db.engine.begin() as conn:
            user = conn.execute(select(Usuario.__table__).where(
                Usuario.id == owner, Usuario.activo.is_(True)).with_for_update()).mappings().first()
            if user is None:
                raise PreparationError('business_owner_unavailable', 403)
            publication_id = conn.execute(select(Publicacion.id).where(
                Publicacion.user_id == owner, Publicacion.texto == slug)).scalar_one_or_none()
            if publication_id is None:
                publication_id = conn.execute(select(Publicacion.id).join(Public_imagen_video,
                    Public_imagen_video.publicacion_id == Publicacion.id).join(Image,
                    Image.id == Public_imagen_video.imagen_id).where(Publicacion.user_id == owner,
                    Image.user_id == owner, Image.title == f'{slug}-0.jpg')).scalar_one_or_none()

            if publication_id is None and prepared is not None:
                publication_id = persist_prepared_publication(conn, user=user, slug=slug,
                    title=content['title'], description=content['description'], ids=prepared['ids'],
                    context=prepared['context'], scope=prepared['context']['ambito'], photos=photos,
                    price=None, currency=None, purchase_enabled=False)
        if publication_id is None:
            prepared = content_context(content, owner)
    url = site_url(publication_id)
    verify_site(url)
    return {'publication_id': publication_id, 'microsite_id': publication_id, 'url': url}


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
