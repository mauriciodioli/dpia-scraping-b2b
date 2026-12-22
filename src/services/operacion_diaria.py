"""Qué servicio alimenta cada sala y cómo se combinan sus respuestas.

Business es la fuente de catálogo, costos, márgenes, compras, alertas y presupuestos. Bot421 lo es de
pedidos, cobros, diseños, promociones y consultas. B2B no recalcula ni guarda esos datos.
Cada fuente se informa por separado: si una no responde, la otra se muestra igual y la falla queda visible.

La autorización no es parcial. Si cualquier fuente responde que el negocio no existe, es ajeno (404) o que
el propietario no tiene permiso (403), se rechaza la sala completa y se descarta lo que hayan respondido
las demás, aunque sea un 200. Esto incluye a los servicios que no aportan datos a la sala: también se les
pregunta. Un servicio caído no autoriza ni rechaza: alcanza con que el dueño de los datos haya autorizado.
"""
from services import bot421_client, business_client
from services.business_client import BusinessError, BusinessForbidden, BusinessNotFound

FUENTES = {
    'resumen': {'business': 'resumen', 'bot421': 'resumen'},
    'gerencia': {'business': 'gerencia', 'bot421': 'resumen'},
    'compras': {'business': 'compras'},
    'presupuestos': {'business': 'presupuestos'},
    'ventas': {'business': 'ventas', 'bot421': 'ventas'},
    'pedidos': {'bot421': 'ventas'},
    'cobranzas': {'bot421': 'ventas'},
    'diseno': {'bot421': 'diseno'},
    'marketing': {'bot421': 'marketing'},
    'recepcion': {'bot421': 'recepcion'},
    'soporte': {'bot421': 'recepcion'},
}


def _acceso_business(owner_id, publicacion_id):
    negocios = business_client.listar_negocios(owner_id).get('negocios', [])
    if not any(n.get('publicacion_id') == publicacion_id for n in negocios):
        raise BusinessNotFound('negocio_no_encontrado')


def _acceso_bot421(owner_id, publicacion_id):
    bot421_client.area(owner_id, publicacion_id, 'acceso')


ACCESO = {'business': _acceso_business, 'bot421': _acceso_bot421}


def comprobar_acceso(servicios, owner_id, publicacion_id, registrar):
    """Propaga el rechazo de cualquiera de los servicios. Devuelve los que no respondieron."""
    caidos = set()
    for nombre in servicios:
        try:
            ACCESO[nombre](owner_id, publicacion_id)
        except (BusinessNotFound, BusinessForbidden) as exc:
            registrar(nombre, exc)
            raise
        except BusinessError as exc:
            registrar(nombre, exc)
            caidos.add(nombre)
    return caidos


def consultar(sala, owner_id, publicacion_id, registrar):
    """Devuelve {fuente: {...}} o propaga BusinessNotFound / BusinessForbidden si alguna fuente rechaza."""
    clientes = {'business': business_client.area, 'bot421': bot421_client.area}
    comprobar_acceso([n for n in ACCESO if n not in FUENTES[sala]], owner_id, publicacion_id, registrar)
    fuentes = {}
    for nombre, area in FUENTES[sala].items():
        try:
            datos = clientes[nombre](owner_id, publicacion_id, area)
        except (BusinessNotFound, BusinessForbidden) as exc:
            # Un solo rechazo alcanza: `fuentes` se descarta y no se consulta el resto.
            registrar(nombre, exc)
            raise
        except BusinessError as exc:
            registrar(nombre, exc)
            fuentes[nombre] = {'estado': 'error', 'error': exc.code}
        else:
            fuentes[nombre] = {'estado': datos['disponibilidad'], 'actualizado_en': datos.get('actualizado_en'),
                               'monedas': datos.get('monedas', []), 'datos': datos['datos']}
    return fuentes
