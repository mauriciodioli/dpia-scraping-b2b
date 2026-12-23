import hashlib
import hmac
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError

from controllers import publicaciones
from model.categoriaCodigoPostal import CategoriaCodigoPostal
from model.codigoPostal import CodigoPostal, GeoPais, GeoCiudad, GeoCiudadCodigoPostal
from model.idioma import Idioma
from model.publicaciones.publicaciones import PublicacionIdioma
from model.image import Image
from model.publicaciones.ambito_general import AmbitoGeneral
from model.publicaciones.ambito_usuario import Ambito_usuario
from model.publicaciones.ambitoCategoria import AmbitoCategoria
from model.publicaciones.ambitoCategoriaRelation import AmbitoCategoriaRelation
from model.publicaciones.ambitos import Ambitos
from model.publicaciones.categoria_general import CategoriaGeneral, CategoriaTraduccion
from model.publicaciones.categoriaPublicacion import CategoriaPublicacion
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.publicaciones.publicacionCodigoPostal import PublicacionCodigoPostal
from model.publicaciones.publicacion_idempotencia import PublicacionIdempotencia
from model.publicaciones.publicaciones import Publicacion
from model.usuario import Usuario
from model.usuarioPublicacionUbicacion import UsuarioPublicacionUbicacion
from model.usuarioRegion import UsuarioRegion
from model.usuarioUbicacion import UsuarioUbicacion
from services import business_publication, query_publication
from services.agents_commercial import PATH, execute
from services.query_images import normalize_products
from services.publication_deletion import delete_owned_publication
from services.query_preparation import PreparationError
from services.query_publication import publish_product
from services.scraping_quota import MySQLScrapingQuota, cupos, operaciones
from utils.db import db
from utils.db_session import get_db_session

SECRET = 'test-hmac-key'
RELATIONS = (PublicacionIdioma, CategoriaCodigoPostal, CategoriaPublicacion,
             Public_imagen_video, PublicacionCodigoPostal, UsuarioPublicacionUbicacion)
MODELS = (*RELATIONS, Ambito_usuario, AmbitoCategoriaRelation, GeoPais, GeoCiudad, GeoCiudadCodigoPostal, Idioma, Usuario, UsuarioRegion, UsuarioUbicacion, Ambitos, AmbitoCategoria,
          AmbitoGeneral, CategoriaGeneral, CategoriaTraduccion, CodigoPostal, Publicacion, PublicacionIdempotencia, Image)
TABLES = [model.__table__ for model in MODELS]


@pytest.fixture
def app(monkeypatch, tmp_path):
    mysql_url = os.getenv('B2B_TEST_MYSQL_URL')
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=mysql_url or f'sqlite:///{tmp_path / "publications.db"}',
                      PWA_ACTIVATION_SECRET=SECRET)
    db.init_app(app)
    app.add_url_rule(PATH, view_func=execute, methods=['POST'])

    def catalog(postal_id, language, scope_id=None, *, session=None, postal=None):
        assert postal_id == 12
        if scope_id is None:
            return [{'id': 7, 'nombre': 'Servicios'}]
        assert scope_id == 7
        return [{'id': 11, 'nombre': 'Reparación'}, {'id': 19, 'nombre': 'Jardinería'}]

    monkeypatch.setattr(business_publication, 'publication_catalog', catalog)
    monkeypatch.setattr(business_publication, 'verify_site', lambda url: None)
    with app.app_context():
        if inspect(db.engine).get_table_names():
            pytest.fail('Use an empty database dedicated to these tests')
        db.metadata.create_all(db.engine, tables=TABLES)
        with get_db_session() as session:
            user = Usuario('owner@example.com')
            user.id = 1
            scope = Ambitos('Servicios', '', idioma='es', valor='servicios')
            scope.id = 7
            category = AmbitoCategoria('Reparación', '', 'blue', idioma='es', valor='reparación')
            category.id = 11
            scope.ambito_general_id = category.categoria_general_id = 1
            scope.idioma_id = category.idioma_id = 1
            session.add_all([Idioma(id=1, codigo='es', nombre='Español'),
                             AmbitoGeneral(id=1, slug='servicios'), CategoriaGeneral(id=1, slug='reparacion'),
                             GeoPais(id=1, nombre='Italia', iso2='IT')])
            session.flush()
            session.add_all([user, scope, category, GeoCiudad(id=1, pais_id=1, nombre='Roma'),
                             CodigoPostal(id=12, codigoPostal='00100', pais_id=1),
                             CodigoPostal(id=13, codigoPostal='00101', pais_id=1)])
            session.flush()
            session.add_all([GeoCiudadCodigoPostal(ciudad_id=1, codigo_postal_id=i, pais_id=1)
                             for i in (12, 13)])
            session.add(AmbitoCategoriaRelation(7, 11, 'ACTIVO'))
    yield app
    with app.app_context():
        db.metadata.drop_all(db.engine, tables=TABLES)


