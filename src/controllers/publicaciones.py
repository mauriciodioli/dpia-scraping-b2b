from flask import Blueprint, render_template, request, current_app, redirect, url_for, flash, jsonify
from utils.db_session import get_db_session
from sqlalchemy import func, or_, select, text
from model.idioma import Idioma
from services.locations import city_key, postal_ids_for_city
from model.usuario import Usuario
from sqlalchemy.exc import SQLAlchemyError
from model.publicaciones.publicacion_idempotencia import PublicacionIdempotencia
from model.publicaciones.publicaciones import Publicacion, PublicacionIdioma
from model.publicaciones.estado_publi_usu import Estado_publi_usu
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.usuarioRegion import UsuarioRegion
from model.usuarioUbicacion import UsuarioUbicacion
from model.usuarioPublicacionUbicacion import UsuarioPublicacionUbicacion
from model.publicaciones.ambitoCategoria import AmbitoCategoria
from model.publicaciones.categoriaPublicacion import CategoriaPublicacion
from model.publicaciones.publicacionCodigoPostal import PublicacionCodigoPostal
from model.publicaciones.ambitos import Ambitos
from model.publicaciones.ambitoCategoriaRelation import AmbitoCategoriaRelation
from model.categoriaCodigoPostal import CategoriaCodigoPostal
from model.publicaciones.categoria_general import CategoriaGeneral, CategoriaTraduccion, normalizar_slug
from services.query_preparation import PreparationError
from model.image import Image
from model.video import Video
from model.codigoPostal import CodigoPostal
from sqlalchemy import and_
import os
import random
import re
from datetime import datetime
from werkzeug.utils import secure_filename

publicaciones = Blueprint('publicaciones', __name__)
SHEET_ID_DETECTOR_TENDENCIA = os.environ.get('SHEET_ID_DETECTOR_TENDENCIA')


def _language_id(session, code):
    language_id = session.execute(select(Idioma.id).where(
        Idioma.codigo == ("en" if code == "in" else code))).scalar_one_or_none()
    if language_id is None:
        raise PreparationError('Idioma no disponible.', 409)
    return language_id


def _taxonomy(session, model, language):
    query = session.query(model.id, model.nombre, model.valor, model.idioma)
    language_id = _language_id(session, language)
    fk = model.idioma_id
    return query.filter(or_(fk == language_id, and_(fk.is_(None), model.idioma == language)))


def _verified_postal_id(session, row):
    country = row.get('pais') or row.get('País')
    city = row.get('ciudad')
    postal_id = row.get('codigo_postal_id')
    query = session.query(CodigoPostal.id).filter(CodigoPostal.codigoPostal == row['codigoPostal'],
                                                   CodigoPostal.pais_id.isnot(None))
    if postal_id is not None:
        query = query.filter(CodigoPostal.id == postal_id)
    if country and city:
        query = query.filter(CodigoPostal.id.in_(postal_ids_for_city(country, city, session=session)))
    elif country:
        query = query.filter(CodigoPostal.id.in_(text("""
            SELECT cp.id FROM codigo_postal cp JOIN geo_pais p ON p.id=cp.pais_id
            WHERE LOWER(TRIM(p.nombre))=:country
        """).bindparams(country=country.strip().lower())))
    elif postal_id is None or city:
        raise PreparationError('Ubicación incompleta.', 409)
    matches = query.limit(2).all()
    if len(matches) != 1:
        raise PreparationError('Código postal no disponible o ambiguo.', 409)
    return matches[0].id


