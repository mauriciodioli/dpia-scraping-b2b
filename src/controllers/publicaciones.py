from flask import Blueprint, render_template, request, current_app, redirect, url_for, flash, jsonify
from utils.db import db
from utils.db_session import get_db_session
from sqlalchemy import func, or_
from model.usuario import Usuario
from sqlalchemy.exc import SQLAlchemyError
from model.publicaciones.publicacion_idempotencia import PublicacionIdempotencia
from model.publicaciones.publicaciones import Publicacion
from model.publicaciones.estado_publi_usu import Estado_publi_usu
from model.publicaciones.publicacion_imagen_video import Public_imagen_video
from model.usuarioRegion import UsuarioRegion
from model.usuarioUbicacion import UsuarioUbicacion
from model.usuarioPublicacionUbicacion import UsuarioPublicacionUbicacion
from model.publicaciones.ambitoCategoria import AmbitoCategoria
from model.publicaciones.categoriaPublicacion import CategoriaPublicacion
from model.publicaciones.publicacionCodigoPostal import PublicacionCodigoPostal
from model.publicaciones.ambitos import Ambitos
from model.publicaciones.ambito_usuario import Ambito_usuario
from model.publicaciones.ambitoCategoriaRelation import AmbitoCategoriaRelation
from model.categoriaCodigoPostal import CategoriaCodigoPostal
from model.publicaciones.categoria_general import CategoriaGeneral, CategoriaTraduccion, normalizar_slug
from services.query_preparation import PreparationError
from model.image import Image
from model.video import Video
from model.codigoPostal import CodigoPostal
from model.publicaciones.ambito_general import get_or_create_ambito
from sqlalchemy import and_
import os
import random
import re
from datetime import datetime
from werkzeug.utils import secure_filename

publicaciones = Blueprint('publicaciones', __name__)
SHEET_ID_DETECTOR_TENDENCIA = os.environ.get('SHEET_ID_DETECTOR_TENDENCIA')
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
            ambito_class = session.get(Ambitos, row["ambito_id"])
            codigo_postal_id = row["codigo_postal_id"]
        else:
            slug_base = generar_slug(producto)
            titulo = slug_base
            contador = 1
            while session.query(Publicacion).filter_by(titulo=titulo).first():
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
        categoria_id = machear_ambitoCategoria_s(
            session, categoria, idioma, ambito_class.id,
            categoria_id=row.get("categoria_id") if clave_publicacion is not None else None,
            exigir_relacion=row.get("categoria_sin_catalogo", False) if micrositio_slug is not None else False,
            buscar_por_nombre=micrositio_slug is not None,
        )
        registrar_relacion_categoria_ambito_s(session, categoria_id, ambito_class.id)

        usuario_id = machear_usuario_s(session, user_id)
        usuario = session.get(Usuario, usuario_id) if usuario_id else None
        if not usuario or not usuario.activo:
            raise ValueError("Usuario no disponible.")

        publicacion = Publicacion(
            user_id=usuario_id,
            titulo=titulo,
            texto=texto,
            ambito=(ambito_class.valor or ambito) if clave_publicacion is not None else ambito_class.valor,
            correo_electronico=usuario.correo_electronico,
            descripcion=descripcion,
            color_texto="black",
            color_titulo="black",
            fecha_creacion=row["fecha"],
            estado=row["estado"],
            botonCompra=str(row["botonCompra"]).strip().upper() == "TRUE",
            imagen=imagenes_urls[0] if imagenes_urls else None,
            idioma=idioma,
            codigoPostal=codigo_postal,
            afiliado_link=row["afiliado_link"],
            pagoOnline=str(row["pagoOnline"]).strip().upper() == "TRUE",
            categoria_id=categoria_id,
            precio=precio,
            moneda=moneda,
        )
        session.add(publicacion)
        session.flush()

        publicacion_id = publicacion.id
        publicaciones_ids.append(publicacion_id)
        if clave_publicacion is not None:
            session.add(PublicacionIdempotencia(
                publicacion_id=publicacion_id, origen='B2B' if micrositio_slug is not None else 'PWA',
                clave_idempotencia=clave_publicacion,
            ))
        registrar_publicacion_ubicacion_s(
            session, publicacion_id, codigo_postal, user_id,
            postal_id=codigo_postal_id,
        )
        registrar_categoria_publicacion_s(session, categoria_id, publicacion_id)
        if clave_publicacion is None:
            codigo_postal_id = machear_codigo_postal_id_s(
                session, codigo_postal, data[0]["pais_scrapeado"], row["País"],
            )
        registrar_ambito_usuario_s(session, user_id, ambito_class.id, publicacion_id)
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


