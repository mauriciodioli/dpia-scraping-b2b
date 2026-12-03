"""Isolated checks for publication persistence without a scraping operation."""
import pytest
from sqlalchemy import create_engine, func, select

from model.image import Image
from model.publicaciones.ambito_usuario import Ambito_usuario
from model.publicaciones.categoriaPublicacion import CategoriaPublicacion
from model.publicaciones.publicacionCodigoPostal import PublicacionCodigoPostal
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.publicaciones.publicaciones import Publicacion
from services.query_preparation import PreparationError
from services.query_publication import persist_prepared_publication


@pytest.fixture
def prepared():
    engine = create_engine('sqlite://')
    tables = [model.__table__ for model in (Publicacion, Image, Ambito_usuario, CategoriaPublicacion,
                                            PublicacionCodigoPostal, Public_imagen_video)]
    Publicacion.metadata.create_all(engine, tables=tables)
    data = {
        'user': {'id': 42, 'correo_electronico': 'owner@example.test'},
        'slug': 'commercial-test',
        'title': 'Empanadas',
        'description': 'Empanadas hechas a pedido.',
        'scope': 'alimentos',
        'context': {'codigoPostal': '44100', 'idioma': 'es'},
        'ids': {'categoria_id': 3, 'ambito_id': 4, 'codigo_postal_id': 5},
        'photos': ['/media/test-1.jpg', '/media/test-2.jpg'],
        'price': None,
        'currency': None,
        'purchase_enabled': False,
    }
    yield engine, data
    engine.dispose()


def test_persists_prepared_data_and_existing_gallery_relations(prepared):
    engine, data = prepared
    with engine.begin() as conn:
        publication_id = persist_prepared_publication(conn, **data)
    with engine.connect() as conn:
        row = conn.execute(select(Publicacion.__table__)).mappings().one()
        assert (row['id'], row['user_id'], row['idioma'], row['codigoPostal']) == (publication_id, 42, 'es', '44100')
        assert row['precio'] is None and row['moneda'] is None
        assert row['botonCompra'] is False
        assert row['imagen'] == data['photos'][0]
        for model in (Ambito_usuario, CategoriaPublicacion, PublicacionCodigoPostal):
            assert conn.execute(select(model.publicacion_id)).scalar_one() == publication_id
        images = conn.execute(select(Image.filepath).join(
            Public_imagen_video, Public_imagen_video.imagen_id == Image.id
        ).where(Public_imagen_video.publicacion_id == publication_id,
                Public_imagen_video.media_type == 'imagen', Image.user_id == 42).order_by(Image.id)).scalars().all()
        assert images == data['photos']
    with pytest.raises(PreparationError):
        with engine.begin() as conn:
            persist_prepared_publication(conn, **data)
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(Publicacion)).scalar_one() == 1


def test_caller_can_roll_back_publication_and_relations_together(prepared):
    engine, data = prepared
    with engine.connect() as conn:
        transaction = conn.begin()
        persist_prepared_publication(conn, **data)
        transaction.rollback()
    with engine.connect() as conn:
        for model in (Publicacion, Image, Ambito_usuario, CategoriaPublicacion,
                      PublicacionCodigoPostal, Public_imagen_video):
            assert conn.execute(select(func.count()).select_from(model)).scalar_one() == 0


def test_business_publication_reuses_existing_microsite_without_new_gallery(prepared):
    from unittest.mock import patch
    from sqlalchemy import text
    from services import business_publication as business

    engine, data = prepared
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE usuarios (id INTEGER PRIMARY KEY, activo BOOLEAN, correo_electronico TEXT)'))
        conn.execute(text("INSERT INTO usuarios VALUES (42, 1, 'owner@example.test')"))
    # Select just the required fields in this isolated legacy-table fixture.
    from sqlalchemy import MetaData, Table
    users = Table('usuarios', MetaData(), autoload_with=engine)
    from types import SimpleNamespace
    owner = SimpleNamespace(__table__=users, id=users.c.id, activo=users.c.activo)
    content = {'title': data['title'], 'description': data['description']}
    location = {'ids': data['ids'], 'context': {**data['context'], 'ambito': data['scope']}}
    with patch.object(business, 'db', SimpleNamespace(engine=engine)), patch.object(business, 'Usuario', owner), \
         patch.object(business, 'content_context', return_value=location) as resolve, \
         patch.object(business, 'verify_site') as verify:
        root = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
        first = business.persist_business(42, root, content, data['photos'])
        second = business.persist_business(42, root, content, data['photos'])
        assert first == second
        assert first['url'] == 'https://dpia.site/publicacion/' + str(first['publication_id'])
        assert first['microsite_id'] == first['publication_id']
        resolve.assert_called_once()
        assert verify.call_count == 2
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(Publicacion)).scalar_one() == 1
        assert conn.execute(select(func.count()).select_from(Public_imagen_video)).scalar_one() == len(data['photos'])