def payload():
    return {
        'owner_id': 1, 'business_id': str(uuid4()),
        'content': {'title': 'Árbol y jardín', 'description': 'Cuidado en Roma.',
                    'language': 'es', 'codigo_postal_id': 12, 'ambito_id': 7, 'categoria_id': 11},
        'photos': [f'https://storage.googleapis.com/bucket_202404/business/1/{uuid4()}-{"a" * 64}.png'
                   for _ in range(3)],
    }


def send(app, body, *, signed=True, operation='business-publication'):
    raw = json.dumps(body).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(SECRET.encode(), stamp.encode() + b'\n' + PATH.encode() + b'\n' + raw,
                         hashlib.sha256).hexdigest()
    return app.test_client().post(
        PATH, data=raw, content_type=f'application/vnd.dpia.{operation}+json',
        headers={'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': signature if signed else 'invalid'},
    )


def named_category(body, category):
    content = body['content']
    for key in ('codigo_postal_id', 'ambito_id', 'categoria_id'):
        del content[key]
    content.update(country='Italia', city='Roma', postal_code='00100', scope='Servicios', category=category)


def legacy_row(**changes):
    return {
        'Producto': 'Árbol de Roma', 'Categoría': '  REPARACIÓN  ', 'País': 'Italia',
        'pais_scrapeado': 'Roma', 'Motivo de tendencia': 'Motivo original',
        'descripcion': 'Descripción de entrada', 'precio_amazon': 'EUR 24.50',
        'precio_ebay': '', 'precio_aliexpress': '', 'precio_venta_sugerido': 'EUR 24.50',
        'margen_estimado': '', 'fecha': datetime(2026, 12, 1, 10),
        'motivo_tendencia_extendido': '', 'codigoPostal': '00100', 'usuario': '1',
        'estado': 'ACTIVO', 'botonCompra': 'TRUE', 'pagoOnline': 'TRUE', 'idioma': 'es',
        'ambito': ' SERVICIOS ', 'afiliado_link': 'https://example.com/affiliate',
        'imagen': 'https://example.com/main.jpg', 'imagen3': 'https://example.com/third.jpg',
        **changes,
    }


def seed_profile(app):
    with app.app_context(), get_db_session() as session:
        region = UsuarioRegion(1, 'es', '00100', 'Italia', 'Lazio', 'Roma', 'Roma')
        region.ciudad_id, region.codigo_postal_id = 1, 12
        session.add(region)
        session.flush()
        location = UsuarioUbicacion(1, region.id, '00100', 41.9, 12.5)
        session.add(location)
        session.flush()
        return region.id, location.id