def registrar_publicacion_ubicacion(publicacion_id, codigo_postal, user_id):
    try:
        if db.session.query(UsuarioPublicacionUbicacion).filter_by(id_publicacion=publicacion_id).first():
            return True

        region = db.session.query(UsuarioRegion).filter_by(user_id=user_id).first()
        ubicacion = db.session.query(UsuarioUbicacion).filter_by(user_id=user_id).first()

        new = UsuarioPublicacionUbicacion(
            user_id=user_id,
            id_region=region.id if region else None,
            id_publicacion=publicacion_id,
            id_ubicacion=ubicacion.id if ubicacion else 0,
            codigoPostal=codigo_postal
        )
        db.session.add(new)
        return True
    except Exception as e:
        print(f"❌ Error registrar_publicacion_ubicacion: {e}")
        return False
    
    
    
    
def registrar_categoria_publicacion(categoria_id, publicacion_id):
    try:
        new = CategoriaPublicacion(
            categoria_id=categoria_id,
            publicacion_id=publicacion_id,
            estado='activo'
        )
        db.session.add(new)
        return True
    except Exception as e:
        print(f"❌ Error registrar_categoria_publicacion: {e}")
        return False
def cargar_imagen(request, filename,url, id_publicacion, color_texto, titulo, mimetype, userid, index, size=0):
    try:
        existente = db.session.query(Image).filter_by(title=filename).first()
        if existente:
            registrar_media(publicacion_id=id_publicacion, imagen_id=existente.id, video_id=0, tipo='imagen', size=size)
            return filename

        nueva = Image(
            user_id=userid,
            title=filename,
            description=titulo,
            colorDescription=color_texto,
            filepath=url,
            randomNumber=random.randint(1, 1_000_000),
            size=float(size),
            mimetype=mimetype
        )
        db.session.add(nueva)
        db.session.flush()
        registrar_media(id_publicacion, nueva.id, 0, 'imagen', size)
        return filename

    except Exception as e:
        print(f"❌ Error en cargar_imagen: {e}")
        return None
def registrar_media(publicacion_id, imagen_id, video_id, tipo='imagen', size=0):
    try:
        media = Public_imagen_video(
            publicacion_id=publicacion_id,
            imagen_id=imagen_id,
            video_id=video_id,
            fecha_creacion=datetime.now(),
            media_type=tipo,
            size=float(size)
        )
        db.session.add(media)
    except Exception as e:
        print(f"❌ Error en registrar_media: {e}")
        
        
def machear_ambito_id(ambito_input, idioma='es'):
    if not ambito_input:
        return None

    try:
        ambito_id = int(ambito_input)  # Asegura que sea un entero
    except ValueError:
        print(f"❌ ID inválido para ámbito: '{ambito_input}'")
        return None

    ambito = (
        db.session.query(Ambitos)
        .filter(
            Ambitos.id == ambito_id,
            Ambitos.idioma == idioma
        )
        .first()
    )

    if ambito:
        return ambito
    else:
        print(f"⚠️ No se encontró ámbito con ID {ambito_id} e idioma '{idioma}'")
        return None

def machear_ambito(ambito_input, idioma='es'):
    if not ambito_input:
        return None

    ambito_normalizado = ambito_input.strip().lower()

    ambito = (
        db.session.query(Ambitos)
        .filter(
            func.lower(Ambitos.valor) == ambito_normalizado,
            Ambitos.idioma == idioma
        )
        .first()
    )

    if ambito:
        return ambito
    else:
        print(f"⚠️ No se encontró ámbito para la categoría: '{ambito_normalizado}'")
        return None 
    
    
