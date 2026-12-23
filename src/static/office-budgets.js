// Presupuestos de la sala: preparar uno para un cliente y revisar las proyecciones guardadas.
// Business calcula todo; acá solo se arma el pedido, se muestra la respuesta y se entrega.
window.createOfficeBudgets = function ({ el, negocio, plata, porciento, fecha, tabla, lista, titulo, nota, vacio, escenarios }) {
  const DEMORA = 450, MAXIMO = 50;
  const abiertos = new Map(); // Un borrador por negocio, mientras la página está abierta. No se guarda.

  const boton = (texto, clase, accion) => { const b = el('button', clase, texto); b.type = 'button'; b.addEventListener('click', accion); return b; };
  function campo(etiqueta, control) { const l = el('label', 'budget-field'); l.append(el('span', null, etiqueta), control); return l; }
  function entrada(tipo, atributos) { const i = el('input'); i.type = tipo; Object.assign(i, atributos); return i; }

  function crear(pid) {
    const raiz = el('div', 'budget');
    const e = { pid, raiz, catalogo: [], items: [], total: null, error: '', calculando: false, version: 0, timer: null, elegido: null, datos: null };

    // --- Para un cliente ---
    const inicio = el('div', 'budget-start'), filas = el('div', 'budget-rows');
    const cliente = entrada('text', { maxLength: 120, placeholder: 'Ej. Panadería López', autocomplete: 'off' });
    const validez = entrada('number', { min: 1, max: 365, value: 15 });
    const comentario = el('textarea'); comentario.maxLength = 1000; comentario.rows = 2; comentario.placeholder = 'Ej. Incluye entrega. Seña del 50 %.';
    const agregar = boton('Agregar producto', 'budget-link', () => { sumar(); dibujarFilas(); filas.lastChild.querySelector('select').focus(); });
    const total = el('p', 'budget-total'), aviso = el('p', 'budget-note'); total.setAttribute('role', 'status'); aviso.setAttribute('role', 'alert');
    const privado = el('div', 'budget-private');
    const estado = el('p', 'budget-note'); estado.setAttribute('role', 'status');
    const pdf = boton('Descargar PDF', 'pc-task-button', () => descargar('cliente'));
    const whatsapp = boton('Enviar por WhatsApp', 'budget-secondary', () => {
      window.open('https://wa.me/?text=' + encodeURIComponent(mensaje()), '_blank', 'noopener');
    });
    const copiar = boton('Copiar texto', 'budget-secondary', async () => {
      try { await navigator.clipboard.writeText(mensaje()); avisar('Texto copiado.'); }
      catch (_) { avisar('No se pudo copiar. Probá con el PDF.'); }
    });
    const hoja = boton('Descargar hoja interna', 'budget-link', () => descargar('interno'));
    const acciones = el('div', 'budget-actions'); acciones.append(pdf, whatsapp, copiar);
    const datosCliente = el('div', 'budget-client');
    datosCliente.append(campo('Cliente (opcional)', cliente), campo('Válido por (días)', validez), campo('Comentario para el cliente (opcional)', comentario));

    // --- Proyecciones guardadas ---
    const guardados = el('div');
    raiz.append(titulo('Presupuesto para un cliente'), inicio, filas, agregar, aviso, total, datosCliente, acciones, estado, privado, guardados);

    const avisar = texto => { estado.textContent = texto; };
    const producto = id => e.catalogo.find(p => p.producto_id === id);
    const nuevo = (id = null, cantidad = '1', precio = '') => ({ id, cantidad, precio });
    const sumar = (...datos) => { if (e.items.length < MAXIMO) e.items.push(nuevo(...datos)); };
    const validos = () => e.items.filter(i => i.id && Number(i.cantidad) > 0);
    const pedido = () => validos().map(i => ({ producto_id: i.id, cantidad: i.cantidad, ...(i.precio !== '' ? { precio_unitario: i.precio } : {}) }));

    function empezar(plantilla) {
      e.items = [];
      (plantilla ? plantilla.items : []).filter(i => producto(i.producto_id)).forEach(i => sumar(i.producto_id, i.cantidad));
      if (!e.items.length) sumar();
      dibujarFilas(); calcular();
    }

    function dibujarFilas() {
      filas.replaceChildren(...e.items.map((item, n) => {
        const fila = el('div', 'budget-row'), elegir = el('select');
        elegir.append(new Option('Elegí un producto', ''), ...e.catalogo.map(p => new Option(p.nombre + (p.publicado ? '' : ' (sin publicar)'), p.producto_id)));
        elegir.value = item.id || '';
        const cantidad = entrada('number', { min: 0, step: 'any', value: item.cantidad, inputMode: 'decimal' });
        const precio = entrada('number', { min: 0, step: '0.01', value: item.precio, inputMode: 'decimal' });
        const base = () => { const p = producto(item.id); precio.placeholder = p ? p.precio : ''; };
        base();
        elegir.addEventListener('change', () => { item.id = Number(elegir.value) || null; item.precio = precio.value = ''; base(); calcular(); });
        cantidad.addEventListener('input', () => { item.cantidad = cantidad.value; calcular(); });
        precio.addEventListener('input', () => { item.precio = precio.value; calcular(); });
        const subtotal = el('output', 'budget-subtotal');
        const quitar = boton('✕', 'budget-remove', () => { e.items.splice(n, 1); if (!e.items.length) sumar(); dibujarFilas(); calcular(); });
        quitar.setAttribute('aria-label', 'Quitar ' + (producto(item.id) ? producto(item.id).nombre : 'producto'));
        fila.append(campo('Producto', elegir), campo('Cantidad', cantidad), campo('Precio unitario', precio), subtotal, quitar);
        return fila;
      }));
      agregar.hidden = e.items.length >= MAXIMO;
      mostrar();
    }

    // Muestra lo último que calculó Business. Mientras recalcula no se puede entregar un total viejo.
    function mostrar() {
      const c = e.total, listo = c && !e.calculando && !e.error;
      [...filas.children].forEach((fila, n) => {
        const linea = listo && c.cliente.items.find(x => x.producto_id === e.items[n].id);
        const repetido = e.items.filter(x => x.id && x.id === e.items[n].id).length > 1;
        fila.querySelector('output').textContent = linea && !repetido ? plata(linea.subtotal, c.moneda) : '';
      });
      const sinPrecio = Boolean(listo && c.cliente.items.some(i => i.precio_unitario == null));
      total.textContent = e.calculando ? 'Calculando…' : listo ? 'Total al cliente: ' + plata(c.cliente.total, c.moneda) : '';
      aviso.textContent = e.error || (sinPrecio ? 'Falta el precio de un producto: escribilo para poder entregarlo.' : '');
      [pdf, whatsapp, copiar].forEach(b => { b.disabled = !listo || sinPrecio; });
      hoja.disabled = !listo;
      privado.hidden = !listo;
      if (!listo) return;
      const i = c.interno;
      privado.replaceChildren(el('strong', null, 'Solo para vos'), el('p', null, i.ganancia_total == null
        ? 'No se puede calcular la ganancia: falta un costo o un precio.'
        : 'Costo ' + plata(i.costo_total, c.moneda) + ' · Ganancia ' + plata(i.ganancia_total, c.moneda) + ' · Margen ' + porciento(i.margen_porcentual)),
        ...(c.pendientes.length ? [lista(c.pendientes)] : []), hoja);
    }

    const enviar = (ruta, cuerpo) => fetch('/api/oficina/negocios/' + pid + ruta, { method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-DPIA-Action': 'quote' }, body: JSON.stringify(cuerpo) });
    const motivo = async respuesta => {
      const cuerpo = await respuesta.json().catch(() => null);
      return cuerpo && cuerpo.mensaje || (respuesta.status === 401 ? 'Tu sesión venció. Volvé a entrar.' : 'DPIA Business no respondió. Probá de nuevo en un momento.');
    };

    function calcular() {
      clearTimeout(e.timer); avisar('');
      const version = ++e.version;
      e.error = ''; e.total = null; e.calculando = validos().length > 0;
      mostrar();
      if (!e.calculando) return;
      e.timer = setTimeout(async () => {
        let datos = null, error = '';
        try {
          const respuesta = await enviar('/cotizacion', { items: pedido() });
          if (respuesta.ok) datos = (await respuesta.json()).cotizacion; else error = await motivo(respuesta);
        } catch (_) { error = 'No hay conexión. Probá de nuevo en un momento.'; }
        if (version !== e.version) return; // Ya cambió el pedido.
        Object.assign(e, { total: datos, error, calculando: false });
        mostrar();
      }, DEMORA);
    }

    const dias = () => Math.min(365, Math.max(1, Math.round(Number(validez.value)) || 15));
    async function descargar(parte) {
      avisar('Preparando el PDF…');
      try {
        const respuesta = await enviar('/cotizacion.pdf', { items: pedido(), parte, cliente: cliente.value.trim(), validez_dias: dias(), nota: comentario.value.trim() });
        if (!respuesta.ok) { avisar(await motivo(respuesta)); return; }
        const enlace = el('a'); enlace.href = URL.createObjectURL(await respuesta.blob());
        enlace.download = parte === 'interno' ? 'hoja-interna.pdf' : 'presupuesto' + (cliente.value.trim() ? '-' + cliente.value.trim().replace(/[^\p{L}\p{N}]+/gu, '-') : '') + '.pdf';
        enlace.click(); setTimeout(() => URL.revokeObjectURL(enlace.href), 10000);
        avisar(parte === 'interno' ? 'Hoja interna descargada. No la envíes al cliente.' : 'PDF descargado.');
      } catch (_) { avisar('No hay conexión. Probá de nuevo en un momento.'); }
    }

    // Texto para el cliente: solo usa `cliente`, que no trae costos.
    function mensaje() {
      const c = e.total, hasta = new Date(Date.now() + dias() * 864e5);
      return ['*' + ((negocio() || {}).titulo || 'Presupuesto') + '*', 'Presupuesto' + (cliente.value.trim() ? ' para ' + cliente.value.trim() : ''), '',
        ...c.cliente.items.map(i => '• ' + i.cantidad.replace('.', ',') + ' × ' + i.producto + ': ' + plata(i.subtotal, c.moneda)), '',
        '*Total: ' + plata(c.cliente.total, c.moneda) + '*', 'Válido hasta el ' + hasta.toLocaleDateString('es-AR'),
        ...(comentario.value.trim() ? ['', comentario.value.trim()] : [])].join('\n');
    }

    function detalle(p) {
      const caja = el('div');
      caja.append(...escenarios(p), ...(p.lineas.length ? [tabla([{ t: 'Producto' }, { t: 'Costo', num: 1 }, { t: 'Precio', num: 1 }, { t: 'Margen', num: 1 }],
        p.lineas.map(l => [l.nombre || 'Producto ' + l.producto_id, plata(l.costo_unitario, p.moneda), plata(l.precio_unitario, p.moneda), porciento(l.margen_porcentual)]), 'Productos del presupuesto'),
        nota('Valores del día en que se guardó. La rentabilidad vigente está en Gerencia.')] : []));
      [['Supuestos', p.supuestos], ['Pendientes', p.pendientes]].filter(([, x]) => x.length).forEach(([nombre, x]) => {
        const d = el('details', 'room-details'); d.append(el('summary', null, nombre + ' (' + x.length + ')'), lista(x)); caja.append(d);
      });
      return caja;
    }

    function dibujarGuardados() {
      const d = e.datos;
      guardados.replaceChildren(titulo('Proyecciones del negocio'));
      if (!d.items.length) { guardados.append(vacio('Todavía no hay presupuestos comerciales guardados.')); return; }
      const p = d.items.find(x => x.operacion_id === e.elegido) || d.items[0];
      if (d.items.length > 1) {
        const elegir = el('select');
        elegir.append(...d.items.map((x, n) => new Option('#' + x.operacion_id + ' · ' + fecha(x.creado_en, true) + (n ? '' : ' · el más reciente'), x.operacion_id)));
        elegir.value = p.operacion_id;
        elegir.addEventListener('change', () => { e.elegido = Number(elegir.value); dibujarGuardados(); guardados.querySelector('select').focus(); });
        guardados.append(campo('Elegí cuál ver', elegir));
      }
      guardados.append(detalle(p), ...(d.hay_mas ? [nota('Acá ves los más recientes.')] : []));
    }

    e.actualizar = datos => {
      const primera = !e.datos;
      e.datos = datos; e.catalogo = datos.catalogo || [];
      // Solo las plantillas cuyos productos siguen en el catálogo, sin repetir nombres.
      const plantillas = datos.items.flatMap(p => p.plantillas || []).filter((p, n, todas) =>
        p.items.some(i => producto(i.producto_id)) && todas.findIndex(x => x.nombre === p.nombre) === n).slice(0, 6);
      const editor = [filas, agregar, aviso, total, datosCliente, acciones, estado, privado];
      editor.forEach(n => { n.hidden = !e.catalogo.length; });
      if (!e.catalogo.length) inicio.replaceChildren(vacio(datos.catalogo ? 'Cargá productos con precio en tu catálogo para poder presupuestar.' : 'Todavía no se puede presupuestar desde acá.'));
      else {
        inicio.replaceChildren(nota(plantillas.length ? 'Empezá con un pedido modelo y cambiá lo que necesites, o armalo desde cero.' : 'Elegí productos y cantidades.'),
          ...plantillas.map(p => { const b = boton(p.nombre, 'budget-chip', () => empezar(p)); b.title = p.descripcion || ''; return b; }),
          ...(plantillas.length ? [boton('Desde cero', 'budget-chip', () => empezar(null))] : []));
        if (primera) empezar(null); else dibujarFilas();
      }
      dibujarGuardados();
    };
    return e;
  }

  return datos => {
    const pid = (negocio() || {}).publicacion_id;
    if (!abiertos.has(pid)) abiertos.set(pid, crear(pid));
    const e = abiertos.get(pid);
    if (e.datos !== datos) e.actualizar(datos);
    return [e.raiz];
  };
};