# Completar la publicación con datos del sheet y base de datos
def completar_publicaciones(data, *, solo_base_datos=True, session=None, micrositio_slug=None,
                            producto_preparado_slug=None):
    if not solo_base_datos:
        raise ValueError("La PWA admite únicamente publicaciones en base de datos, sin Sheets.")
    if micrositio_slug is not None and producto_preparado_slug is not None:
        raise ValueError("Indicá una sola clave de publicación.")
    if session is None:
        with get_db_session() as session:
            return completar_publicaciones(
                data, session=session, micrositio_slug=micrositio_slug,
                producto_preparado_slug=producto_preparado_slug,
            )

    clave_publicacion = micrositio_slug if micrositio_slug is not None else producto_preparado_slug
    publicaciones_ids = []
    for row in data:
        producto = row["Producto"]
        categoria = row["Categoría"]
        codigo_postal = row["codigoPostal"]
        user_id = int(row["usuario"])
        idioma = row["idioma"]
        ambito = row["ambito"]
        imagenes_urls = [row.get(key) for key in ("imagen", "imagen2", "imagen3", "imagen4", "imagen5", "imagen6")]
        imagenes_urls = [url for url in imagenes_urls if url and url.strip()]

        if clave_publicacion is not None:
            titulo = producto
            texto = row.get("texto") or ""
            descripcion = row["descripcion"]
            precio = row["precio"] if producto_preparado_slug is not None else None
            moneda = row["moneda"] if producto_preparado_slug is not None else None
            ambito_class = _taxonomy(session, Ambitos, idioma).filter(Ambitos.id == row["ambito_id"]).one_or_none()
            codigo_postal_id = row["codigo_postal_id"]
        else:
            slug_base = generar_slug(producto)
            titulo = slug_base
            contador = 1
            while session.query(Publicacion.id).filter_by(titulo=titulo).first():
                contador += 1
                titulo = f"{slug_base}-{contador}"
            descripcion = row["Motivo de tendencia"]
            precio_formateado, moneda = normalizar_precio(row["precio_venta_sugerido"])
            texto = f"{moneda+' '+precio_formateado} DPI {descripcion} {producto}"
            precio = float(precio_formateado)
            ambito_class = machear_ambito_s(session, ambito, idioma)
            codigo_postal_id = None

        if ambito_class is None:
            if micrositio_slug:
                raise PreparationError("invalid_business_publication")
            raise ValueError("Ámbito no disponible.")
        codigo_postal_id = _verified_postal_id(session, row)
        categoria_id = machear_ambitoCategoria_s(
            session, categoria, idioma, ambito_class.id,
            categoria_id=row.get("categoria_id") if clave_publicacion is not None else None,
            exigir_relacion=row.get("categoria_sin_catalogo", False) if micrositio_slug is not None else False,
            buscar_por_nombre=micrositio_slug is not None,
        )
        if not categoria_id:
            raise PreparationError('Categoría no disponible.', 409)
        registrar_relacion_categoria_ambito_s(session, categoria_id, ambito_class.id)

        usuario_id = machear_usuario_s(session, user_id)
        usuario = session.get(Usuario, usuario_id) if usuario_id else None
        if not usuario or not usuario.activo:
            raise ValueError("Usuario no disponible.")

        values = dict(
            user_id=usuario_id,
            titulo=titulo,
            texto=texto,
            correo_electronico=usuario.correo_electronico,
            descripcion=descripcion,
            color_texto="black",
            color_titulo="black",
            fecha_creacion=row["fecha"],
            estado=row["estado"],
            botonCompra=str(row["botonCompra"]).strip().upper() == "TRUE",
            imagen=imagenes_urls[0] if imagenes_urls else None,
            afiliado_link=row["afiliado_link"],
            pagoOnline=str(row["pagoOnline"]).strip().upper() == "TRUE",
            precio=precio,
            moneda=moneda,
        )
        publicacion = Publicacion(**values)
        session.add(publicacion)
        session.flush()
        publicacion_id = publicacion.id
        session.add(PublicacionIdioma(publicacion_id=publicacion_id, idioma_id=_language_id(session, idioma)))
        publicaciones_ids.append(publicacion_id)
        if clave_publicacion is not None:
            session.add(PublicacionIdempotencia(
                publicacion_id=publicacion_id, origen='B2B' if micrositio_slug is not None else 'PWA',
                clave_idempotencia=clave_publicacion,
            ))
        registrar_publicacion_ubicacion_s(
            session, publicacion_id, codigo_postal, user_id,
            postal_id=codigo_postal_id, city=row.get('ciudad'),
        )
        registrar_categoria_publicacion_s(session, categoria_id, publicacion_id)
        if codigo_postal_id:
            registrar_codigo_postal_s(session, publicacion_id, codigo_postal_id)
            machear_categoria_codigoPostal_s(session, categoria_id, codigo_postal_id)

        for index, url in enumerate(imagenes_urls):
            filename = (f"{clave_publicacion}-{index}.jpg" if clave_publicacion
                        else secure_filename(f"{titulo}_{index}.jpg"))
            mimetype = "image/png" if micrositio_slug else "image/jpeg"
            if producto_preparado_slug is not None:
                mimetype = None
            cargar_imagen_s(session, request, filename, url, publicacion_id,
                            "black", producto, mimetype, user_id, index)

    return publicaciones_ids




        
        

    
    
    
    
    
 
 
    

    
    

    
    












    
    
    
    


