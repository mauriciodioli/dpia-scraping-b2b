(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const canvas = $('officeCanvas');
  const ctx = canvas.getContext('2d');
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  // --- Geometría isométrica -------------------------------------------------
  const TW = 64, TH = 32, ROOM = 6, GAP = 1, WALL = 46;
  let scene, prefer3D = true, use3D = false, angle = Math.PI / 4, zoom = 1;
  const unit = 32 * Math.SQRT2;
  const iso = (gx, gy, z = 0) => use3D ? {
    x: unit * (gx * Math.cos(angle) - gy * Math.sin(angle)),
    y: unit / 2 * (gx * Math.sin(angle) + gy * Math.cos(angle)) - z
  } : ({ x: (gx - gy) * TW / 2, y: (gx + gy) * TH / 2 - z });

  const ROLE_KINDS = {
    recepcion: ['atencion'], ventas: ['calificacion', 'derivacion', 'presupuesto', 'venta'], cobranzas: ['link_pago', 'cobro'],
    auditoria: ['auditoria', 'alerta'], pedidos: ['pedido'], soporte: ['atencion'], agenda: ['turno'], gerencia: [], diseno: [],
    compras: [], presupuestos: [], marketing: [],
  };
  const DEMO_TEXT = {
    atencion: ['Respondió por WhatsApp a un interesado', 'Contestó dudas sobre el plan familiar', 'Dio la bienvenida a un contacto nuevo'],
    calificacion: ['Calificó un interesado: listo para comprar', 'Detectó un interesado con presupuesto'],
    derivacion: ['Derivó una venta caliente a un vendedor', 'Pasó la conversación a un humano'],
    presupuesto: ['Armó un presupuesto para un cliente nuevo', 'Envió un presupuesto a un cliente'],
    venta: ['Se cerró una venta del plan individual', 'Venta confirmada por el vendedor'],
    link_pago: ['Envió el link de pago del micrositio', 'Reenvió el link de pago a un cliente'],
    cobro: ['Se acreditó un pago con link', 'Cobro registrado del primer mes'],
    auditoria: ['Revisó una llamada: guion completo', 'Revisó una llamada: buen cierre'],
    alerta: ['Alerta: faltó leer las condiciones', 'Alerta: objeción de precio sin responder'],
    pedido: ['Tomó un pedido nuevo', 'Confirmó la entrega de un pedido'],
    turno: ['Agendó un turno para mañana', 'Reprogramó una cita'],
  };
  const SHORT = {
    atencion: 'Atendiendo…', calificacion: 'Calificando…', derivacion: '¡A un vendedor!', presupuesto: 'Presupuesto enviado', venta: '¡Venta!',
    link_pago: 'Link enviado', cobro: '¡Cobrado!', auditoria: 'Revisando…', alerta: '¡Ojo!', pedido: 'Pedido nuevo', turno: 'Turno agendado',
  };

  const state = {
    catalog: null, office: null, authed: false, demo: true, events: [], totals: {}, lastId: 0,
    selected: null, focusIndex: 0, active: {}, layout: [], view: { scale: 1, ox: 0, oy: 0 },
    demoTimer: null, pollTimer: null, hoverChat: null, hoverTag: null, unread: {}, ops: {}, visits: {},
    // Modo «armado»: una sala por área del negocio, con las tareas del plan de creación.
    mode: 'operacion', realOffice: null,
  };

  // --- Utilidades -----------------------------------------------------------
  function shade(hex, f) {
    const n = parseInt(hex.slice(1), 16);
    let r = n >> 16, g = (n >> 8) & 255, b = n & 255;
    if (f >= 0) { r += (255 - r) * f; g += (255 - g) * f; b += (255 - b) * f; }
    else { r *= 1 + f; g *= 1 + f; b *= 1 + f; }
    return `rgb(${r | 0},${g | 0},${b | 0})`;
  }
  // Nombre de cada agente (muñeco): el que eligió el usuario o uno sugerido según el rol.
  const DEFAULT_AGENT = { recepcion: 'Ana', ventas: 'Bruno', cobranzas: 'Celeste', auditoria: 'Dante', pedidos: 'Elena', soporte: 'Facu', agenda: 'Gabi', gerencia: 'Hugo', diseno: 'Ivana', compras: 'Karen', presupuestos: 'Pablo', marketing: 'Marina' };
  const EXTRA_AGENTS = ['Iris', 'Joaquín', 'Kiara', 'Lautaro', 'Mora', 'Nico'];
  function agentName(room) {
    if (room.agent && room.agent.trim()) return room.agent.trim();
    const rooms = state.office ? state.office.rooms : [room];
    const used = new Set(rooms.map(r => r.agent && r.agent.trim()).filter(Boolean));
    let extra = 0;
    for (const r of rooms) {
      if (r.agent && r.agent.trim()) continue;
      let name = DEFAULT_AGENT[r.role];
      while (!name || used.has(name)) name = EXTRA_AGENTS[extra++ % EXTRA_AGENTS.length] + (extra > EXTRA_AGENTS.length ? ' ' + Math.ceil(extra / EXTRA_AGENTS.length) : '');
      used.add(name);
      if (r === room) return name;
    }
    return DEFAULT_AGENT[room.role] || 'Agente';
  }
  const roleOf = room => room.color ? { label: room.label, color: room.color, desc: room.desc } : (state.catalog && state.catalog.roles[room.role]) || { label: room.role, color: '#888888', desc: '' };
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
      for (const [gx, gy, z] of [[box.x0, box.y0, use3D ? 116 : WALL + 30], [box.x1, box.y0, use3D ? 110 : WALL], [box.x0, box.y1, use3D ? 110 : WALL], [box.x1, box.y1, -34]]) {
        const p = iso(gx, gy, z);
        minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x); minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
      }
    }
    const pad = 24 * dpr;
    const inset = use3D ? 38 * dpr : 0;
    const scale = zoom * Math.min((canvas.width - pad * 2) / (maxX - minX), (canvas.height - pad * 2 - inset) / (maxY - minY), 1.6 * dpr);
    state.view = { scale, ox: (canvas.width - (maxX - minX) * scale) / 2 - minX * scale, oy: (canvas.height + inset - (maxY - minY) * scale) / 2 - minY * scale };
    const focus = state.layout.find(b => b.room.key === state.selected);
    if (zoom > 1 && focus) {
      const center = iso(focus.x0 + ROOM/2, focus.y0 + ROOM/2, 36);
      const weight = Math.min(1, (zoom - 1) * 2);
      state.view.ox += (canvas.width/2 - center.x*scale - state.view.ox)*weight;
      state.view.oy += (canvas.height/2 - center.y*scale - state.view.oy)*weight;
    }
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

  function bubble(x, y, text, color, signLeft) {
    ctx.font = '700 12px Inter, "Segoe UI", Arial, sans-serif';
    const w = ctx.measureText(text).width + 18, h = 24;
    const tip = x;
    x = Math.min(x, signLeft - w/2 - 5);
    const tail = Math.min(tip,x+w/2-10);
    roundRect(x - w / 2, y - h - 10, w, h, 10);
    ctx.fillStyle = '#ffffff'; ctx.fill();
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.stroke();
    ctx.beginPath(); ctx.moveTo(tail - 5, y - 10); ctx.lineTo(tip, y - 2); ctx.lineTo(tail + 5, y - 10); ctx.closePath();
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

  // Una misma superficie pintada para la pared 2D y la textura de Three.js.
  function paintSign(name) {
    const board = document.createElement('canvas');
    board.width = 768;
    board.height = 192;
    const g = board.getContext('2d');
    const wood = g.createLinearGradient(0,0,0,192);
    wood.addColorStop(0,'#ffe0a6');
    wood.addColorStop(.55,'#eec18b');
    wood.addColorStop(1,'#ce9157');
    g.fillStyle = wood;
    g.fillRect(0,0,768,192);
    g.strokeStyle = '#78401d25';
    for (let i=0; i<42; i++) {
      const y = i*4.6;
      g.lineWidth = 1+i%3;
      g.beginPath();
      g.moveTo(0,y);
      g.bezierCurveTo(210,y+10*Math.sin(i),530,y-9,768,y+5*Math.cos(i));
      g.stroke();
    }
    g.strokeStyle = '#754723';
    g.lineWidth = 9;
    g.strokeRect(4,4,760,184);
    g.fillStyle = '#15100b';
    g.font = 'bold 112px Arial, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    const text = name.trim() || 'Sala';
    const spaces = [...text.matchAll(/ /g)].map(match => match.index);
    const space = spaces.sort((a,b) => Math.abs(a-text.length/2)-Math.abs(b-text.length/2))[0];
    if (space && g.measureText(text).width > 940) {
      g.font = 'bold 78px Arial, sans-serif';
      g.fillText(text.slice(0,space),384,58,704);
      g.fillText(text.slice(space+1),384,138,704);
    } else g.fillText(text,384,100,704);
    return board;
  }

  function wallSign(b) {
    if (!b.sign) b.sign = paintSign(b.room.name);
    const anchor = iso(b.x0+.45,b.y0,WALL);
    ctx.save();
    ctx.translate(anchor.x,anchor.y);
    ctx.transform(1,.5,0,1,0,0);
    ctx.strokeStyle = '#45392f';
    ctx.lineWidth = 1.4;
    ctx.setLineDash([2,1]);
    for (const x of [9,67]) {
      ctx.beginPath(); ctx.moveTo(x,0); ctx.lineTo(x,8); ctx.stroke();
    }
    ctx.drawImage(b.sign,0,7,76,21);
    ctx.restore();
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
    wallSign(b);
    // Ventana
    poly([iso(b.x0 + 3.6, b.y0, 16), iso(b.x0 + 5.2, b.y0, 16), iso(b.x0 + 5.2, b.y0, 36), iso(b.x0 + 3.6, b.y0, 36)], '#bfe6f5', '#ffffff');

    const active = state.active[b.room.key];
    const busy = active && active.until > t;
    wallBoard2D(b, t);
    // Planta
    box(b.x0 + 0.4, b.y1 - 1.1, 0.7, 0.7, 10, '#b5835a');
    ctx.fillStyle = '#2fb67c';
    const leaf = iso(b.x0 + 0.75, b.y1 - 0.75, 22);
    ctx.beginPath(); ctx.arc(leaf.x, leaf.y, 10, 0, Math.PI * 2); ctx.fill();
    // Escritorio, monitor y agente
    box(b.x0 + 2.2, b.y0 + 1.6, 2.4, 1.1, 16, '#8a6a4f');
    // El monitor titila siempre (suave en reposo, rápido cuando el agente trabaja).
    const idleBlink = !reduceMotion.matches && Math.floor(t / 1100 + b.x0 + b.y0) % 3 === 0;
    const screen = busy ? (Math.floor(t / 180) % 2 ? '#40b7d8' : '#2b2b3d') : (idleBlink ? '#3a3a6a' : '#2b2b3d');
    box(b.x0 + 3, b.y0 + 1.75, 0.9, 0.18, 14, screen, 16);
    b.chatAnchor = iso(b.x0 + 4.65, b.y0 + 1.45, 28);
    b.busy = busy;
    const head = person(b.x0 + 3.45, b.y0 + 3.6, color, t, busy);
    b.personBase = iso(b.x0 + 3.45, b.y0 + 3.6);
    b.personRect = { x: b.personBase.x - 13, y: head.y - 2, w: 26, h: b.personBase.y - head.y + 8 };
    b.bubble = busy ? { x: head.x, y: head.y, text: active.text, color: active.color || color } : null;
    if (state.mode === 'armado') buildDrawRoom(b, t);
  }

  // Mini chat sobre cada monitor: renglones ilegibles que van apareciendo. Al tocarlo se abre la computadora.
  const seeded = n => { const x = Math.sin(n * 12.9898) * 43758.5453; return x - Math.floor(x); };
  function miniChat(b, color, t) {
    const W = 50, H = 36, a = b.chatAnchor;
    const x = a.x - W / 2 + 10, y = a.y - H - 12;
    const hover = state.hoverChat === b.room.key;
    const seed = [...b.room.key].reduce((n, ch) => n + ch.charCodeAt(0), 0);
    ctx.save();
    ctx.globalAlpha = hover ? 1 : 0.82;
    roundRect(x, y, W, H, 7);
    ctx.fillStyle = '#ffffff'; ctx.fill();
    ctx.strokeStyle = hover ? '#ffbb29' : color; ctx.lineWidth = hover ? 2.5 : 1.5; ctx.stroke();
    ctx.beginPath(); ctx.moveTo(a.x - 4, y + H); ctx.lineTo(a.x, a.y - 3); ctx.lineTo(a.x + 5, y + H); ctx.closePath();
    ctx.fillStyle = '#ffffff'; ctx.fill();
    // Barra de ventana con luz que titila
    ctx.fillStyle = shade(color, 0.75);
    roundRect(x + 1, y + 1, W - 2, 6, 5); ctx.fill();
    const pulse = reduceMotion.matches ? 1 : 0.35 + 0.65 * Math.abs(Math.sin(t / (b.busy ? 160 : 520) + seed));
    ctx.globalAlpha = (hover ? 1 : 0.82) * pulse;
    ctx.fillStyle = b.busy ? '#2fb67c' : '#ffbb29';
    ctx.beginPath(); ctx.arc(x + W - 6, y + 4, 2, 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = hover ? 1 : 0.82;
    // Renglones del chat
    ctx.save();
    roundRect(x + 1, y + 7, W - 2, H - 8, 6); ctx.clip();
    const step = reduceMotion.matches ? 3 : t / (b.busy ? 650 : 1700) + seed;
    const n = Math.floor(step), frac = step - n, slide = reduceMotion.matches ? 0 : (1 - Math.min(1, frac * 4)) * 8.5;
    for (let k = -1; k < 3; k++) {
      const idx = n - 2 + k, rowY = y + 10 + k * 8.5 + slide, mine = idx % 2 === 0;
      const w = 12 + seeded(idx + seed) * 22;
      if (k === 2 && frac < 0.4 && !reduceMotion.matches) {
        ctx.fillStyle = '#b9b2d6';
        for (let d = 0; d < 3; d++) {
          ctx.globalAlpha = 0.4 + 0.6 * Math.abs(Math.sin(t / 180 + d));
          ctx.beginPath(); ctx.arc(x + 9 + d * 4.5, rowY + 2.75, 1.5, 0, Math.PI * 2); ctx.fill();
        }
        ctx.globalAlpha = hover ? 1 : 0.82;
        continue;
      }
      if (k === 2) ctx.globalAlpha = (hover ? 1 : 0.82) * Math.min(1, (frac - 0.4) * 4 + (reduceMotion.matches ? 1 : 0));
      roundRect(mine ? x + 5 : x + W - 5 - w, rowY, w, 5.5, 2.75);
      ctx.fillStyle = mine ? '#ddd8ee' : shade(color, 0.25); ctx.fill();
    }
    ctx.restore();
    // Novedades sin ver
    const unread = state.unread[b.room.key] || 0;
    if (unread) {
      ctx.globalAlpha = 1;
      ctx.fillStyle = '#e5527a';
      ctx.beginPath(); ctx.arc(x + W, y, 7, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#fff'; ctx.font = '800 9px Inter, "Segoe UI", Arial, sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(unread > 9 ? '9+' : String(unread), x + W, y + 0.5);
    }
    ctx.restore();
    b.chatRect = { x: x - 6, y: y - 8, w: W + 14, h: H + 18 };
  }

  // Etiqueta con el nombre del agente bajo sus pies: muestra la inicial y, al pasar el mouse, el nombre completo.
  function nameTag(b, color) {
    if (!b.personBase) return;
    const name = agentName(b.room), open = state.hoverTag === b.room.key || pop.key === b.room.key;
    const x = b.personBase.x, y = b.personBase.y + 13;
    ctx.save();
    ctx.font = '700 11px Inter, "Segoe UI", Arial, sans-serif';
    ctx.textBaseline = 'middle';
    if (open) {
      const tw = ctx.measureText(name).width, w = tw + 32, h = 20, left = x - w / 2;
      roundRect(left, y - h / 2, w, h, 10);
      ctx.fillStyle = '#17132e'; ctx.fill();
      ctx.strokeStyle = '#ffbb29'; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = '#ffffff'; ctx.textAlign = 'left';
      ctx.fillText(name, left + 9, y + 0.5);
      // Lápiz: indica que el nombre se puede cambiar.
      const px = left + tw + 17, py = y;
      ctx.save(); ctx.translate(px, py); ctx.rotate(-Math.PI / 4);
      ctx.fillStyle = '#ffbb29'; ctx.fillRect(-4, -1.5, 7, 3);
      ctx.beginPath(); ctx.moveTo(3, -1.5); ctx.lineTo(5.5, 0); ctx.lineTo(3, 1.5); ctx.closePath(); ctx.fill();
      ctx.restore();
      b.tagRect = { x: x - w / 2 - 4, y: y - h / 2 - 4, w: w + 8, h: h + 8 };
    } else {
      ctx.globalAlpha = 0.92;
      ctx.beginPath(); ctx.arc(x, y, 8, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff'; ctx.fill();
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = '#17132e'; ctx.textAlign = 'center'; ctx.font = '800 9px Inter, "Segoe UI", Arial, sans-serif';
      ctx.fillText(name.slice(0, 1).toUpperCase(), x, y + 0.5);
      b.tagRect = { x: x - 13, y: y - 13, w: 26, h: 26 };
    }
    ctx.restore();
  }

  function drawLabel(b, t) {
    const color = roleOf(b.room).color;
    if (state.mode !== 'armado') nameTag(b, color);
    if (b.chatAnchor) miniChat(b, color, t);
    if (b.bubble) {
      const left = use3D ? iso(b.x0+1.37,b.y0+.25) : iso(b.x0+.45,b.y0);
      bubble(b.bubble.x, b.bubble.y, b.bubble.text, b.bubble.color, left.x);
    }
    const selected = state.selected === b.room.key;
    const focused = state.layout[state.focusIndex] === b;
    if (state.mode === 'armado') {
      const front = use3D ? iso(b.x1-1.25,b.y1-.85,10) : iso(b.x0+.5,b.y0+2.8,17);
      const counter = buildCounter(b.room).trim().replace(/^· /,'');
      if (counter) {
        ctx.font = 'bold 13px Arial, sans-serif';
        const width = ctx.measureText(counter).width + 16;
        roundRect(front.x-width/2,front.y+6,width,22,10);
        ctx.fillStyle = '#17132e'; ctx.fill();
        ctx.fillStyle = '#fff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText(counter,front.x,front.y+17);
      }
    }
    const keyboardFocus = focused && state.keyNav && document.activeElement === canvas;
    if (selected || keyboardFocus) {
      ctx.strokeStyle = keyboardFocus ? '#ffbb29' : color; ctx.lineWidth = 3;
      ctx.beginPath();
      [iso(b.x0, b.y0), iso(b.x1, b.y0), iso(b.x1, b.y1), iso(b.x0, b.y1)].forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
      ctx.closePath(); ctx.stroke();
    }
  }

  let walk, walking = false, walkChat = null;
  // Mini chat de operaciones sobre el monitor también dentro de la sala (vista en primera persona).
  const chatPx = () => (canvas.width / Math.max(1, canvas.getBoundingClientRect().width)) * (canvas.getBoundingClientRect().width < 600 ? 2.1 : 2.5);
  function insideChat(inside, t) {
    const world = scene.chatWorld;
    if (!world) { walkChat = null; return; }
    const p = world.clone().project(inside.camera);
    if (p.z > 1) { walkChat = null; return; }
    const k = chatPx();
    const room = inside.room, active = state.active[room.key];
    walkChat = walkChat && walkChat.room.key === room.key ? walkChat : { room };
    walkChat.busy = active?.until > t;
    walkChat.k = k;
    // Se mantiene dentro de la pantalla aunque el monitor quede en el borde.
    const x = Math.max(24, Math.min(canvas.width / k - 46, (p.x + 1) / 2 * canvas.width / k));
    const y = Math.max(70, (1 - p.y) / 2 * canvas.height / k);
    walkChat.chatAnchor = { x, y };
    ctx.setTransform(k, 0, 0, k, 0, 0);
    miniChat(walkChat, roleOf(room).color, t);
    if (walkChat.busy) bubble(x, y - 52, active.text, active.color || roleOf(room).color, Infinity);
  }
  function overWalkChat(e) {
    if (!walkChat || !walkChat.chatRect) return false;
    const rect = canvas.getBoundingClientRect(), dpr = canvas.width / rect.width;
    const sx = (e.clientX - rect.left) * dpr / walkChat.k, sy = (e.clientY - rect.top) * dpr / walkChat.k, r = walkChat.chatRect;
    return sx >= r.x && sx <= r.x + r.w && sy >= r.y && sy <= r.y + r.h;
  }
  const sales = window.createOfficeSales({
    isDemo: () => !state.authed || state.demo,
    canWalk: () => !!walk,
    publication: () => state.office && state.office.business || null,
    visit: (boxes,key) => {
      const room = state.office.rooms.find(r=>r.key===state.selected && r.role==='ventas')
        || state.office.rooms.find(r=>r.role==='ventas');
      if(!room || !walk)return;
      if(!walking)setWalk(true);
      walk.visitBoxes(room,boxes,key);
    },
  });
  function setWalk(on) {
    closeAgentPop();
    walking = on;
    if (on && !use3D) toggleScene(true);
    $('sceneTools').hidden = on;
    $('walkPanel').hidden = !on;
    $('officeHint').hidden = on;
    canvas.inert = on;
    walk.reset();
    if (on) {
      select(null);
      walk.sync(state.office.rooms);
      $('walkPanel').focus({preventScroll:true});
    } else if (window.innerWidth <= 980) {
      // En el celular la visita queda fija a pantalla completa (oficina.css): al salir se muestra el plano.
      canvas.parentElement.scrollIntoView({ block: 'start' });
    }
    lastStatic = -Infinity;
  }

  function draw(t) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(state.view.scale, 0, 0, state.view.scale, state.view.ox, state.view.oy);
    if (walking) {
      if (state.mode === 'armado') buildDrawCouriers(t, false);
      walk.sync(state.office.rooms);
      const inside = walk.render(canvas,t);
      if (inside) {
        scene.render(state,canvas,angle,roleOf,t,reduceMotion.matches,paintWallBoard,inside);
        if (inside.room.role==='sales-box') walkChat=null;
        else insideChat(inside, t);
      } else walkChat = null;
      return;
    }
    if (use3D) {
      scene.render(state, canvas, angle, roleOf, t, reduceMotion.matches, paintWallBoard);
      for (const b of state.layout) {
        const active = state.active[b.room.key];
        b.busy = active?.until > t;
        b.chatAnchor = iso(b.x0 + 3, b.y0 + 2.35, 44);
        b.chatAnchor.x += 52;
        const signBottom = iso(b.x0+3.53,b.y0+.25,64);
        b.chatAnchor.y = Math.max(b.chatAnchor.y,signBottom.y+59);
        b.personBase = iso(b.x0 + 3, b.y0 + 2.35);
        const {x,y} = b.personBase;
        b.personRect = {x:x-19, y:y-94, w:38, h:96};
        b.bubble = b.busy ? {x, y:y-100, text:active.text, color:active.color || roleOf(b.room).color} : null;
        wallBoard3D(b);
      }
    } else for (const b of state.layout) drawRoom(b, t);
    if (state.mode === 'armado') buildDrawCouriers(t);
    for (const b of state.layout) drawLabel(b, t);
  }

  function adjustView(turn, factor) {
    angle = Math.max(.32, Math.min(1.25, angle + turn));
    zoom = Math.max(.72, Math.min(2.4, zoom * factor));
    fit();
    lastStatic = -Infinity;
    if (pop.key) requestAnimationFrame(placeAgentPop);
  }
  function toggleScene(enabled) {
    prefer3D = enabled;
    use3D = enabled;
    $('sceneTools').hidden = false;
    enabled = use3D;
    scene.layer.hidden = !enabled;
    $('sceneMode').textContent = enabled ? 'Ver 2D' : 'Ver 3D';
    $('turnLeft').hidden = $('turnRight').hidden = !enabled;
    angle = Math.PI/4;
    adjustView(0,1/zoom);
  }
  import('./office-scene.js?v=7').then(({createOffice}) => {
    scene = createOffice(canvas, paintSign);
    import('./office-walk.js?v=7').then(({createWalk}) => {
      walk = createWalk(scene.renderer,roleOf,select,openPc,reduceMotion,{
        hits: () => scene.hits,
        sales,
        salesEnabled: () => state.mode === 'operacion',
        overChat: overWalkChat,
        onTap: (e, room) => { if (!overWalkChat(e)) return false; closeAgentPop(); openPc(room.key, 'live'); return true; },
        onHit: (kind, room) => {
          if (kind==='seller-name') return sales.rename(room);
          if (room.role==='sales-box') return sales.open(room.key);
          if (kind==='sales-door') return $('salesDoor').click();
          if (kind === 'person') openAgentPop(room.key);
          else { closeAgentPop(); openPc(room.key, kind === 'board' ? 'board' : undefined); }
        },
      });
      $('walkStart').hidden = false;
      $('walkStart').onclick = () => setWalk(true);
      $('walkMap').onclick = () => setWalk(false);
    }).catch(error => console.warn('Pasillo 3D no disponible.',error));
    $('sceneTools').hidden = false;
    $('turnLeft').onclick = () => adjustView(-.15,1);
    $('turnRight').onclick = () => adjustView(.15,1);
    $('zoomIn').onclick = () => adjustView(0,1.2);
    $('zoomOut').onclick = () => adjustView(0,1/1.2);
    $('fitOffice').onclick = () => toggleScene(use3D);
    $('sceneMode').onclick = () => toggleScene(!use3D);
    scene.layer.addEventListener('webglcontextlost', () => {
      if (walking) setWalk(false);
      toggleScene(false);
      $('sceneTools').hidden = true;
    });
    toggleScene(true);
  }).catch(error => console.warn('Se mantiene la vista 2D.', error));

  let lastStatic = 0;
  function loop(t) {
    if (walking || !reduceMotion.matches || t - lastStatic > 1000) { draw(t); lastStatic = t; }
    requestAnimationFrame(loop);
  }

  // --- Interacción con la maqueta -------------------------------------------
  function toWorld(clientX, clientY) {
    const rect = canvas.getBoundingClientRect(), dpr = canvas.width / rect.width;
    return { sx: ((clientX - rect.left) * dpr - state.view.ox) / state.view.scale, sy: ((clientY - rect.top) * dpr - state.view.oy) / state.view.scale };
  }
  function chatAt(clientX, clientY) {
    const { sx, sy } = toWorld(clientX, clientY);
    for (let i = state.layout.length - 1; i >= 0; i--) {
      const r = state.layout[i].chatRect;
      if (r && sx >= r.x && sx <= r.x + r.w && sy >= r.y && sy <= r.y + r.h) return state.layout[i];
    }
    return null;
  }
  const inside = (r, p) => r && p.sx >= r.x && p.sx <= r.x + r.w && p.sy >= r.y && p.sy <= r.y + r.h;
  function agentAt(clientX, clientY) {
    if (state.mode === 'armado') return null;
    const p = toWorld(clientX, clientY);
    for (let i = state.layout.length - 1; i >= 0; i--) {
      const b = state.layout[i];
      if (inside(b.tagRect, p) || inside(b.personRect, p)) return b;
    }
    return null;
  }
  function roomAt(clientX, clientY) {
    const { sx, sy } = toWorld(clientX, clientY);
    if (use3D) {
      const gx = (sx*Math.cos(angle)+2*sy*Math.sin(angle))/unit;
      const gy = (-sx*Math.sin(angle)+2*sy*Math.cos(angle))/unit;
      return state.layout.find(b => gx >= b.x0 && gx <= b.x1 && gy >= b.y0 && gy <= b.y1);
    }
    const gx = (sy / (TH / 2) + sx / (TW / 2)) / 2, gy = (sy / (TH / 2) - sx / (TW / 2)) / 2;
    return state.layout.find(b => gx >= b.x0 && gx <= b.x1 && gy >= b.y0 && gy <= b.y1);
  }
  function boardAt(clientX, clientY) {
    const p = toWorld(clientX, clientY);
    return state.layout.find(b => inside(b.wallBoard, p)) || null;
  }
  canvas.tabIndex = 0;
  // El marco amarillo es el foco del teclado: se muestra solo al navegar con flechas.
  canvas.addEventListener('pointerdown', () => { state.keyNav = false; });
  canvas.addEventListener('click', e => {
    const board = boardAt(e.clientX, e.clientY);
    if (board) { closeAgentPop(); select(board.room.key); openPc(board.room.key, 'board'); return; }
    const chat = chatAt(e.clientX, e.clientY);
    if (chat) { closeAgentPop(); select(chat.room.key); openPc(chat.room.key); return; }
    const agent = agentAt(e.clientX, e.clientY);
    if (agent) { select(agent.room.key); openAgentPop(agent.room.key); return; }
    closeAgentPop();
    const b = roomAt(e.clientX, e.clientY); select(b ? b.room.key : null);
  });
  canvas.addEventListener('mousemove', e => {
    const chat = chatAt(e.clientX, e.clientY);
    const agent = chat ? null : agentAt(e.clientX, e.clientY);
    state.hoverChat = chat ? chat.room.key : null;
    const board = chat || agent ? null : boardAt(e.clientX, e.clientY);
    state.hoverBoard = board ? board.room.key : null;
    if (board) { canvas.style.cursor = 'pointer'; canvas.title = 'Abrir la pizarra de ' + board.room.name; return; }
    state.hoverTag = agent ? agent.room.key : null;
    canvas.style.cursor = chat || agent || roomAt(e.clientX, e.clientY) ? 'pointer' : 'default';
    canvas.title = chat ? 'Abrir la computadora de ' + chat.room.name : agent ? agentName(agent.room) + ' · tocá para cambiarle el nombre' : '';
  });
  canvas.addEventListener('mouseleave', () => { state.hoverChat = null; state.hoverTag = null; });
  canvas.addEventListener('keydown', e => {
    if (!state.layout.length) return;
    state.keyNav = true;
    if (['ArrowRight', 'ArrowDown'].includes(e.key)) state.focusIndex = (state.focusIndex + 1) % state.layout.length;
    else if (['ArrowLeft', 'ArrowUp'].includes(e.key)) state.focusIndex = (state.focusIndex - 1 + state.layout.length) % state.layout.length;
    else if (e.key === 'Enter' || e.key === ' ') select(state.layout[state.focusIndex].room.key);
    else if (e.key === 'c' || e.key === 'C') openPc(state.layout[state.focusIndex].room.key);
    else if (e.key === 'p' || e.key === 'P') openPc(state.layout[state.focusIndex].room.key, 'board');
    else if (e.key === 'n' || e.key === 'N') openAgentPop(state.layout[state.focusIndex].room.key);
    else if (e.key === 'Escape') select(null);
    else return;
    e.preventDefault();
  });
  new ResizeObserver(() => { computeLayout(); if (pop.key) requestAnimationFrame(placeAgentPop); }).observe(canvas);

  // --- Renombrar agente (popover sobre el muñeco) ----------------------------
  const pop = { key: null, timer: null };
  function placeAgentPop() {
    const box = $('agentPop');
    if (walking) {
      // En la visita a la sala el globo queda centrado arriba, sin tapar los controles.
      const stage = canvas.parentElement.getBoundingClientRect();
      box.style.left = Math.max(8, (stage.width - box.offsetWidth) / 2) + 'px';
      box.style.top = '64px';
      return;
    }
    const b = state.layout.find(x => x.room.key === pop.key);
    if (!b || !b.personBase) return;
    const rect = canvas.getBoundingClientRect(), dpr = canvas.width / rect.width;
    const px = (b.personBase.x * state.view.scale + state.view.ox) / dpr + canvas.offsetLeft;
    const py = (b.personRect.y * state.view.scale + state.view.oy) / dpr + canvas.offsetTop;
    const stage = canvas.parentElement.getBoundingClientRect();
    const left = Math.max(8, Math.min(stage.width - box.offsetWidth - 8, px - box.offsetWidth / 2));
    let top = py - box.offsetHeight - 10;
    if (top < 8) top = (b.personBase.y * state.view.scale + state.view.oy) / dpr + canvas.offsetTop + 24;
    box.style.left = left + 'px'; box.style.top = top + 'px';
  }
  function openAgentPop(key) {
    if (state.mode === 'armado') return;
    const room = state.office.rooms.find(r => r.key === key);
    if (!room) return;
    clearTimeout(pop.timer);
    pop.key = key;
    state.hoverTag = key;
    $('agentPopName').textContent = agentName(room);
    $('agentPopRole').textContent = roleOf(room).label + ' · sala ' + room.name;
    const input = $('agentPopInput');
    input.value = room.agent || ''; input.placeholder = agentName(room);
    input.maxLength = (state.catalog.limits && state.catalog.limits.agent_name) || 24;
    $('agentPopStatus').textContent = '';
    $('agentPop').hidden = false;
    placeAgentPop();
    input.focus({ preventScroll: true });
  }
  function closeAgentPop(refocus) {
    if ($('agentPop').hidden) return;
    clearTimeout(pop.timer);
    $('agentPop').hidden = true;
    pop.key = null; state.hoverTag = null;
    if (refocus) (walking ? $('walkPanel') : canvas).focus({ preventScroll: true });
  }
  $('agentPopCancel').addEventListener('click', () => closeAgentPop(true));
  $('agentPop').addEventListener('keydown', e => { if (e.key === 'Escape') { e.preventDefault(); closeAgentPop(true); } });
  $('agentPop').addEventListener('submit', async e => {
    e.preventDefault();
    const room = state.office.rooms.find(r => r.key === pop.key);
    if (!room) return closeAgentPop();
    const value = $('agentPopInput').value.replace(/[\u0000-\u001f]/g, '').trim();
    if (value) room.agent = value; else delete room.agent;
    refreshAgentName(room);
    const report = (text, kind) => { $('agentPopStatus').textContent = text; $('agentPopStatus').dataset.kind = kind || ''; };
    if (!state.authed) { report('Listo. Iniciá sesión en DPIA para que quede guardado.', 'ok'); pop.timer = setTimeout(() => closeAgentPop(true), 1800); return; }
    const ok = await saveOffice(report, $('agentPopSave'));
    if (ok) { report('Nombre guardado.', 'ok'); pop.timer = setTimeout(() => closeAgentPop(true), 900); }
  });
  function refreshAgentName(room) {
    $('agentPopName').textContent = agentName(room);
    renderEditor();
    if (state.selected) select(state.selected);
    if (pc.dialog.open) { pcRenderHead(); if (pc.view === 'chat') pcRender(); }
  }

  function select(key) {
    state.selected = key;
    const index = state.layout.findIndex(b => b.room.key === key);
    if (index >= 0) state.focusIndex = index;
    const room = state.office.rooms.find(r => r.key === key);
    $('roomDetail').hidden = !room;
    $('salesOverview').hidden = state.mode!=='operacion' || room?.role!=='ventas';
    if (!room) return;
    showTab('live');
    if (state.mode === 'armado') { buildSelect(room); return; }
    const role = roleOf(room);
    $('roomName').textContent = room.name;
    $('roomDot').style.background = role.color;
    $('roomAgent').textContent = agentName(room);
    $('roomRole').textContent = role.label + ' · ' + role.desc;
    $('roomSkills').replaceChildren(...(room.skills.length ? room.skills : ['sin skills']).map(skill => {
      const chip = document.createElement('span');
      chip.textContent = state.catalog.skills[skill] ? state.catalog.skills[skill].label : skill;
      return chip;
    }));
    if (room.role === 'ventas') {
      const publicationId = sitePublication();
      if (publicationId) {
        $('roomSkills').append(el('span', null, visitsChip(publicationId)));
        loadVisits(publicationId, () => { if (state.selected === key) select(key); });
      }
    }
    renderEvents($('roomEvents'), state.events.filter(e => e.room_key === key).slice(-8));
  }
  $('closeRoom').addEventListener('click', () => select(null));
  $('openPc').addEventListener('click', () => { if (state.selected) openPc(state.selected); });
  $('officeHint').textContent = 'Tocá una sala para ver qué hace su agente, o su chat para abrir la computadora.';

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
      if (pc.key !== event.room_key || !pc.dialog.open) state.unread[event.room_key] = (state.unread[event.room_key] || 0) + 1;
      const ops = state.ops[event.room_key] = state.ops[event.room_key] || [];
      ops.unshift({ kind: event.kind, summary: event.summary, room: event.room_key, start: now, dur: event.demo ? 3500 + Math.random() * 3500 : 0 });
      ops.length = Math.min(ops.length, 5);
    }
    pcOnEvents(events);
    state.events = state.events.slice(-80);
    renderEvents($('feed'), state.events.slice(-20));
    if (state.selected) renderEvents($('roomEvents'), state.events.filter(e => e.room_key === state.selected).slice(-8));
  }

  function demoTick(forced) {
    const rooms = state.office.rooms.filter(r => (ROLE_KINDS[r.role] || []).length);
    if (!rooms.length) return;
    const room = forced && forced.role ? forced : rooms[Math.floor(Math.random() * rooms.length)];
    const kinds = ROLE_KINDS[room.role];
    const kind = kinds[Math.floor(Math.random() * kinds.length)];
    const texts = DEMO_TEXT[kind];
    state.totals[kind] = (state.totals[kind] || 0) + 1;
    addEvents([{ id: 'demo-' + Date.now(), room_key: room.key, kind, summary: texts[Math.floor(Math.random() * texts.length)], created_at: new Date().toISOString(), demo: true }]);
    renderMetrics();
  }

  // --- Negocios de DPIA Business (Operación diaria) ------------------------
  // Cada negocio tiene su propia oficina, actividad y puntos de venta, identificados por publicacion_id.
  // Al cambiar de negocio, `biz.seq` descarta las respuestas pendientes del anterior y se vacía su estado.
  const biz = { list: null, error: null, selected: null, seq: 0, timer: null, office: null, officeKey: null,
    layout: 'idle', rooms: {}, abort: null, denied: false };
  const BIZ_STORE = 'dpia-oficina-negocio';
  const remembered = () => { try { return Number(localStorage.getItem(BIZ_STORE)) || null; } catch (_) { return null; } };
  const remember = pid => { try { if (pid) localStorage.setItem(BIZ_STORE, String(pid)); else localStorage.removeItem(BIZ_STORE); } catch (_) { /* sin almacenamiento */ } };
  const CAP_LABELS = {
    catalogo: 'Productos del catálogo', categorias: 'Categorías', recursos: 'Recursos comerciales',
    proveedores: 'Proveedores', composiciones: 'Composiciones de productos', costos: 'Productos con historial de costos',
    alertas_abiertas: 'Alertas abiertas', presupuestos: 'Presupuestos guardados', operaciones: 'Operaciones registradas',
  };
  const OP_LABELS = { presupuesto: 'Presupuesto', venta: 'Venta' };
  const businessHasBusinesses = () => biz.error !== null || Boolean(biz.list && biz.list.length);
  const businessMode = () => state.mode !== 'armado' && businessHasBusinesses();

  function businessOffice() {
    const negocio = biz.selected;
    const key = negocio ? 'negocio-' + negocio.publicacion_id : 'sin-negocio';
    if (biz.officeKey !== key) {
      biz.officeKey = key;
      // Vacía hasta que responda su configuración: nunca se dibujan las salas de otro negocio.
      biz.layout = negocio ? 'loading' : 'idle';
      biz.office = { business_type: 'negocio', business: negocio ? negocio.publicacion_id : null,
        readonly: true, saved: true, revision: 0, rooms: [] };
      clearBusinessState();
      if (negocio) loadBusinessLayout();
    }
    return biz.office;
  }
  // Oficina que corresponde al modo diario real: la del negocio elegido, la del usuario sin negocios
  // (comportamiento de siempre) o una vacía. Nunca la plantilla de call center para un negocio real.
  function realOperationOffice() {
    return businessHasBusinesses() ? businessOffice() : (state.ownOffice || state.office);
  }

  function clearBusinessState() {
    if (biz.abort) biz.abort.abort();
    biz.abort = new AbortController();
    biz.rooms = {}; biz.denied = false;
    state.events = []; state.totals = {}; state.active = {}; state.unread = {}; state.ops = {}; state.lastId = 0;
  }
  const current = (seq, pid) => seq === biz.seq && biz.selected && biz.selected.publicacion_id === pid;

  // Un 403 o 404 significa que el negocio ya no está autorizado: se borra todo lo que se había mostrado de él.
  function denyBusiness() {
    if (biz.denied) return;
    clearBusinessState();
    biz.denied = true; biz.layout = 'denied';
    clearInterval(biz.timer); biz.timer = null;
    const showing = state.office === biz.office;
    biz.office = { ...biz.office, readonly: true, rooms: [] };
    if (showing) { closePc(); select(null); state.office = state.realOffice = biz.office; computeLayout(); }
    ['bizIndicators', 'bizCaps', 'bizAlerts', 'bizOps'].forEach(id => $(id).replaceChildren());
    $('businessData').hidden = $('bizIndicators').hidden = true;
    renderEvents($('feed'), []);
    refreshBusinessStatus();
  }
  const rejected = response => response.status === 403 || response.status === 404;

  async function loadBusinessLayout() {
    const seq = biz.seq, pid = biz.selected.publicacion_id;
    biz.layout = 'loading';
    let office = null;
    try {
      const response = await fetch('/api/oficina/configuracion?publicacion_id=' + pid, { credentials: 'same-origin', cache: 'no-store', signal: biz.abort.signal });
      const data = await response.json().catch(() => ({}));
      if (rejected(response)) { if (current(seq, pid)) denyBusiness(); return; }
      if (response.ok && data.success && data.office) office = data.office;
    } catch (_) { /* se informa abajo */ }
    if (!current(seq, pid) || biz.denied) return;
    biz.layout = office ? (office.saved ? 'saved' : 'suggested') : 'error';
    if (office) {
      const showing = state.office === biz.office;
      biz.office = { ...office, business: pid };
      if (state.realOffice && state.realOffice.business === pid) state.realOffice = biz.office;
      if (showing) { state.office = biz.office; $('businessType').value = office.business_type; computeLayout(); renderEditor(); }
    }
    refreshBusinessStatus();
    if (state.office === biz.office) poll();
  }

  async function loadBusinesses() {
    try {
      const response = await fetch('/api/oficina/negocios', { credentials: 'same-origin', cache: 'no-store' });
      const data = await response.json().catch(() => ({}));
      if (response.status === 401) { biz.list = null; biz.error = null; }
      else if (response.ok && data.success) { biz.list = data.negocios || []; biz.error = null; }
      else { biz.list = null; biz.error = data.error || 'business_unavailable'; }
    } catch (_) { biz.list = null; biz.error = 'business_unavailable'; }
    if (biz.list && !biz.selected) biz.selected = biz.list.length === 1 ? biz.list[0] : biz.list.find(n => n.publicacion_id === remembered()) || null;
    if (biz.selected && biz.list && !biz.list.some(n => n.publicacion_id === biz.selected.publicacion_id)) biz.selected = null;
    populateBusinessSelect();
    if (state.mode !== 'armado') applyBusinessContext();
  }

  function populateBusinessSelect() {
    const select = $('businessSelect');
    const list = biz.list || [];
    select.replaceChildren(
      new Option(list.length > 1 ? 'Elegí un negocio…' : 'Sin negocio elegido', ''),
      ...list.map(n => new Option(n.titulo || ('Negocio ' + n.publicacion_id), String(n.publicacion_id))));
    select.value = biz.selected ? String(biz.selected.publicacion_id) : '';
    select.disabled = list.length === 0;
  }

  function selectBusiness(pid) {
    biz.selected = (biz.list || []).find(n => n.publicacion_id === pid) || null;
    biz.seq++;
    remember(biz.selected && biz.selected.publicacion_id);
    if (state.mode === 'armado') setMode('operacion');
    if (state.demo) setDemo(false);
    if (walking) setWalk(false);
    populateBusinessSelect();
    applyBusinessContext();
  }

  function applyBusinessContext() {
    const office = realOperationOffice();
    state.realOffice = office;
    if (state.mode !== 'armado' && !state.demo && state.office !== office) {
      closePc(); closeAgentPop(); select(null);
      state.office = office;
      computeLayout(); renderEditor();
    }
    refreshBusinessUI();
  }

  function refreshBusinessUI() {
    const show = businessMode();
    const hideLegacy = show && !state.demo;
    const negocio = biz.selected;
    $('businessPanel').hidden = !show;
    const viewing = show && negocio && !state.demo && !biz.denied;
    // Las cuatro cifras de 24 h salen de eventos de la oficina. Con un negocio real se muestran sus indicadores.
    document.querySelector('.of-metrics').hidden = hideLegacy;
    if (state.mode !== 'armado') document.querySelector('.of-board h2 small').hidden = hideLegacy;
    $('bizIndicators').hidden = !viewing;
    $('feed').hidden = hideLegacy && !negocio;
    document.querySelector('.of-feed-title').hidden = hideLegacy && !negocio;
    refreshBusinessStatus();
    $('businessData').hidden = !viewing;
    clearInterval(biz.timer); biz.timer = null;
    if (viewing) { renderIndicators(null); loadBusinessData(); biz.timer = setInterval(() => { if (!document.hidden) loadBusinessData(); }, 60000); }
  }

  function refreshBusinessStatus() {
    const show = businessMode(), negocio = biz.selected, layout = negocio ? biz.layout : 'idle';
    const listError = biz.error !== null;
    $('tabSetup').hidden = state.mode === 'armado' || state.office === demoOffice || (show && layout !== 'saved' && layout !== 'suggested');
    $('businessRetry').hidden = !(listError || (show && (layout === 'error' || layout === 'denied')));
    $('businessSave').hidden = !(show && !state.demo && layout === 'suggested');
    const name = negocio && (negocio.titulo || 'tu negocio');
    $('businessStatus').textContent = listError ? 'No pudimos consultar tus negocios en DPIA Business. Reintentá en unos minutos.'
      : !show ? ''
      : state.demo ? 'Estás viendo la demostración. Los datos de tu negocio no se muestran.'
      : !negocio ? 'Elegí un negocio para ver sus datos, su micrositio y sus operaciones.'
      : layout === 'loading' ? 'Cargando la oficina de ' + name + '…'
      : layout === 'denied' ? 'Este negocio no está disponible para tu cuenta. Elegí otro o reintentá.'
      : layout === 'error' ? 'No pudimos cargar la oficina de ' + name + '. Tus datos no se modificaron.'
      : layout === 'suggested' ? name + ' todavía no tiene una oficina guardada. Te proponemos estas salas: podés cambiarlas en «Armar oficina» o guardarlas así.'
      : 'Viendo los datos de ' + name + '.';
  }

  function renderIndicators(fuentes) {
    $('bizIndicators').replaceChildren(...rooms.indicadores(fuentes || {}).map(([label, value, detail]) => {
      const tile = el('div');
      tile.append(el('strong', value == null ? 'off' : null, value != null ? value : fuentes ? 'No disponible' : '…'), el('span', null, label));
      if (value != null && detail) tile.append(el('small', null, detail));
      return tile;
    }));
  }

  // Datos de una sala, guardados por negocio y sala. Se renuevan al abrirla o a pedido.
  const ROOM_TTL = 60000;
  async function loadRoomData(role, force) {
    const cached = biz.rooms[role];
    if (cached && (cached.loading || (!force && performance.now() - cached.at < ROOM_TTL))) return;
    const seq = biz.seq, pid = biz.selected.publicacion_id;
    const entry = biz.rooms[role] = { loading: true, at: 0, data: cached ? cached.data : null };
    let data = null;
    try {
      const response = await fetch('/api/oficina/negocios/' + pid + '/salas/' + role, { credentials: 'same-origin', cache: 'no-store', signal: biz.abort.signal });
      if (rejected(response)) { if (current(seq, pid)) denyBusiness(); return; }
      const body = await response.json().catch(() => null);
      if (body && body.publicacion_id === pid && body.fuentes) data = body;
    } catch (_) { /* la vista lo informa como no disponible */ }
    if (!current(seq, pid) || biz.rooms[role] !== entry) return;
    Object.assign(entry, { loading: false, at: performance.now(), data });
    const room = pc.dialog.open && pcRoom();
    if (room && room.role === role && pc.view === 'data') pcRender();
  }
  const hasRoomData = room => state.mode !== 'armado' && !state.demo && Boolean(state.office && state.office.business) && rooms.tiene(room.role);
  function roomDataView(room) {
    loadRoomData(room.role);
    const entry = biz.rooms[room.role] || {};
    if (entry.loading && !entry.data) return [el('p', 'pc-note', 'Consultando los datos de ' + (biz.selected.titulo || 'tu negocio') + '…')];
    return rooms.vista(room.role, entry.data, () => { loadRoomData(room.role, true); pcRender(); });
  }

  function bizItem(text, extra) {
    const li = el('li', 'of-business-item');
    li.append(el('span', null, text));
    if (extra) li.append(el('small', 'of-muted', extra));
    return li;
  }
  function fechaCorta(iso) {
    if (!iso) return '';
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short' });
  }

  async function loadBusinessData() {
    const negocio = biz.selected;
    if (!negocio || state.mode === 'armado' || state.demo) return;
    const seq = biz.seq;
    const base = '/api/oficina/negocios/' + negocio.publicacion_id;
    const pedir = async ruta => {
      try {
        const response = await fetch(base + ruta, { credentials: 'same-origin', cache: 'no-store' });
        const data = await response.json().catch(() => ({}));
        return response.ok && data.success ? { ok: true, data } : { ok: false, rejected: rejected(response) };
      } catch (_) { return { ok: false }; }
    };
    const [caps, alertas, ops, resumen] = await Promise.all([
      pedir('/capacidades'), pedir('/alertas?estado=abierta&limite=20'), pedir('/operaciones?limite=20'), pedir('/salas/resumen')]);
    if (seq !== biz.seq || biz.denied) return;
    if ([caps, alertas, ops, resumen].some(r => r.rejected)) { denyBusiness(); return; }
    renderIndicators(resumen.ok ? resumen.data.fuentes : {});

    const capsList = $('bizCaps');
    if (!caps.ok) capsList.replaceChildren(bizItem('No pudimos consultar las capacidades de este negocio.'));
    else capsList.replaceChildren(...Object.entries(CAP_LABELS).map(([key, label]) => {
      const cap = caps.data.capacidades && caps.data.capacidades[key];
      if (!cap) return bizItem(label, 'Sin datos todavía');
      const cantidad = cap.cantidad == null ? (cap.disponible ? 'Con registros' : 'Sin registros todavía')
        : cap.disponible ? String(cap.cantidad) + (cap.hay_mas ? '+' : '') : 'Sin registros todavía';
      return bizItem(label, cantidad);
    }));

    const alertsList = $('bizAlerts');
    if (!alertas.ok) alertsList.replaceChildren(bizItem('No pudimos consultar las alertas.'));
    else if (!alertas.data.alertas.length) alertsList.replaceChildren(bizItem('Sin alertas abiertas.'));
    else alertsList.replaceChildren(...alertas.data.alertas.map(a => bizItem(a.titulo || 'Alerta', a.gravedad || '')));

    const opsList = $('bizOps');
    if (!ops.ok) opsList.replaceChildren(bizItem('No pudimos consultar las operaciones.'));
    else if (!ops.data.operaciones.length) opsList.replaceChildren(bizItem('Sin operaciones registradas todavía.'));
    else opsList.replaceChildren(...ops.data.operaciones.map(o => bizItem(OP_LABELS[o.tipo] || o.tipo, fechaCorta(o.creada_en))));
  }

  $('businessSelect').addEventListener('change', event => {
    const value = Number(event.target.value);
    selectBusiness(Number.isInteger(value) && value > 0 ? value : null);
  });
  $('businessRetry').addEventListener('click', () => {
    if (biz.error === null && biz.selected) { clearBusinessState(); loadBusinessLayout(); refreshBusinessUI(); return; }
    biz.error = null; loadBusinesses();
  });
  $('businessSave').addEventListener('click', () => saveOffice(text => { $('businessStatus').textContent = text; }, $('businessSave')));

  async function poll() {
    if (state.mode === 'armado') return;
    const pid = businessMode() ? (biz.selected && biz.selected.publicacion_id) : null, seq = biz.seq;
    if (businessMode() && (!pid || state.demo)) return;
    try {
      const response = await fetch('/api/oficina/actividad?after=' + state.lastId + (pid ? '&publicacion_id=' + pid : ''), { credentials: 'same-origin' });
      if (!response.ok) return;
      const data = await response.json();
      if (pid && !current(seq, pid)) return;
      if (!state.demo) { state.totals = data.totals_24h || {}; renderMetrics(); }
      if (data.events.length) {
        state.lastId = data.events[data.events.length - 1].id;
        if (!state.demo) addEvents(data.events);
      }
    } catch (_) { /* se reintenta en el próximo ciclo */ }
  }

  // La demostración usa su propia oficina de ejemplo: nunca se dibuja sobre las salas reales del usuario
  // ni se mezcla con su actividad. La oficina real queda guardada aparte en state.ownOffice.
  let demoOffice = null;
  function sampleOffice() {
    if (!demoOffice) demoOffice = { business_type: 'call_center', demo: true, saved: true, revision: 0,
      rooms: state.catalog.presets.call_center.map(r => ({ ...r, skills: [...r.skills] })) };
    return demoOffice;
  }
  function isDemoView() {
    return state.mode === 'armado' ? Boolean(build.preview) : state.office === demoOffice;
  }
  function syncDemoView() {
    const demo = isDemoView();
    $('demoBanner').hidden = !demo;
    document.body.classList.toggle('is-demo', demo);
    if (state.mode !== 'armado') refreshBusinessStatus();
  }

  function setDemo(on) {
    if (walking && walk.inSales()) setWalk(false);
    state.demo = on;
    state.demoMode = on;
    if (state.mode !== 'armado') {
      const next = on ? sampleOffice() : realOperationOffice();
      if (state.office !== next) {
        closePc(); closeAgentPop(); select(null);
        state.office = next;
        computeLayout();
        if (!on) renderEditor();
        if (on) showTab('live');
      }
    }
    syncDemoView();
    clearInterval(state.demoTimer);
    $('modeBadge').textContent = on ? 'Demostración' : 'En vivo';
    $('modeBadge').classList.toggle('live', !on);
    demoButton();
    state.events = []; state.totals = {}; state.active = {}; state.unread = {}; state.ops = {};
    if (pc.dialog.open) pcRender();
    renderEvents($('feed'), []); renderMetrics();
    if (on) { state.demoTimer = setInterval(demoTick, reduceMotion.matches ? 4000 : 2200); demoTick(); }
    else if (state.authed) { state.lastId = 0; poll(); }
    if (state.mode !== 'armado') refreshBusinessUI();
  }
  // Botón de demostración para mostrarle la oficina a un cliente. Vale para los dos modos y nunca
  // mezcla datos de ejemplo con los reales: al salir se vuelve exactamente a lo real.
  function demoButton() {
    const on = state.demoMode;
    $('demoToggle').textContent = state.authed ? (on ? 'Salir de la demo' : 'Mostrar demo a un cliente') : (state.demo || state.mode === 'armado' ? 'Pausar demo' : 'Reanudar demo');
    $('demoToggle').setAttribute('aria-pressed', String(on));
  }
  $('demoToggle').addEventListener('click', () => {
    if (state.authed && state.mode === 'armado') {
      state.demoMode = !state.demoMode;
      if (state.demoMode) enterPreview();
      else {
        exitPreview();
        if (!build.available) { setMode('operacion'); return; }
      }
      showArmado();
      return;
    }
    if (!state.authed && state.mode === 'armado') return;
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
      name.addEventListener('input', () => { room.name = name.value; computeLayout(); if (pc.key === room.key) pcRenderHead(); });
      nameLabel.append(name);
      const role = document.createElement('select');
      role.setAttribute('aria-label', 'Rol de la sala ' + (index + 1));
      for (const [value, info] of Object.entries(roles)) role.add(new Option(info.label, value, false, value === room.role));
      role.addEventListener('change', () => { room.role = role.value; renderEditor(); computeLayout(); });
      row.append(nameLabel, role);
      const agent = document.createElement('input');
      agent.className = 'agent'; agent.value = room.agent || ''; agent.placeholder = 'Agente: ' + agentName(room);
      agent.maxLength = limits.agent_name || 24; agent.setAttribute('aria-label', 'Nombre del agente de la sala ' + (index + 1));
      agent.addEventListener('change', () => {
        const value = agent.value.trim();
        if (value) room.agent = value; else delete room.agent;
        if (state.selected) select(state.selected);
        if (pc.key === room.key && pc.dialog.open) pcRenderHead();
      });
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
      remove.addEventListener('click', () => { if (room.role === 'diseno') state.office.designDismissed = true; state.office.rooms.splice(index, 1); renderEditor(); computeLayout(); select(null); });
      fs.append(legend, row, agent, list, remove);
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
    ensureDesignRoom();
    renderEditor(); computeLayout(); select(null);
  });
  $('businessType').addEventListener('change', () => { state.office.business_type = $('businessType').value; });

  function status(text, kind) { $('saveStatus').textContent = text; $('saveStatus').dataset.kind = kind || ''; }

  async function saveOffice(report, button) {
    // Sin la configuración del negocio ya cargada no se guarda nada: podría pisar la que tiene.
    if (state.office && state.office.readonly) { report('Esperá a que cargue la oficina de este negocio para guardarla.', 'error'); return false; }
    if (!state.authed) { report('Iniciá sesión en DPIA para guardar tu oficina.', 'error'); return; }
    button.disabled = true; report('Guardando…');
    const pid = state.office.business || null, seq = biz.seq;
    try {
      const response = await fetch('/api/oficina/configuracion', {
        method: 'PUT', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-DPIA-Action': 'configure-office' },
        body: JSON.stringify({ business_type: state.office.business_type, rooms: state.office.rooms, expected_revision: state.office.revision,
          ...(pid ? { publicacion_id: pid } : {}) }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.success) throw new Error(data.error || 'No se pudo guardar.');
      if (pid) {
        if (!current(seq, pid)) return true;
        biz.office = state.office = { ...data.office, business: pid };
        biz.layout = 'saved';
        refreshBusinessStatus();
      } else state.office = state.ownOffice = data.office;
      computeLayout(); renderEditor();
      report('Oficina guardada.', 'ok');
      return true;
    } catch (error) { report(error.message, 'error'); return false; }
    finally { button.disabled = false; }
  }
  $('saveOffice').addEventListener('click', () => saveOffice(status, $('saveOffice')));

  // --- Computadora del agente (modal) ---------------------------------------
  const STEPS = {
    atencion: ['Mensaje recibido', 'Entendiendo la consulta', 'Respondiendo'],
    calificacion: ['Leyendo la conversación', 'Evaluando necesidad y presupuesto', 'Interesado calificado'],
    derivacion: ['Venta caliente detectada', 'Buscando vendedor libre', 'Derivada a un humano'],
    presupuesto: ['Armando precios y cantidades', 'Calculando el total para el cliente', 'Presupuesto enviado'],
    venta: ['Propuesta enviada', 'Cliente acepta', 'Venta cerrada'],
    link_pago: ['Generando link del micrositio', 'Enviando por WhatsApp', 'Link entregado'],
    cobro: ['Esperando el pago', 'Verificando acreditación', 'Cobro registrado'],
    auditoria: ['Escuchando la llamada', 'Comparando con el guion', 'Llamada revisada'],
    alerta: ['Escuchando la llamada', 'Detectando un desvío', 'Alerta marcada'],
    pedido: ['Pedido recibido', 'Confirmando datos y stock', 'Pedido tomado'],
    turno: ['Consultando la agenda', 'Ofreciendo horarios', 'Turno agendado'],
  };
  const CLIENTS = ['Lucía', 'Martín', 'Sofía', 'Diego', 'Valentina', 'Jorge', 'Camila', 'Andrés'];
  const CHAT = {
    atencion: [['c', 'Hola! Quería info de los planes'], ['a', '¡Hola! Con gusto. ¿Es para vos o para tu familia?'], ['c', 'Para mi familia, somos 4'], ['a', 'Te paso el plan familiar con precios y coberturas 👇']],
    calificacion: [['c', '¿Cuánto sale el plan familiar?'], ['a', 'Depende de las edades. ¿Me contás cuántos son y qué edades tienen?'], ['c', '2 adultos y 2 chicos. Quiero arrancar este mes'], ['a', 'Perfecto, te marco como listo para comprar ✅']],
    derivacion: [['c', 'Me interesa, ¿cómo sigo?'], ['a', 'Genial. Te paso con Carla, del equipo de ventas, para cerrar los detalles'], ['h', 'Carla tomó la conversación']],
    presupuesto: [['c', '¿Me pueden pasar un presupuesto?'], ['h', 'Presupuesto armado en Business'], ['a', 'Te paso el presupuesto con precios y total 👇'], ['c', 'Perfecto, gracias!']],
    venta: [['c', 'Dale, lo contrato'], ['a', '¡Excelente! Te confirmo el plan individual desde el 1° del mes'], ['h', 'Venta confirmada por el vendedor'], ['a', 'Te llega el comprobante por mail 📩']],
    link_pago: [['c', '¿Cómo pago la cuota?'], ['a', 'Te envío el link de pago seguro del micrositio'], ['a', '🔗 pago.dpia.app/••••••'], ['c', 'Gracias!']],
    cobro: [['h', 'Pago acreditado con link'], ['a', '¡Recibimos tu pago! Gracias 🙌'], ['c', 'Genial, ¿me mandan la factura?'], ['a', 'Ya está en camino a tu mail']],
    auditoria: [['h', 'Llamada #1042 · 6 min'], ['a', 'Saludo ✓ · Presentación ✓ · Condiciones ✓'], ['a', 'Cierre correcto. Sin observaciones']],
    alerta: [['h', 'Llamada #1043 · 4 min'], ['a', 'Saludo ✓ · Presentación ✓'], ['a', '⚠️ No se leyeron las condiciones del plan'], ['a', 'Marqué la llamada para revisión del supervisor']],
    pedido: [['c', 'Quiero 2 cajas del combo grande'], ['a', '¡Anotado! ¿Lo enviamos a la dirección de siempre?'], ['c', 'Sí, a la tarde'], ['a', 'Pedido tomado para hoy a la tarde 📦']],
    turno: [['c', '¿Tienen turno para mañana?'], ['a', 'Sí: 10:00, 11:30 o 16:00. ¿Cuál te queda mejor?'], ['c', '11:30'], ['a', 'Listo, turno agendado para mañana 11:30 📅']],
  };
  const ICONS = {
    live: '<circle cx="12" cy="12" r="3.5"/><path d="M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/>',
    chat: '<path d="M4 5h16v11H9l-5 4z"/>',
    data: '<path d="M4 5h16v14H4zM4 10h16M10 10v9"/>',
    results: '<path d="M5 20V10M12 20V4M19 20v-7"/>',
    board: '<rect x="3" y="4" width="18" height="15" rx="2"/><path d="M8 4v15M13 4v15M5 8h1.5M10 8h1.5M15 8h3"/>',
    site: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M7 6.5h.01M10 6.5h.01"/>',
    config: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/>',
  };
  const APPS = [['board', 'Pizarra'], ['live', 'En vivo'], ['chat', 'Conversación'], ['results', 'Resultados'], ['config', 'Configuración']];
  const pc = { dialog: $('pcModal'), key: null, view: 'live', chat: [], queue: [], typing: false, timer: null, chatTimer: null };

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const rooms = window.createOfficeRooms({ el, negocio: () => biz.selected });
  const pcRoom = () => state.office && state.office.rooms.find(r => r.key === pc.key);
  const roomKinds = room => ROLE_KINDS[room.role] || [];

  function pcRenderHead() {
    const room = pcRoom();
    if (!room) return;
    const role = roleOf(room);
    pc.dialog.style.setProperty('--room', role.color);
    $('pcTitle').textContent = room.name;
    $('pcSubtitle').textContent = agentName(room) + ' · agente de ' + role.label + ' · ' + (state.demo ? 'demostración' : 'en vivo');
    const busy = state.active[room.key] && state.active[room.key].until > performance.now();
    $('pcStatus').textContent = busy ? 'Trabajando' : 'Esperando';
    $('pcStatus').dataset.busy = String(!!busy);
  }

  function openPc(key, view) {
    const room = state.office.rooms.find(r => r.key === key);
    if (!room) return;
    if (state.mode === 'armado') { buildOpenPc(room, view); return; }
    const changed = pc.key !== key;
    pc.key = key;
    state.unread[key] = 0;
    if (changed) { pc.chat = []; pc.queue = []; pc.typing = false; pcSeedChat(room); }
    const hasChat = roomKinds(room).length > 0;
    const withData = hasRoomData(room);
    pc.view = view || (changed || (!hasChat && pc.view === 'chat') || (!withData && pc.view === 'data') ? (withData ? 'data' : 'live') : pc.view);
    const base = withData ? [['data', 'Datos'], ...APPS] : APPS;
    const apps = room.role !== 'diseno' ? base : withData ? [base[0], ['site', 'Micrositio'], ...APPS] : [['site', 'Micrositio'], ...APPS];
    $('pcApps').replaceChildren(...apps.filter(([id]) => id !== 'chat' || hasChat).map(([id, label]) => {
      const button = el('button');
      button.type = 'button'; button.setAttribute('role', 'tab'); button.dataset.view = id;
      button.innerHTML = '<svg class="pc-ico" viewBox="0 0 24 24" aria-hidden="true">' + ICONS[id] + '</svg>';
      button.append(el('span', null, label));
      button.addEventListener('click', () => { pc.view = id; pcRender(); });
      return button;
    }));
    if (!pc.dialog.open) pc.dialog.showModal();
    // En la demo, la sala que se abre arranca a trabajar enseguida para que se vea en acción.
    if (state.demo && hasChat && !(state.ops[key] || []).length && state.demoTimer) demoTick(room);
    pcRender();
    clearInterval(pc.timer); clearInterval(pc.chatTimer);
    pc.timer = setInterval(pcTick, 250);
    pc.chatTimer = setInterval(pcChatTick, reduceMotion.matches ? 600 : 1300);
  }

  function closePc() {
    clearInterval(pc.timer); clearInterval(pc.chatTimer);
    if (pc.dialog.open) pc.dialog.close();
  }
  pc.dialog.addEventListener('close', () => { clearInterval(pc.timer); clearInterval(pc.chatTimer); if ($('taskBoard').hidden) (walking ? $('walkPanel') : canvas).focus({preventScroll:true}); });
  pc.dialog.addEventListener('click', e => { if (e.target === pc.dialog) closePc(); });
  $('pcClose').addEventListener('click', closePc);
  $('pcMaximize').addEventListener('click', () => {
    const maximized = pc.dialog.classList.toggle('pc-max');
    $('pcMaximize').setAttribute('aria-pressed', String(maximized));
    $('pcMaximize').setAttribute('aria-label', maximized ? 'Restaurar tamaño' : 'Maximizar pantalla');
  });

  function pcRender() {
    const room = pcRoom();
    if (!room) { closePc(); return; }
    if (state.mode === 'armado') { buildPcRender(room); return; }
    pcRenderHead();
    $('pcApps').querySelectorAll('button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.view === pc.view)));
    const view = $('pcView');
    view.dataset.view = pc.view;
    if (pc.view === 'live') view.replaceChildren(...pcLive(room));
    else if (pc.view === 'chat') view.replaceChildren(...pcChatView(room));
    else if (pc.view === 'results') view.replaceChildren(...pcResults(room));
    else if (pc.view === 'site') view.replaceChildren(...siteView());
    else if (pc.view === 'data') {
      // Mientras se escribe un presupuesto, una actualización no puede quitar el foco ni mover la página.
      if (!view.querySelector('.budget:focus-within')) view.replaceChildren(...roomDataView(room));
    }
    else if (pc.view === 'board') view.replaceChildren(...dayBoard(room));
    else view.replaceChildren(...pcConfig(room));
    pcTick();
  }

  // En vivo: operaciones en marcha con sus pasos y un registro tipo consola.
  function pcLive(room) {
    const intro = el('p', 'pc-desc', roleOf(room).desc);
    if (room.role === 'ventas') {
      const publicationId = sitePublication();
      if (publicationId) {
        intro.append(el('br'), el('small', null, visitsChip(publicationId)));
        loadVisits(publicationId, () => { if (pc.dialog.open && pc.key === room.key && pc.view === 'live') pcRender(); });
      }
    }
    const opsTitle = el('h3', null, 'Operaciones en marcha');
    const ops = el('div', 'pc-ops'); ops.id = 'pcOps';
    const logTitle = el('h3', null, 'Registro del agente');
    const log = el('ol', 'pc-log'); log.id = 'pcLog';
    pcFillLog(log, room);
    return [intro, opsTitle, ops, logTitle, log];
  }

  function pcFillLog(log, room) {
    const events = room.role === 'gerencia' ? state.events.slice(-12) : state.events.filter(e => e.room_key === room.key).slice(-12);
    if (!events.length) { log.replaceChildren(el('li', 'idle', state.demo ? '> esperando actividad_' : '> todavía no hay actividad de este agente_')); return; }
    log.replaceChildren(...events.map((event, i) => {
      const li = el('li', i === events.length - 1 ? 'new' : null);
      li.append(el('time', null, '[' + timeLabel(event.created_at) + ']'), el('b', null, ' ' + event.kind + ' › '), document.createTextNode(event.summary));
      return li;
    }));
    log.scrollTop = log.scrollHeight;
  }

  function pcRenderOps() {
    const box = $('pcOps');
    const room = pcRoom();
    if (!box || !room) return;
    const ops = room.role === 'gerencia' ? Object.values(state.ops).flat().sort((a, b) => b.start - a.start).slice(0, 5) : (state.ops[room.key] || []);
    if (!ops.length) {
      if (!box.querySelector('.idle')) box.replaceChildren(el('div', 'idle', 'Sin operaciones en curso. El agente está listo para el próximo contacto.'));
      return;
    }
    const now = performance.now();
    const cards = box.children.length === ops.length && !box.querySelector('.idle') ? [...box.children] : null;
    const nodes = ops.map((op, i) => {
      const p = op.dur ? Math.min(1, (now - op.start) / op.dur) : 1;
      const steps = STEPS[op.kind] || ['En proceso', 'Terminando', 'Listo'];
      const current = Math.min(steps.length - 1, Math.floor(p * steps.length));
      const card = cards ? cards[i] : el('div', 'pc-op');
      if (!cards) {
        const head = el('div', 'pc-op-head');
        head.append(el('strong', null, op.summary), el('span', 'pc-op-state'));
        const bar = el('div', 'pc-bar'); bar.append(el('i'));
        const list = el('ul', 'pc-steps');
        steps.forEach(s => list.append(el('li', null, s)));
        card.append(head, bar, list);
      }
      card.querySelector('strong').textContent = op.summary;
      card.querySelector('.pc-op-state').textContent = p >= 1 ? '✓ Completado' : 'En curso · ' + Math.round(p * 100) + '%';
      card.classList.toggle('done', p >= 1);
      card.querySelector('.pc-bar i').style.width = (p * 100) + '%';
      [...card.querySelectorAll('.pc-steps li')].forEach((li, k) => { li.className = p >= 1 || k < current ? 'ok' : k === current ? 'now' : ''; });
      return card;
    });
    if (!cards) box.replaceChildren(...nodes);
  }

  // Conversación: chat de ejemplo en demo; en vivo, los resúmenes que reportan los agentes.
  function pcSeedChat(room) {
    if (!state.demo) return;
    const last = state.events.filter(e => e.room_key === room.key).slice(-1)[0];
    const kinds = roomKinds(room);
    if (kinds.length) pcQueueChat(last ? last.kind : kinds[Math.floor(Math.random() * kinds.length)]);
  }
  function pcQueueChat(kind) {
    const script = CHAT[kind];
    if (!script || pc.queue.length > 8) return;
    const client = CLIENTS[Math.floor(Math.random() * CLIENTS.length)];
    pc.queue.push(['sep', 'Conversación con ' + client + ' · ' + timeLabel()], ...script.map(([who, text]) => [who, text, who === 'c' ? client : null]));
  }
  function pcChatTick() {
    if (!pc.dialog.open || !state.demo) return;
    if (!pc.queue.length) {
      if (pc.view === 'chat' && Math.random() < 0.25) { const room = pcRoom(); if (room) pcSeedChat(room); }
      return;
    }
    const next = pc.queue[0];
    if (next[0] === 'a' && !pc.typing && !reduceMotion.matches) { pc.typing = true; pcPaintChat(); return; }
    pc.typing = false;
    pc.chat.push([...pc.queue.shift(), timeLabel()]);
    pc.fresh = true;
    pc.chat = pc.chat.slice(-40);
    pcPaintChat();
  }
  function pcChatView(room) {
    const wrap = el('div', 'pc-chat');
    const head = el('div', 'pc-chat-head');
    head.append(el('span', 'pc-avatar', agentName(room).slice(0, 1).toUpperCase()), el('div', null));
    head.lastChild.append(el('strong', null, agentName(room) + ' · ' + room.name), el('small', null, state.demo ? 'WhatsApp · conversación de ejemplo' : 'Resúmenes que reporta el agente'));
    const list = el('div', 'pc-msgs'); list.id = 'pcMsgs'; list.setAttribute('aria-live', 'polite');
    const foot = el('p', 'pc-chat-foot', state.demo
      ? 'Ejemplo ilustrativo. Con WhatsApp conectado vas a ver acá las conversaciones reales de tus clientes.'
      : 'Cuando el equipo DPIA conecte WhatsApp vas a ver la conversación completa.');
    wrap.append(head, list, foot);
    setTimeout(pcPaintChat);
    return [wrap];
  }
  function pcPaintChat() {
    const list = $('pcMsgs');
    const room = pcRoom();
    if (!list || !room) return;
    let items;
    if (state.demo) {
      items = pc.chat.map(([who, text, name, time]) => {
        if (who === 'sep' || who === 'h') return el('div', 'pc-sep', text);
        const msg = el('div', 'pc-msg ' + (who === 'a' ? 'agent' : 'client'));
        const author = who === 'a' ? agentName(room) : name;
        if (author) msg.append(el('b', null, author));
        msg.append(document.createTextNode(text), el('time', null, time));
        return msg;
      });
      if (pc.typing) { const t = el('div', 'pc-msg agent typing'); t.setAttribute('aria-label', agentName(room) + ' está escribiendo'); t.append(el('i'), el('i'), el('i')); items.push(t); }
    } else {
      items = state.events.filter(e => e.room_key === room.key).slice(-20).map(event => {
        const msg = el('div', 'pc-msg agent', event.summary);
        msg.append(el('time', null, timeLabel(event.created_at)));
        return msg;
      });
    }
    if (!items.length) items = [el('div', 'pc-sep', 'Sin mensajes todavía')];
    const last = items[items.length - (pc.typing ? 2 : 1)];
    if (pc.fresh && last) last.classList.add('new');
    pc.fresh = false;
    list.replaceChildren(...items);
    list.scrollTop = list.scrollHeight;
  }

  // Resultados del agente en esta sesión (o de la oficina entera para Gerencia).
  function pcResults(room) {
    const kinds = room.role === 'gerencia' ? Object.keys(STEPS) : roomKinds(room);
    const events = room.role === 'gerencia' ? state.events : state.events.filter(e => e.room_key === room.key);
    const counts = Object.fromEntries(kinds.map(k => [k, room.role === 'gerencia' && !state.demo ? (state.totals[k] || 0) : events.filter(e => e.kind === k).length]));
    const total = Object.values(counts).reduce((a, b) => a + b, 0);
    const tiles = el('div', 'pc-tiles');
    const tile = (value, label) => { const d = el('div'); d.append(el('strong', null, String(value)), el('span', null, label)); return d; };
    tiles.append(tile(total, room.role === 'gerencia' ? 'Acciones de la oficina' : 'Acciones del agente'));
    const last = events.slice(-1)[0];
    tiles.append(tile(last ? timeLabel(last.created_at) : '—', 'Última actividad'));
    tiles.append(tile(room.skills.length, 'Skills activos'));
    const chartTitle = el('h3', null, 'Por tipo de acción');
    const chart = el('div', 'pc-chart');
    const max = Math.max(1, ...Object.values(counts));
    for (const k of kinds) {
      const row = el('div', 'pc-row');
      const bar = el('div', 'pc-track'); const fill = el('i'); fill.style.width = (counts[k] / max * 100) + '%'; bar.append(fill);
      row.append(el('span', null, (state.catalog.event_kinds && state.catalog.event_kinds[k]) || k), bar, el('b', null, String(counts[k])));
      chart.append(row);
    }
    const note = el('p', 'pc-note', room.role === 'gerencia' && !state.demo ? 'Totales de las últimas 24 horas.' : 'Contado desde que abriste esta página' + (state.demo ? ' (datos de demostración).' : '.'));
    const recentTitle = el('h3', null, 'Últimos resultados');
    const recent = el('ul', 'of-feed pc-recent');
    renderEvents(recent, events.slice(-6));
    return [tiles, chartTitle, chart, note, recentTitle, recent];
  }

  // Configuración ordenada en pasos: identidad, skills, canales y guardar.
  function pcConfig(room) {
    const { roles, skills, limits } = state.catalog;
    const sec = (n, title, hint) => { const s = el('section', 'pc-cfg'); const h = el('h3'); h.append(el('span', 'pc-num', String(n)), title); s.append(h); if (hint) s.append(el('p', 'pc-desc', hint)); return s; };

    const id = sec(1, 'Identidad del agente');
    const grid = el('div', 'pc-grid');
    const nameLabel = el('label', null, 'Nombre de la sala');
    const name = el('input'); name.value = room.name; name.maxLength = 40;
    name.addEventListener('input', () => { room.name = name.value; computeLayout(); renderEditor(); pcRenderHead(); });
    nameLabel.append(name);
    const roleLabel = el('label', null, 'Rol');
    const role = el('select');
    for (const [value, info] of Object.entries(roles)) role.add(new Option(info.label, value, false, value === room.role));
    role.addEventListener('change', () => { room.role = role.value; computeLayout(); renderEditor(); openPc(room.key, 'config'); });
    roleLabel.append(role);
    const agentLabel = el('label', 'wide', 'Nombre del agente');
    const agent = el('input'); agent.value = room.agent || ''; agent.placeholder = agentName(room);
    agent.maxLength = limits.agent_name || 24;
    agent.addEventListener('change', () => {
      const value = agent.value.trim();
      if (value) room.agent = value; else delete room.agent;
      agent.placeholder = agentName(room); renderEditor(); pcRenderHead();
      if (state.selected) select(state.selected);
    });
    agentLabel.append(agent);
    grid.append(agentLabel, nameLabel, roleLabel);
    id.append(grid, el('p', 'pc-desc', roleOf(room).desc));

    const sk = sec(2, 'Skills', 'Activá lo que este agente puede hacer. Los recomendados para su rol aparecen primero.');
    const counter = el('p', 'pc-counter');
    const paintCounter = () => { counter.textContent = room.skills.length + ' de ' + limits.skills_per_room + ' skills activos'; };
    paintCounter();
    const list = el('div', 'pc-switches');
    const ordered = Object.entries(skills).sort(([, a], [, b]) => b.roles.includes(room.role) - a.roles.includes(room.role));
    for (const [value, info] of ordered) {
      const label = el('label', 'pc-switch');
      const box = el('input'); box.type = 'checkbox'; box.checked = room.skills.includes(value); box.setAttribute('role', 'switch');
      box.addEventListener('change', () => {
        if (box.checked && room.skills.length >= limits.skills_per_room) { box.checked = false; report('Cada sala admite hasta ' + limits.skills_per_room + ' skills.', 'error'); return; }
        room.skills = box.checked ? [...room.skills, value] : room.skills.filter(s => s !== value);
        paintCounter(); renderEditor();
      });
      const text = el('span', null, info.label);
      if (info.roles.includes(room.role)) text.append(el('em', null, 'recomendado'));
      label.append(box, el('i'), text);
      list.append(label);
    }
    sk.append(counter, list);

    const ch = sec(3, 'Canales', 'La conexión de canales la activa el equipo DPIA.');
    const chList = el('ul', 'of-channels');
    for (const name of ['WhatsApp', 'PagueloFacil / pasarela de pago']) { const li = el('li'); li.append(el('span', null, name), el('b', null, 'Sin conectar')); chList.append(li); }
    ch.append(chList);

    const sv = sec(4, 'Guardar cambios');
    const msg = el('p', 'of-status'); msg.setAttribute('role', 'status');
    const report = (text, kind) => { msg.textContent = text; msg.dataset.kind = kind || ''; };
    const save = el('button', 'of-primary', 'Guardar oficina'); save.type = 'button';
    save.addEventListener('click', async () => { await saveOffice(report, save); if (pcRoom()) pcRenderHead(); else closePc(); });
    if (!state.authed) sv.append(el('p', 'pc-desc', 'Podés probar los cambios ahora; para guardarlos iniciá sesión en DPIA.'));
    sv.append(msg, save);
    return [id, sk, ch, sv];
  }

  // --- Pizarra de la operación diaria ----------------------------------------
  // Lo que hace el agente de la sala (entra → en proceso → alerta / resuelto) y,
  // debajo, las tareas del armado de su área, para que la sala no arranque vacía.
  const DAY_LANES = [['Entra', '#b9b2d6'], ['En proceso', '#40b7d8'], ['Alerta', '#e5527a'], ['Resuelto', '#2fb67c']];
  const DAY_AREA = { ventas: 'ventas', cobranzas: 'ventas', pedidos: 'ventas', gerencia: 'gerencia',
    diseno: 'diseno', compras: 'compras', marketing: 'marketing' };
  let daySignature = '';
  function dayLanes() {
    const box = $('pcDayLanes'), room = pcRoom();
    if (!box || !room) return;
    const entries = boardEntries(room);
    const signature = JSON.stringify(entries.map(e => [e.id, e.lane]));
    if (signature === daySignature && box.childElementCount) return;
    daySignature = signature;
    box.replaceChildren(...DAY_LANES.map(([title, color], lane) => {
      const items = entries.filter(e => e.lane === lane).reverse();
      const column = el('section', 'pc-lane');
      column.style.borderTopColor = color;
      const head = el('h4', null, title);
      head.append(el('span', null, String(items.length)));
      column.append(head);
      for (const { obj } of items) {
        const card = el('article', 'pc-mini' + (lane === 1 ? ' working' : ''));
        const who = state.office.rooms.find(r => r.key === obj.room);
        card.append(el('strong', null, obj.summary));
        card.append(el('small', 'pc-mini-meta', (room.role === 'gerencia' && who ? who.name + ' · ' : '') + (SHORT[obj.kind] || obj.kind)));
        column.append(card);
      }
      if (!items.length) column.append(el('p', 'pc-lane-empty', '—'));
      return column;
    }));
  }
  function dayBoard(room) {
    daySignature = '';
    const parts = [el('p', 'pc-desc', 'Lo que hace ' + agentName(room) + ' en esta sala. Cada tarjeta se mueve de columna a medida que avanza.')];
    const lanes = el('div', 'pc-lanes pc-day-lanes'); lanes.id = 'pcDayLanes';
    parts.push(lanes);
    const empty = !Object.values(state.ops).some(list => list.length);
    if (!state.demo && empty) {
      const note = el('div', 'pc-day-empty');
      note.append(el('p', null, hasRoomData(room) ? 'Todavía no hay actividad de este agente. Los datos del negocio están en la pestaña Datos.'
        : 'Todavía no hay actividad en la oficina.'));
      const demo = el('button', 'pc-task-button', 'Ver la demostración');
      demo.type = 'button';
      demo.addEventListener('click', () => { setDemo(true); pcRender(); });
      note.append(demo);
      parts.push(note);
    }
    // Tareas del armado de esta área (Recepción: lo que necesita de vos).
    if (build.loaded && !build.preview) {
      const area = room.role === 'recepcion' ? null : ROOMS.find(a => a.key === DAY_AREA[room.role]);
      const onlyPending = room.role === 'ventas' || room.role === 'cobranzas' || room.role === 'pedidos';
      const areaOps = area ? area.operations.map(([id]) => build.ops[id]).filter(Boolean) : [];
      const ops = room.role === 'recepcion' ? needsYou()
        : onlyPending ? areaOps.filter(op => PLAN.needsUser(op, op.id) && !build.submissions.has(op.id))
        : areaOps;
      if (room.role === 'recepcion' || area) {
        const heading = room.role === 'recepcion' ? 'Del armado: lo que necesita de vos'
          : onlyPending ? 'Para operar: pendiente de vos'
          : 'Del armado: tareas de ' + area.name.toLowerCase();
        parts.push(el('h3', null, heading));
        const list = el('div', 'pc-tasks pc-day-build');
        const emptyNote = room.role === 'recepcion' || onlyPending ? 'Nada pendiente de tu parte.' : 'Sin tareas.';
        if (!ops.length) list.append(el('p', 'pc-note', emptyNote));
        for (const op of ops) {
          const card = el('article', 'pc-mini');
          card.dataset.operation = String(op.id);
          card.dataset.group = op.group;
          const head = el('div', 'pc-task-head');
          head.append(el('span', 'pc-task-id', '#' + op.id), el('strong', null, op.label), el('span', 'pc-task-state', PLAN.labels[op.status] || op.status));
          card.append(head);
          const error = build.errors.get(op.id) || op.error;
          if (error) card.append(el('small', 'pc-mini-error', error));
          const actions = buildActions(op);
          if (actions.childNodes.length) card.append(actions);
          list.append(card);
        }
        parts.push(list);
      }
    }
    return parts;
  }

  function pcTick() {
    if (!pc.dialog.open) return;
    $('pcClock').textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    $('pcMode').textContent = state.demo ? 'Demostración' : 'En vivo';
    if (state.mode === 'armado') return;
    pcRenderHead();
    if (pc.view === 'live') pcRenderOps();
    if (pc.view === 'board') dayLanes();
  }

  function pcOnEvents(events) {
    if (!pc.dialog.open) return;
    const room = pcRoom();
    if (!room) return;
    const mine = room.role === 'gerencia' ? events : events.filter(e => e.room_key === room.key);
    if (!mine.length) return;
    state.unread[room.key] = 0;
    if (state.demo) mine.forEach(e => pcQueueChat(e.kind));
    if (pc.view === 'live') { pcRenderOps(); const log = $('pcLog'); if (log) pcFillLog(log, room); }
    else if (pc.view === 'results') pcRender();
    else if (pc.view === 'chat' && !state.demo) pcPaintChat();
  }

  // --- Armado del negocio ---------------------------------------------------
  // Una sala por área del negocio (Gerencia, Diseño, Compras, Presupuestos,
  // Ventas, Marketing), con el plan real que devuelve /api/consultas/negocio/progreso.
  // Cada tarea del armado vive en el área donde después se trabaja. Recepción
  // muestra lo que necesita una acción del usuario; las tareas que Agents todavía
  // no tomó esperan en su mesa y un mensajero las lleva a su sala cuando arrancan.
  // La computadora de cada sala lista sus operaciones con los mismos «Continuar»,
  // «Reintentar» y «Generar de nuevo» del modal. (room.stage es el índice del área.)
  const PLAN = window.DPIABusinessPlan;
  const GROUP_COLOR = { done: '#2fb67c', active: '#40b7d8', error: '#e5527a', waiting: '#ffbb29', pending: '#b9b2d6' };
  const GROUP_FLASH = { done: '¡Lista!', active: 'Trabajando…', error: '¡Falló!', waiting: 'Esperando datos', pending: 'En espera' };
  // El micrositio (10), el catálogo (11) y el video (36) piden datos o autorizaciones
  // que solo pide el modal: desde la oficina se los abre allí.
  const MODAL_ONLY = new Set([10, 11, 36]);
  const BUILD_METRICS = ['Tareas listas', 'En curso', 'Con error', 'Esperan tu acción'];
  const build = {
    plan: null, schedule: null, ops: {}, couriers: [], loaded: false, available: false, timer: null, polling: false,
    submissions: new Set(), errors: new Map(), flash: {}, seq: 0, metricLabels: null, userChose: false,
  };
  const ROOMS = PLAN ? PLAN.areas : [];
  const AREA_OF = {}, MILESTONE_OF = {};
  ROOMS.forEach(area => area.operations.forEach(([id]) => { AREA_OF[id] = area; }));
  if (PLAN) PLAN.stages.forEach((stage, i) => stage.operations.forEach(([id]) => { MILESTONE_OF[id] = i; }));
  // Orden de cada operación dentro del plan (el mismo del modal), no por número.
  const ORDER = {};
  if (PLAN) PLAN.stages.flatMap(stage => stage.operations).forEach(([id], i) => { ORDER[id] = i; });
  const orderedOps = () => PLAN.stages.flatMap(stage => stage.operations.map(([id]) => build.ops[id])).filter(Boolean);
  const boxOf = key => state.layout.find(b => b.room.key === key);
  const shortLabel = text => (text.length > 26 ? text.slice(0, 25) + '…' : text);

  function buildOffice() {
    return { business_type: 'armado', saved: true, rooms: [
      { key: 'recepcion', name: 'Recepción', label: 'Recepción', role: 'recepcion', color: '#8a7fb8', skills: [],
        title: 'Recepción — lo que necesita de vos',
        desc: 'Lo que espera una decisión o un dato tuyo. Lo demás lo hacen los agentes solos.' },
      ...ROOMS.map((area, i) => ({ key: area.key, name: area.short, label: area.name, role: area.role, color: area.color,
        skills: [], stage: i, title: area.name, desc: area.desc + ' · ' + area.operations.length + ' tareas del armado.' })),
    ] };
  }

  // Recepción: lo que necesita al usuario. Las demás salas: las tareas de su área.
  const needsYou = () => orderedOps().filter(op => PLAN.needsUser(op, op.id) && !build.submissions.has(op.id));
  const queued = () => orderedOps().filter(op => !op.delivered);
  function roomOps(room) {
    if (room.stage == null) return needsYou();
    return ROOMS[room.stage].operations.map(([id]) => build.ops[id]).filter(Boolean);
  }

  function buildCounter(room) {
    if (!build.loaded) return '';
    if (room.stage == null) { const n = roomOps(room).length; return n ? ' · ' + n + ' para vos' : ''; }
    const ops = roomOps(room);
    return ' · ' + ops.filter(op => op.group === 'done').length + '/' + ops.length;
  }

  function buildDrawRoom(b, t) {
    if (b.room.stage == null) {
      // Mesa de entrada con las fichas que esperan turno.
      box(b.x0 + 4.2, b.y0 + 0.4, 1.3, 0.9, 12, '#8a6a4f');
      const waiting = queued().length;
      for (let i = 0; i < Math.min(waiting, 10); i++) box(b.x0 + 4.3 + (i % 2) * 0.6, b.y0 + 0.55, 0.45, 0.6, 2, i % 2 ? '#f5f3fc' : '#ffffff', 12 + Math.floor(i / 2) * 2.4);
      return;
    }
    // Una baldosa por tarea de la etapa: gris si todavía no llegó, color según su estado.
    roomOps(b.room).forEach((op, i) => {
      const gx = b.x0 + 1.4 + i * 0.5, gy = b.y1 - 0.6;
      let color = op.delivered ? GROUP_COLOR[op.group] : 'rgba(255,255,255,.35)';
      if (op.delivered && op.group === 'active' && !reduceMotion.matches && Math.floor(t / 420) % 2) color = '#2b8fb0';
      poly([iso(gx, gy, 1), iso(gx + 0.38, gy, 1), iso(gx + 0.38, gy + 0.38, 1), iso(gx, gy + 0.38, 1)], color, op.delivered ? '#ffffff' : null);
    });
  }

  // Pizarra en la pared izquierda: un tablero en miniatura de la sala, ilegible a
  // propósito. Cada tarea es un bloque que se desliza a su columna cuando cambia.
  const WALL_LANES = { pending: 0, active: 1, waiting: 1, error: 2, done: 3 };
  function wallBoard2D(b, t) {
    const gx = b.x0, gy0 = b.y0 + 0.9, gy1 = b.y0 + 4.6, z0 = 9, z1 = WALL - 3;
    const hover = state.hoverBoard === b.room.key;
    poly([iso(gx, gy0, z0), iso(gx, gy1, z0), iso(gx, gy1, z1), iso(gx, gy0, z1)], '#ffffff', hover ? '#ffbb29' : shade(roleOf(b.room).color, -0.1));
    if (hover) { ctx.lineWidth = 2.5; ctx.strokeStyle = '#ffbb29'; ctx.stroke(); }
    const laneW = (gy1 - gy0 - 0.2) / 4;
    // Encabezados y separadores de columna.
    ['#b9b2d6', '#40b7d8', '#e5527a', '#2fb67c'].forEach((color, lane) => {
      // La pared corre de derecha a izquierda en pantalla: se invierte para leer como un tablero.
      const a = gy0 + 0.1 + (3 - lane) * laneW;
      poly([iso(gx, a + 0.05, z1 - 4.5), iso(gx, a + laneW - 0.05, z1 - 4.5), iso(gx, a + laneW - 0.05, z1 - 2.5), iso(gx, a + 0.05, z1 - 2.5)], color);
      if (lane < 3) poly([iso(gx, a - 0.01, z0 + 2), iso(gx, a + 0.01, z0 + 2), iso(gx, a + 0.01, z1 - 5.5), iso(gx, a - 0.01, z1 - 5.5)], '#ddd8ee');
    });
    for (const { op, id, color } of wallItems(b.room, t)) {
      const a = gy0 + 0.1 + (3 - op.wall.lane) * laneW + 0.07, w = laneW - 0.14;
      const top = z1 - 6.5 - op.wall.slot * 3.1, bottom = top - 2.4;
      if (bottom < z0 + 1) continue;
      poly([iso(gx, a, bottom), iso(gx, a + w, bottom), iso(gx, a + w, top), iso(gx, a, top)], color);
      // Garabato ilegible: el «texto» de la tarjeta.
      const scribble = 0.25 + seeded(id) * 0.55;
      poly([iso(gx, a + 0.06, top - 1.3), iso(gx, a + 0.06 + w * scribble, top - 1.3), iso(gx, a + 0.06 + w * scribble, top - 0.8), iso(gx, a + 0.06, top - 0.8)], 'rgba(23,19,46,.45)');
    }
    const corners = [iso(gx, gy0, z0), iso(gx, gy1, z0), iso(gx, gy1, z1), iso(gx, gy0, z1)];
    const xs = corners.map(p => p.x), ys = corners.map(p => p.y);
    b.wallBoard = { x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) };
  }

  // Posición animada de cada tarea en la pizarra (columna y fila) y su color.
  const WALL_HEAD = ['#b9b2d6', '#40b7d8', '#e5527a', '#2fb67c'];
  // Qué muestra la pizarra de cada sala:
  // - Armado: las tareas de la etapa (pendiente, en curso, error, lista).
  // - Operación diaria: lo que el agente está haciendo (entra, en proceso, alerta,
  //   resuelto). Gerencia junta lo de todas las salas.
  function boardEntries(room) {
    const now = performance.now();
    if (state.mode === 'armado') return roomOps(room).map(op => ({
      obj: op, id: op.id, lane: WALL_LANES[op.group] ?? 0,
      hot: op.group === 'active' || (op.changedAt && now - op.changedAt < 2500),
    }));
    const ops = room.role === 'gerencia'
      ? Object.values(state.ops).flat().sort((a, b) => b.start - a.start).slice(0, 9)
      : (state.ops[room.key] || []);
    return ops.slice().reverse().map(op => {
      const p = op.dur ? (now - op.start) / op.dur : 1;
      const lane = p >= 1 ? (op.kind === 'alerta' ? 2 : 3) : p < 0.3 ? 0 : 1;
      return { obj: op, id: op.start, lane, hot: lane === 1 || now - op.start < 2500 };
    });
  }

  function wallItems(room, t) {
    const slots = [0, 0, 0, 0];
    const step = reduceMotion.matches ? 1 : 0.14;
    return boardEntries(room).map(({ obj, id, lane, hot }) => {
      const slot = slots[lane]++;
      obj.wall = obj.wall ? { lane: obj.wall.lane + (lane - obj.wall.lane) * step, slot: obj.wall.slot + (slot - obj.wall.slot) * step } : { lane, slot };
      let color = WALL_HEAD[lane];
      if (hot && !reduceMotion.matches && Math.floor(t / 380) % 2) color = shade(color, 0.35);
      return { op: obj, id, color };
    });
  }

  // La misma pizarra para la vista 3D: se pinta en la textura de la pantalla de pared.
  function paintWallBoard(room, c, w, h, t) {
    if (sales.paint(room,c,w,h)) return;
    const hover = state.hoverBoard === room.key;
    c.fillStyle = '#ffffff'; c.fillRect(0, 0, w, h);
    const pad = 14, laneW = (w - pad * 2) / 4;
    WALL_HEAD.forEach((color, lane) => {
      const x = pad + lane * laneW;
      c.fillStyle = color; c.fillRect(x + 4, pad, laneW - 8, 10);
      if (lane) { c.fillStyle = '#ddd8ee'; c.fillRect(x - 1, pad + 16, 2, h - pad * 2 - 16); }
    });
    for (const { op, id, color } of wallItems(room, t)) {
      const x = pad + op.wall.lane * laneW + 8, y = pad + 20 + op.wall.slot * 22, bw = laneW - 16;
      if (y + 17 > h - 6) continue;
      c.fillStyle = color; c.fillRect(x, y, bw, 17);
      c.fillStyle = 'rgba(23,19,46,.45)';
      c.fillRect(x + 5, y + 6, (bw - 10) * (0.3 + seeded(id) * 0.6), 3);
      c.fillRect(x + 5, y + 12, (bw - 10) * (0.2 + seeded(id + 7) * 0.4), 2);
    }
    c.lineWidth = hover ? 10 : 4; c.strokeStyle = hover ? '#ffbb29' : roleOf(room).color;
    c.strokeRect(0, 0, w, h);
  }

  // Zona tocable de la pantalla de pared en 3D (x=0.255, z 0.845–3.155, alto 1.11–2.21).
  function wallBoard3D(b) {
    const px = 0.866 * 32 * Math.SQRT2;
    const corners = [[0.845, 1.11], [3.155, 1.11], [3.155, 2.21], [0.845, 2.21]].map(([gy, y]) => iso(b.x0 + 0.255, b.y0 + gy, y * px));
    const xs = corners.map(p => p.x), ys = corners.map(p => p.y);
    b.wallBoard = { x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) };
  }

  function along(path, p) {
    const lengths = path.slice(1).map((pt, i) => Math.hypot(pt[0] - path[i][0], pt[1] - path[i][1]));
    let rest = p * lengths.reduce((a, b) => a + b, 0);
    for (let i = 0; i < lengths.length; i++) {
      if (rest <= lengths[i] || i === lengths.length - 1) {
        const f = lengths[i] ? Math.min(1, rest / lengths[i]) : 1;
        return [path[i][0] + (path[i + 1][0] - path[i][0]) * f, path[i][1] + (path[i + 1][1] - path[i][1]) * f];
      }
      rest -= lengths[i];
    }
    return path[path.length - 1];
  }

  function buildSpawn(op, delay) {
    const from = boxOf('recepcion'), to = boxOf(op.stage.key);
    if (!from || !to || reduceMotion.matches) { op.delivered = true; return; }
    // Sale de Recepción, recorre los pasillos y entra por el frente de la sala.
    const path = [[from.x0 + 3, from.y0 + 4.2], [from.x0 + 3, from.y1 + 0.5], [to.x1 + 0.5, from.y1 + 0.5],
      [to.x1 + 0.5, to.y1 + 0.5], [to.x0 + 3.1, to.y1 + 0.5], [to.x0 + 3.1, to.y0 + 4.4]];
    const length = path.slice(1).reduce((sum, pt, i) => sum + Math.hypot(pt[0] - path[i][0], pt[1] - path[i][1]), 0);
    build.couriers.push({ op, path, start: performance.now() + delay, dur: Math.max(1800, length * 230), color: op.stage.color });
  }

  function buildArrive(op) {
    op.delivered = true;
    build.flash[op.stage.key] = { text: GROUP_FLASH[op.group], color: GROUP_COLOR[op.group], until: performance.now() + 2600 };
    buildMetrics();
  }

  function buildActive(now) {
    state.active = {};
    if (build.couriers.some(c => c.start <= now)) state.active.recepcion = { text: 'Repartiendo tareas', until: Infinity };
    for (const stage of ROOMS) {
      const flash = build.flash[stage.key];
      const running = roomOps({ stage: ROOMS.indexOf(stage) }).find(op => op.delivered && op.group === 'active');
      if (flash && flash.until > now) state.active[stage.key] = flash;
      else if (running) state.active[stage.key] = { text: shortLabel(running.label), until: Infinity };
    }
  }

  function buildDrawCouriers(t, visible = true) {
    const now = performance.now();
    build.couriers = build.couriers.filter(c => {
      const p = (now - c.start) / c.dur;
      if (p >= 1) { buildArrive(c.op); return false; }
      if (p < 0 || !visible) return true;
      const [gx, gy] = along(c.path, p);
      const head = person(gx, gy, c.color, t, true);
      // La ficha que lleva, con el número de operación.
      roundRect(head.x - 11, head.y - 18, 22, 14, 3);
      ctx.fillStyle = '#ffffff'; ctx.fill();
      ctx.strokeStyle = c.color; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = '#17132e'; ctx.font = '800 9px Inter, "Segoe UI", Arial, sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(String(c.op.id), head.x, head.y - 10.5);
      return true;
    });
    buildActive(now);
  }

  // Reparte de nuevo todas las fichas que Agents ya tomó: es la animación de entrada.
  function buildDistribute() {
    build.couriers = [];
    let delay = 400;
    for (const op of orderedOps()) {
      op.delivered = false;
      if (op.group !== 'pending') { buildSpawn(op, delay); delay += 320; }
    }
  }

  function buildLog(roomKey, text) {
    state.events.push({ id: 'armado-' + (++build.seq), room_key: roomKey || 'recepcion', summary: text, created_at: new Date().toISOString() });
    state.events = state.events.slice(-80);
    if (state.mode !== 'armado') return;
    renderEvents($('feed'), state.events.slice(-20));
    if (state.selected) renderEvents($('roomEvents'), state.events.filter(e => e.room_key === state.selected).slice(-8));
  }

  function buildSummary() {
    const ops = orderedOps(), count = g => ops.filter(op => op.group === g).length;
    return count('done') + ' de ' + ops.length + ' tareas listas · ' + count('active') + ' en curso · ' + count('error') + ' con error';
  }

  // La fuente de verdad es el plan de Agents. La animación de reparto no modifica el estado.
  const lanes = [['pending','Recepción'], ['active','En curso'], ['waiting','Esperando datos'],
    ['error','Con error'], ['done','Listas']];
  const columns = new Map(), cards = new Map();
  let boardTrigger = null;

  function initBoard() {
    const filter = $('boardRoom');
    filter.add(new Option('Todas las salas',''));
    filter.add(new Option('Recepción (para vos)','recepcion'));
    for (const stage of ROOMS) filter.add(new Option(stage.short,stage.key));
    for (const [group,title] of lanes) {
      const col = el('section','kan-lane');
      col.dataset.group = group;
      col.style.setProperty('--tone', GROUP_COLOR[group]);
      const count = el('span'), heading = el('h3',null,title);
      heading.append(count);
      const list = el('div','kan-list');
      col.append(heading,list);
      $('boardLanes').append(col);
      columns.set(group,{count,list});
    }
    filter.onchange = () => {
      select(filter.value || null);
      renderBoard();
      $('boardLanes').scrollLeft = 0;
      for (const {list} of columns.values()) list.scrollTop = 0;
    };
    $('showBoard').onclick = () => {
      build.userChose = true;
      setMode('armado');
      showBoard('', $('showBoard'));
    };
    $('roomBoard').onclick = () => showBoard(state.selected, $('roomBoard'));
    $('backToMap').onclick = () => hideBoard(true);
    $('taskBoard').onkeydown = event => {
      if (event.key === 'Escape') hideBoard(true);
    };
  }

  function showBoard(key, trigger) {
    if (walking) setWalk(false);
    boardTrigger = trigger;
    $('boardRoom').value = key;
    $('boardNotice').textContent = build.preview ? 'Demostración con datos de ejemplo. No se envían acciones a Agents.' : 'Agents actualiza las tarjetas automáticamente. Tocá una para ver sus detalles.';
    $('showBoard').hidden = $('roomBoard').hidden = true;
    canvas.inert = true;
    $('officeHint').hidden = true;
    select(key || null);
    $('taskBoard').hidden = false;
    renderBoard();
    $('boardRoom').focus();
    $('boardLanes').scrollLeft = 0;
    for (const {list} of columns.values()) list.scrollTop = 0;
  }

  function hideBoard(refocus = false) {
    $('taskBoard').hidden = true;
    canvas.inert = false;
    $('officeHint').hidden = false;
    $('showBoard').hidden = false;
    $('roomBoard').hidden = state.mode !== 'armado';
    if (refocus) (boardTrigger?.offsetWidth ? boardTrigger : canvas).focus();
  }

  function boardCard(op) {
    const card = el('button','kan-card');
    card.type = 'button';
    card.dataset.id = op.id;
    const meta = el('span','kan-meta','#' + op.id + ' · ' + op.stage.short);
    card.append(meta,el('strong',null,op.label),el('small'));
    card.onclick = () => {
      openPc(op.stage.key,'ops');
      const target = $('pcView').querySelector('[data-operation="' + op.id + '"]');
      if (target) {
        target.tabIndex = -1;
        target.focus({preventScroll:true});
        target.scrollIntoView({block:'center'});
      }
    };
    cards.set(op.id,card);
    return card;
  }

  function renderBoard() {
    if ($('taskBoard').hidden) return;
    const key = $('boardRoom').value;
    const ops = orderedOps().filter(op => !key || (key === 'recepcion' ? PLAN.needsUser(op, op.id) : op.stage.key === key));
    const visible = new Set(ops.map(op => op.id));
    for (const [id,card] of cards) if (!visible.has(id)) card.remove();
    const done = ops.filter(op => op.group === 'done').length;
    $('boardProgress').max = ops.length || 1;
    $('boardProgress').value = done;
    $('boardCount').textContent = key === 'recepcion' ? ops.length + ' en espera' : done + ' de ' + ops.length + ' listas';
    for (const op of ops) {
      const card = cards.get(op.id) || boardCard(op);
      const {list} = columns.get(op.group);
      const status = PLAN.labels[op.status] || op.status;
      if (card.lastChild.textContent !== status) card.lastChild.textContent = status;
      if (card.parentNode === list) continue;
      const before = card.isConnected && card.getBoundingClientRect();
      const focused = document.activeElement === card;
      const next = Array.from(list.children).find(item => ORDER[item.dataset.id] > ORDER[op.id]);
      list.insertBefore(card,next || null);
      if (focused) card.focus({preventScroll:true});
      if (before && !reduceMotion.matches) {
        const after = card.getBoundingClientRect();
        // La copia vuela por encima de las columnas sin alterar su desplazamiento.
        const ghost = card.cloneNode(true);
        ghost.removeAttribute('data-id');
        ghost.inert = true;
        ghost.classList.add('kan-flight');
        Object.assign(ghost.style,{left:before.left+'px',top:before.top+'px',width:before.width+'px'});
        document.body.append(ghost);
        const flight = ghost.animate([{transform:'none'},{transform:'translate('+(after.left-before.left)+'px,'+(after.top-before.top)+'px)',opacity:0}],{duration:480,easing:'ease-in-out'});
        flight.onfinish = flight.oncancel = () => ghost.remove();
      }
    }
    for (const {count,list} of columns.values()) count.textContent = list.childElementCount;
  }

  // Barra de armado: el mismo porcentaje de completitud que el modal
  // «Preparando tu negocio», visible en la Oficina IA en cualquier modo.
  function updateBuildProgress() {
    const wrap = $('buildProgress');
    if (!build.loaded) { wrap.hidden = true; return; }
    const ops = orderedOps(), total = ops.length || 1, count = g => ops.filter(op => op.group === g).length;
    const done = count('done'), active = count('active'), error = count('error'), needs = needsYou().length;
    const pct = Math.round((done / total) * 100);
    wrap.hidden = false;
    $('buildProgressFill').style.width = pct + '%';
    $('buildProgressText').textContent = done + '/' + total + ' listas (' + pct + '%)'
      + (active ? ' · ' + active + ' en curso' : '')
      + (error ? ' · ' + error + ' con error' : '')
      + (needs ? ' · ' + needs + (needs === 1 ? ' espera tu acción' : ' esperan tu acción') : '');
  }

  function buildMetrics() {
    updateBuildProgress();
    if (state.mode !== 'armado') return;
    const ops = orderedOps(), count = g => ops.filter(op => op.group === g).length;
    $('mContacts').textContent = count('done'); $('mSales').textContent = count('active');
    $('mPayments').textContent = count('error'); $('mAlerts').textContent = needsYou().length;
  }

  function buildApply(plan) {
    const first = !build.loaded;
    build.plan = plan;
    build.schedule = (plan.schedule && plan.schedule.id) || build.schedule;
    build.loaded = build.available = true;
    const changes = [];
    for (const stage of PLAN.stages) for (const [id, label] of stage.operations) {
      const info = PLAN.statusOf(plan, id), prev = build.ops[id];
      const op = Object.assign(prev || { id, label, stage: AREA_OF[id], milestone: MILESTONE_OF[id], delivered: false }, info, { group: PLAN.group(info.status) });
      build.ops[id] = op;
      if (!first && prev && prev.lastStatus !== op.status) { changes.push(op); op.changedAt = performance.now(); op.changedFrom = prev.lastStatus; }
      op.lastStatus = op.status;
      const carried = build.couriers.some(c => c.op === op);
      if (op.group === 'pending') {
        op.delivered = false;
        if (carried) build.couriers = build.couriers.filter(c => c.op !== op);
      } else if (!op.delivered && !carried) {
        if (state.mode === 'armado' && !first) buildSpawn(op, 0); else if (state.mode !== 'armado') op.delivered = true;
      } else if (op.delivered && !carried && changes.includes(op)) {
        build.flash[op.stage.key] = { text: GROUP_FLASH[op.group], color: GROUP_COLOR[op.group], until: performance.now() + 2600 };
      }
    }
    for (const op of changes) buildLog(op.stage.key, '#' + op.id + ' ' + op.label + ' → ' + (PLAN.labels[op.status] || op.status));
    if (first && state.mode === 'armado') { buildDistribute(); buildLog(null, buildSummary()); }
    buildMetrics();
    renderBoard();
    const filter = $('boardRoom').value;
    const last = changes.filter(op => !filter || filter === 'recepcion' || filter === op.stage.key).pop();
    if (last && !$('taskBoard').hidden) {
      $('boardNotice').textContent = '#' + last.id + ' · ' + last.label + ' → ' + PLAN.labels[last.status];
    }
    if (state.mode === 'armado') {
      if (state.selected) select(state.selected);
      if (pc.dialog.open) buildPcRender(pcRoom());
    } else if (pc.dialog.open && pc.view === 'board') pcRender();
  }

  // Vista de ejemplo aislada. Solo se crea al abrir el armado sin un plan real.
  function previewPlan() {
    build.preview = true;
    const operations = {
      1: {state:'COMPLETED', text:'Ejemplo de objetivo comercial definido.'},
      2: {state:'RUNNING'}, 3: {state:'WAITING_DEPENDENCY'},
      7: {state:'COMPLETED'}, 8: {state:'RUNNING'},
      13: {state:'COMPLETED'}, 18: {state:'FAILED', error:'Ejemplo de presupuesto pendiente de revisión.'},
    };
    buildApply({operations});
  }

  function previewTick() {
    if (!build.preview || state.mode !== 'armado') return;
    const steps = ['PENDING','RUNNING','WAITING_DEPENDENCY','RUNNING','COMPLETED'];
    const operations = build.plan.operations;
    const id = 2 + Math.floor(build.tick / steps.length) % 5;
    const step = (build.tick + 2) % steps.length;
    operations[id] = {state:steps[step]};
    build.tick++;
    buildApply({operations});
    build.timer = setTimeout(previewTick, 4500);
  }

  async function buildPoll() {
    if (build.preview) return;
    clearTimeout(build.timer);
    if (build.polling) return;
    build.polling = true;
    try {
      if (!document.hidden || !build.loaded) {
        const query = build.schedule ? '?schedule_id=' + encodeURIComponent(build.schedule) : '';
        const response = await fetch('/api/consultas/negocio/progreso' + query, { signal: AbortSignal.timeout(8000), credentials: 'same-origin', cache: 'no-store' });
        const data = await response.json().catch(() => ({}));
        if (response.ok && data.business) buildApply(data.business);
      }
    } catch (_) { /* se reintenta en el próximo ciclo */ }
    build.polling = false;
    buildRenderSwitch();
    if (state.mode === 'armado') build.timer = setTimeout(buildPoll, 6000);
  }

  async function buildContinue(op) {
    if (build.preview || !build.schedule || build.submissions.has(op.id)) return;
    build.submissions.add(op.id); build.errors.delete(op.id);
    pcRender();
    try {
      const response = await fetch('/api/consultas/negocio/progreso', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-DPIA-Action': 'continue-operation' },
        body: JSON.stringify({ schedule_id: build.schedule, operation_id: op.id }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) build.errors.set(op.id, data.message || data.error || 'Agents no aceptó la solicitud.');
      else buildLog(op.stage.key, '#' + op.id + ' ' + op.label + ' → enviada a Agents');
    } catch (_) {
      build.errors.set(op.id, 'No se confirmó la solicitud. Consultá el estado.');
    }
    build.submissions.delete(op.id);
    if (pc.dialog.open) pcRender();
    buildPoll();
  }

  function buildSelect(room) {
    $('roomName').textContent = room.name;
    $('roomDot').style.background = room.color;
    $('roomRole').textContent = room.desc;
    const ops = roomOps(room), chips = [];
    if (room.stage == null) chips.push(ops.length ? ops.length + ' esperan tu acción' : 'Nada pendiente de tu parte');
    else for (const [group, text] of [['done', 'listas'], ['active', 'en curso'], ['error', 'con error'], ['waiting', 'esperando datos'], ['pending', 'pendientes']]) {
      const n = ops.filter(op => op.group === group).length;
      if (n) chips.push(n + ' ' + text);
    }
    $('roomSkills').replaceChildren(...chips.map(text => el('span', null, text)));
    $('openPc').textContent = '🖥 Ver las operaciones de esta sala';
    renderEvents($('roomEvents'), state.events.filter(e => e.room_key === room.key).slice(-8));
  }

  const BUILD_APPS = [['board', 'Pizarra', 'results'], ['ops', 'Operaciones', 'live'], ['log', 'Cambios', 'chat']];
  const appsFor = room => room.key === 'diseno' ? [['site', 'Micrositio', 'site'], ...BUILD_APPS] : BUILD_APPS;

  // --- Micrositio en la sala de Diseño --------------------------------------
  // Bot 421 permite mostrar en un iframe solo una vista anónima del micrositio
  // (portada, nombre y descripción). Editar y comprar se abren en otra pestaña.
  // Visitas recientes al micrositio (sala de Ventas): foto de actividad de los
  // últimos 5 minutos, no una cuenta en vivo al segundo. Se refresca cada vez
  // que se mira la sala, con un margen de 20s para no golpear el servidor.
  const VISITS_TTL = 20000;
  async function loadVisits(publicationId, after) {
    const cached = state.visits[publicationId];
    if (cached && (cached.loading || performance.now() - cached.at < VISITS_TTL)) return;
    state.visits[publicationId] = Object.assign({}, cached, { loading: true });
    let count = null;
    try {
      const response = await fetch('/api/oficina/visitas?publicacion_id=' + publicationId, { credentials: 'same-origin', cache: 'no-store' });
      const data = await response.json().catch(() => ({}));
      if (response.ok && data.success) count = data.visitas_recientes;
    } catch (_) { /* se reintenta la próxima vez que se mire la sala */ }
    state.visits[publicationId] = { count, at: performance.now(), loading: false };
    if (after) after();
  }
  function visitsChip(publicationId) {
    const v = state.visits[publicationId];
    if (!v || (v.count == null && v.loading)) return '👥 visitas recientes: calculando…';
    if (v.count == null) return '👥 visitas recientes: no disponibles';
    return '👥 ' + v.count + (v.count === 1 ? ' persona en el sitio (5 min)' : ' personas en el sitio (5 min)');
  }
  const site = { publication: null, data: null, loading: false, error: null };
  function sitePublication() {
    // Con un negocio elegido, Diseño muestra el micrositio de ese negocio (mismo endpoint de Bot421).
    if (state.mode !== 'armado' && biz.selected && !state.demo) return biz.selected.publicacion_id;
    const evidence = build.plan && build.plan.operations && build.plan.operations['10'];
    const id = evidence && evidence.publication && evidence.publication.publication_id;
    if (Number.isInteger(id) && id > 0) return id;
    const url = evidence && evidence.publication && evidence.publication.url;
    const match = typeof url === 'string' && url.match(/\/publicacion\/([1-9]\d*)$/);
    return match ? Number(match[1]) : null;
  }
  async function siteLoad() {
    const id = sitePublication();
    if (!id || site.loading || (site.publication === id && (site.data || site.error))) return;
    site.publication = id; site.loading = true; site.error = null;
    try {
      const response = await fetch('/api/oficina/micrositio?publicacion_id=' + id, { credentials: 'same-origin', cache: 'no-store' });
      const data = await response.json().catch(() => ({}));
      if (response.ok && data.success) site.data = data; else site.error = data.error || 'microsite_unavailable';
    } catch (_) { site.error = 'microsite_unavailable'; }
    site.loading = false;
    if (pc.dialog.open && pc.view === 'site') pcRender();
  }
  function siteLink(text, href, primary) {
    const link = el('a', primary ? 'pc-site-button primary' : 'pc-site-button', text);
    link.href = href; link.target = '_blank'; link.rel = 'noopener noreferrer';
    return link;
  }
  function siteView() {
    const intro = el('p', 'pc-desc', 'Tu micrositio tal como lo ven los clientes. Para editarlo o comprar se abre en otra pestaña, con tu sesión.');
    const id = sitePublication();
    if (!id) {
      const note = el('p', 'pc-note', build.loaded
        ? 'Tu micrositio todavía no está creado. Lo arma la tarea #10 «Crear micrositio en DPIA».'
        : 'Cuando crees tu negocio, acá vas a ver tu micrositio.');
      return [intro, note];
    }
    siteLoad();
    if (site.loading || site.publication !== id) return [intro, el('p', 'pc-note', 'Cargando tu micrositio…')];
    if (site.error) return [intro, el('p', 'pc-task-error', 'No se pudo cargar el micrositio. Probá de nuevo en un momento.')];
    const data = site.data, actions = el('div', 'pc-site-actions');
    if (data.editor_url) actions.append(siteLink('Abrir el editor', data.editor_url, true));
    actions.append(siteLink('Ver el sitio', data.public_url, !data.editor_url));
    if (!data.embed_url) return [intro, el('p', 'pc-note', 'El micrositio todavía no tiene dirección propia (/p/…). Mientras tanto podés verlo en su página.'), actions];
    const frame = el('iframe', 'pc-site-frame');
    frame.src = data.embed_url;
    frame.title = 'Vista previa del micrositio';
    frame.loading = 'lazy';
    frame.referrerPolicy = 'no-referrer';
    // Sin scripts ni origen propio: es solo para mirar. Los enlaces abren pestañas nuevas.
    frame.setAttribute('sandbox', 'allow-popups allow-popups-to-escape-sandbox');
    return [intro, actions, frame];
  }
  const PC_LANES = [['pending', 'Pendientes'], ['active', 'En curso'], ['waiting', 'Esperando datos'], ['error', 'Con error'], ['done', 'Listas']];

  // Pizarra de la sala en la computadora: las tareas de esta etapa, en el orden
  // del plan, por columna de estado. La última que cambió queda resaltada.
  function buildPcBoard(room, ops) {
    const last = ops.filter(op => op.changedAt).sort((a, b) => b.changedAt - a.changedAt)[0];
    const parts = [el('p', 'pc-desc', last
      ? 'Último cambio: #' + last.id + ' ' + last.label + ' · ' + (PLAN.labels[last.changedFrom] || 'Pendiente') + ' → ' + (PLAN.labels[last.status] || last.status)
      : 'Las tareas de esta sala, en el orden del plan. Se mueven de columna cuando Agents las actualiza.')];
    const lanes = el('div', 'pc-lanes');
    for (const [group, title] of PC_LANES) {
      const items = ops.filter(op => op.group === group);
      const lane = el('section', 'pc-lane');
      lane.dataset.group = group;
      const head = el('h4', null, title);
      head.append(el('span', null, String(items.length)));
      lane.append(head);
      for (const op of items) {
        const card = el('article', 'pc-mini' + (op === last && performance.now() - op.changedAt < 15000 ? ' changed' : ''));
        card.dataset.operation = String(op.id);
        const open = el('button', 'pc-mini-title');
        open.type = 'button';
        open.append(el('span', null, '#' + op.id), document.createTextNode(' ' + op.label));
        open.title = 'Ver el detalle de esta operación';
        open.addEventListener('click', () => {
          pc.view = 'ops'; buildPcRender(pcRoom());
          const target = $('pcView').querySelector('.pc-task[data-operation="' + op.id + '"]');
          if (target) { target.tabIndex = -1; target.focus({ preventScroll: true }); target.scrollIntoView({ block: 'center' }); }
        });
        card.append(open);
        const error = build.errors.get(op.id) || op.error;
        if (error) card.append(el('small', 'pc-mini-error', error));
        const actions = buildActions(op);
        if (actions.childNodes.length) card.append(actions);
        lane.append(card);
      }
      if (!items.length) lane.append(el('p', 'pc-lane-empty', '—'));
      lanes.append(lane);
    }
    parts.push(lanes);
    return parts;
  }
  function buildOpenPc(room, view) {
    const changed = pc.key !== room.key;
    pc.key = room.key;
    const apps = appsFor(room);
    pc.view = view && apps.some(a => a[0] === view) ? view : (changed || !apps.some(a => a[0] === pc.view) ? (room.stage == null ? 'ops' : room.key === 'diseno' && sitePublication() ? 'site' : 'board') : pc.view);
    $('pcApps').replaceChildren(...apps.map(([id, label, icon]) => {
      const button = el('button');
      button.type = 'button'; button.setAttribute('role', 'tab'); button.dataset.view = id;
      button.innerHTML = '<svg class="pc-ico" viewBox="0 0 24 24" aria-hidden="true">' + ICONS[icon] + '</svg>';
      button.append(el('span', null, label));
      button.addEventListener('click', () => { pc.view = id; buildPcRender(pcRoom()); });
      return button;
    }));
    if (!pc.dialog.open) pc.dialog.showModal();
    buildPcRender(room);
    clearInterval(pc.timer); clearInterval(pc.chatTimer);
    pc.timer = setInterval(pcTick, 1000);
  }

  function waitingText(items) {
    return items.map(item => {
      if (typeof item === 'number' && build.ops[item]) return '#' + item + ' ' + build.ops[item].label;
      if (typeof item === 'string') return /^\d+$/.test(item) && build.ops[item] ? '#' + item + ' ' + build.ops[item].label : item;
      return item && (item.label || item.name || item.operation) ? String(item.label || item.name || item.operation) : JSON.stringify(item);
    }).join(', ');
  }

  function buildDetails(summary, text) {
    const details = el('details', 'pc-task-more');
    details.append(el('summary', null, summary), el('pre', null, text.length > 2400 ? text.slice(0, 2400) + '\n…' : text));
    return details;
  }

  function buildOpCard(op) {
    const card = el('article', 'pc-task');
    card.dataset.group = op.group; card.dataset.operation = String(op.id);
    const head = el('div', 'pc-task-head');
    head.append(el('span', 'pc-task-id', '#' + op.id), el('strong', null, op.label), el('span', 'pc-task-state', PLAN.labels[op.status] || op.status));
    card.append(head);
    const evidence = op.evidence || {};
    const error = build.errors.get(op.id) || op.error;
    if (error) card.append(el('p', 'pc-task-error', 'Motivo: ' + error));
    else if (Array.isArray(evidence.waiting_for) && evidence.waiting_for.length) card.append(el('p', 'pc-note', 'Espera: ' + waitingText(evidence.waiting_for)));
    if (typeof evidence.text === 'string' && evidence.text.trim()) card.append(buildDetails('Ver resultado', evidence.text));
    if (typeof evidence.request_preview === 'string' && evidence.request_preview.trim()) card.append(buildDetails('Ver solicitud a Agents', evidence.request_preview));
    const actions = buildActions(op);
    if (actions.childNodes.length) card.append(actions);
    return card;
  }

  // Carrito (12): el mismo aviso que el modal «Preparando tu negocio». Las claves de
  // pago se cargan en el micrositio (Bot 421), nunca en B2B.
  const paymentsUrl = url => typeof url === 'string' &&
    /^https:\/\/dpia\.site\/(p\/[a-z0-9]+(?:-[a-z0-9]+)*\/administrar#micro-payment-editor|publicacion\/[1-9]\d*)$/.test(url) ? url : null;
  function paymentsDialog(evidence) {
    if (document.querySelector('.of-pay')) return;
    const dialog = el('dialog', 'of-pay');
    dialog.setAttribute('aria-labelledby', 'ofPayTitle');
    const title = el('h2', null, 'Configurá el tipo de pago'); title.id = 'ofPayTitle';
    dialog.append(title,
      el('p', null, 'Para habilitar el carrito, configurá el tipo de pago desde tu micrositio. Las claves se cargan ahí, no en B2B.'),
      el('p', null, 'La tarea se completa sola cuando Bot421 confirma el pago activo.'));
    const actions = el('div', 'of-pay-actions');
    const url = paymentsUrl(evidence.configure_url);
    if (url) {
      const open = el('a', 'pc-site-button primary', 'Abrir medios de pago del micrositio');
      open.href = url; open.target = '_blank'; open.rel = 'noopener noreferrer';
      actions.append(open);
    }
    const close = el('button', 'pc-site-button', 'Cerrar'); close.type = 'button';
    close.addEventListener('click', () => dialog.close());
    actions.append(close);
    dialog.append(actions);
    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
  }

  function buildActions(op) {
    const evidence = op.evidence || {};
    if (op.id === 12 && evidence.needs_payment_setup === true && !build.preview) {
      const actions = el('div', 'pc-task-actions');
      const button = el('button', 'pc-task-button', 'Configurar pagos');
      button.type = 'button';
      button.addEventListener('click', () => paymentsDialog(evidence));
      actions.append(button);
      return actions;
    }
    const may = (evidence.can_continue ?? (op.content && op.content.can_continue) ?? (op.task && op.task.can_continue)) === true;
    const actions = el('div', 'pc-task-actions');
    if (build.submissions.has(op.id)) {
      const sending = el('span', 'pc-task-sending', 'Enviando a Agents…');
      sending.setAttribute('role', 'status');
      actions.append(sending);
    } else if (build.preview) {
      actions.append(el('span','pc-note','Ejemplo · solo lectura'));
    } else if (MODAL_ONLY.has(op.id)) {
      if (op.group !== 'done' || may) {
        const link = el('a', 'pc-task-link', 'Abrir en «Preparando tu negocio»');
        link.href = '/?office_plan=1&business_schedule=' + encodeURIComponent(build.schedule || '') + '#agentPage';
        actions.append(link);
      }
    } else if (may) {
      const button = el('button', 'pc-task-button', evidence.can_regenerate === true ? 'Generar de nuevo' : op.status === 'error' ? 'Reintentar' : 'Continuar');
      button.type = 'button';
      button.addEventListener('click', () => buildContinue(op));
      actions.append(button);
    }
    return actions;
  }

  function buildPcRender(room) {
    if (!room) { closePc(); return; }
    pc.dialog.style.setProperty('--room', room.color);
    const ops = roomOps(room);
    $('pcTitle').textContent = room.title || room.name;
    $('pcSubtitle').textContent = room.stage == null ? 'Tareas que todavía no tomó Agents' : 'Armado del negocio' + buildCounter(room) + ' listas';
    const busy = ops.some(op => op.delivered && op.group === 'active') || (room.stage == null && build.couriers.length > 0);
    $('pcStatus').textContent = busy ? 'Trabajando' : 'Esperando';
    $('pcStatus').dataset.busy = String(busy);
    $('pcApps').querySelectorAll('button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.view === pc.view)));
    const view = $('pcView');
    view.dataset.view = pc.view;
    const open = new Set(Array.from(view.querySelectorAll('details[open]'), item =>
      item.closest('[data-operation]').dataset.operation + ':' + item.querySelector('summary').textContent));
    if (pc.view === 'log') {
      const events = (room.stage == null ? state.events : state.events.filter(e => e.room_key === room.key)).slice(-30);
      const log = el('ol', 'pc-log');
      log.replaceChildren(...(events.length ? events.map(event => {
        const li = el('li');
        li.append(el('time', null, '[' + timeLabel(event.created_at) + '] '), document.createTextNode(event.summary));
        return li;
      }) : [el('li', 'idle', '> todavía no hubo cambios en esta sala_')]));
      view.replaceChildren(el('p', 'pc-desc', 'Cambios de estado desde que abriste la oficina.'), log);
      return;
    }
    if (pc.view === 'site') {
      if (!view.querySelector('.pc-site-frame') || !site.data) view.replaceChildren(...siteView());
      return;
    }
    if (pc.view === 'board') {
      const scroll = view.querySelector('.pc-lanes') ? view.scrollTop : 0;
      view.replaceChildren(...(build.loaded ? buildPcBoard(room, ops) : [el('p', 'pc-note', 'Cargando el plan de tu negocio…')]));
      view.scrollTop = scroll;
      return;
    }
    const intro = el('p', 'pc-desc', room.stage == null
      ? 'Esto espera una decisión o un dato tuyo. Lo demás lo hacen los agentes solos.'
      : room.desc);
    const list = el('div', 'pc-tasks');
    if (!build.loaded) list.append(el('p', 'pc-note', 'Cargando el plan de tu negocio…'));
    else if (!ops.length) list.append(el('p', 'pc-note', room.stage == null ? 'No hay nada pendiente de tu parte. Los agentes siguen trabajando.' : 'Esta sala todavía no tiene tareas.'));
    else list.append(...ops.map(op => {
      const card = buildOpCard(op);
      if (room.stage == null) card.querySelector('.pc-task-id').textContent = '#' + op.id + ' · ' + op.stage.short;
      for (const detail of card.querySelectorAll('details')) {
        detail.open = open.has(op.id + ':' + detail.querySelector('summary').textContent);
      }
      return card;
    }));
    const extra = [];
    if (room.stage == null && build.loaded) {
      // La cola: tareas que Agents todavía no tomó. Solo informativa.
      const waiting = queued().filter(op => !ops.includes(op));
      if (waiting.length) {
        const more = el('details', 'pc-task-more pc-queue');
        more.append(el('summary', null, waiting.length + ' tareas esperan turno (las toman los agentes solos)'));
        const items = el('ul');
        items.append(...waiting.map(op => el('li', null, '#' + op.id + ' · ' + op.stage.short + ' · ' + op.label)));
        more.append(items);
        extra.push(more);
      }
    }
    const focusedCard = document.activeElement;
    const focusedId = view.contains(focusedCard) && focusedCard.dataset.operation;
    view.replaceChildren(intro, list, ...extra);
    if (focusedId) {
      const replacement = view.querySelector('[data-operation="' + focusedId + '"]');
      if (replacement) {
        replacement.tabIndex = -1;
        replacement.focus({preventScroll:true});
      }
    }
  }

  function buildRenderSwitch() {
    const box = $('modeSwitch');
    box.hidden = false;
    const example = state.mode === 'armado' ? Boolean(build.preview) : Boolean(state.demoMode);
    const armado = box.querySelector('[data-mode="armado"]');
    const missing = !state.demoMode && !build.available;
    armado.querySelector('small').textContent = state.demoMode ? 'Agents · demo' : missing ? 'Agents · sin armado' : 'Agents';
    armado.disabled = missing && state.mode !== 'armado';
    armado.title = missing ? 'Todavía no hay un negocio en armado con Agents. Crealo desde la pantalla Agente.' : '';
    $('showBoard').textContent = example ? 'Ver pizarra de tareas · demo' : 'Ver pizarra de tareas';
    box.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.mode === state.mode)));
    syncDemoView();
  }

  // El armado del negocio lo ejecuta DPIA Agents (las operaciones del plan); la operación diaria,
  // con el negocio ya creado, es DPIA Business. Se muestran por separado y no se mezclan.
  const PRODUCTS = {
    armado: ['DPIA Agents', 'Armado del negocio: DPIA Agents ejecuta las operaciones del plan para crear tu negocio.'],
    operacion: ['DPIA Business', 'Operación diaria: ventas, cobros y presupuestos del negocio ya creado, en DPIA Business.'],
  };
  function showProduct(mode) {
    const [name, title] = PRODUCTS[mode] || PRODUCTS.operacion;
    const tag = $('productTag');
    tag.textContent = name; tag.title = title;
    tag.classList.toggle('business', mode !== 'armado');
    $('pcProduct').textContent = name;
  }

  // Datos de ejemplo del armado aparte del plan real: al salir de la demo se restaura el plan real tal cual.
  function enterPreview() {
    if (build.preview) return;
    clearTimeout(build.timer);
    build.real = { plan: build.plan, schedule: build.schedule, ops: build.ops, loaded: build.loaded, available: build.available, flash: build.flash };
    Object.assign(build, { plan: null, ops: {}, loaded: false, flash: {}, couriers: [], tick: 0 });
    previewPlan();
  }
  function exitPreview() {
    if (!build.preview) return;
    clearTimeout(build.timer);
    const real = build.real || { plan: null, schedule: null, ops: {}, loaded: false, available: false, flash: {} };
    Object.assign(build, real, { preview: false, real: null, couriers: [] });
  }
  // Dibuja el modo Armado con lo que haya en build (real o demo) y arranca su ciclo.
  function showArmado() {
    clearTimeout(build.timer);
    state.office = buildOffice();
    state.events = []; state.active = {}; state.unread = {}; state.ops = {};
    $('modeBadge').textContent = build.preview ? 'Demostración' : 'En vivo';
    $('modeBadge').classList.toggle('live', !build.preview);
    computeLayout();
    select(null);
    renderEvents($('feed'), []);
    buildRenderSwitch();
    demoButton();
    if (build.loaded) { buildDistribute(); buildLog(null, buildSummary()); buildMetrics(); }
    if (build.preview) build.timer = setTimeout(previewTick, 4500);
    else buildPoll();
  }

  function setMode(mode) {
    if (state.mode === mode) return;
    if (mode === 'armado') {
      // Lo real primero: solo se muestra la demo si se eligió mostrarle una demo a un cliente.
      if (state.demoMode) enterPreview();
      else if (!build.available) { buildRenderSwitch(); return; }
    }
    closePc();
    closeAgentPop();
    if (walking) setWalk(false);
    state.mode = mode;
    showProduct(mode);
    hideBoard();
    document.querySelector('.of-agent-line').hidden = mode === 'armado';
    document.querySelector('.of-board').setAttribute('aria-label',mode === 'armado' ? 'Avance del armado' : 'Números de las últimas 24 horas');
    if (scene) toggleScene(prefer3D);
    const spans = document.querySelectorAll('.of-metrics span');
    if (!build.metricLabels) build.metricLabels = Array.from(spans, span => span.textContent);
    if (mode === 'armado') {
      state.realOffice = state.office === demoOffice ? realOperationOffice() : state.office;
      clearInterval(state.demoTimer);
      state.demo = false;
      spans.forEach((span, i) => { span.textContent = BUILD_METRICS[i]; });
      document.querySelector('.of-board h2').firstChild.textContent = 'Avance del armado ';
      document.querySelector('.of-board h2 small').hidden = true;
      $('officeHint').textContent = 'Cada sala es un área de tu negocio. Recepción te muestra lo que necesita de vos; tocá la computadora de una sala para ver sus tareas.';
    } else {
      state.office = state.realOffice;
      build.couriers = [];
      spans.forEach((span, i) => { span.textContent = build.metricLabels[i]; });
      document.querySelector('.of-board h2').firstChild.textContent = 'Pizarra de gerencia ';
      document.querySelector('.of-board h2 small').hidden = false;
      $('openPc').textContent = '🖥 Abrir la computadora del agente';
      $('officeHint').textContent = 'Tocá una sala para ver qué hace su agente, o su chat para abrir la computadora.';
    }
    $('demoToggle').hidden = mode === 'armado' && !state.authed;
    refreshBusinessStatus();
    showTab('live');
    if (mode === 'armado') { showArmado(); return; }
    computeLayout();
    select(null);
    clearTimeout(build.timer);
    exitPreview();
    buildRenderSwitch();
    setDemo(Boolean(state.demoMode));
  }

  // Diseño forma parte de la oficina diaria incluso sin plan de armado.
  // El micrositio se vincula cuando la operación 10 devuelve una publicación.
  function ensureDesignRoom() {
    const office = state.office;
    if (!state.catalog.roles.diseno || office.rooms.some(r => r.role === 'diseno')) return;
    if (office.rooms.length >= state.catalog.limits.rooms || office.designDismissed) return;
    office.rooms.push({ key: uniqueKey('diseno'), name: 'Diseño', role: 'diseno', skills: ['editar_micrositio'] });
  }

  function buildStart() {
    if (!PLAN) return;
    initBoard();
    $('modeSwitch').querySelectorAll('button').forEach(button => button.addEventListener('click', () => {
      build.userChose = true;
      setMode(button.dataset.mode);
    }));
    // Si el usuario ya tiene un negocio en armado, la oficina arranca mostrándolo.
    const button = $('showBoard');
    button.hidden = false;
    button.disabled = true;
    button.textContent = 'Cargando pizarra…';
    const initial = state.authed ? buildPoll() : Promise.resolve();
    initial.then(() => {
      button.disabled = false;
      buildRenderSwitch();
      if (build.available && !build.userChose && !state.demoMode) setMode('armado');
    });
    document.addEventListener('visibilitychange', () => { if (!document.hidden && state.mode === 'armado') buildPoll(); });
  }

  // --- Arranque -------------------------------------------------------------
  // Una falla del servidor nunca se muestra como demostración: se avisa y se ofrece reintentar.
  function showLoadError() {
    clearInterval(state.demoTimer);
    clearInterval(state.pollTimer);
    document.body.classList.remove('is-demo');
    document.body.classList.add('is-load-error');
    $('demoBanner').hidden = true;
    $('demoToggle').hidden = true;
    $('loginLink').hidden = true;
    $('modeSwitch').hidden = true;
    $('modeBadge').textContent = 'Sin conexión';
    $('loadError').hidden = false;
  }
  $('loadRetry').addEventListener('click', () => location.reload());

  async function start() {
    const catalogResponse = await fetch('/api/oficina/catalogo');
    if (!catalogResponse.ok) throw new Error('office_catalog_unavailable');
    state.catalog = await catalogResponse.json();
    for (const [value, label] of Object.entries(state.catalog.business_types)) $('businessType').add(new Option(label, value));
    // Solo un 401 significa «sin sesión» y abre la demostración. Cualquier otra falla llega a showLoadError.
    const response = await fetch('/api/oficina/configuracion', { credentials: 'same-origin' });
    if (response.ok) { const data = await response.json(); state.office = data.office; state.authed = true; }
    else if (response.status !== 401) throw new Error('office_configuration_unavailable');
    if (!state.office) state.office = { business_type: 'call_center', rooms: state.catalog.presets.call_center.map(r => ({ ...r, skills: [...r.skills] })), revision: 0, saved: false };
    ensureDesignRoom();
    state.ownOffice = state.office;
    if (state.authed) await loadBusinesses();
    $('businessType').value = state.office.business_type;
    $('authNotice').hidden = state.authed;
    $('loginLink').hidden = state.authed;
    computeLayout(); renderEditor();
    setDemo(!state.authed);
    if (state.authed) state.pollTimer = setInterval(poll, 5000);
    requestAnimationFrame(loop);
    buildStart();
  }
  start().catch(showLoadError);
})();
