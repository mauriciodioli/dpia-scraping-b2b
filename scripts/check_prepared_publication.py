"""Isolated checks for the shared publication transaction without a scraper."""
from datetime import datetime
from unittest.mock import patch

import pytest
from flask import Flask
from sqlalchemy import select

from controllers.publicaciones import completar_publicaciones
from model.codigoPostal import CodigoPostal, GeoPais, GeoCiudad, GeoCiudadCodigoPostal
from model.idioma import Idioma
from model.publicaciones.publicaciones import PublicacionIdioma
from model.publicaciones.ambitoCategoriaRelation import AmbitoCategoriaRelation
from model.image import Image
from model.publicaciones.ambito_usuario import Ambito_usuario
from model.publicaciones.ambitoCategoria import AmbitoCategoria
from model.publicaciones.ambitos import Ambitos
from model.publicaciones.categoriaPublicacion import CategoriaPublicacion
from model.publicaciones.publicacionCodigoPostal import PublicacionCodigoPostal
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.publicaciones.publicaciones import Publicacion
from model.usuario import Usuario
from services import business_publication
from utils.db import db
from utils.db_session import get_db_session

PHOTOS = [f'https://example.test/{name}.png' for name in ('first', 'second', 'third')]


@pytest.fixture
def prepared():
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite://'
    db.init_app(app)
    with app.app_context():
        db.create_all()
        with get_db_session() as session:
            user = Usuario('owner@example.test')
            user.id = 42
            postal = CodigoPostal(codigoPostal='44100', pais_id=1)
            session.add_all([GeoPais(id=1, iso2='MX', nombre='México'),
                             GeoCiudad(id=1, pais_id=1, nombre='Guadalajara'),
                             GeoCiudadCodigoPostal(ciudad_id=1, pais_id=1, codigo_postal_id=5),
                             Idioma(id=1, codigo='es', nombre='Español'), AmbitoCategoriaRelation(4, 3, 'ACTIVO')])
            postal.id = 5
            scope = Ambitos('Alimentos', '', idioma='es', valor='alimentos')
            scope.id = 4
            category = AmbitoCategoria('Comidas', '', 'blue', idioma='es', valor='comidas')
            category.id = 3
            scope.ambito_general_id = category.categoria_general_id = 1
            session.add_all((user, postal, scope, category))
        yield {
            'usuario': 42, 'Producto': 'Empanadas', 'descripcion': 'Empanadas hechas a pedido.',
            'ambito': 'alimentos', 'ambito_id': 4, 'Categoría': 'Comidas', 'categoria_id': 3,
            'codigoPostal': '44100', 'codigo_postal_id': 5, 'idioma': 'es',
            'fecha': datetime(2026, 12, 1), 'estado': 'ACTIVO', 'botonCompra': True,
            'pagoOnline': False, 'afiliado_link': '', 'imagen': PHOTOS[0], 'imagen2': PHOTOS[1], 'imagen3': PHOTOS[2],
            'precio': 24.5, 'moneda': 'MXN',
        }


def test_persists_prepared_data_and_existing_gallery_relations(prepared):
    with get_db_session() as session:
        publication_id, = completar_publicaciones(
            [prepared], session=session, producto_preparado_slug='pwa-test',
        )
    with get_db_session() as session:
        row = session.get(Publicacion, publication_id)
        assert row.user_id == 42
        assert session.query(PublicacionIdioma).filter_by(publicacion_id=row.id, idioma_id=1).one()
        assert session.query(PublicacionCodigoPostal).filter_by(publicacion_id=row.id, codigoPostal_id=5).one()
        assert (row.precio, row.moneda, row.botonCompra) == (24.5, 'MXN', True)
        assert row.imagen == PHOTOS[0]
        for model in (PublicacionIdioma, CategoriaPublicacion, PublicacionCodigoPostal):
            assert session.execute(select(model.publicacion_id)).scalar_one() == publication_id
        images = session.execute(select(Image.filepath).join(
            Public_imagen_video, Public_imagen_video.imagen_id == Image.id
        ).where(Public_imagen_video.publicacion_id == publication_id,
                Public_imagen_video.media_type == 'imagen', Image.user_id == 42).order_by(Image.id)).scalars().all()
        assert images == PHOTOS


def test_caller_can_roll_back_publication_and_relations_together(prepared):
    with pytest.raises(RuntimeError, match='abort'):
        with get_db_session() as session:
            completar_publicaciones([prepared], session=session, producto_preparado_slug='pwa-test')
            raise RuntimeError('abort')
    with get_db_session() as session:
        for model in (Publicacion, Image, Ambito_usuario, CategoriaPublicacion,
                      PublicacionCodigoPostal, Public_imagen_video):
            assert session.query(model).count() == 0


def test_business_publication_reuses_existing_microsite_without_new_gallery(prepared):
    content = {'title': prepared['Producto'], 'description': prepared['descripcion']}
    location = {'codigo_postal_id': 5, 'postal_code': '44100', 'ambito_id': 4, 'scope': 'alimentos',
                'categoria_id': 3, 'category': 'Comidas', 'language': 'es'}
    content.update(location)
    with patch.object(business_publication, 'normalized_content_context', wraps=business_publication.normalized_content_context) as resolve, \
         patch.object(business_publication, 'verify_site') as verify:
        root = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
        first = business_publication.persist_business(42, root, content, PHOTOS)
        second = business_publication.persist_business(42, root, content, PHOTOS)
    assert first == second
    assert first['url'] == f"https://dpia.site/publicacion/{first['publication_id']}"
    assert first['microsite_id'] == first['publication_id']
    resolve.assert_called_once()
    assert verify.call_count == 2
    with get_db_session() as session:
        assert session.query(Publicacion).count() == 1
        assert session.query(Public_imagen_video).count() == len(PHOTOS)
