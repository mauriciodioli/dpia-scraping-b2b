// Plan de creación del negocio: etapas y operaciones tal como las muestra
// «Preparando tu negocio» (intent-chat-gate.js). La Oficina IA lo usa para
// armar sus salas (por área). scripts/check_office_build.py verifica que estas
// etiquetas coincidan con las del modal, para que no se desincronicen.
(() => {
  'use strict';
  const stages = [
    { key: 'investigacion', name: 'Investigación y viabilidad', short: 'Investigación', color: '#40b7d8', operations: [
      [1, 'Interpretar el objetivo comercial'], [2, 'Investigar mercado, demanda y tendencias'],
      [3, 'Realizar benchmarking de competidores, precios y promociones'], [4, 'Analizar reputación y necesidades insatisfechas'],
      [5, 'Evaluar inversión, viabilidad y riesgos'], [6, 'Identificar requisitos legales y habilitaciones']] },
    { key: 'creacion', name: 'Creación del negocio', short: 'Creación', color: '#5c30e9', operations: [
      [7, 'Buscar proveedores'], [8, 'Definir productos y categorías'], [9, 'Crear identidad y posicionamiento comercial'],
      [34, 'Preparar contenido comercial'], [35, 'Generar imágenes del negocio'], [10, 'Crear micrositio en DPIA'],
      [36, 'Generar video de portada de 15 segundos'], [11, 'Crear catálogo de productos y servicios'],
      [12, 'Habilitar carrito de compras']] },
    { key: 'inteligencia', name: 'Inteligencia comercial', short: 'Inteligencia comercial', color: '#ffbb29', operations: [
      [13, 'Relacionar productos, insumos y proveedores'], [14, 'Calcular inversión inicial y capital de trabajo'],
      [15, 'Analizar costos unitarios, recetas y stock según el rubro'], [16, 'Establecer precios, márgenes y punto de equilibrio'],
      [17, 'Proyectar flujo de caja'], [18, 'Preparar presupuestos comerciales y ganancias estimadas'],
      [19, 'Configurar entregas y medios de pago']] },
    { key: 'marketing', name: 'Marketing y lanzamiento', short: 'Marketing', color: '#e5527a', operations: [
      [20, 'Optimizar SEO y posicionamiento local'], [21, 'Crear imágenes para redes sociales'],
      [22, 'Generar video promocional con HeyGen'], [23, 'Preparar campaña publicitaria'],
      [24, 'Programar calendario de marketing'], [25, 'Identificar potenciales clientes y oportunidades']] },
    { key: 'automatizacion', name: 'Automatización operativa', short: 'Automatización', color: '#2fb67c', operations: [
      [26, 'Programar actualización de proveedores'], [27, 'Monitorear costos, precios y disponibilidad'],
      [28, 'Programar alertas de reposición y desperdicios según el rubro'], [29, 'Programar seguimiento de campañas y oportunidades']] },
    { key: 'crecimiento', name: 'Crecimiento y optimización', short: 'Crecimiento', color: '#9d5ef5', operations: [
      [30, 'Programar benchmarking periódico'], [31, 'Preparar seguimiento de clientes y fidelización'],
      [32, 'Programar informes de ventas, flujo de caja y rentabilidad'], [33, 'Identificar oportunidades de expansión y optimización']] },
  ];

  // Áreas del negocio: las salas de la oficina. Cada tarea del armado cae en el
  // área donde después se trabaja en el día a día (Diseño arma el micrositio y
  // después lo edita, Compras busca proveedores y después repone, etc.).
  const areaDefs = [
    { key: 'gerencia', name: 'Gerencia', short: 'Gerencia', color: '#6a5acd', role: 'gerencia',
      desc: 'Objetivo, mercado, viabilidad e informes del negocio.', operations: [1, 2, 3, 4, 5, 6, 14, 17, 30, 32, 33] },
    { key: 'diseno', name: 'Diseño y micrositio', short: 'Diseño', color: '#e5527a', role: 'diseno',
      desc: 'Identidad, contenido, imágenes, micrositio, video y catálogo.', operations: [9, 34, 35, 10, 36, 11] },
    { key: 'compras', name: 'Productos y compras', short: 'Compras', color: '#2fb67c', role: 'compras',
      desc: 'Proveedores, productos, insumos, costos y reposición.', operations: [7, 8, 13, 15, 26, 27, 28] },
    { key: 'presupuestos', name: 'Precios y presupuestos', short: 'Presupuestos', color: '#ffbb29', role: 'presupuestos',
      desc: 'Precios, márgenes y presupuestos para clientes.', operations: [16, 18] },
    { key: 'ventas', name: 'Ventas y cobros', short: 'Ventas', color: '#40b7d8', role: 'ventas',
      desc: 'Carrito, medios de pago, entregas y seguimiento de clientes.', operations: [12, 19, 31] },
    { key: 'marketing', name: 'Marketing', short: 'Marketing', color: '#9d5ef5', role: 'marketing',
      desc: 'SEO, redes, video promocional, campañas y oportunidades.', operations: [20, 21, 22, 23, 24, 25, 29] },
  ];
  const labelOf = {};
  stages.forEach(stage => stage.operations.forEach(([id, label]) => { labelOf[id] = label; }));
  const areas = areaDefs.map(area => ({ ...area, operations: area.operations.map(id => [id, labelOf[id]]) }));

  // Mismo criterio de estados que el modal.
  const states = {
    CREATED: 'pending', PENDING: 'pending', SCHEDULED: 'scheduled', QUEUED: 'queued', RUNNING: 'running',
    COMPLETED: 'done', DELIVERED: 'done', FAILED: 'error', CANCELLED: 'error', BLOCKED_UNCERTAIN: 'error',
    WAITING_DEPENDENCY: 'waiting', WAITING_DEPENDENCIES: 'waiting', PENDING_INTEGRATION: 'integration',
    REVIEWING: 'review', APPROVED: 'approved', READY_FOR_DELIVERY: 'delivery', CORRECTION_REQUIRED: 'error',
  };
  const labels = {
    pending: 'Pendiente', scheduled: 'Programada', queued: 'En cola', running: 'En curso', done: 'Lista',
    error: 'Con error', waiting: 'Esperando datos', integration: 'Pendiente de integración', review: 'En revisión',
    approved: 'Aprobada', delivery: 'Lista para entregar', unconfirmed: 'Sin confirmar',
  };
  // Grupos que usa la oficina para colores y contadores.
  const group = status => ({
    done: 'done', delivery: 'done', approved: 'done',
    running: 'active', scheduled: 'active', queued: 'active', review: 'active',
    error: 'error', unconfirmed: 'error',
    waiting: 'waiting',
  }[status] || 'pending');

  // Estado de una operación a partir de la respuesta de /api/consultas/negocio/progreso.
  function statusOf(plan, operation) {
    const evidence = plan && plan.operations ? plan.operations[operation] || plan.operations[String(operation)] : null;
    const tasks = (plan && plan.tasks) || [];
    const task = tasks.find(t => t.operation_id != null && String(t.operation_id) === String(operation)) ||
      (operation !== 1 && evidence && evidence.task_id ? tasks.find(t => t.id === evidence.task_id) : null);
    const content = operation === 34 ? plan && plan.content : null;
    const raw = operation === 13 ? evidence && evidence.state : (evidence && evidence.state) || (content && content.state) || (task && task.state);
    const status = operation === 36 && raw === 'UNCONFIRMED' ? 'unconfirmed' : states[raw] || 'pending';
    const error = (evidence && evidence.error) || (task && task.error) || null;
    return { status, raw: raw || null, evidence: evidence || null, task: task || null, content: content || null, error };
  }

  // ¿Esta tarea espera algo del usuario? Un error para decidir, un paso que el
  // modal deja en «Continuar» o un dato que solo el dueño puede dar.
  function needsUser(info, operation) {
    const evidence = info.evidence || {}, kind = group(info.status);
    // Carrito (12): solo el dueño puede configurar el medio de pago en su micrositio.
    if (operation === 12 && evidence.needs_payment_setup === true && kind !== 'done') return true;
    if (kind === 'done' || kind === 'active') return false;
    if (kind === 'error') return true;
    if (operation === 10 && evidence.needs_confirmation) return true;
    const may = (evidence.can_continue ?? (info.content && info.content.can_continue) ?? (info.task && info.task.can_continue)) === true;
    return may;
  }

  window.DPIABusinessPlan = { stages, areas, states, labels, group, statusOf, needsUser };
})();