def test_legacy_batch_preserves_fields_taxonomy_postals_and_media(app):
    region_id, location_id = seed_profile(app)
    with app.app_context(), get_db_session() as session:
        category = session.get(AmbitoCategoria, 11)
        category.nombre = 'Reparación visible'
        misleading_name = AmbitoCategoria('Reparación', '', 'blue', idioma='es', valor='otro', categoria_general_id=1)
        misleading_name.id = 9
        session.add(misleading_name)
    first = legacy_row(categoria_id=9, ambito_id=999)
    second = legacy_row(Categoría='Jardinería', codigoPostal='00101')
    third = legacy_row(Producto='Otro título', Categoría=' jardinería ', codigoPostal='00101')
    with app.app_context():
        first_id, second_id, third_id = publicaciones.completar_publicaciones([first, second, third])
        with get_db_session() as session:
            publication = session.get(Publicacion, first_id)
            assert publication.titulo == 'árbol-de-roma'
            assert publication.texto == 'EUR 24.50 DPI Motivo original Árbol de Roma'
            assert publication.descripcion == first['Motivo de tendencia']
            assert (publication.precio, publication.moneda) == (24.5, 'EUR')
            assert publication.user_id == 1
            assert session.query(CategoriaPublicacion).filter_by(publicacion_id=publication.id, categoria_id=11).one()
            assert session.query(PublicacionIdioma).filter_by(publicacion_id=first_id, idioma_id=1).one()
            assert publication.correo_electronico == 'owner@example.com'
            assert publication.estado == 'ACTIVO' and publication.fecha_creacion == first['fecha']
            assert publication.botonCompra and publication.pagoOnline
            assert publication.afiliado_link == first['afiliado_link'] and publication.imagen == first['imagen']
            assert publication.color_texto == publication.color_titulo == 'black'

            created = session.query(AmbitoCategoria).filter_by(valor='jardinería', idioma='es').one()
            general = session.get(CategoriaGeneral, created.categoria_general_id)
            translation = session.query(CategoriaTraduccion).filter_by(categoria_id=general.id).one()
            assert (created.nombre, general.slug, translation.valor, translation.idioma) == (
                'Jardinería', 'jardineria', 'Jardinería', 'es')
            assert session.query(AmbitoCategoria).count() == 3
            assert session.get(Publicacion, second_id).titulo == 'árbol-de-roma-2'
            assert {link.publicacion_id for link in session.query(CategoriaPublicacion).filter_by(
                categoria_id=created.id)} == {second_id, third_id}
            postal = session.query(CodigoPostal).filter_by(codigoPostal='00101').one()
            assert business_publication.publication_postal(session, postal.id).ciudad == 'Roma' and postal.pais_id == 1
            for publication_id, category_id, postal_id, postal_code in (
                (first_id, 11, 12, '00100'), (second_id, created.id, postal.id, '00101'),
                (third_id, created.id, postal.id, '00101'),
            ):
                assert session.query(AmbitoCategoriaRelation).filter_by(ambito_id=7, ambitoCategoria_id=category_id).count() == 1
                assert session.query(CategoriaCodigoPostal).filter_by(categoria_id=category_id, codigo_postal_id=postal_id).count() == 1
                assert session.query(CategoriaPublicacion).filter_by(publicacion_id=publication_id, categoria_id=category_id).count() == 1
                assert session.query(PublicacionCodigoPostal).filter_by(publicacion_id=publication_id, codigoPostal_id=postal_id).count() == 1
                assert session.query(Ambito_usuario).count() == 0
                assert session.query(UsuarioPublicacionUbicacion).filter_by(
                    id_publicacion=publication_id, user_id=1, id_region=region_id,
                    id_ubicacion=location_id, codigoPostal=postal_code,
                ).count() == int(postal_id == 12)
                media = session.query(Image.filepath, Image.mimetype).join(
                    Public_imagen_video, Public_imagen_video.imagen_id == Image.id,
                ).filter(Public_imagen_video.publicacion_id == publication_id).order_by(Public_imagen_video.id).all()
                assert media == [(first['imagen'], 'image/jpeg'), (first['imagen3'], 'image/jpeg')]