def allowed_file(filename):
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'mp4', 'avi', 'mov'}
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def es_formato_imagen(filepath):
    # Extensiones de archivo de imagen comunes
    extensiones_imagen = ['.jpg', '.jpeg', '.png', '.gif', '.bmp']

    # Verificar si la extensión del archivo está en la lista de extensiones de imagen
    return any(filepath.lower().endswith(ext) for ext in extensiones_imagen)



def cargar_id_publicacion_id_imagen_video(id_publicacion,nueva_imagen_id,nuevo_video_id,media_type,size=0):
    nuevo_ids= Public_imagen_video(
        publicacion_id=id_publicacion,
        imagen_id=nueva_imagen_id,
        video_id=nuevo_video_id,
        fecha_creacion=datetime.now(),
        media_type=media_type,
        size=float(size)
    )
    with get_db_session() as session:
        session.add(nuevo_ids)
    return True



def generar_slug(texto):
    texto = texto.lower()
    texto = re.sub(r'[^\w\s-]', '', texto)  # quita símbolos raros
    texto = re.sub(r'[\s_]+', '-', texto)   # reemplaza espacios/guiones bajos por guiones
    return texto.strip('-')






















def normalizar_precio(precio):
    if not precio:
        return "0", None  # precio, moneda

    precio_str = str(precio).strip()

    # Eliminar caracteres invisibles (espacios raros, NO-BREAK SPACE, etc.)
    precio_str = re.sub(r"[\u202f\u00a0]", "", precio_str)

    # Mapas de símbolos a códigos de moneda
    monedas_detectadas = {
        "EUR": "EUR",
        "€": "EUR",
        "USD": "USD",
        "$": "USD",
        "ARS": "ARS",
        "GBP": "GBP",
        "£": "GBP",
        "AUD": "AUD",
        "CAD": "CAD",
        "BRL": "BRL",
        "MXN": "MXN",
        "COP": "COP",
    }

    moneda = "USD"  # por defecto
    for clave, codigo in monedas_detectadas.items():
        if clave in precio_str:
            moneda = codigo
            break

    # Extraer valor numérico
    match = re.search(r"[\d]+[.,]?\d*", precio_str)
    if match:
        try:
            valor_float = float(match.group(0).replace(",", "."))
            valor_formateado = (
                f"{int(valor_float)}" if valor_float.is_integer() else f"{valor_float:.2f}"
            )
            return valor_formateado, moneda
        except ValueError:
            pass

    return "0", None


























# --------- machear_* ----------
def machear_ambito_s(session, ambito_input, idioma='es'):
    if not ambito_input: return None
    ambito_normalizado = ambito_input.strip().lower()
    return (
        _taxonomy(session, Ambitos, idioma)
        .filter(func.lower(Ambitos.valor)==ambito_normalizado)
        .first()
    )

