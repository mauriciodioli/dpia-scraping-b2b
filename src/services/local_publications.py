"""Read active publications for all postal records of a selected city."""
import random
import time

from sqlalchemy import and_, func, or_, select
from model.publicaciones.categoriaPublicacion import CategoriaPublicacion
from model.codigoPostal import CodigoPostal, GeoPais
from model.publicaciones.publicaciones import Publicacion
from model.publicaciones.publicacionCodigoPostal import PublicacionCodigoPostal
from services.locations import postal_ids_for_city
from utils.db_session import get_db_session


def listing_query(session, category_id=None, category_ids=None):
    """Consulta sobre la sesión del gestor que recibe: hay que ejecutarla dentro del mismo bloque."""
    query = session.query(
        Publicacion.id, Publicacion.titulo, Publicacion.descripcion,
        Publicacion.imagen, Publicacion.precio, Publicacion.moneda,
    ).filter(func.lower(func.trim(Publicacion.estado)) == 'activo')
    if category_id is None and category_ids is None:
        return query
    ids = category_ids if category_id is None else [category_id]
    if category_id is not None and category_ids is not None and category_id not in category_ids:
        ids = []
    return query.filter(select(CategoriaPublicacion.id).where(
        CategoriaPublicacion.publicacion_id == Publicacion.id,
        CategoriaPublicacion.categoria_id.in_(ids),
    ).exists())


def _postal_scope(country, city, scope):
    def associated(ids):
        return select(PublicacionCodigoPostal.id).where(
            PublicacionCodigoPostal.publicacion_id == Publicacion.id,
            PublicacionCodigoPostal.codigoPostal_id.in_(ids),
        ).exists()

    if scope == 'local':
        return associated(postal_ids_for_city(country, city))
    # Compare countries by the postal FK, never by the printable postal code.
    name = func.lower(func.trim(GeoPais.nombre))
    postals = select(CodigoPostal.id).join(GeoPais, GeoPais.id == CodigoPostal.pais_id).where(name != '')
    country_key = country.strip().lower()
    domestic = associated(postals.where(name == country_key))
    if scope == 'pais':
        return domestic
    return and_(associated(postals.where(name != country_key)), ~domestic)


def publications_for_city(*args, **kwargs):
    with get_db_session() as session:
        return _publications_for_city(session, *args, **kwargs)


def _publications_for_city(session, country, city, offset=0, category_id=None, terms=None, category_ids=None, rotate=False, promoted_only=False, viewer_id=None, scope='local'):
    query = listing_query(session, category_id, category_ids).filter(_postal_scope(country, city, scope))
    if promoted_only:
        from services.publication_promotions import active_publication_ids
        query = query.filter(Publicacion.id.in_(active_publication_ids(viewer_id)))
        if viewer_id is not None:
            query = query.filter(Publicacion.user_id != viewer_id)
    if terms:
        query = query.filter(or_(*(or_(Publicacion.titulo.ilike('%'+term+'%'), Publicacion.texto.ilike('%'+term+'%'), Publicacion.descripcion.ilike('%'+term+'%')) for term in terms)))
    ordered = query.order_by(Publicacion.fecha_creacion.desc(), Publicacion.id.desc())
    if rotate:
        # Rotate over the entire matching catalogue, not only the newest page.
        bucket = int(time.time()) // (48 * 60 * 60)
        total = query.count()
        start = bucket % total if total else 0
        rows = ordered.offset(start).limit(min(total, 24)).all()
        if len(rows) < min(total, 24):
            rows += ordered.limit(min(total, 24) - len(rows)).all()
        random.Random(bucket).shuffle(rows)
    else:
        rows = ordered.offset(offset).limit(25).all()
    return [dict(id=row.id, titulo=row.titulo, descripcion=row.descripcion,
                 imagen=row.imagen, precio=row.precio, moneda=row.moneda,
                 ciudad=city) for row in rows[:24]], (total > 24 if rotate else len(rows) > 24)