def test_legacy_invalid_second_owner_rolls_back_first_publication(app):
    seed_profile(app)
    with app.app_context():
        with pytest.raises(ValueError, match='Usuario no disponible'):
            publicaciones.completar_publicaciones([
                legacy_row(Categoría='Jardinería'),
                legacy_row(Producto='Otra publicación', usuario='999'),
            ])
        with get_db_session() as session:
            assert session.query(AmbitoCategoria).count() == 1
            for model in (*RELATIONS, Publicacion, PublicacionIdempotencia, Image, CategoriaTraduccion):
                assert session.query(model).count() == 0


def test_legacy_database_only_contract(app):
    with app.app_context():
        assert publicaciones.completar_publicaciones([]) == []
        with pytest.raises(ValueError, match='sin Sheets'):
            publicaciones.completar_publicaciones([], solo_base_datos=False)


def test_existing_category_all_relations_images_and_single_session(app, monkeypatch):
    with app.app_context(), get_db_session() as session:
        region = UsuarioRegion(1, 'es', '00100', 'Italia', 'Lazio', 'Roma', 'Roma')
        region.ciudad_id, region.codigo_postal_id = 1, 12
        session.add(region)
        session.flush()
        location = UsuarioUbicacion(1, region.id, '00100', 41.9, 12.5)
        session.add(location)
        session.flush()
        region_id, location_id = region.id, location.id

    with app.app_context():
        engine = db.engine
    transactions = []
    observed = []

    def begin(connection):
        transactions.append(connection)

    original = business_publication.persist_normalized

    def complete(session, *args, **kwargs):
        observed.append(session())
        return original(session, *args, **kwargs)

    monkeypatch.setattr(business_publication, 'persist_normalized', complete)
    body = payload()
    event.listen(engine, 'begin', begin)
    try:
        response = send(app, body)
    finally:
        event.remove(engine, 'begin', begin)
    assert response.status_code == 200
    assert len(transactions) == len(observed) == 1
    publication_id = response.json['publication_id']
    assert response.json == {'publication_id': publication_id, 'microsite_id': publication_id,
                             'url': f'https://dpia.site/publicacion/{publication_id}'}
    assert send(app, body).json == response.json

    with app.app_context(), get_db_session() as session:
        publication = session.get(Publicacion, publication_id)
        assert (publication.titulo, publication.descripcion, publication.imagen) == (
            body['content']['title'], body['content']['description'], body['photos'][0])
        assert publication.user_id == 1
        assert session.query(PublicacionIdioma).filter_by(publicacion_id=publication_id, idioma_id=1).one()
        key = publication.idempotencias[0]
        assert publication.texto == ''
        assert key.origen == 'B2B'
        assert key.clave_idempotencia == 'business-' + hashlib.sha256(f"1:{body['business_id']}".encode()).hexdigest()
        assert key.fecha_creacion is not None
        assert publication.precio is publication.moneda is None
        assert not publication.botonCompra and not publication.pagoOnline
        assert session.query(AmbitoCategoria).count() == 1
        assert session.query(Publicacion).count() == 1
        assert session.query(AmbitoCategoriaRelation).filter_by(ambito_id=7, ambitoCategoria_id=11).count() == 1
        assert session.query(CategoriaCodigoPostal).filter_by(categoria_id=11, codigo_postal_id=12).count() == 1
        assert session.query(CategoriaPublicacion).filter_by(publicacion_id=publication_id, categoria_id=11).count() == 1
        assert session.query(PublicacionCodigoPostal).filter_by(
            publicacion_id=publication_id, codigoPostal_id=12).count() == 1
        assert session.query(Ambito_usuario).count() == 0
        assert session.query(UsuarioPublicacionUbicacion).filter_by(
            id_publicacion=publication_id, user_id=1, codigoPostal='00100',
            id_region=region_id, id_ubicacion=location_id).count() == 1
        media = session.query(Image.filepath, Image.mimetype).join(
            Public_imagen_video, Public_imagen_video.imagen_id == Image.id,
        ).filter(Public_imagen_video.publicacion_id == publication_id).order_by(Public_imagen_video.id).all()
        assert media == [(url, 'image/png') for url in body['photos']]