def machear_ambitoCategoria(categoria, idioma='es', ambito_id=None):
    if not categoria:
        print("❌ Categoría vacía")
        return None

    categoria_normalizada = categoria.strip().lower()
    print(f"🔍 Buscando categoría: '{categoria_normalizada}'")

    try:
        with db.session.no_autoflush:
            ambito_categoria = db.session.query(AmbitoCategoria).filter_by(valor=categoria_normalizada,idioma=idioma).first()

        if ambito_categoria:
            categoria_id = ambito_categoria.id
            print(f"✅ Categoría encontrada: ID {ambito_categoria.id}")         
            # Crear categoría general y obtener ID
        categoria_general_id = get_or_create_categoria(categoria, idioma)

        # Crear color aleatorio
        COLORES_DISPONIBLES = ["red", "green", "blue", "orange", "purple", "yellow", "cyan", "teal", "brown"]
        color_aleatorio = random.choice(COLORES_DISPONIBLES)
        
        if not ambito_categoria:
            # Crear nueva categoría específica
            nueva_categoria = AmbitoCategoria(
                nombre=categoria.strip().capitalize(),
                descripcion=f"Categoría generada automáticamente para '{categoria}'",
                idioma=idioma,
                valor=categoria_normalizada,
                estado="ACTIVO",
                color=color_aleatorio,
                categoria_general_id=categoria_general_id
            )
            db.session.add(nueva_categoria)
            db.session.commit()
            categoria_id = nueva_categoria.id
    
        return categoria_id

    except SQLAlchemyError as e:
        print(f"❌ Error creando categoría '{categoria}': {e}")
        db.session.rollback()
        return None
    
    
    
 
def machear_ambitoCategoria_id(categoria, idioma='es'):
    if not categoria:
        print("❌ Categoría vacía")
        return None

    try:
        cat_id = int(categoria)
    except ValueError:
        print(f"❌ ID de categoría inválido: '{categoria}'")
        return None

    try:
        with db.session.no_autoflush:
            ambito_categoria = (
                db.session.query(AmbitoCategoria)
                .filter_by(id=cat_id, idioma=idioma)
                .first()
            )

        if ambito_categoria:
            print(f"✅ Categoría encontrada: ID {ambito_categoria.id}")
            return ambito_categoria.id

        print("⚠️ No se encontró la categoría")
        return None

    except SQLAlchemyError as e:
        print(f"❌ Error consultando categoría '{categoria}': {e}")
        return None
 
    

def machear_usuario(user_id):
    try:
        usuario = db.session.query(Usuario).filter(Usuario.id == int(user_id)).first()
        if usuario:
            return usuario.id
        else:
            print(f"⚠️ No se encontró usuario para el ID: '{user_id}'")
            return None
    except ValueError:
        print(f"❌ user_id inválido: '{user_id}'")
        return None
def machear_imagen(imagen):
    if not imagen:
        return None

    imagen_normalizada = imagen.strip().lower()

    imagen = db.session.query(Image).filter(
        (Image.url.ilike(f"%{imagen_normalizada}%")) |
        (Image.producto.ilike(f"%{imagen_normalizada}%"))
    ).first()

    if imagen:
        return imagen.id
    else:
        print(f"⚠️ No se encontró imagen para la URL: '{imagen}'")
        return None
def machear_video(video):
    if not video:
        return None

    video_normalizado = video.strip().lower()

    video = db.session.query(Video).filter(
        (Video.url.ilike(f"%{video_normalizado}%")) |
        (Video.producto.ilike(f"%{video_normalizado}%"))
    ).first()

    if video:
        return video.id
    else:
        print(f"⚠️ No se encontró video para la URL: '{video}'")
        return None
def machear_ubicacion(user_id, codigoPostal):    
    if not codigoPostal:
        return None

    try:
        ubicacion = db.session.query(UsuarioUbicacion).filter_by( user_id=int(user_id),  codigoPostal=codigoPostal ).first()
    except Exception as e:
        print(f"❌ Error al machear ubicación: {e}")
        return None

    if ubicacion:
        return ubicacion
    else:
        print(f"⚠️ No se encontró ubicación para el código postal: '{codigoPostal}'")
        return None
    
    
def machear_categoria_codigoPostal(categoria_id, codigo_postal_id):
    """
    Verifica si existe la relación categoria-codigo_postal.
    Si no existe, la crea. Devuelve True si todo va bien, False si hay error.
    """
    if not codigo_postal_id:
        return False

    try:
       

        # Verificar si ya existe la relación
        relacion = (
            db.session.query(CategoriaCodigoPostal)
            .filter_by(categoria_id=categoria_id, codigo_postal_id=int(codigo_postal_id))
            .first()
        )

        if not relacion:
            # Crear la relación
            relacion = CategoriaCodigoPostal(categoria_id=categoria_id, codigo_postal_id=int(codigo_postal_id))
            db.session.add(relacion)

        db.session.commit()
        return True

    except Exception as e:
        db.session.rollback()
        print(f"❌ Error en machear_categoria_codigoPostal: {e}")
        return False

    
