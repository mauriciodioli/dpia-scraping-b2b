(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const canvas = $('officeCanvas');
  const ctx = canvas.getContext('2d');
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  // --- Geometría isométrica -------------------------------------------------
  const TW = 64, TH = 32, ROOM = 6, GAP = 1, WALL = 46;
  const iso = (gx, gy, z = 0) => ({ x: (gx - gy) * TW / 2, y: (gx + gy) * TH / 2 - z });

  const ROLE_KINDS = {
    recepcion: ['atencion'], ventas: ['calificacion', 'derivacion', 'venta'], cobranzas: ['link_pago', 'cobro'],
    auditoria: ['auditoria', 'alerta'], pedidos: ['pedido'], soporte: ['atencion'], agenda: ['turno'], gerencia: [],
  };
  const DEMO_TEXT = {
    atencion: ['Respondió por WhatsApp a un interesado', 'Contestó dudas sobre el plan familiar', 'Dio la bienvenida a un contacto nuevo'],
    calificacion: ['Calificó un interesado: listo para comprar', 'Detectó un interesado con presupuesto'],
    derivacion: ['Derivó una venta caliente a un vendedor', 'Pasó la conversación a un humano'],
    venta: ['Se cerró una venta del plan individual', 'Venta confirmada por el vendedor'],
    link_pago: ['Envió el link de pago del micrositio', 'Reenvió el link de pago a un cliente'],
    cobro: ['Se acreditó un pago con link', 'Cobro registrado del primer mes'],
    auditoria: ['Revisó una llamada: guion completo', 'Revisó una llamada: buen cierre'],
    alerta: ['Alerta: faltó leer las condiciones', 'Alerta: objeción de precio sin responder'],
    pedido: ['Tomó un pedido nuevo', 'Confirmó la entrega de un pedido'],
    turno: ['Agendó un turno para mañana', 'Reprogramó una cita'],
  };
  const SHORT = {
    atencion: 'Atendiendo…', calificacion: 'Calificando…', derivacion: '¡A un vendedor!', venta: '¡Venta!',
    link_pago: 'Link enviado', cobro: '¡Cobrado!', auditoria: 'Revisando…', alerta: '¡Ojo!', pedido: 'Pedido nuevo', turno: 'Turno agendado',
  };

  const state = {
    catalog: null, office: null, authed: false, demo: true, events: [], totals: {}, lastId: 0,
    selected: null, focusIndex: 0, active: {}, layout: [], view: { scale: 1, ox: 0, oy: 0 },
    demoTimer: null, pollTimer: null,
  };

  // --- Utilidades -----------------------------------------------------------
  function shade(hex, f) {
    const n = parseInt(hex.slice(1), 16);
    let r = n >> 16, g = (n >> 8) & 255, b = n & 255;
    if (f >= 0) { r += (255 - r) * f; g += (255 - g) * f; b += (255 - b) * f; }
    else { r *= 1 + f; g *= 1 + f; b *= 1 + f; }
    return `rgb(${r | 0},${g | 0},${b | 0})`;
  }
  const roleOf = room => (state.catalog && state.catalog.roles[room.role]) || { label: room.role, color: '#888888', desc: '' };
  const timeLabel = iso8601 => {
    const date = iso8601 ? new Date(iso8601) : new Date();
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  };

  // --- Distribución de salas ------------------------------------------------
  function computeLayout() {
    const rooms = state.office ? state.office.rooms : [];
    const narrow = canvas.getBoundingClientRect().width < 600;
    const cols = rooms.length <= 3 ? rooms.length : Math.ceil(rooms.length / 2);
    state.layout = rooms.map((room, i) => {
      // En pantallas angostas las salas se escalonan en diagonal para ocupar el alto del celular.
      const c = narrow ? Math.ceil(i / 2) : i % cols, r = narrow ? Math.floor(i / 2) : Math.floor(i / cols);
      const x0 = c * (ROOM + GAP), y0 = r * (ROOM + GAP);
      return { room, c, r, x0, y0, x1: x0 + ROOM, y1: y0 + ROOM };
    }).sort((a, b) => (a.c + a.r) - (b.c + b.r) || a.c - b.c);
    fit();
  }

  function fit() {
    const rect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(rect.width * dpr));
    canvas.height = Math.max(1, Math.round(rect.height * dpr));
    if (!state.layout.length) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const box of state.layout) {
      for (const [gx, gy, z] of [[box.x0, box.y0, WALL + 30], [box.x1, box.y0, WALL], [box.x0, box.y1, WALL], [box.x1, box.y1, -34]]) {
        const p = iso(gx, gy, z);
        minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x); minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
      }
    }
    const pad = 24 * dpr;
    const scale = Math.min((canvas.width - pad * 2) / (maxX - minX), (canvas.height - pad * 2) / (maxY - minY), 1.6 * dpr);
    state.view = { scale, ox: (canvas.width - (maxX - minX) * scale) / 2 - minX * scale, oy: (canvas.height - (maxY - minY) * scale) / 2 - minY * scale };
  }

  // --- Dibujo ---------------------------------------------------------------
  function poly(points, fill, stroke) {
    ctx.beginPath();
    points.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
    ctx.closePath();
    ctx.fillStyle = fill; ctx.fill();
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.stroke(); }
  }

  function box(gx, gy, w, d, h, color, z = 0) {
    poly([iso(gx, gy, z + h), iso(gx + w, gy, z + h), iso(gx + w, gy + d, z + h), iso(gx, gy + d, z + h)], shade(color, 0.15));
    poly([iso(gx, gy + d, z), iso(gx + w, gy + d, z), iso(gx + w, gy + d, z + h), iso(gx, gy + d, z + h)], shade(color, -0.12));
    poly([iso(gx + w, gy, z), iso(gx + w, gy + d, z), iso(gx + w, gy + d, z + h), iso(gx + w, gy, z + h)], shade(color, -0.28));
  }

  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }

  function bubble(x, y, text, color) {
    ctx.font = '700 12px Inter, "Segoe UI", Arial, sans-serif';
    const w = ctx.measureText(text).width + 18, h = 24;
    roundRect(x - w / 2, y - h - 10, w, h, 10);
    ctx.fillStyle = '#ffffff'; ctx.fill();
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x - 5, y - 10); ctx.lineTo(x, y - 2); ctx.lineTo(x + 5, y - 10); ctx.closePath();
    ctx.fillStyle = '#ffffff'; ctx.fill();
    ctx.fillStyle = '#17132e'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(text, x, y - h / 2 - 10);
  }

  function person(gx, gy, color, t, busy) {
    const base = iso(gx, gy);
    const bob = reduceMotion.matches ? 0 : Math.sin(t / (busy ? 140 : 600) + gx) * (busy ? 2 : 1.2);
    ctx.fillStyle = 'rgba(0,0,0,.22)';
    ctx.beginPath(); ctx.ellipse(base.x, base.y, 11, 5, 0, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = color;
    roundRect(base.x - 9, base.y - 30 + bob, 18, 26, 8); ctx.fill();
    ctx.fillStyle = '#f1c7a6';
    ctx.beginPath(); ctx.arc(base.x, base.y - 38 + bob, 8, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = shade(color, -0.45);
    ctx.beginPath(); ctx.arc(base.x, base.y - 41 + bob, 8, Math.PI, Math.PI * 2); ctx.fill();
    return { x: base.x, y: base.y - 48 + bob };
  }

  function drawBoard(b, color) {
    // Pizarra sobre la pared izquierda con barras de contactos, ventas y cobros.
    const gx = b.x0, gy0 = b.y0 + 1.2, gy1 = b.y0 + 4.8, z0 = 12, z1 = WALL - 6;
    poly([iso(gx, gy0, z0), iso(gx, gy1, z0), iso(gx, gy1, z1), iso(gx, gy0, z1)], '#ffffff', shade(color, 0.2));
    const values = metrics();
    const list = [[values.contacts, '#40b7d8'], [values.sales, '#5c30e9'], [values.payments, '#ffbb29']];
    const max = Math.max(1, ...list.map(v => v[0]));
    list.forEach(([value, barColor], i) => {
      const gy = gy0 + 0.5 + i * 1.15, height = 4 + (value / max) * (z1 - z0 - 10);
      poly([iso(gx, gy, z0 + 3), iso(gx, gy + 0.7, z0 + 3), iso(gx, gy + 0.7, z0 + 3 + height), iso(gx, gy, z0 + 3 + height)], barColor);
    });
  }

  function drawRoom(b, t) {
    const color = roleOf(b.room).color;
    // Piso con baldosas
    for (let i = 0; i < ROOM; i++) for (let j = 0; j < ROOM; j++) {
      const tone = (i + j) % 2 ? 0.86 : 0.8;
      poly([iso(b.x0 + i, b.y0 + j), iso(b.x0 + i + 1, b.y0 + j), iso(b.x0 + i + 1, b.y0 + j + 1), iso(b.x0 + i, b.y0 + j + 1)], shade(color, tone));
    }
    // Paredes del fondo
    poly([iso(b.x0, b.y0), iso(b.x1, b.y0), iso(b.x1, b.y0, WALL), iso(b.x0, b.y0, WALL)], shade(color, 0.55));
    poly([iso(b.x0, b.y0), iso(b.x0, b.y1), iso(b.x0, b.y1, WALL), iso(b.x0, b.y0, WALL)], shade(color, 0.4));
    poly([iso(b.x0, b.y0, WALL), iso(b.x1, b.y0, WALL), iso(b.x1, b.y0, WALL + 4), iso(b.x0, b.y0, WALL + 4)], shade(color, -0.2));
    poly([iso(b.x0, b.y0, WALL), iso(b.x0, b.y1, WALL), iso(b.x0, b.y1, WALL + 4), iso(b.x0, b.y0, WALL + 4)], shade(color, -0.3));
    // Ventana
    poly([iso(b.x0 + 3.6, b.y0, 16), iso(b.x0 + 5.2, b.y0, 16), iso(b.x0 + 5.2, b.y0, 36), iso(b.x0 + 3.6, b.y0, 36)], '#bfe6f5', '#ffffff');

    const active = state.active[b.room.key];
    const busy = active && active.until > t;
    if (b.room.role === 'gerencia') drawBoard(b, color);
    // Planta
    box(b.x0 + 0.4, b.y1 - 1.1, 0.7, 0.7, 10, '#b5835a');
    ctx.fillStyle = '#2fb67c';
    const leaf = iso(b.x0 + 0.75, b.y1 - 0.75, 22);
    ctx.beginPath(); ctx.arc(leaf.x, leaf.y, 10, 0, Math.PI * 2); ctx.fill();
    // Escritorio, monitor y agente
    box(b.x0 + 2.2, b.y0 + 1.6, 2.4, 1.1, 16, '#8a6a4f');
    box(b.x0 + 3, b.y0 + 1.75, 0.9, 0.18, 14, busy && Math.floor(t / 180) % 2 ? '#40b7d8' : '#2b2b3d', 16);
    const head = person(b.x0 + 3.45, b.y0 + 3.6, color, t, busy);
    b.bubble = busy ? { x: head.x, y: head.y, text: active.text, color } : null;
  }

  function drawLabel(b) {
    const color = roleOf(b.room).color;
    if (b.bubble) bubble(b.bubble.x, b.bubble.y, b.bubble.text, b.bubble.color);
    const selected = state.selected === b.room.key;
    const focused = state.layout[state.focusIndex] === b;
    const front = iso(b.x1, b.y1);
    ctx.font = '800 13px Inter, "Segoe UI", Arial, sans-serif';
    const label = b.room.name, w = ctx.measureText(label).width + 22;
    roundRect(front.x - w / 2, front.y + 8, w, 24, 12);
    ctx.fillStyle = selected ? color : '#17132e'; ctx.fill();
    if (focused && document.activeElement === canvas) { ctx.strokeStyle = '#ffbb29'; ctx.lineWidth = 3; ctx.stroke(); }
    ctx.fillStyle = '#ffffff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(label, front.x, front.y + 20);
    if (selected) {
      ctx.strokeStyle = color; ctx.lineWidth = 3;
      ctx.beginPath();
      [iso(b.x0, b.y0), iso(b.x1, b.y0), iso(b.x1, b.y1), iso(b.x0, b.y1)].forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
      ctx.closePath(); ctx.stroke();
    }
  }

  function draw(t) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(state.view.scale, 0, 0, state.view.scale, state.view.ox, state.view.oy);
    for (const b of state.layout) drawRoom(b, t);
    for (const b of state.layout) drawLabel(b);
  }

  let lastStatic = 0;
  function loop(t) {
    if (!reduceMotion.matches || t - lastStatic > 1000) { draw(t); lastStatic = t; }
    requestAnimationFrame(loop);
  }

  // --- Interacción con la maqueta -------------------------------------------
  function roomAt(clientX, clientY) {
    const rect = canvas.getBoundingClientRect(), dpr = canvas.width / rect.width;
    const sx = ((clientX - rect.left) * dpr - state.view.ox) / state.view.scale;
    const sy = ((clientY - rect.top) * dpr - state.view.oy) / state.view.scale;
    const gx = (sy / (TH / 2) + sx / (TW / 2)) / 2, gy = (sy / (TH / 2) - sx / (TW / 2)) / 2;
    return state.layout.find(b => gx >= b.x0 && gx <= b.x1 && gy >= b.y0 && gy <= b.y1);
  }
  canvas.tabIndex = 0;
  canvas.addEventListener('click', e => { const b = roomAt(e.clientX, e.clientY); select(b ? b.room.key : null); });
  canvas.addEventListener('mousemove', e => { canvas.style.cursor = roomAt(e.clientX, e.clientY) ? 'pointer' : 'default'; });
  canvas.addEventListener('keydown', e => {
    if (!state.layout.length) return;
    if (['ArrowRight', 'ArrowDown'].includes(e.key)) state.focusIndex = (state.focusIndex + 1) % state.layout.length;
    else if (['ArrowLeft', 'ArrowUp'].includes(e.key)) state.focusIndex = (state.focusIndex - 1 + state.layout.length) % state.layout.length;
    else if (e.key === 'Enter' || e.key === ' ') select(state.layout[state.focusIndex].room.key);
    else if (e.key === 'Escape') select(null);
    else return;
    e.preventDefault();
  });
  new ResizeObserver(() => computeLayout()).observe(canvas);

  function select(key) {
    state.selected = key;
    const room = state.office.rooms.find(r => r.key === key);
    $('roomDetail').hidden = !room;
    if (!room) return;
    showTab('live');
    const role = roleOf(room);
    $('roomName').textContent = room.name;
    $('roomDot').style.background = role.color;
    $('roomRole').textContent = role.label + ' · ' + role.desc;
    $('roomSkills').replaceChildren(...(room.skills.length ? room.skills : ['sin skills']).map(skill => {
      const chip = document.createElement('span');
      chip.textContent = state.catalog.skills[skill] ? state.catalog.skills[skill].label : skill;
      return chip;
    }));
    renderEvents($('roomEvents'), state.events.filter(e => e.room_key === key).slice(-8));
  }
  $('closeRoom').addEventListener('click', () => select(null));
  $('officeHint').textContent = 'Tocá una sala para ver qué hace su agente.';

  // --- Actividad ------------------------------------------------------------
  function metrics() {
    const totals = state.totals;
    return {
      contacts: (totals.atencion || 0) + (totals.calificacion || 0),
      sales: (totals.venta || 0) + (totals.pedido || 0) + (totals.turno || 0),
      payments: totals.cobro || 0,
      alerts: totals.alerta || 0,
    };
  }

  function renderMetrics() {
    const m = metrics();
    $('mContacts').textContent = m.contacts; $('mSales').textContent = m.sales;
    $('mPayments').textContent = m.payments; $('mAlerts').textContent = m.alerts;
  }

  function renderEvents(list, events) {
    if (!events.length) {
      const empty = document.createElement('li');
      empty.className = 'empty';
      empty.textContent = state.demo ? 'Esperando actividad…' : 'Todavía no hay actividad. Cuando tus agentes trabajen, la vas a ver acá.';
      list.replaceChildren(empty);
      return;
    }
    list.replaceChildren(...events.slice().reverse().map(event => {
      const room = state.office.rooms.find(r => r.key === event.room_key);
      const li = document.createElement('li');
      const dot = document.createElement('i');
      dot.style.background = room ? roleOf(room).color : '#999';
      const text = document.createElement('div');
      const who = document.createElement('b');
      who.textContent = (room ? room.name : event.room_key) + (event.demo ? ' · demo' : '');
      text.append(who, document.createTextNode(event.summary));
      const time = document.createElement('time');
      time.textContent = timeLabel(event.created_at);
      li.append(dot, text, time);
      return li;
    }));
  }

  function addEvents(events) {
    if (!events.length) return;
    const now = performance.now();
    for (const event of events) {
      state.events.push(event);
      state.active[event.room_key] = { text: SHORT[event.kind] || 'Trabajando…', until: now + 5000 };
    }
    state.events = state.events.slice(-80);
    renderEvents($('feed'), state.events.slice(-20));
    if (state.selected) renderEvents($('roomEvents'), state.events.filter(e => e.room_key === state.selected).slice(-8));
  }

  function demoTick() {
    const rooms = state.office.rooms.filter(r => (ROLE_KINDS[r.role] || []).length);
    if (!rooms.length) return;
    const room = rooms[Math.floor(Math.random() * rooms.length)];
    const kinds = ROLE_KINDS[room.role];
    const kind = kinds[Math.floor(Math.random() * kinds.length)];
    const texts = DEMO_TEXT[kind];
    state.totals[kind] = (state.totals[kind] || 0) + 1;
    addEvents([{ id: 'demo-' + Date.now(), room_key: room.key, kind, summary: texts[Math.floor(Math.random() * texts.length)], created_at: new Date().toISOString(), demo: true }]);
    renderMetrics();
  }

  async function poll() {
    try {
      const response = await fetch('/api/oficina/actividad?after=' + state.lastId, { credentials: 'same-origin' });
      if (!response.ok) return;
      const data = await response.json();
      if (!state.demo) { state.totals = data.totals_24h || {}; renderMetrics(); }
      if (data.events.length) {
        state.lastId = data.events[data.events.length - 1].id;
        if (!state.demo) addEvents(data.events);
      }
    } catch (_) { /* se reintenta en el próximo ciclo */ }
  }

  function setDemo(on) {
    state.demo = on;
    clearInterval(state.demoTimer);
    $('modeBadge').textContent = on ? 'Demostración' : 'En vivo';
    $('modeBadge').classList.toggle('live', !on);
    $('demoToggle').textContent = on ? (state.authed ? 'Ver mi actividad real' : 'Pausar demo') : 'Ver demostración';
    $('demoToggle').setAttribute('aria-pressed', String(on));
    state.events = []; state.totals = {}; state.active = {};
    renderEvents($('feed'), []); renderMetrics();
    if (on) { state.demoTimer = setInterval(demoTick, reduceMotion.matches ? 4000 : 2200); demoTick(); }
    else if (state.authed) { state.lastId = 0; poll(); }
  }
  $('demoToggle').addEventListener('click', () => {
    if (!state.authed && state.demo) { clearInterval(state.demoTimer); state.demo = false; $('demoToggle').textContent = 'Reanudar demo'; $('modeBadge').textContent = 'Demo en pausa'; return; }
    setDemo(!state.demo);
  });

  // --- Armar oficina --------------------------------------------------------
  function showTab(which) {
    const live = which === 'live';
    $('tabLive').setAttribute('aria-selected', String(live));
    $('tabSetup').setAttribute('aria-selected', String(!live));
    $('paneLive').hidden = !live; $('paneSetup').hidden = live;
  }
  $('tabLive').addEventListener('click', () => showTab('live'));
  $('tabSetup').addEventListener('click', () => showTab('setup'));

  function uniqueKey(role) {
    const keys = new Set(state.office.rooms.map(r => r.key));
    let key = role, n = 2;
    while (keys.has(key)) key = role + '_' + n++;
    return key;
  }

  function renderEditor() {
    const { roles, skills, limits } = state.catalog;
    const editor = $('roomsEditor');
    editor.replaceChildren(...state.office.rooms.map((room, index) => {
      const fs = document.createElement('fieldset');
      const legend = document.createElement('legend');
      const dot = document.createElement('span'); dot.className = 'of-dot'; dot.style.background = roleOf(room).color;
      legend.append(dot, 'Sala ' + (index + 1));
      const row = document.createElement('div'); row.className = 'row';
      const nameLabel = document.createElement('label');
      const name = document.createElement('input');
      name.value = room.name; name.maxLength = 40; name.setAttribute('aria-label', 'Nombre de la sala ' + (index + 1));
      name.addEventListener('input', () => { room.name = name.value; computeLayout(); });
      nameLabel.append(name);
      const role = document.createElement('select');
      role.setAttribute('aria-label', 'Rol de la sala ' + (index + 1));
      for (const [value, info] of Object.entries(roles)) role.add(new Option(info.label, value, false, value === room.role));
      role.addEventListener('change', () => { room.role = role.value; renderEditor(); computeLayout(); });
      row.append(nameLabel, role);
      const list = document.createElement('div'); list.className = 'skills';
      for (const [value, info] of Object.entries(skills)) {
        const label = document.createElement('label');
        if (info.roles.includes(room.role)) label.className = 'suggested';
        const box = document.createElement('input');
        box.type = 'checkbox'; box.checked = room.skills.includes(value);
        box.addEventListener('change', () => {
          if (box.checked && room.skills.length >= limits.skills_per_room) { box.checked = false; status('Cada sala admite hasta ' + limits.skills_per_room + ' skills.', 'error'); return; }
          room.skills = box.checked ? [...room.skills, value] : room.skills.filter(s => s !== value);
        });
        label.append(box, info.label);
        list.append(label);
      }
      const remove = document.createElement('button');
      remove.type = 'button'; remove.className = 'remove'; remove.textContent = 'Quitar sala';
      remove.disabled = state.office.rooms.length <= 1;
      remove.addEventListener('click', () => { state.office.rooms.splice(index, 1); renderEditor(); computeLayout(); select(null); });
      fs.append(legend, row, list, remove);
      return fs;
    }));
    $('addRoom').disabled = state.office.rooms.length >= limits.rooms;
  }

  $('addRoom').addEventListener('click', () => {
    if (state.office.rooms.length >= state.catalog.limits.rooms) return;
    state.office.rooms.push({ key: uniqueKey('soporte'), name: 'Nueva sala', role: 'soporte', skills: ['responder_faq'] });
    renderEditor(); computeLayout();
  });
  $('applyPreset').addEventListener('click', () => {
    const type = $('businessType').value;
    state.office.business_type = type;
    state.office.rooms = state.catalog.presets[type].map(r => ({ ...r, skills: [...r.skills] }));
    renderEditor(); computeLayout(); select(null);
  });
  $('businessType').addEventListener('change', () => { state.office.business_type = $('businessType').value; });

  function status(text, kind) { $('saveStatus').textContent = text; $('saveStatus').dataset.kind = kind || ''; }

  $('saveOffice').addEventListener('click', async () => {
    if (!state.authed) { status('Iniciá sesión en DPIA para guardar tu oficina.', 'error'); return; }
    $('saveOffice').disabled = true; status('Guardando…');
    try {
      const response = await fetch('/api/oficina/configuracion', {
        method: 'PUT', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-DPIA-Action': 'configure-office' },
        body: JSON.stringify({ business_type: state.office.business_type, rooms: state.office.rooms, expected_revision: state.office.revision }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.success) throw new Error(data.error || 'No se pudo guardar.');
      state.office = data.office; computeLayout(); renderEditor();
      status('Oficina guardada.', 'ok');
    } catch (error) { status(error.message, 'error'); }
    finally { $('saveOffice').disabled = false; }
  });

  // --- Arranque -------------------------------------------------------------
  async function start() {
    const catalogResponse = await fetch('/api/oficina/catalogo');
    state.catalog = await catalogResponse.json();
    for (const [value, label] of Object.entries(state.catalog.business_types)) $('businessType').add(new Option(label, value));
    try {
      const response = await fetch('/api/oficina/configuracion', { credentials: 'same-origin' });
      if (response.ok) { const data = await response.json(); state.office = data.office; state.authed = true; }
    } catch (_) { /* sin sesión: modo demostración */ }
    if (!state.office) state.office = { business_type: 'call_center', rooms: state.catalog.presets.call_center.map(r => ({ ...r, skills: [...r.skills] })), revision: 0, saved: false };
    $('businessType').value = state.office.business_type;
    $('authNotice').hidden = state.authed;
    computeLayout(); renderEditor();
    setDemo(!state.authed || !state.office.saved);
    if (state.authed) state.pollTimer = setInterval(poll, 5000);
    requestAnimationFrame(loop);
  }
  start().catch(() => { $('officeHint').textContent = 'No se pudo cargar la oficina. Recargá la página.'; });
})();