def test_recovers_migrated_key_and_preserves_existing_text_and_files(app):
    body = payload()
    original = send(app, body)
    assert original.status_code == 200
    with app.app_context(), get_db_session() as session:
        publication = session.get(Publicacion, original.json['publication_id'])
        slug = business_publication.business_slug(1, body['business_id'])
        publication.texto = slug  # Matches the state of records previously migrated in MySQL.
        session.add(Usuario('another@example.com'))
    assert send(app, body).json == original.json
    lookup = {'business_id': body['business_id'], 'owner_id': 2}
    assert send(app, lookup, operation='business-publication-lookup').json == {'found': False}
    with app.app_context(), get_db_session() as session:
        publication = session.get(Publicacion, original.json['publication_id'])
        assert publication.texto == slug
        assert business_publication.find_business_publication(session, 2, slug) is None
        publication.texto = 'Contenido legítimo de la publicación'
    assert send(app, body).json == original.json
    with app.app_context(), get_db_session() as session:
        assert session.get(Publicacion, original.json['publication_id']).texto == 'Contenido legítimo de la publicación'
        assert {row.title for row in session.query(Image)} == {f'{slug}-{i}.jpg' for i in range(3)}
    body['business_id'] = str(uuid4())
    assert send(app, body).status_code == 409


@pytest.mark.parametrize('catalogued', [True, False])
def test_missing_category_cannot_bypass_normalized_catalog(app, catalogued):
    body = payload()
    if catalogued:
        body['content'].update(categoria_id=19, language='es-Latn')
    else:
        named_category(body, 'Jardinería')
    assert send(app, body).status_code == 409
    with app.app_context(), get_db_session() as session:
        assert session.query(Publicacion).count() == 0
        assert session.query(AmbitoCategoria).count() == 1
        assert session.query(UsuarioPublicacionUbicacion).count() == 0


def test_preserves_security_checks(app):
    body = payload()
    assert send(app, body, signed=False).status_code == 401
    body['content']['categoria_id'] = 9999
    assert send(app, body).status_code == 409
    named_category(body, 'Reparación ajena')
    with app.app_context(), get_db_session() as session:
        session.add(AmbitoCategoria('Reparación ajena', '', 'blue', idioma='es', valor='reparación ajena', categoria_general_id=1))
    assert send(app, body).status_code == 409
    body['photos'][0] = body['photos'][0].replace('/business/1/', '/business/2/')
    assert send(app, body).status_code == 400


def test_rolls_back_category_publication_relations_and_images(app, monkeypatch):
    body = payload()
    register = publicaciones.registrar_media_s

    def reject_second_image(session, publication_id, image_id, *args):
        register(session, publication_id, image_id, *args)
        if session.query(Image).count() == 2:
            # Force an actual flush failure after writing the first image and all other relations.
            session.execute(Image.__table__.update().where(Image.id == image_id).values(title=None))

    monkeypatch.setattr(publicaciones, 'registrar_media_s', reject_second_image)
    with pytest.raises(IntegrityError):
        send(app, body)
    with app.app_context(), get_db_session() as session:
        assert session.query(AmbitoCategoria).count() == 1
        for model in (*RELATIONS, Publicacion, PublicacionIdempotencia, Image, CategoriaTraduccion):
            assert session.query(model).count() == 0
    monkeypatch.setattr(publicaciones, 'registrar_media_s', register)
    assert send(app, body).status_code == 200