def machear_ambitoCategoria_s(session, categoria, idioma='es', ambito_id=None, *,
                             categoria_id=None, exigir_relacion=False, buscar_por_nombre=False):
    ambito_categoria = _taxonomy(session, AmbitoCategoria, idioma).filter_by(
        id=categoria_id).one_or_none() if categoria_id else None
    if categoria_id and not ambito_categoria:
        raise PreparationError('Categoría no disponible para este idioma.', 409)
    if ambito_categoria is None:
        if not categoria:
            return None
        categoria_normalizada = categoria.strip().lower()
        criterio = AmbitoCategoria.valor == categoria_normalizada
        if buscar_por_nombre:
            criterio = or_(func.lower(AmbitoCategoria.valor) == categoria_normalizada,
                           func.lower(AmbitoCategoria.nombre) == categoria_normalizada)
        with session.no_autoflush:
            ambito_categoria = _taxonomy(session, AmbitoCategoria, idioma).filter(
                criterio,
            ).first()
    if ambito_categoria:
        if exigir_relacion and not session.query(AmbitoCategoriaRelation).filter(
            AmbitoCategoriaRelation.ambito_id == ambito_id,
            AmbitoCategoriaRelation.ambitoCategoria_id == ambito_categoria.id,
            func.lower(AmbitoCategoriaRelation.estado) == "activo",
        ).first():
            raise PreparationError("business_publication_context_missing", 409)
        return ambito_categoria.id

    # The translation table accepts five characters. Keep the full locale on the publication and category.
    idioma_traduccion = idioma
    if buscar_por_nombre and len(idioma) > 5:
        idioma_traduccion = re.split(r"[-_]", idioma, maxsplit=1)[0]
    categoria_general_id = get_or_create_categoria_s(session, categoria, idioma_traduccion)
    color_aleatorio = random.choice(["red", "green", "blue", "orange", "purple", "yellow", "cyan", "teal", "brown"])
    nueva = AmbitoCategoria(
        nombre=categoria.strip().capitalize(),
        descripcion=f"Categoría generada automáticamente para '{categoria}'",
        idioma=idioma, valor=categoria_normalizada, estado="ACTIVO",
        color=color_aleatorio, categoria_general_id=categoria_general_id,
    )
    return _insert_category(session, nueva)


def _insert_category(session, category):
    category.idioma_id = _language_id(session, category.idioma)
    session.add(category)
    session.flush()
    return category.id


def machear_usuario_s(session, user_id):
    try:
        u = session.query(Usuario).filter(Usuario.id==int(user_id)).first()
        return u.id if u else None
    except ValueError:
        print(f"❌ user_id inválido: '{user_id}'"); return None

def machear_ubicacion_s(session, user_id, codigoPostal):
    if not codigoPostal: return None
    try:
        matches = session.query(UsuarioUbicacion).filter_by(
            user_id=int(user_id), codigoPostal=codigoPostal).limit(2).all()
        return matches[0] if len(matches) == 1 else None
    except Exception as e:
        print(f"❌ Error al machear ubicación: {e}")
        return None

def machear_codigo_postal_id_s(session, codigo_postal_texto, ciudad, pais, existe=False):
    return _verified_postal_id(session, {'codigoPostal': codigo_postal_texto,
                                         'ciudad': ciudad, 'pais': pais})


def registrar_publicacion_ubicacion_s(session, publicacion_id, codigo_postal, user_id, *, postal_id=None, city=None):
    if session.query(UsuarioPublicacionUbicacion.id).filter_by(id_publicacion=publicacion_id).first():
        return True
    # A postal association does not imply a saved profile location.
    if postal_id is None:
        return False
    matches = session.query(UsuarioRegion.id, UsuarioUbicacion.id).join(
        UsuarioUbicacion, and_(UsuarioUbicacion.id_region == UsuarioRegion.id,
                               UsuarioUbicacion.user_id == UsuarioRegion.user_id)
    ).filter(UsuarioRegion.user_id == user_id, UsuarioUbicacion.codigoPostal == codigo_postal)
    cities = session.execute(text('''
        SELECT c.id, c.nombre FROM geo_ciudad_codigo_postal loc
        JOIN geo_ciudad c ON c.id=loc.ciudad_id AND c.pais_id=loc.pais_id
        JOIN codigo_postal cp ON cp.id=loc.codigo_postal_id AND cp.pais_id=loc.pais_id
        WHERE cp.id=:postal AND cp.codigoPostal=:code
    '''), {'postal': postal_id, 'code': codigo_postal}).all()
    city_ids = {c.id for c in cities if not city or city_key(c.nombre) == city_key(city)}
    if len(city_ids) != 1:
        return False
    matches = matches.filter(UsuarioRegion.codigo_postal_id == postal_id,
                             UsuarioRegion.ciudad_id.in_(city_ids))
    pairs = matches.limit(2).all()
    if len(pairs) != 1:
        return False
    region_id, location_id = pairs[0]
    session.add(UsuarioPublicacionUbicacion(
        user_id=user_id, id_region=region_id, id_publicacion=publicacion_id,
        id_ubicacion=location_id, codigoPostal=codigo_postal))
    return True


