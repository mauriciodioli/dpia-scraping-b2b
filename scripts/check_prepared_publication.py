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