def test_concurrent_replays_create_one_microsite(app, monkeypatch):
    with app.app_context():
        engine = db.engine
    first_in_creation, second_lock_attempt = Event(), Event()
    complete = business_publication.persist_normalized
    calls = []

    def wait_for_second_request(data, *args, **kwargs):
        calls.append(data)
        first_in_creation.set()
        assert second_lock_attempt.wait(timeout=10)
        return complete(data, *args, **kwargs)

    def lock_attempt(conn, cursor, statement, params, context, executemany):
        if first_in_creation.is_set() and (
            statement == 'BEGIN IMMEDIATE' or ('FOR UPDATE' in statement and 'usuarios' in statement)
        ):
            second_lock_attempt.set()

    monkeypatch.setattr(business_publication, 'persist_normalized', wait_for_second_request)
    body = payload()
    def sqlite_transaction(connection):
        connection.exec_driver_sql('BEGIN IMMEDIATE')

    if engine.dialect.name == 'sqlite':
        event.listen(engine, 'begin', sqlite_transaction)
    event.listen(engine, 'before_cursor_execute', lock_attempt)
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(send, app, body)
            assert first_in_creation.wait(timeout=10)
            second = executor.submit(send, app, body)
            first_response, second_response = first.result(timeout=15), second.result(timeout=15)
    finally:
        event.remove(engine, 'before_cursor_execute', lock_attempt)
        if engine.dialect.name == 'sqlite':
            event.remove(engine, 'begin', sqlite_transaction)
    assert first_response.status_code == second_response.status_code == 200
    assert first_response.json == second_response.json == send(app, body).json
    assert len(calls) == 1
    with app.app_context(), get_db_session() as session:
        assert session.query(Publicacion).count() == 1
        assert session.query(AmbitoCategoria).count() == 1
        assert session.query(Image).count() == 3
        assert session.query(PublicacionIdempotencia).count() == 1