def registrar_categoria_publicacion_s(session, categoria_id, publicacion_id):
    session.add(CategoriaPublicacion(categoria_id=categoria_id, publicacion_id=publicacion_id, estado='activo'))
    return True

def registrar_media_s(session, publicacion_id, imagen_id, video_id, tipo='imagen', size=0):
    session.add(Public_imagen_video(
        publicacion_id=publicacion_id,
        imagen_id=imagen_id,
        video_id=video_id,
        fecha_creacion=datetime.now(),
        media_type=tipo,
        size=float(size)
    ))

def registrar_relacion_categoria_ambito_s(session, categoria_id, ambito_id):
    existe = session.query(AmbitoCategoriaRelation).filter_by(
        ambito_id=ambito_id, ambitoCategoria_id=categoria_id
    ).first()
    if not existe:
        session.add(AmbitoCategoriaRelation(
            ambito_id=ambito_id, ambitoCategoria_id=categoria_id, estado="ACTIVO"
        ))

def registrar_codigo_postal_s(session, publicacion_id, codigo_postal_id):
    existe = session.query(PublicacionCodigoPostal).filter_by(
        publicacion_id=publicacion_id, codigoPostal_id=codigo_postal_id
    ).first()
    if not existe:
        session.add(PublicacionCodigoPostal(
            publicacion_id=publicacion_id, codigoPostal_id=codigo_postal_id, estado="ACTIVO"
        ))

# --------- imágenes ----------
def cargar_imagen_s(session, request, filename, url, id_publicacion, color_texto, titulo, mimetype, userid, index, size=0):
    existente = session.query(Image).filter_by(title=filename).first()
    if existente:
        registrar_media_s(session, id_publicacion, existente.id, 0, 'imagen', size)
        return filename

    nueva = Image(
        user_id=userid, title=filename, description=titulo, colorDescription=color_texto,
        filepath=url, randomNumber=random.randint(1, 1_000_000), size=float(size), mimetype=mimetype
    )
    session.add(nueva)
    session.flush()
    registrar_media_s(session, id_publicacion, nueva.id, 0, 'imagen', size)
    return filename


# --------- categorías generales / traducciones ----------
def get_or_create_categoria_s(session, valor_original, idioma):
    slug = normalizar_slug(valor_original)
    categoria = session.query(CategoriaGeneral).filter_by(slug=slug).first()
    if not categoria:
        categoria = CategoriaGeneral(slug=slug, descripcion=valor_original.strip())
        session.add(categoria)
        session.flush()

    traduccion = session.query(CategoriaTraduccion).filter_by(categoria_id=categoria.id, idioma=idioma).first()
    if not traduccion:
        session.add(CategoriaTraduccion(categoria_id=categoria.id, idioma=idioma, valor=valor_original.strip()))
    # commit NO acá; lo hace quien llamó
    return categoria.id


def machear_categoria_codigoPostal_s(session, categoria_id, codigo_postal_id):
    """
    Crea (si no existe) la relación categoría–código postal.
    No hace commit: lo maneja quien llama (get_db_session()).
    """
    if not categoria_id or not codigo_postal_id:
        return False
    try:
        cat_id = int(categoria_id)
        cp_id  = int(codigo_postal_id)
    except (TypeError, ValueError):
        print("❌ IDs inválidos en machear_categoria_codigoPostal_s")
        return False

    rel = (
        session.query(CategoriaCodigoPostal)
        .filter_by(categoria_id=cat_id, codigo_postal_id=cp_id)
        .first()
    )
    if not rel:
        session.add(CategoriaCodigoPostal(categoria_id=cat_id, codigo_postal_id=cp_id))
    return True


# PWA endpoints. Legacy helpers above are retained, without Sheets dependencies.
from flask import session as flask_session
from werkzeug.exceptions import HTTPException
from services.publication_deletion import delete_owned_publication


