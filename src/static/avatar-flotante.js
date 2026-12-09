/* Avatar flotante B2B: botón circular + visor grande de la cara + modal
 * de chat (~1/4 de pantalla). Un solo avatar para todos los clientes,
 * imagen fija (ver avatar-asistente.js). Sin HeyGen en vivo y sin
 * backend nuevo: el envío reutiliza el flujo existente (#promptText /
 * #intentChatInput + #preparePrompt) y el historial sigue en Consultar.
 * Al tocar el botón flotante se abre SOLO la cara grande
 * (#avatarFaceViewer), sin chat debajo; la modal de chat se abre desde
 * el flujo de Consultar y su vista maximizada sigue mostrando el
 * cuerpo entero.
 *
 * ESTADOS (no se tocó la lógica original): el fondo del avatar conserva
 * los estados del logo anterior. Este archivo solo COPIA, con un
 * MutationObserver, data-activity del orbe de consulta (.consult-art,
 * queries.js setQueryArtState: running/success/error/warning, con giro
 * query-symbol-spin) y data-active del logo del agente (.agent-logo,
 * agent.js: "true" cuando el agente está active/running) al botón
 * flotante y a la modal. Los colores son los mismos de styles.css.
 *
 * ARREGLO CLIC (2026-12-09): el clic del botón flotante tiene que abrir
 * la modal sí o sí. Por eso el inicio es defensivo: si el script corre
 * antes de que el DOM esté listo, reintenta en DOMContentLoaded; cada
 * paso (sincronizar estados, espejar mensajes, abrir, cerrar, ir al chat
 * completo) está protegido para que un fallo en uno no bloquee la
 * apertura; y hay un respaldo delegado en el documento que abre/cierra
 * la modal aunque el listener directo no se haya atado. "Abrir chat
 * completo" también tiene respaldo: si window.show no existe o falla,
 * muestra #consultPage directamente.
 *
 * MAXIMIZAR (PR #39, rebase 2026-12-09 sobre master 8a2b7720): la modal se
 * puede maximizar con #avatarFloatMaximize; en vista maximizada se muestra
 * el avatar grande de cuerpo entero (.avatar-float-hero, DPIA_AVATAR_SRC).
 *
 * VISOR DE CARA (2026-12-09, corrección de Mauricio): al tocar el botón
 * flotante o el avatar pequeño de la cabecera se abre SOLO la cara grande
 * (#avatarFaceViewer, cabeza + hombros de avatar-asistente-cara-grande.js,
 * fondo blanco), SIN chat debajo. El visor lleva un botón "Abrir chat"
 * debajo de la cara que cierra el visor y abre la modal de chat
 * existente (open()). Antes el botón abría la modal de chat
 * y la cabecera abría la vista maximizada de cuerpo entero. La modal de
 * chat (#avatarFloatModal) sigue existiendo con su chat, y su vista
 * maximizada sigue mostrando el cuerpo entero; solo cambió el punto de
 * entrada del botón flotante, que ahora es el visor de cara.
 * TODOS LOS AVATARES (2026-12-09, reporte de Mauri): el visor se abre
 * desde CUALQUIER avatar — botón flotante, anillo de la cabecera, orbe
 * de Consultar (.consult-art) y logo del agente (.agent-logo) — con el
 * mismo visor. El clic se ata delegado en el documento (cubre los
 * avatares creados dinámicamente, como el logo del agente) y con
 * bindAvatarTriggers() para teclado (Enter/Espacio). Los dos últimos
 * eran <div> sin listener y no hacían nada al tocarlos.
 * DIMENSIONES DEL VISOR (2026-12-09): es una modal centrada de ~1/4
 * de pantalla (tarjeta blanca de 380 px en PC, con fondo oscuro
 * detrás), como la modal de Dam y como la modal de chat. ANTES era
 * inset:0 a pantalla completa y quedaba horrible.
 * ARREGLO LOOP (2026-12-09): la página se quedaba en negro y el clic no
 * se capturaba porque syncState() escribía data-activity / data-active
 * en el botón y en la modal, y el MutationObserver observaba todo
 * document.body para esos mismos atributos. Cada escritura volvía a
 * disparar el observador, que volvía a escribir, en un bucle de
 * microtareas que dejaba el hilo principal sin responder (sin pintar,
 * sin clics). El arreglo: syncState solo escribe cuando el valor cambió
 * de verdad, el callback ignora las mutaciones del propio botón/modal
 * (son salidas, no fuentes), y hay guarda de reentrada e init
 * idempotente. Además todo el inicio está envuelto para que un fallo
 * del avatar nunca pueda romper la página. */