def test_existing_product_publication_and_replay(app, monkeypatch):
    operation = str(uuid4())
    photos = [f'https://example.com/product-{index}.png' for index in range(6)]
    data = [{'items': [{'titulo': 'Producto original', 'precio': 24.5}]}]
    outcome = {'data': data, 'products': normalize_products(data, 'amazon'),
               'image_stages': {'0': {'status': 'complete', 'images': photos}}}
    prepared = {'ids': {'codigo_postal_id': 12, 'ambito_id': 7, 'categoria_id': 11},
                'context': {'codigoPostal': '00100', 'idioma': 'es', 'ambito': 'servicios'}}
    with app.app_context():
        if db.engine.dialect.name == 'sqlite':
            monkeypatch.setattr(MySQLScrapingQuota, '_engine', lambda self: db.engine)
            monkeypatch.setattr(MySQLScrapingQuota, '_lock', lambda self, session, user: 6)
        cupos.metadata.create_all(db.engine)
        try:
            with get_db_session() as session:
                session.execute(operaciones.insert().values(
                    operacion_id=operation, usuario_id=1, origen='amazon', estado='consumed',
                    contexto_json=json.dumps(prepared), resultado_json=json.dumps(outcome),
                ))
            body = {'product_index': 0, 'titulo': 'Producto', 'descripcion': 'Descripción',
                    'moneda': 'EUR', 'imagenes': photos}
            with get_db_session() as session:
                session.query(AmbitoCategoriaRelation).filter_by(ambito_id=7, ambitoCategoria_id=11).delete()
            with pytest.raises(PreparationError) as stale:
                publish_product(MySQLScrapingQuota(), operation, 1, body)
            assert stale.value.status == 409
            with get_db_session() as session:
                session.add(AmbitoCategoriaRelation(7, 11, 'ACTIVO'))

            original = query_publication.persist_normalized
            sessions = []
            transactions = []

            def complete(session, *args, **kwargs):
                sessions.append(session())
                return original(session, *args, **kwargs)

            def begin(connection):
                transactions.append(connection)

            def reject_replay_marker(conn, cursor, statement, params, context, executemany):
                if statement.startswith('UPDATE pwa_scraping_operaciones'):
                    raise RuntimeError('No se pudo guardar la confirmación')

            monkeypatch.setattr(query_publication, 'persist_normalized', complete)
            engine = db.engine
            event.listen(engine, 'before_cursor_execute', reject_replay_marker)
            try:
                with pytest.raises(RuntimeError, match='No se pudo guardar la confirmación'):
                    publish_product(MySQLScrapingQuota(), operation, 1, body)
            finally:
                event.remove(engine, 'before_cursor_execute', reject_replay_marker)
            with get_db_session() as session:
                assert session.query(AmbitoCategoriaRelation).count() == 1
                for model in (Publicacion, PublicacionIdempotencia, Image, *(item for item in RELATIONS if item is not AmbitoCategoriaRelation)):
                    assert session.query(model).count() == 0
                assert session.execute(operaciones.select()).mappings().one()['resultado_json'] == json.dumps(outcome)

            event.listen(engine, 'begin', begin)
            try:
                result = publish_product(MySQLScrapingQuota(), operation, 1, body)
            finally:
                event.remove(engine, 'begin', begin)
            assert len(sessions) == 2 and len(transactions) == 1
            assert publish_product(MySQLScrapingQuota(), operation, 1, body) == result
            with pytest.raises(PreparationError) as different:
                publish_product(MySQLScrapingQuota(), operation, 1, {**body, 'titulo': 'Otro producto'})
            assert different.value.status == 409
            with get_db_session() as session:
                publication = session.get(Publicacion, result['publicacion_id'])
                assert (publication.precio, publication.moneda, publication.botonCompra) == (24.5, 'EUR', True)
                assert (publication.titulo, publication.descripcion) == ('Producto', 'Descripción')
                assert publication.user_id == 1
                assert session.query(CategoriaPublicacion).filter_by(publicacion_id=publication.id, categoria_id=11).one()
                assert session.query(PublicacionIdioma).filter_by(publicacion_id=publication.id, idioma_id=1).one()
                assert session.query(PublicacionCodigoPostal).filter_by(publicacion_id=publication.id, codigoPostal_id=12).one()
                slug = 'pwa-' + hashlib.sha256(f'1:{operation}:0'.encode()).hexdigest()
                assert publication.texto == ''
                assert publication.idempotencias[0].clave_idempotencia == slug
                assert publication.idempotencias[0].origen == 'PWA'
                assert not publication.pagoOnline and publication.imagen == photos[0]
                images = session.query(Image.filepath, Image.title).join(
                    Public_imagen_video, Public_imagen_video.imagen_id == Image.id,
                ).filter(Public_imagen_video.publicacion_id == publication.id).order_by(Public_imagen_video.id).all()
                assert images == [(photo, f'{slug}-{index}.jpg') for index, photo in enumerate(photos)]
                assert session.query(Publicacion).count() == 1
                for model in RELATIONS:
                    if model not in (Public_imagen_video, UsuarioPublicacionUbicacion):
                        assert session.query(model).count() == 1
                publication.texto = slug
                session.execute(operaciones.update().where(operaciones.c.operacion_id == operation)
                                .values(resultado_json=json.dumps(outcome)))
            assert publish_product(MySQLScrapingQuota(), operation, 1, body) == result
            with get_db_session() as session:
                publication = session.get(Publicacion, result['publicacion_id'])
                assert publication.texto == slug
                delete_owned_publication(publication.id, 1, session=session)
            with pytest.raises(PreparationError) as deleted:
                publish_product(MySQLScrapingQuota(), operation, 1, body)
            assert deleted.value.status == 409
        finally:
            cupos.metadata.drop_all(db.engine)


def test_normalized_publication_preflight_persists_relations_and_reuses_result(app):
    body = payload()
    body['content'].update(country='Italia', city='Roma', postal_code='00100',
                           scope='servicios', category='reparacion')
    lookup = {key: body[key] for key in ('owner_id', 'business_id', 'content')}
    operation = 'business-publication-lookup'

    assert send(app, lookup, operation=operation, signed=False).status_code == 401
    stale = {**lookup, 'content': {**lookup['content'], 'city': 'Milano'}}
    assert send(app, stale, operation=operation).json == {'error': 'business_publication_context_missing'}
    assert send(app, lookup, operation=operation).json == {'found': False}

    first = send(app, body)
    assert first.status_code == 200
    assert send(app, lookup, operation=operation).json == first.json
    assert send(app, body).json == first.json
    publication_id = first.json['publication_id']
    with app.app_context(), get_db_session() as session:
        assert session.query(Publicacion.id).count() == 1
        assert session.query(Ambito_usuario).count() == 0
        assert session.query(CategoriaPublicacion).filter_by(publicacion_id=publication_id, categoria_id=11).count() == 1
        assert session.query(PublicacionCodigoPostal).filter_by(publicacion_id=publication_id, codigoPostal_id=12).count() == 1
        assert session.execute(text('SELECT idioma_id FROM publicacion_idioma')).scalar_one() == 1
        assert session.query(Public_imagen_video).filter_by(publicacion_id=publication_id).count() == 3