@publicaciones.after_request
def private_publications(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def authenticated_publication_user(session):
    user_id = flask_session.get('user_id')
    if type(user_id) is not int:
        return None
    user = session.get(Usuario, user_id)
    return user if user and user.activo else None


@publicaciones.get('/api/publicaciones/mias')
def my_publications():
    try:
        with get_db_session() as session:
            user = authenticated_publication_user(session)
            if user is None:
                return jsonify(success=False, error='Iniciá sesión.'), 401
            offset = request.args.get('offset', '0')
            if not offset.isdecimal() or len(offset) > 6:
                return jsonify(success=False, error='Página inválida.'), 400
            rows = session.query(
                Publicacion.id, Publicacion.titulo, Publicacion.descripcion, Publicacion.imagen,
                Publicacion.precio, Publicacion.moneda, Publicacion.estado,
            ).filter_by(user_id=user.id).order_by(
                Publicacion.fecha_creacion.desc(), Publicacion.id.desc()).offset(int(offset)).limit(25).all()
            return jsonify(success=True, has_more=len(rows)>24, publicaciones=[{
                'id': row.id, 'titulo': row.titulo, 'descripcion': row.descripcion,
                'imagen': row.imagen, 'precio': row.precio, 'moneda': row.moneda,
                'estado': row.estado, 'can_delete': True,
            } for row in rows[:24]])
    except SQLAlchemyError:
        current_app.logger.warning('Failed to load owned publications')
        return jsonify(success=False, error='No se pudieron consultar tus publicaciones.'), 503


def _publication_metadata(session, row):
    # Keep the existing single-postal contract without joining independent lists.
    params = {'pid': row.id}
    postal = session.execute(text("""
        SELECT cp.codigoPostal, p.nombre AS pais,
               CASE WHEN COUNT(DISTINCT c.id)=1 THEN MIN(c.nombre) END AS ciudad
        FROM publicacionCodigoPostal pc JOIN codigo_postal cp ON cp.id=pc.codigoPostal_id
        LEFT JOIN geo_pais p ON p.id=cp.pais_id
        LEFT JOIN geo_ciudad_codigo_postal loc ON loc.codigo_postal_id=cp.id AND loc.pais_id=p.id
        LEFT JOIN geo_ciudad c ON c.id=loc.ciudad_id AND c.pais_id=p.id
        WHERE pc.publicacion_id=:pid
        GROUP BY cp.id, cp.codigoPostal, p.nombre ORDER BY cp.id LIMIT 1
    """), params).first()
    # BOT421 derives the scope through the publication's active category links.
    taxonomy = session.query(
        AmbitoCategoria.valor, AmbitoCategoria.nombre, Ambitos.valor.label('scope_value'),
        Ambitos.nombre.label('scope_name'),
    ).select_from(CategoriaPublicacion).join(
        AmbitoCategoria, AmbitoCategoria.id == CategoriaPublicacion.categoria_id
    ).join(AmbitoCategoriaRelation, AmbitoCategoriaRelation.ambitoCategoria_id == AmbitoCategoria.id
    ).join(Ambitos, Ambitos.id == AmbitoCategoriaRelation.ambito_id).filter(
        CategoriaPublicacion.publicacion_id == row.id,
        *(func.upper(func.coalesce(model.estado, 'ACTIVO')) == 'ACTIVO'
          for model in (CategoriaPublicacion, AmbitoCategoria, AmbitoCategoriaRelation, Ambitos)),
    ).order_by(AmbitoCategoria.id, Ambitos.id).first()
    language = session.execute(text("""
        SELECT i.codigo FROM publicacion_idioma pi JOIN idiomas i ON i.id=pi.idioma_id
        WHERE pi.publicacion_id=:pid ORDER BY pi.indicado_comunicacion DESC, pi.id LIMIT 1
    """), params).scalar()
    return dict(ambito=(taxonomy.scope_value or taxonomy.scope_name) if taxonomy else None, idioma=language,
                categoria=(taxonomy.valor or taxonomy.nombre) if taxonomy else None,
                codigoPostal=postal.codigoPostal if postal else None,
                ciudad=postal.ciudad if postal else None, pais=postal.pais if postal else None)


@publicaciones.get('/api/publicaciones/<int:publication_id>')
def publication_detail(publication_id):
    try:
        with get_db_session() as session:
            fields = [Publicacion.id, Publicacion.user_id, Publicacion.estado, Publicacion.titulo,
                      Publicacion.texto, Publicacion.descripcion, Publicacion.precio, Publicacion.moneda,
                      Publicacion.imagen, Publicacion.fecha_creacion, Publicacion.afiliado_link]
            row = session.query(*fields).filter(Publicacion.id == publication_id).one_or_none()
            user=authenticated_publication_user(session)
            if not row or (str(row.estado).strip().lower()!='activo' and (not user or row.user_id!=user.id)):
                return jsonify(success=False,error='Publicación no encontrada.'),404
            photos=session.query(Image.filepath).join(Public_imagen_video,Public_imagen_video.imagen_id==Image.id).filter(
                Public_imagen_video.publicacion_id==row.id,Public_imagen_video.media_type=='imagen').order_by(Public_imagen_video.id).all()
            images=list(dict.fromkeys([url for url in [row.imagen,*[photo[0] for photo in photos]] if url]))
            metadata = _publication_metadata(session, row)
            return jsonify(success=True,publicacion={'id':row.id,'titulo':row.titulo,'texto':row.texto,'descripcion':row.descripcion,
                'precio':row.precio,'moneda':row.moneda,'imagenes':images,'imagen':row.imagen, **metadata,
                'fecha':row.fecha_creacion.isoformat() if row.fecha_creacion else None,'afiliado_link':row.afiliado_link})
    except SQLAlchemyError:
        return jsonify(success=False,error='No se pudo consultar la publicación.'),503


@publicaciones.delete('/api/publicaciones/<int:publication_id>')
def delete_publication(publication_id):
    try:
        with get_db_session() as session:
            user_id = flask_session.get('user_id')
            user = session.get(Usuario, user_id) if type(user_id) is int else None
            if not user or not user.activo:
                return jsonify(success=False, error='Iniciá sesión.'), 401
            if request.headers.get('X-DPIA-Action') != 'delete-publication':
                return jsonify(success=False, error='Solicitud de eliminación inválida.'), 400
            if not 1 <= publication_id <= 2147483647:
                return jsonify(success=False, error='Publicación no encontrada.'), 404
            return jsonify(delete_owned_publication(publication_id, user.id, session=session))
    except HTTPException as exc:
        return jsonify(success=False, error=exc.description), exc.code
    except SQLAlchemyError:
        current_app.logger.warning('Publication deletion rolled back')
        return jsonify(success=False, error='No se pudo eliminar la publicación. No se confirmaron cambios.'), 503


@publicaciones.get('/api/publicaciones/promociones')
def promotion_balance():
    try:
        with get_db_session() as session:
            user = authenticated_publication_user(session)
            if user is None:
                return jsonify(success=False, error='Iniciá sesión.'), 401
            from services.publication_promotions import summary
            return jsonify(success=True, **summary(user.id))
    except SQLAlchemyError:
        return jsonify(success=False, error='No se pudieron consultar los puntos de promoción.'), 503


@publicaciones.post('/api/publicaciones/<int:publication_id>/destacar')
def promote_publication(publication_id):
    try:
        with get_db_session() as session:
            user = authenticated_publication_user(session)
            if user is None:
                return jsonify(success=False, error='Iniciá sesión.'), 401
            if request.headers.get('X-DPIA-Action')!='promote-publication':
                return jsonify(success=False, error='Solicitud inválida.'), 400
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or set(body)!={'operacion_id'}:
                return jsonify(success=False, error='Solicitud inválida.'), 400
            from services.publication_promotions import activate
            return jsonify(activate(publication_id, user.id, body['operacion_id']))
    except HTTPException as exc:
        return jsonify(success=False, error=exc.description), exc.code
    except SQLAlchemyError:
        return jsonify(success=False, error='No se confirmó la promoción. Actualizá tu perfil antes de reintentar.'), 503
