"""Qué servicio alimenta cada sala y cómo se combinan sus respuestas.

Business es la fuente de catálogo, costos, márgenes, compras, alertas y presupuestos. Bot421 lo es de
pedidos, cobros, diseños, promociones y consultas. B2B no recalcula ni guarda esos datos.
Cada fuente se informa por separado: si una falla, la otra se muestra igual y la falla queda visible.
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


def consultar(sala, owner_id, publicacion_id, registrar):
    """Devuelve {fuente: {...}}. Un negocio ajeno para todas las fuentes se propaga como no encontrado."""
    clientes = {'business': business_client.area, 'bot421': bot421_client.area}
    fuentes, rechazos = {}, []
    for nombre, area in FUENTES[sala].items():
        try:
            datos = clientes[nombre](owner_id, publicacion_id, area)
        except BusinessError as exc:
            if isinstance(exc, (BusinessNotFound, BusinessForbidden)):
                rechazos.append(exc)
            registrar(nombre, exc)
            fuentes[nombre] = {'estado': 'error', 'error': exc.code}
        else:
            fuentes[nombre] = {'estado': datos['disponibilidad'], 'actualizado_en': datos.get('actualizado_en'),
                               'monedas': datos.get('monedas', []), 'datos': datos['datos']}
    if len(rechazos) == len(fuentes):
        raise rechazos[0]
    return fuentes
