// Plan de creación del negocio: etapas y operaciones tal como las muestra
// «Preparando tu negocio» (intent-chat-gate.js). La Oficina IA lo usa para
// armar una sala por etapa. scripts/check_office_build.py verifica que estas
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

  window.DPIABusinessPlan = { stages, states, labels, group, statusOf };
})();
