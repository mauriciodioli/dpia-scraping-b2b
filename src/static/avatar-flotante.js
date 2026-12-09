/* Avatar flotante B2B: botón circular + modal de chat (~1/4 de pantalla).
 * Un solo avatar para todos los clientes, imagen fija (ver
 * avatar-asistente.js). Sin HeyGen en vivo y sin backend nuevo: el envío
 * reutiliza el flujo existente (#promptText / #intentChatInput +
 * #preparePrompt) y el historial sigue en Consultar.
 *
 * ESTADOS (no se tocó la lógica original): el fondo del avatar conserva
 * los estados del logo anterior. Este archivo solo COPIA, con un
 * MutationObserver, data-activity del orbe de consulta (.consult-art,
 * queries.js setQueryArtState: running/success/error/warning, con giro
 * query-symbol-spin) y data-active del logo del agente (.agent-logo,
 * agent.js: "true" cuando el agente está active/running) al botón
 * flotante y a la modal. Los colores son los mismos de styles.css. */
(() => {
  const btn = document.getElementById('avatarFloatBtn');
  const modal = document.getElementById('avatarFloatModal');
  const messages = document.getElementById('avatarFloatMessages');
  const form = document.getElementById('avatarFloatForm');
  const input = document.getElementById('avatarFloatInput');
  const status = document.getElementById('avatarFloatStatus');
  if (!btn || !modal) return;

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
    document.querySelectorAll('img.avatar-img').forEach((img) => { img.src = faceSrc; });
  }

  const maximizeBtn = document.getElementById('avatarFloatMaximize');
  const heroImg = document.getElementById('avatarFloatHeroImg');
  // Avatar grande de cuerpo entero para la vista maximizada: usa
  // DPIA_AVATAR_SRC (avatar-asistente.js), nunca la cara recortada.
  // El img del héroe no tiene clase avatar-img, así el bucle de arriba
  // que pone la cara en los círculos pequeños no lo toca.
  const fullSrc = window.DPIA_AVATAR_SRC || '/static/images/avatar-asistente.jpg';
  if (heroImg && fullSrc) heroImg.src = fullSrc;

  function setMaximized(on) {
    modal.classList.toggle('avatar-float-modal--maximized', on);
    modal.setAttribute('aria-modal', on ? 'true' : 'false');
    if (maximizeBtn) {
      maximizeBtn.setAttribute('aria-expanded', String(on));
      maximizeBtn.setAttribute('aria-label', on ? 'Restaurar tamaño' : 'Maximizar');
      maximizeBtn.title = on ? 'Restaurar tamaño' : 'Maximizar';
      maximizeBtn.textContent = on ? '🗗' : '⛶';
    }
  }
  function isMaximized() { return modal.classList.contains('avatar-float-modal--maximized'); }
  maximizeBtn?.addEventListener('click', () => setMaximized(!isMaximized()));

  const ACTIVITY_LABEL = { running: 'Buscando…', success: 'Listo', error: 'Hubo un error', warning: 'Revisá los resultados' };
  function syncState() {
    const art = document.querySelector('.consult-art');
    const logo = document.querySelector('.agent-logo');
    const activity = art ? art.dataset.activity || '' : '';
    const active = logo ? logo.dataset.active || '' : '';
    [btn, modal].forEach((el) => {
      if (activity) el.dataset.activity = activity; else delete el.dataset.activity;
      if (active) el.dataset.active = active; else delete el.dataset.active;
    });
    if (status) status.textContent = ACTIVITY_LABEL[activity] || (active === 'true' ? 'Agente activo' : 'En línea');
  }
  syncState();
  // .agent-logo se crea dinámicamente al abrir Mi agente: observar todo
  // el documento por cambios de data-activity / data-active.
  new MutationObserver(syncState).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['data-activity', 'data-active'] });

  function mirrorMessages() {
    if (!messages) return;
    const source = document.getElementById('intentChatMessages');
    messages.replaceChildren();
    if (source && source.children.length) messages.append(...source.cloneNode(true).children);
  }
  function open() {
    mirrorMessages();
    modal.hidden = false;
    btn.hidden = true;
    btn.setAttribute('aria-expanded', 'true');
    syncState();
    input?.focus();
  }
  function close() {
    setMaximized(false);
    modal.hidden = true;
    btn.hidden = false;
    btn.setAttribute('aria-expanded', 'false');
    btn.focus();
  }
  btn.addEventListener('click', open);
  document.getElementById('avatarFloatClose')?.addEventListener('click', close);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !modal.hidden) close(); });

  function openPage(tabId) {
    close();
    if (typeof window.show === 'function') window.show('consultPage');
    if (tabId) document.getElementById(tabId)?.click();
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
      if (typeof window.show === 'function') window.show('consultPage');
      field?.focus();
    }
    if (input) input.value = '';
  });
})();
