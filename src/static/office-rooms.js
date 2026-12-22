// Datos reales de cada sala en «Operación diaria». Solo dibuja lo que responden Business y Bot421:
// un error se muestra como no disponible, nunca como cero, y las monedas no se suman.
window.createOfficeRooms = function ({ el }) {
  const FUENTE = { business: 'DPIA Business', bot421: 'tu micrositio' };
  const ESTADOS = { pendiente: 'Pendientes', terminado: 'Terminados', enviado: 'Enviados', entregado: 'Entregados',
    cancelado: 'Cancelados', sin_estado: 'Sin estado' };
  const numero = (valor, decimales) => new Intl.NumberFormat('es-AR', { minimumFractionDigits: decimales, maximumFractionDigits: decimales }).format(Number(valor));
  function plata(valor, moneda) {
    if (valor == null || valor === '' || Number.isNaN(Number(valor))) return 'Sin dato';
    return numero(valor, 2) + ' ' + (!moneda || moneda === 'sin_moneda' ? '(sin moneda)' : moneda);
  }
  const porciento = valor => valor == null ? 'Sin dato' : numero(valor, 2) + ' %';
  function fecha(iso, conHora) {
    const date = iso ? new Date(iso) : null;
    if (!date || Number.isNaN(date.getTime())) return 'Sin fecha';
    return date.toLocaleString('es-AR', conHora ? { dateStyle: 'short', timeStyle: 'short' } : { dateStyle: 'short' });
  }
  const titulo = texto => el('h3', null, texto);
  const nota = texto => el('p', 'pc-note', texto);
  const vacio = texto => el('p', 'room-empty', texto);

  function tabla(columnas, filas, etiqueta) {
    const caja = el('div', 'room-table'), table = el('table');
    caja.tabIndex = 0; caja.setAttribute('role', 'region'); caja.setAttribute('aria-label', etiqueta);
    const cabeza = el('tr');
    columnas.forEach(c => { const th = el('th', c.num ? 'num' : null, c.t); th.scope = 'col'; cabeza.append(th); });
    const thead = el('thead'), tbody = el('tbody'); thead.append(cabeza);
    filas.forEach(fila => {
      const tr = el('tr');
      fila.forEach((valor, i) => tr.append(el('td', columnas[i].num ? 'num' : null, valor == null || valor === '' ? '—' : String(valor))));
      tbody.append(tr);
    });
    table.append(thead, tbody); caja.append(table);
    return caja;
  }
  function tarjetas(items) {
    const caja = el('div', 'pc-tiles');
    items.forEach(([valor, etiqueta]) => { const d = el('div'); d.append(el('strong', null, String(valor)), el('span', null, etiqueta)); caja.append(d); });
    return caja;
  }
  function lista(items) {
    const ul = el('ul', 'room-list');
    items.forEach(texto => ul.append(el('li', null, texto)));
    return ul;
  }
  const mas = hay => hay ? [nota('Hay más registros. Acá ves los más recientes.')] : [];

  // --- Bloques por fuente ---------------------------------------------------
  function alertas(datos, texto) {
    if (!datos.items.length) return [vacio(texto)];
    return [...datos.items.map(a => {
      const caja = el('article', 'room-alert'); caja.dataset.gravedad = a.gravedad || '';
      caja.append(el('strong', null, a.titulo || 'Alerta'), el('p', null, a.mensaje || ''),
        el('small', null, (a.gravedad || 'sin gravedad') + ' · detectada ' + fecha(a.ultima_deteccion, true)));
      return caja;
    }), ...(datos.hay_mas ? [nota('Mostramos ' + datos.items.length + ' de ' + datos.total + ' alertas abiertas.')] : [])];
  }
  function escenarios(p) {
    return [nota('Proyección mensual guardada el ' + fecha(p.creado_en) + '. No son ventas ni ganancias obtenidas.'),
      tabla([{ t: 'Escenario' }, { t: 'Ingresos', num: 1 }, { t: 'Costos', num: 1 }, { t: 'Ganancia proyectada', num: 1 }],
        p.escenarios.map(e => [e.nombre, plata(e.ingresos_mensuales, p.moneda), plata(e.costos_mensuales, p.moneda), plata(e.ganancia_mensual, p.moneda)]),
        'Escenarios proyectados')];
  }
  function cobros(c) {
    if (!c.disponible) return [titulo('Cobros confirmados'), vacio('El registro de pagos no está disponible, así que no podemos informar cobros.')];
    const partes = [titulo('Cobros confirmados')];
    partes.push(c.confirmados.length ? tarjetas(c.confirmados.map(x => [plata(x.importe, x.moneda), x.cantidad + (x.cantidad === 1 ? ' pago acreditado' : ' pagos acreditados')]))
      : vacio('Todavía no hay pagos acreditados.'));
    if (c.en_revision.length) partes.push(nota('En revisión: ' + c.en_revision.map(x => plata(x.importe, x.moneda)).join(' · ')));
    if (c.pruebas.length) partes.push(nota('Pagos de prueba, fuera del total: ' + c.pruebas.map(x => plata(x.importe, x.moneda)).join(' · ')));
    return partes;
  }
  function contenidos(c) {
    if (!c.items.length) return [vacio('Todavía no hay imágenes ni videos asociados.')];
    const grilla = el('div', 'room-media');
    c.items.forEach(m => {
      const caja = el('figure');
      if (m.url && m.tipo === 'imagen') {
        const img = el('img'); img.src = m.url; img.alt = m.titulo || 'Imagen del negocio'; img.loading = 'lazy'; img.referrerPolicy = 'no-referrer';
        caja.append(img);
      } else caja.append(el('div', 'room-media-empty', m.tipo === 'video' ? 'Video' : 'Imagen'));
      caja.append(el('figcaption', null, m.disponible ? (m.titulo || 'Sin título') : 'Archivo no encontrado'));
      grilla.append(caja);
    });
    return [grilla, ...mas(c.hay_mas)];
  }

  const VISTAS = {
    gerencia: {
      business: d => [
        titulo('Rentabilidad vigente por producto'),
        ...(d.rentabilidad_vigente.length ? [
          nota('Calculada ahora con los costos y precios actuales.'),
          tabla([{ t: 'Producto' }, { t: 'Precio', num: 1 }, { t: 'Costo', num: 1 }, { t: 'Ganancia', num: 1 }, { t: 'Margen', num: 1 }],
            d.rentabilidad_vigente.map(f => [f.nombre + (f.publicado ? '' : ' (sin publicar)'), plata(f.precio, f.moneda),
              f.estado_calculo === 'calculado' ? plata(f.costo, f.moneda) : 'Falta cargar', f.estado_calculo === 'calculado' ? plata(f.ganancia_unitaria, f.moneda) : '—',
              f.estado_calculo === 'calculado' ? porciento(f.margen_porcentual) : '—']), 'Rentabilidad por producto')] : [vacio('Todavía no hay productos en el catálogo.')]),
        titulo('Alertas abiertas'), ...alertas(d.alertas, 'Sin alertas abiertas.'),
        titulo('Proyección comercial'), ...(d.proyeccion ? escenarios(d.proyeccion) : [vacio('Todavía no hay un presupuesto comercial guardado.')]),
        titulo('Actividad comercial registrada'), d.actividad.length
          ? lista(d.actividad.map(a => a.tipo.replaceAll('_', ' ') + ' · ' + fecha(a.fecha, true))) : vacio('Sin actividad registrada.'),
      ],
      bot421: d => [titulo('Pedidos'), ...pedidosPorEstado(d.pedidos), ...cobros(d.cobros)],
    },
    compras: {
      business: d => [
        titulo('Alertas de precios'), ...alertas(d.alertas_precio, 'Sin aumentos de precio pendientes de revisar.'),
        titulo('Recursos e insumos'),
        ...(d.recursos.items.length ? [
          nota(d.recursos.total + (d.recursos.total === 1 ? ' recurso activo.' : ' recursos activos.') + ' El costo interno es el que usás para calcular; el precio del proveedor es el que él registra.'),
          tabla([{ t: 'Recurso' }, { t: 'Unidad' }, { t: 'Costo interno', num: 1 }, { t: 'Proveedor' }, { t: 'Precio del proveedor', num: 1 }, { t: 'Precio anterior', num: 1 }],
            d.recursos.items.flatMap(r => (r.proveedores.length ? r.proveedores : [null]).map((p, i) => {
              const previo = p && p.historial_precios.find(h => h.precio_anterior != null);
              return [i ? '' : r.nombre, i ? '' : r.unidad_medida, i ? '' : plata(r.costo_interno, r.moneda_costo_interno),
                p ? p.nombre_comercio + (p.proveedor_preferido ? ' (preferido)' : '') : 'Sin proveedor', p ? plata(p.precio_actual, p.moneda) : '—',
                previo ? plata(previo.precio_anterior, previo.moneda_anterior) + ' · ' + fecha(previo.fecha_verificacion) : '—'];
            })), 'Recursos y proveedores'), ...mas(d.recursos.hay_mas)] : [vacio('Todavía no hay recursos cargados en DPIA Business.')]),
        titulo('Composición de productos'),
        ...(d.composiciones.items.length ? d.composiciones.items.map(c => {
          const caja = el('details', 'room-details');
          caja.append(el('summary', null, c.nombre), lista([
            ...c.recursos.map(r => r.nombre + ': ' + Number(r.cantidad) + ' ' + r.unidad_medida + (Number(r.porcentaje_merma) ? ' · merma ' + Number(r.porcentaje_merma) + ' %' : '')),
            ...c.componentes.map(x => x.nombre + ': ' + Number(x.cantidad) + ' unidades')]));
          return caja;
        }) : [vacio('Ningún producto tiene composición cargada.')]),
      ],
    },
    presupuestos: {
      business: d => [
        ...(d.items.length ? d.items.flatMap(p => [
          titulo('Presupuesto comercial #' + p.operacion_id), ...escenarios(p),
          ...(p.lineas.length ? [tabla([{ t: 'Producto' }, { t: 'Costo', num: 1 }, { t: 'Precio', num: 1 }, { t: 'Margen', num: 1 }],
            p.lineas.map(l => [l.nombre || 'Producto ' + l.producto_id, plata(l.costo_unitario, p.moneda), plata(l.precio_unitario, p.moneda), porciento(l.margen_porcentual)]), 'Productos del presupuesto'),
          nota('Valores del día en que se guardó. La rentabilidad vigente está en Gerencia.')] : []),
          ...(p.supuestos.length ? [el('h4', null, 'Supuestos'), lista(p.supuestos)] : []),
          ...(p.pendientes.length ? [el('h4', null, 'Pendientes'), lista(p.pendientes)] : [])]) : [vacio('Todavía no hay presupuestos comerciales guardados.')]),
        ...mas(d.hay_mas),
        titulo('Cotizaciones para clientes'), vacio('DPIA Business calcula cotizaciones, pero todavía no las guarda. Por eso no hay un historial para mostrar.'),
      ],
    },
    ventas: {
      business: d => [titulo('Catálogo'), d.catalogo.length ? tabla([{ t: 'Producto' }, { t: 'Precio', num: 1 }, { t: 'Estado' }],
        d.catalogo.map(p => [p.nombre, plata(p.precio, p.moneda) + (p.precio_promocional ? ' · promo ' + plata(p.precio_promocional, p.moneda) : ''), p.publicado ? 'Publicado' : p.estado]), 'Catálogo')
        : vacio('Todavía no hay productos en el catálogo.')],
      bot421: d => [
        titulo('Pedidos'), ...pedidosPorEstado(d.totales),
        ...(d.pedidos.length ? [nota('Un pedido terminado no significa que esté pagado.'), tabla([{ t: 'Pedido' }, { t: 'Producto' }, { t: 'Cant.', num: 1 }, { t: 'Importe', num: 1 }, { t: 'Estado' }, { t: 'Fecha' }],
          d.pedidos.map(p => ['#' + p.id, p.producto, p.cantidad, plata(p.importe, p.moneda), p.estado, fecha(p.fecha)]), 'Pedidos'), ...mas(d.hay_mas)] : []),
        ...cobros(d.cobros),
      ],
    },
    diseno: {
      bot421: d => {
        const c = d.configuracion;
        return [titulo('Diseño del micrositio'),
          !d.tiene_diseno ? vacio('Este negocio todavía no tiene un diseño guardado. Se ve con el estilo inicial.')
            : c ? tarjetas([[c.tema || 'Sin nombre', 'Tema'], [c.bloques_visibles + ' de ' + c.bloques, 'Bloques visibles'], [c.portada_elegida ? 'Elegida' : 'Automática', 'Portada']])
            : vacio('Hay un diseño guardado, pero no pudimos leerlo. Abrilo en el editor.'),
          nota('Para verlo o editarlo, abrí la pestaña Micrositio.'), titulo('Imágenes y videos'), ...contenidos(d.contenidos)];
      },
    },
    marketing: {
      bot421: d => [
        titulo('Publicación'), lista([d.publicacion.titulo + ' · ' + (d.publicacion.publicada ? 'Publicada' : 'Estado: ' + (d.publicacion.estado || 'sin estado'))]),
        titulo('Promociones'), ...(d.promociones.items.length ? [tabla([{ t: 'Estado' }, { t: 'Desde' }, { t: 'Hasta' }, { t: 'Puntos', num: 1 }],
          d.promociones.items.map(p => [p.estado, fecha(p.inicio), fecha(p.fin), p.puntos]), 'Promociones'), ...mas(d.promociones.hay_mas)] : [vacio('Este negocio no tiene promociones registradas.')]),
        titulo('Contenidos'), ...contenidos(d.contenidos)],
    },
    recepcion: {
      bot421: d => [
        tarjetas([[d.consultas.por_estado.nueva || 0, 'Consultas nuevas'], [d.contactos, 'Contactos del negocio'], [d.canales.reduce((n, c) => n + c.cantidad, 0), 'Canales activos']]),
        titulo('Consultas del micrositio'), ...(d.consultas.items.length ? [...d.consultas.items.map(c => {
          const caja = el('article', 'room-alert'); caja.append(el('strong', null, c.nombre), el('p', null, c.extracto), el('small', null, c.estado + ' · ' + fecha(c.fecha, true))); return caja;
        }), ...mas(d.consultas.hay_mas)] : [vacio('Todavía no hay consultas.')]),
        titulo('Conversaciones'), ...(d.conversaciones.items.length ? [tabla([{ t: 'Conversación' }, { t: 'Canal' }, { t: 'Estado' }, { t: 'Última novedad' }],
          d.conversaciones.items.map(c => ['#' + c.id, c.canal, c.estado, fecha(c.actualizada, true)]), 'Conversaciones'), ...mas(d.conversaciones.hay_mas)] : [vacio('No hay conversaciones asociadas a este negocio.')])],
    },
  };
  VISTAS.pedidos = VISTAS.cobranzas = { bot421: VISTAS.ventas.bot421 };
  VISTAS.soporte = VISTAS.recepcion;

  function pedidosPorEstado(totales) {
    if (!totales.length) return [vacio('Todavía no hay pedidos.')];
    return [tarjetas(totales.map(t => [plata(t.importe, t.moneda), t.cantidad + ' · ' + (ESTADOS[t.estado] || t.estado)]))];
  }

  // Indicadores de la pizarra. `null` = la fuente no respondió.
  function indicadores(fuentes) {
    const datos = nombre => fuentes[nombre] && fuentes[nombre].estado !== 'error' ? fuentes[nombre].datos : null;
    const b = datos('business'), s = datos('bot421');
    const pendientes = s && s.pedidos.filter(p => p.estado === 'pendiente');
    const suma = (filas, campo) => filas.length ? filas.map(f => plata(f[campo], f.moneda)).join(' · ') : '';
    const cobrado = s && s.cobros.disponible ? s.cobros.confirmados : null;
    return [
      ['Productos publicados', b && String(b.productos.publicados), b && b.productos.total !== b.productos.publicados ? 'de ' + b.productos.total + ' cargados' : ''],
      ['Alertas abiertas', b && String(b.alertas_abiertas.cantidad), ''],
      ['Pedidos pendientes', pendientes && String(pendientes.reduce((n, p) => n + p.cantidad, 0)), pendientes ? suma(pendientes, 'importe') : ''],
      ['Pagos acreditados', cobrado && String(cobrado.reduce((n, p) => n + p.cantidad, 0)), cobrado ? suma(cobrado, 'importe') : ''],
      ['Consultas nuevas', s && String(s.consultas.nuevas), s ? 'de ' + s.consultas.total + ' recibidas' : ''],
      ['Recursos activos', b && String(b.recursos_activos), ''],
    ];
  }

  function vista(sala, respuesta, reintentar) {
    const partes = [];
    for (const [fuente, dibujar] of Object.entries(VISTAS[sala])) {
      const f = respuesta && respuesta.fuentes && respuesta.fuentes[fuente];
      if (!f || f.estado === 'error') {
        const caja = el('div', 'room-error'); caja.setAttribute('role', 'alert');
        const boton = el('button', 'pc-task-button', 'Reintentar'); boton.type = 'button'; boton.addEventListener('click', reintentar);
        caja.append(el('strong', null, 'Información no disponible'), el('p', null, 'No pudimos consultar ' + FUENTE[fuente] + '. No significa que no haya datos.'), boton);
        partes.push(caja);
        continue;
      }
      partes.push(...dibujar(f.datos), el('p', 'room-source', 'Datos de ' + FUENTE[fuente] + ' · ' + fecha(f.actualizado_en, true)));
    }
    return partes;
  }
  return { vista, indicadores, tiene: sala => Boolean(VISTAS[sala]) };
};
