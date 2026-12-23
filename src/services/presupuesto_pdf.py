"""PDF de un presupuesto. Solo dibuja lo que calculó Business: acá no se hace ninguna cuenta.

Hay dos documentos separados a propósito. El del cliente se arma únicamente con `datos['cliente']`, que no
trae costos ni ganancias; la hoja interna usa `datos['interno']`.
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

TINTA, SUAVE, LINEA, FONDO = (colors.HexColor(c) for c in ('#17132e', '#6b6483', '#ddd8ea', '#f4f1fb'))
BASE = ParagraphStyle('base', fontName='Helvetica', fontSize=10.5, leading=14, textColor=TINTA)
NOTA = ParagraphStyle('nota', parent=BASE, fontSize=9, leading=12, textColor=SUAVE)
TITULO = ParagraphStyle('titulo', parent=BASE, fontName='Helvetica-Bold', fontSize=20, leading=25)
SECCION = ParagraphStyle('seccion', parent=BASE, fontName='Helvetica-Bold', fontSize=12, leading=16, spaceBefore=12, spaceAfter=5)
TOTAL = ParagraphStyle('total', parent=BASE, fontName='Helvetica-Bold', fontSize=15, leading=20, alignment=TA_RIGHT)
DERECHA = ParagraphStyle('derecha', parent=BASE, alignment=TA_RIGHT)
CABEZA = ParagraphStyle('cabeza', parent=NOTA, fontName='Helvetica-Bold')
CABEZA_NUM = ParagraphStyle('cabeza_num', parent=CABEZA, alignment=TA_RIGHT)


def _texto(valor):
    """Las letras del PDF cubren las lenguas de Europa occidental. Lo demás (emojis) se omite."""
    return escape(' '.join(str(valor).encode('cp1252', 'ignore').decode('cp1252').split()))


def numero(valor):
    if valor in (None, ''):
        return '—'
    try:
        texto = f'{Decimal(str(valor)):,f}'
    except (InvalidOperation, ValueError):
        return str(valor)
    return texto.replace(',', ' ').replace('.', ',').replace(' ', '.')


def _tabla(columnas, filas, anchos):
    """`columnas`: (título, campo, es_número)."""
    datos = [[Paragraph(_texto(t), CABEZA_NUM if n else CABEZA) for t, _, n in columnas]]
    datos += [[Paragraph(_texto(numero(f.get(c)) if n else f.get(c) or '—'), DERECHA if n else BASE) for _, c, n in columnas]
              for f in filas]
    tabla = Table(datos, colWidths=[a * mm for a in anchos], repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), FONDO), ('LINEBELOW', (0, 0), (-1, -1), .5, LINEA),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
    return tabla


def _documento(titulo, partes, pie):
    salida = BytesIO()

    def pagina(lienzo, doc):
        lienzo.setFont('Helvetica', 8)
        lienzo.setFillColor(SUAVE)
        lienzo.drawString(20 * mm, 12 * mm, pie)
        lienzo.drawRightString(190 * mm, 12 * mm, f'Página {doc.page}')

    SimpleDocTemplate(salida, pagesize=A4, title=titulo, author='', leftMargin=20 * mm, rightMargin=20 * mm,
                      topMargin=20 * mm, bottomMargin=22 * mm).build(partes, onFirstPage=pagina, onLaterPages=pagina)
    return salida.getvalue()


def cliente(negocio, datos, nombre='', validez_dias=15, nota='', hoy=None):
    hoy = hoy or date.today()
    moneda, pedido = datos.get('moneda') or '', datos['cliente']
    partes = [Paragraph(_texto(negocio), TITULO), Spacer(1, 3 * mm), Paragraph('<b>Presupuesto</b>', BASE)]
    if nombre:
        partes.append(Paragraph('Para: ' + _texto(nombre), BASE))
    partes += [Paragraph(f'Fecha: {hoy:%d/%m/%Y} · Válido hasta el {hoy + timedelta(days=validez_dias):%d/%m/%Y}', BASE),
               Spacer(1, 6 * mm),
               _tabla([('Producto', 'producto', 0), ('Cantidad', 'cantidad', 1), ('Precio unitario', 'precio_unitario', 1),
                       ('Subtotal', 'subtotal', 1)], pedido['items'], (80, 24, 33, 33)),
               Spacer(1, 5 * mm), Paragraph(_texto(f"Total: {numero(pedido['total'])} {moneda}"), TOTAL)]
    if nota:
        partes += [Spacer(1, 6 * mm), Paragraph('<br/>'.join(_texto(linea) for linea in nota.splitlines()), BASE)]
    return _documento('Presupuesto', partes, f'Importes en {_texto(moneda)}' if moneda else '')


def interno(negocio, datos, nombre=''):
    moneda, hoja = datos.get('moneda') or '', datos['interno']
    importe = lambda campo: f'{numero(hoja.get(campo))} {moneda}'
    partes = [Paragraph('Hoja interna', TITULO), Paragraph(_texto(negocio + (f' · {nombre}' if nombre else '')), BASE),
              Paragraph('Tiene tus costos y ganancias: no la envíes al cliente.', NOTA),
              Paragraph(_texto(f"Total al cliente {importe('ingreso_total')} · Costo {importe('costo_total')} · Ganancia "
                               f"{importe('ganancia_total')} · Margen {numero(hoja.get('margen_porcentual'))} %"), SECCION),
              _tabla([('Producto', 'producto', 0), ('Cantidad', 'cantidad', 1), ('Costo', 'costo_total', 1),
                      ('Ingreso', 'ingreso', 1), ('Ganancia', 'ganancia', 1)], hoja['lineas'], (62, 22, 28, 29, 29))]
    for grupo in hoja['compras']:
        proveedor = grupo.get('proveedor') or {}
        contacto = [proveedor[c] for c in ('telefono', 'email', 'direccion') if proveedor.get(c)]
        partes.append(Paragraph(_texto('Comprar a ' + proveedor['nombre'] if proveedor.get('nombre') else 'Sin proveedor preferido'), SECCION))
        if contacto:
            partes.append(Paragraph(_texto(' · '.join(contacto)), NOTA))
        partes.append(_tabla([('Insumo', 'insumo', 0), ('Unidad', 'unidad', 0), ('Cantidad', 'cantidad', 1), ('Costo', 'costo', 1)],
                             grupo['insumos'], (82, 28, 30, 30)))
    if datos.get('pendientes'):
        partes.append(Paragraph('Pendientes', SECCION))
        partes += [Paragraph('• ' + _texto(p), BASE) for p in datos['pendientes']]
    return _documento('Hoja interna', partes, 'Uso interno')