def machear_publicacion(publicacion):
    if not publicacion:
        return None

    publicacion_normalizada = publicacion.strip().lower()

    publicacion = db.session.query(Publicacion).filter(
        (Publicacion.titulo.ilike(f"%{publicacion_normalizada}%")) |
        (Publicacion.descripcion.ilike(f"%{publicacion_normalizada}%"))
    ).first()

    if publicacion:
        return publicacion.id
    else:
        print(f"⚠️ No se encontró publicación para el título: '{publicacion}'")
        return None
def machear_estado_publicacion(estado):
    if not estado:
        return None

    estado_normalizado = estado.strip().lower()

    estado_publicacion = db.session.query(Estado_publi_usu).filter(
        (Estado_publi_usu.estado.ilike(f"%{estado_normalizado}%")) |
        (Estado_publi_usu.descripcion.ilike(f"%{estado_normalizado}%"))
    ).first()

    if estado_publicacion:
        return estado_publicacion.id
    else:
        print(f"⚠️ No se encontró estado de publicación para el estado: '{estado}'")
        return None
def machear_publicacion_ubicacion(publicacion_ubicacion):   
    if not publicacion_ubicacion:
        return None

    publicacion_ubicacion_normalizada = publicacion_ubicacion.strip().lower()

    publicacion_ubicacion = db.session.query(UsuarioPublicacionUbicacion).filter(
        (UsuarioPublicacionUbicacion.codigoPostal.ilike(f"%{publicacion_ubicacion_normalizada}%")) |
        (UsuarioPublicacionUbicacion.pais.ilike(f"%{publicacion_ubicacion_normalizada}%"))
    ).first()

    if publicacion_ubicacion:
        return publicacion_ubicacion.id
    else:
        print(f"⚠️ No se encontró publicación de ubicación para el código postal: '{publicacion_ubicacion}'")
        return None
    







def registrar_relacion_categoria_ambito(categoria_id, ambito_id):
    try:
        existe = db.session.query(AmbitoCategoriaRelation).filter_by(
            ambito_id=ambito_id,
            ambitoCategoria_id=categoria_id
        ).first()
        if not existe:
            relacion = AmbitoCategoriaRelation(
                ambito_id=ambito_id,
                ambitoCategoria_id=categoria_id,
                estado="ACTIVO"
            )
            db.session.add(relacion)
    except Exception as e:
        print(f"❌ Error al registrar relación categoría-ámbito: {e}")




def registrar_codigo_postal(publicacion_id, codigo_postal_id):
    try:
        existe = db.session.query(PublicacionCodigoPostal).filter_by(
            publicacion_id=publicacion_id,
            codigoPostal_id=codigo_postal_id
        ).first()
        if not existe:
            rel = PublicacionCodigoPostal(
                publicacion_id=publicacion_id,
                codigoPostal_id=codigo_postal_id,
                estado="ACTIVO"
            )
            db.session.add(rel)
    except Exception as e:
        print(f"❌ Error en registrar_codigo_postal: {e}")

    
    
    
    
def machear_codigo_postal_id(codigo_postal_texto,ciudad,pais, existe=False):
    try:
        
        codigo = db.session.query(CodigoPostal).filter_by(codigoPostal=codigo_postal_texto).first()
        if codigo:
            return codigo.id
        else:
           if not existe:
                rel = CodigoPostal(
                    codigoPostal=codigo_postal_texto,
                    ciudad=ciudad,
                    pais=pais
                   )
                db.session.add(rel)
                db.session.flush()
                return rel.id

    except Exception as e:
        print(f"❌ Error en machear_codigo_postal_id: {e}")
        return None


def registrar_ambito_usuario(user_id, ambito_id, publicacion_id):
    try:
        existe = db.session.query(Ambito_usuario).filter_by(
            user_id=user_id,
            ambito_id=ambito_id,
            publicacion_id=publicacion_id
        ).first()
        if not existe:
            rel = Ambito_usuario(
                user_id=user_id,
                ambito_id=ambito_id,
                publicacion_id=publicacion_id,
                estado="ACTIVO"
            )
            db.session.add(rel)
    except Exception as e:
        print(f"❌ Error en registrar_ambito_usuario: {e}")












        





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
    db.session.add(nuevo_ids)
    db.session.commit()
    db.session.close()
    return True