def test_normalized_pwa_publication_reuses_existing_persistence(app, monkeypatch):
    operation = str(uuid4())
    photo = 'https://example.com/product.png'
    data = [{'items': [{'titulo': 'Producto original', 'precio': 24.5}]}]
    outcome = {'data': data, 'products': normalize_products(data, 'amazon'),
               'image_stages': {'0': {'status': 'complete', 'images': [photo]}}}
    prepared = {'ids': {'codigo_postal_id': 12, 'ambito_id': 7, 'categoria_id': 11},
                'context': {'codigoPostal': '00100', 'idioma': 'es', 'ambito': 'servicios'}}
    with app.app_context():
        monkeypatch.setattr(MySQLScrapingQuota, '_engine', lambda self: db.engine)
        monkeypatch.setattr(MySQLScrapingQuota, '_lock', lambda self, session, user: 6)
        operaciones.create(db.engine)
        try:
            with get_db_session() as session:
                session.execute(operaciones.insert().values(
                    operacion_id=operation, usuario_id=1, origen='amazon', estado='consumed',
                    contexto_json=json.dumps(prepared), resultado_json=json.dumps(outcome),
                ))
            body = {'product_index': 0, 'titulo': 'Producto normalizado', 'descripcion': 'Descripción',
                    'moneda': 'EUR', 'imagenes': [photo]}
            first = publish_product(MySQLScrapingQuota(), operation, 1, body)
            assert publish_product(MySQLScrapingQuota(), operation, 1, body) == first
            with get_db_session() as session:
                key = session.query(PublicacionIdempotencia).one()
                assert key.publicacion_id == first['publicacion_id']
                assert key.origen == 'PWA'
                saved = session.execute(text('SELECT texto, precio, moneda, botonCompra FROM publicacion')).one()
                assert tuple(saved) == ('', 24.5, 'EUR', 1)
                assert session.execute(text('SELECT idioma_id FROM publicacion_idioma')).scalar_one() == 1
        finally:
            operaciones.drop(db.engine)


def test_delete_publication_cascades_idempotency_key(app):
    response = send(app, payload())
    publication_id = response.json['publication_id']
    with app.app_context():
        if db.engine.dialect.name == 'sqlite':
            with get_db_session() as session:
                session.execute(text('PRAGMA foreign_keys=ON'))
        assert delete_owned_publication(publication_id, 1)['eliminado']
        with get_db_session() as session:
            assert session.query(PublicacionIdempotencia).count() == 0
            assert session.query(Image).count() == 3


def test_same_user_can_publish_twice_in_one_scope_without_reassigning_it(app):
    with app.app_context(), get_db_session() as session:
        session.add(Ambito_usuario(7, user_id=1, publicacion_id=None, estado='ACTIVO'))
    first, second = payload(), payload()
    second['content']['title'] = 'Otro jardín'
    ids = [send(app, body).json['publication_id'] for body in (first, second)]
    assert len(set(ids)) == 2
    with app.app_context(), get_db_session() as session:
        assert session.query(Ambito_usuario).one().publicacion_id is None
        for pid in ids:
            metadata = publicaciones._publication_metadata(session, session.get(Publicacion, pid))
            assert (metadata['ambito'], metadata['categoria']) == ('servicios', 'reparación')