(() => {
 try {
  // Respaldo delegado (se registra siempre, aunque init falle): si el
  // listener directo no corrió, el clic en el documento igual abre el
  // visor de cara o lo cierra. Los listeners directos hacen
  // stopPropagation, así que cuando funcionan el respaldo no se dispara
  // dos veces. El botón flotante abre el VISOR DE CARA (solo la cara
  // grande, sin chat), no la modal de chat.
  if (!window.__DPIA_AVATAR_FLOAT_DELEGATED__) {
  window.__DPIA_AVATAR_FLOAT_DELEGATED__ = true;
  document.addEventListener('click', (e) => {
    const btn = document.getElementById('avatarFloatBtn');
    const modal = document.getElementById('avatarFloatModal');
    const viewer = document.getElementById('avatarFaceViewer');
    if (!btn || !e.target) return;
    try {
      if (btn.contains(e.target) && (!viewer || viewer.hidden)) {
        if (viewer) viewer.hidden = false;
        btn.hidden = true;
        btn.setAttribute('aria-expanded', 'true');
      } else if ((!viewer || viewer.hidden) && e.target.closest && e.target.closest('.consult-art, .agent-logo')) {
        // CUALQUIER avatar abre el mismo visor de cara: el orbe de
        // Consultar y el logo del agente eran <div> sin listener y no
        // hacían nada al tocarlos (reporte de Mauri 2026-12-09). El
        // clic delegado cubre también los creados dinámicamente (el
        // logo del agente se crea al abrir Mi agente). Si la modal de
        // chat estaba abierta, se cierra primero, igual que al tocar
        // el anillo de la cabecera.
        try {
          if (modal && !modal.hidden) {
            modal.hidden = true;
            modal.classList.remove('avatar-float-modal--maximized');
            const mx = document.getElementById('avatarFloatMaximize');
            if (mx) { mx.setAttribute('aria-expanded', 'false'); mx.setAttribute('aria-label', 'Maximizar'); mx.title = 'Maximizar'; mx.textContent = '⛶'; }
          }
        } catch (_) {}
        if (viewer) viewer.hidden = false;
        btn.hidden = true;
        btn.setAttribute('aria-expanded', 'true');
      } else if (viewer && !viewer.hidden && e.target.closest && e.target.closest('#avatarFaceViewerOpenChat')) {
        // Respaldo delegado del botón "Abrir chat": cierra el visor y
        // abre la modal de chat existente (el listener directo hace lo
        // mismo con mirrorMessages; este solo cubre si ese no corrió).
        viewer.hidden = true;
        if (modal) modal.hidden = false;
        btn.hidden = true;
        btn.setAttribute('aria-expanded', 'true');
      } else if (viewer && !viewer.hidden && (e.target === viewer || (e.target.closest && e.target.closest('#avatarFaceViewerClose')))) {
        viewer.hidden = true;
        btn.hidden = false;
        btn.setAttribute('aria-expanded', 'false');
      } else if (modal && e.target.closest && e.target.closest('#avatarFloatClose') && !modal.hidden) {
        modal.hidden = true;
        btn.hidden = false;
        btn.setAttribute('aria-expanded', 'false');
        try {
          modal.classList.remove('avatar-float-modal--maximized');
          const mx = document.getElementById('avatarFloatMaximize');
          if (mx) { mx.setAttribute('aria-expanded', 'false'); mx.setAttribute('aria-label', 'Maximizar'); mx.title = 'Maximizar'; mx.textContent = '⛶'; }
        } catch (_) {}
      }
    } catch (_) { /* el clic no debe romper nunca la página */ }
  });
  }
  // Teclado para los avatares que son <div> (orbe de Consultar, logo
  // del agente): Enter o Espacio con el foco en ellos abre el mismo
  // visor de cara. Delegado, así cubre los creados dinámicamente.
  if (!window.__DPIA_AVATAR_FLOAT_AVATAR_KEYS__) {
  window.__DPIA_AVATAR_FLOAT_AVATAR_KEYS__ = true;
  document.addEventListener('keydown', (e) => {
    if (!e || (e.key !== 'Enter' && e.key !== ' ')) return;
    const t = (e.target && e.target.closest) ? e.target.closest('.consult-art, .agent-logo') : null;
    if (!t) return;
    const viewer = document.getElementById('avatarFaceViewer');
    const btn = document.getElementById('avatarFloatBtn');
    if (!viewer || !btn || !viewer.hidden) return;
    e.preventDefault();
    try { viewer.hidden = false; } catch (_) {}
    try { btn.hidden = true; btn.setAttribute('aria-expanded', 'true'); } catch (_) {}
  });
  }

  function init() {
    const btn = document.getElementById('avatarFloatBtn');
    const modal = document.getElementById('avatarFloatModal');
    const messages = document.getElementById('avatarFloatMessages');
    const form = document.getElementById('avatarFloatForm');
    const input = document.getElementById('avatarFloatInput');
    const status = document.getElementById('avatarFloatStatus');
    if (!btn || !modal) return false;
    // Idempotente: si el script se carga dos veces, no atar los
    // listeners dos veces (un clic = una apertura, no dos).
    // Va DESPUÉS del chequeo de existencia: si aún no hay botón,
    // init debe devolver false para que reintente en DOMContentLoaded.
    if (window.__DPIA_AVATAR_FLOAT_INIT__) return true;
    window.__DPIA_AVATAR_FLOAT_INIT__ = true;

    // TODOS LOS AVATARES abren el mismo visor de cara: orbe de
    // Consultar (.consult-art, index.html) y logo del agente
    // (.agent-logo, agent.js, creado dinámicamente). Son <div>, así
    // que acá se les da semántica de botón y listener directo; el
    // respaldo delegado en el documento (arriba) cubre los que se
    // creen después de init. Idempotente por elemento
    // (dataset.avatarViewerBound): un clic = una apertura. No toca
    // data-activity/data-active: no interfiere con el arreglo loop
    // (PR #40) ni con la lógica de estados.
    function bindAvatarTriggers() {
      try {
        document.querySelectorAll('.consult-art, .agent-logo').forEach((el) => {
          if (!el || el.dataset.avatarViewerBound) return;
          el.dataset.avatarViewerBound = '1';
          try { if (!el.hasAttribute('role')) el.setAttribute('role', 'button'); } catch (_) {}
          try { if (!el.hasAttribute('tabindex')) el.tabIndex = 0; } catch (_) {}
          try { if (!el.hasAttribute('aria-label')) el.setAttribute('aria-label', 'Ver avatar más grande'); } catch (_) {}
          try { if (!el.hasAttribute('title')) el.title = 'Ver avatar más grande'; } catch (_) {}
          try { el.addEventListener('click', openFaceViewer); } catch (_) {}
        });
      } catch (_) {}
    }
    bindAvatarTriggers();
    // El logo del agente se crea al abrir Mi agente (después de init):
    // observar solo altas de nodos y atar los nuevos avatares. Solo
    // observa childList (no atributos): no escribe data-activity ni
    // data-active, así no puede re-disparar el MutationObserver de
    // estados ni el bucle del PR #40.
    try {
      if (document.body && !window.__DPIA_AVATAR_FLOAT_TRIGGERS_OBSERVED__) {
        window.__DPIA_AVATAR_FLOAT_TRIGGERS_OBSERVED__ = true;
        new MutationObserver(() => { try { bindAvatarTriggers(); } catch (_) {} }).observe(document.body, { subtree: true, childList: true });
      }
    } catch (_) {}

    // Cara recortada (avatar-asistente-cara.js): en los círculos pequeños
    // (botón minimizado, cabecera de la modal, orbe de Consultar) solo se
    // muestra la cara, no el cuerpo entero. La imagen real vive embebida
    // como data URI porque el conector de GitHub no sube binarios; las
    // plantillas apuntan a la ruta canónica
    // /static/images/avatar-asistente-cara.jpg para cuando el archivo exista.
    // DPIA_AVATAR_SRC (cuerpo entero, avatar-asistente.js) queda solo como
    // respaldo y para un futuro avatar grande; ningún círculo lo usa.
    const faceSrc = window.DPIA_AVATAR_CARA_SRC || window.DPIA_AVATAR_SRC;
    if (faceSrc) {
      try {
        document.querySelectorAll('img.avatar-img').forEach((img) => {
          img.src = faceSrc;
          // Marcar de dónde viene la imagen: si es la cara recortada
          // ('cara') se ve tal cual; si falta y cayó al cuerpo entero
          // ('cuerpo'), el CSS la amplía (scale) para que en el círculo
          // se vea solo la cara y nunca el cuerpo entero achicado.
          img.dataset.avatarCrop = window.DPIA_AVATAR_CARA_SRC ? 'cara' : 'cuerpo';
        });
      } catch (_) {}
    }
    // Visor grande de la cara (#avatarFaceViewer): SOLO la cara grande
    // (cabeza + hombros, fondo blanco), sin chat debajo. Su img NO lleva
    // clase avatar-img a propósito: el bucle de arriba pone la cara
    // ajustada en los círculos pequeños y no debe tocar el visor.
    const viewer = document.getElementById('avatarFaceViewer');
    const viewerImg = document.getElementById('avatarFaceViewerImg');
    try {
      const faceLargeSrc = window.DPIA_AVATAR_CARA_GRANDE_SRC || faceSrc;
      if (viewerImg && faceLargeSrc) viewerImg.src = faceLargeSrc;
    } catch (_) {}
    function openFaceViewer(e) {
      if (e) e.stopPropagation();
      try { if (viewer) viewer.hidden = false; } catch (_) {}
      try { btn.hidden = true; btn.setAttribute('aria-expanded', 'true'); } catch (_) {}
      // El botón flotante ya no abre la modal de chat (open(), PR #48),
      // así que syncState() no corría al tocarlo: al abrir/cerrar el
      // visor se evalúa igual si el loop debe pausarse (trabajando) o
      // reanudarse (en espera). syncState es declaración de función y
      // se eleva, igual que open() en openChatFromViewer.
      try { syncState(); } catch (_) {}
    }
    function closeFaceViewer(e) {
      if (e) e.stopPropagation();
      try { if (viewer) viewer.hidden = true; } catch (_) {}
      try { btn.hidden = false; btn.setAttribute('aria-expanded', 'false'); btn.focus(); } catch (_) {}
      try { syncState(); } catch (_) {}
    }
    try { document.getElementById('avatarFaceViewerClose')?.addEventListener('click', closeFaceViewer); } catch (_) {}
    // Botón "Abrir chat" del visor (debajo de la cara): cierra el visor
    // y abre la modal de chat existente reutilizando open() — no duplica
    // lógica de chat. Al cerrar esa modal se vuelve al círculo flotante
    // (close()), nunca se reabre el visor. open() está declarada más
    // abajo en init; las declaraciones de función se elevan (hoisting).
    function openChatFromViewer(e) {
      if (e) e.stopPropagation();
      try { if (viewer) viewer.hidden = true; } catch (_) {}
      try { open(); } catch (_) {}
    }
    try { document.getElementById('avatarFaceViewerOpenChat')?.addEventListener('click', openChatFromViewer); } catch (_) {}
    try { viewer?.addEventListener('click', (e) => { if (e && e.target === viewer) closeFaceViewer(); }); } catch (_) {}
    // VIDEO EN LOOP (PR avatar-video-loop): en los círculos pequeños
    // el video mudo de 6 s reemplaza a la imagen fija (misma clase y
    // tamaño), con la imagen como respaldo si el video falla. No se
    // toca el MutationObserver ni la lógica de estados: el observador
    // solo mira data-activity/data-active, no la lista de hijos, así
    // que cambiar img por video no lo dispara. Con
    // prefers-reduced-motion no hay video: queda la imagen fija.
    const loopVideos = [];
    try {
      if (window.DPIA_AVATAR_LOOP && window.DPIA_AVATAR_LOOP.available && window.DPIA_AVATAR_LOOP.available()) {
        document.querySelectorAll('img.avatar-img').forEach((img) => {
          const v = window.DPIA_AVATAR_LOOP.upgradeImg(img);
          if (v) loopVideos.push(v);
        });
      }
    } catch (_) {}
    // Maximizar (PR #39): botón en la cabecera de la modal. El héroe
    // muestra el avatar grande de cuerpo entero CON FONDO BLANCO
    // (DPIA_AVATAR_BLANCO_SRC, avatar-asistente-blanco.js), nunca la
    // cara recortada: su img no tiene clase avatar-img, así el bucle
    // de arriba que pone la cara en los círculos pequeños no lo toca.
    const maximizeBtn = document.getElementById('avatarFloatMaximize');
    const heroImg = document.getElementById('avatarFloatHeroImg');
    try {
      const fullSrc = window.DPIA_AVATAR_BLANCO_SRC || window.DPIA_AVATAR_SRC || '/static/images/avatar-asistente-fondo-blanco.jpg';
      if (heroImg && fullSrc) heroImg.src = fullSrc;
    } catch (_) {}
    function setMaximized(on) {
      try {
        modal.classList.toggle('avatar-float-modal--maximized', on);
        modal.setAttribute('aria-modal', on ? 'true' : 'false');
        if (maximizeBtn) {
          maximizeBtn.setAttribute('aria-expanded', String(on));
          maximizeBtn.setAttribute('aria-label', on ? 'Restaurar tamaño' : 'Maximizar');
          maximizeBtn.title = on ? 'Restaurar tamaño' : 'Maximizar';
          maximizeBtn.textContent = on ? '🗗' : '⛶';
        }
      } catch (_) {}
    }
    function isMaximized() { try { return modal.classList.contains('avatar-float-modal--maximized'); } catch (_) { return false; } }
    try { maximizeBtn?.addEventListener('click', (e) => { if (e) e.stopPropagation(); setMaximized(!isMaximized()); }); } catch (_) {}
    // Tocar el avatar pequeño de la cabecera de la modal abre el visor
    // grande de la cara (solo la cara, sin chat). Si la modal de chat
    // estaba abierta, se cierra primero. Antes abría la vista
    // maximizada de cuerpo entero.
    try {
      const modalRing = document.getElementById('avatarFloatModalRing');
      modalRing?.addEventListener('click', (e) => { if (e) e.stopPropagation(); try { close(); } catch (_) {} openFaceViewer(); });
    } catch (_) {}
    const ACTIVITY_LABEL = { running: 'Buscando…', success: 'Listo', error: 'Hubo un error', warning: 'Revisá los resultados' };
    let syncing = false;
    function setAttrIfChanged(el, name, value) {
      // CLAVE anti-loop: solo escribir si el valor cambió. Escribir el
      // mismo valor vuelve a disparar el MutationObserver y el bucle
      // no termina nunca (comprobado: oldValue='running' -> 'running'
      // sigue generando mutación).
      if (value) {
        if (el.dataset[name] !== value) el.dataset[name] = value;
      } else if (el.hasAttribute('data-' + name)) {
        el.removeAttribute('data-' + name);
      }
    }
    function syncState() {
      if (syncing) return;
      syncing = true;
      try {
        // La fuente de actividad es el orbe de Consultar, no el logo del
        // agente (que también tiene clase .consult-art).
        const art = document.querySelector('.consult-art:not(.agent-logo)');
        const logo = document.querySelector('.agent-logo');
        const activity = art ? art.dataset.activity || '' : '';
        const active = logo ? logo.dataset.active || '' : '';
        [btn, modal].forEach((el) => {
          setAttrIfChanged(el, 'activity', activity);
          setAttrIfChanged(el, 'active', active);
        });
        if (status) status.textContent = ACTIVITY_LABEL[activity] || (active === 'true' ? 'Agente activo' : 'En línea');
        // Pausar el loop cuando el avatar trabaja (running/active):
        // el video en espera no debe moverse mientras busca o responde;
        // queda la imagen fija como póster. Al volver a espera, reanudar.
        try {
          const busy = !!activity || active === 'true';
          loopVideos.forEach((v) => {
            if (busy) { if (!v.paused) v.pause(); }
            else if (v.paused && v.readyState >= 2) {
              const pr = v.play();
              if (pr && pr.catch) pr.catch(() => {});
            }
          });
        } catch (_) {}
      } catch (_) {
      } finally { syncing = false; }
    }
    syncState();
    // .agent-logo se crea dinámicamente al abrir Mi agente: observar todo
    // el documento por cambios de data-activity / data-active, pero
    // IGNORAR las mutaciones del propio botón/modal: son salidas de
    // syncState, no fuentes, y atenderlas re-dispararía el bucle.
    try {
      if (document.body) {
        new MutationObserver((records) => {
          if (!records || !records.some((r) => r.target !== btn && r.target !== modal)) return;
          syncState();
        }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['data-activity', 'data-active'] });
      }
    } catch (_) {}

    function mirrorMessages() {
      try {
        if (!messages) return;
        const source = document.getElementById('intentChatMessages');
        messages.replaceChildren();
        if (source && source.children.length) messages.append(...source.cloneNode(true).children);
      } catch (_) {}
    }
    function open(e) {
      if (e) e.stopPropagation();
      try { mirrorMessages(); } catch (_) {}
      modal.hidden = false;
      btn.hidden = true;
      btn.setAttribute('aria-expanded', 'true');
      try { syncState(); } catch (_) {}
      try { input?.focus(); } catch (_) {}
    }
    function close(e) {
      if (e) e.stopPropagation();
      try { setMaximized(false); } catch (_) {}
      modal.hidden = true;
      btn.hidden = false;
      btn.setAttribute('aria-expanded', 'false');
      try { btn.focus(); } catch (_) {}
    }
    // El botón flotante abre el VISOR DE CARA (solo la cara grande, sin
    // chat). La modal de chat (#avatarFloatModal) sigue existiendo y su
    // open() se conserva para abrirla desde el flujo de Consultar.
    btn.addEventListener('click', openFaceViewer);
    document.getElementById('avatarFloatClose')?.addEventListener('click', close);
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      try { if (viewer && !viewer.hidden) { closeFaceViewer(); return; } } catch (_) {}
      if (!modal.hidden) close();
    });

    function showConsultPage() {
      if (typeof window.show === 'function') {
        try { window.show('consultPage'); return; } catch (_) {}
      }
      // Respaldo si window.show no existe o falla: mostrar Consultar
      // directamente, sin depender de app.js.
      try {
        ['onboard', 'home', 'mapPage', 'creditsPage', 'accountPage', 'agentPage'].forEach((id) => {
          const page = document.getElementById(id);
          if (page) page.hidden = true;
        });
        const consult = document.getElementById('consultPage');
        if (consult) consult.hidden = false;
        const nav = document.getElementById('nav');
        if (nav) nav.hidden = false;
        if (typeof window.scrollTo === 'function') window.scrollTo(0, 0);
      } catch (_) {}
    }
    function openPage(tabId) {
      close();
      showConsultPage();
      try { if (tabId) document.getElementById(tabId)?.click(); } catch (_) {}
    }
    document.getElementById('avatarFloatOpenChat')?.addEventListener('click', () => openPage('queryCurrentTab'));
    document.getElementById('avatarFloatOpenHistory')?.addEventListener('click', () => openPage('queryHistoryTab'));

    // Enviar reutilizando el flujo existente: el campo de chat de intención
    // cuando está visible, si no el campo de consulta, y el botón Enviar
    // (#preparePrompt) que ya maneja intent-chat-gate / queries.js.
    form?.addEventListener('submit', (e) => {
      e.preventDefault();
      const text = input?.value.trim();
      if (!text) return;
      const chatInput = document.getElementById('intentChatInput');
      const prompt = document.getElementById('promptText');
      const send = document.getElementById('preparePrompt');
      const field = (chatInput && !chatInput.hidden) ? chatInput : prompt;
      if (field) field.value = text;
      if (send && !send.hidden && !send.disabled) {
        close();
        send.click();
      } else {
        // Sin botón de envío disponible: dejar el texto cargado en Consultar.
        close();
        showConsultPage();
        try { field?.focus(); } catch (_) {}
      }
      if (input) input.value = '';
    });
    return true;
  }

  function tryInit() {
    if (!document.body) return false;
    try { return init(); } catch (_) { return false; }
  }
  // El script se carga al final del body, así que el DOM ya existe; si
  // alguna vez se mueve al <head>, el reintento en DOMContentLoaded
  // ata los listeners cuando los elementos ya están.
  if (!tryInit() && document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', tryInit);
  }
 } catch (_) { /* el avatar nunca debe romper la página */ }
})();