def generar_slug(texto):
    texto = texto.lower()
    texto = re.sub(r'[^\w\s-]', '', texto)  # quita símbolos raros
    texto = re.sub(r'[\s_]+', '-', texto)   # reemplaza espacios/guiones bajos por guiones
    return texto.strip('-')
















def get_or_create_categoria(valor_original, idioma):
    slug = normalizar_slug(valor_original)
    categoria = db.session.query(CategoriaGeneral).filter_by(slug=slug).first()
    if not categoria:
        categoria = CategoriaGeneral(slug=slug, descripcion=valor_original.strip())
        db.session.add(categoria)
        db.session.flush()

    traduccion = db.session.query(CategoriaTraduccion).filter_by(categoria_id=categoria.id, idioma=idioma).first()
    if not traduccion:
        nueva = CategoriaTraduccion(categoria_id=categoria.id, idioma=idioma, valor=valor_original.strip())
        db.session.add(nueva)
    db.session.commit()    
    return categoria.id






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
        session.query(Ambitos)
        .filter(func.lower(Ambitos.valor)==ambito_normalizado, Ambitos.idioma==idioma)
        .first()
    )

def machear_ambitoCategoria_s(session, categoria, idioma='es', ambito_id=None, *,
                             categoria_id=None, exigir_relacion=False, buscar_por_nombre=False):
    ambito_categoria = session.get(AmbitoCategoria, categoria_id) if categoria_id else None
    if ambito_categoria is None:
        if not categoria:
            return None
        categoria_normalizada = categoria.strip().lower()
        criterio = AmbitoCategoria.valor == categoria_normalizada
        if buscar_por_nombre:
            criterio = or_(func.lower(AmbitoCategoria.valor) == categoria_normalizada,
                           func.lower(AmbitoCategoria.nombre) == categoria_normalizada)
        with session.no_autoflush:
            ambito_categoria = session.query(AmbitoCategoria).filter(
                AmbitoCategoria.idioma == idioma, criterio,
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
    session.add(nueva)
    session.flush()
    return nueva.id


def machear_usuario_s(session, user_id):
    try:
        u = session.query(Usuario).filter(Usuario.id==int(user_id)).first()
        return u.id if u else None
    except ValueError:
        print(f"❌ user_id inválido: '{user_id}'"); return None

def machear_ubicacion_s(session, user_id, codigoPostal):
    if not codigoPostal: return None
    try:
        return session.query(UsuarioUbicacion).filter_by(user_id=int(user_id), codigoPostal=codigoPostal).first()
    except Exception as e:
        print(f"❌ Error al machear ubicación: {e}")
        return None

def machear_codigo_postal_id_s(session, codigo_postal_texto, ciudad, pais, existe=False):
    codigo = session.query(CodigoPostal).filter_by(codigoPostal=codigo_postal_texto).first()
    if codigo:
        return codigo.id
    if not existe:
        rel = CodigoPostal(codigoPostal=codigo_postal_texto, ciudad=ciudad, pais=pais)
        session.add(rel); session.flush()
        return rel.id



# --------- registrar_* ----------
def registrar_publicacion_ubicacion_s(session, publicacion_id, codigo_postal, user_id, *, postal_id=None):
    if session.query(UsuarioPublicacionUbicacion).filter_by(id_publicacion=publicacion_id).first():
        return True
    regiones = session.query(UsuarioRegion).filter_by(user_id=user_id)
    if postal_id is not None:
        postal = session.get(CodigoPostal, postal_id)
        region = regiones.filter_by(codigoPostal=codigo_postal, pais=postal.pais, ciudad=postal.ciudad).first() if postal else None
        ubicacion = session.query(UsuarioUbicacion).filter_by(
            user_id=user_id, codigoPostal=codigo_postal, id_region=region.id,
        ).first() if region else None
    else:
        region = regiones.first()
        ubicacion = session.query(UsuarioUbicacion).filter_by(user_id=user_id).first()
    new = UsuarioPublicacionUbicacion(
        user_id=user_id,
        # A confirmed postal location may have no matching saved user profile.
        id_region=region.id if region else (0 if postal_id is not None else None),
        id_publicacion=publicacion_id,
        id_ubicacion=ubicacion.id if ubicacion else 0,
        codigoPostal=codigo_postal
    )
    session.add(new)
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

def registrar_ambito_usuario_s(session, user_id, ambito_id, publicacion_id):
    existe = session.query(Ambito_usuario).filter_by(
        user_id=user_id, ambito_id=ambito_id, publicacion_id=publicacion_id
    ).first()
    if not existe:
        session.add(Ambito_usuario(
            user_id=user_id, ambito_id=ambito_id, publicacion_id=publicacion_id, estado="ACTIVO"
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


def authenticated_publication_user():
    user_id = flask_session.get('user_id')
    if type(user_id) is not int:
        return None
    user = db.session.get(Usuario, user_id)
    return user if user and user.activo else None


@publicaciones.get('/api/publicaciones/mias')
def my_publications():
    try:
        user = authenticated_publication_user()
        if user is None:
            return jsonify(success=False, error='Iniciá sesión.'), 401
        offset = request.args.get('offset', '0')
        if not offset.isdecimal() or len(offset) > 6:
            return jsonify(success=False, error='Página inválida.'), 400
        rows = Publicacion.query.filter_by(user_id=user.id).order_by(
            Publicacion.fecha_creacion.desc(), Publicacion.id.desc()).offset(int(offset)).limit(25).all()
        return jsonify(success=True, has_more=len(rows)>24, publicaciones=[{
            'id': row.id, 'titulo': row.titulo, 'descripcion': row.descripcion,
            'imagen': row.imagen, 'precio': row.precio, 'moneda': row.moneda,
            'estado': row.estado, 'can_delete': True,
        } for row in rows[:24]])
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning('Failed to load owned publications')
        return jsonify(success=False, error='No se pudieron consultar tus publicaciones.'), 503


@publicaciones.get('/api/publicaciones/<int:publication_id>')
def publication_detail(publication_id):
    try:
        row=db.session.get(Publicacion,publication_id)
        user=authenticated_publication_user()
        if not row or (str(row.estado).strip().lower()!='activo' and (not user or row.user_id!=user.id)):
            return jsonify(success=False,error='Publicación no encontrada.'),404
        photos=db.session.query(Image.filepath).join(Public_imagen_video,Public_imagen_video.imagen_id==Image.id).filter(
            Public_imagen_video.publicacion_id==row.id,Public_imagen_video.media_type=='imagen').order_by(Public_imagen_video.id).all()
        images=list(dict.fromkeys([url for url in [row.imagen,*[photo[0] for photo in photos]] if url]))
        postal=(db.session.query(CodigoPostal).join(PublicacionCodigoPostal, PublicacionCodigoPostal.codigoPostal_id == CodigoPostal.id).filter(PublicacionCodigoPostal.publicacion_id == row.id).order_by(CodigoPostal.id).first())
        category=db.session.get(AmbitoCategoria,row.categoria_id) if row.categoria_id else None
        return jsonify(success=True,publicacion={'id':row.id,'titulo':row.titulo,'texto':row.texto,'descripcion':row.descripcion,
            'precio':row.precio,'moneda':row.moneda,'imagenes':images,'imagen':row.imagen,'ambito':row.ambito,
            'categoria':(category.valor or category.nombre) if category else None,
            'codigoPostal':postal.codigoPostal if postal else row.codigoPostal,'ciudad':postal.ciudad if postal else None,
            'pais':postal.pais if postal else None,'idioma':row.idioma,
            'fecha':row.fecha_creacion.isoformat() if row.fecha_creacion else None,'afiliado_link':row.afiliado_link})
    except SQLAlchemyError:
        db.session.rollback()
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
        user = authenticated_publication_user()
        if user is None:
            return jsonify(success=False, error='Iniciá sesión.'), 401
        from services.publication_promotions import summary
        return jsonify(success=True, **summary(user.id))
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify(success=False, error='No se pudieron consultar los puntos de promoción.'), 503


@publicaciones.post('/api/publicaciones/<int:publication_id>/destacar')
def promote_publication(publication_id):
    try:
        user = authenticated_publication_user()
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
        db.session.rollback()
        return jsonify(success=False, error='No se confirmó la promoción. Actualizá tu perfil antes de reintentar.'), 503
