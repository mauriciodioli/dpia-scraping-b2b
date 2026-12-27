/* DPIA: preserve the suggested task prompt; use a separate composer for clarifications. */
(()=>{'use strict';
 const button=document.getElementById('preparePrompt'),prompt=document.getElementById('promptText'),root=document.getElementById('queryConversation');
 if(!button||!prompt||!root)return;
 const relevant=()=>typeof queryJourney!=='undefined'&&['start','jobs'].includes(queryJourney);
 const action=()=>({explorar:'explore',novedades:'novel',local:'local',buscar:'search'})[typeof queryMode!=='undefined'?queryMode:'buscar']||'search';
 const identity=()=>JSON.stringify([queryJourney,action(),typeof currentEmail!=='undefined'?currentEmail:null]);
 const section=document.getElementById('intentPromptSection'),display=document.getElementById('intentPromptDisplay'),messages=document.getElementById('intentChatMessages'),preview=document.getElementById('intentTaskPreview'),chatInput=document.getElementById('intentChatInput'),chatLabel=document.getElementById('intentChatInputLabel');
 if(!section||!display||!messages||!preview||!chatInput||!chatLabel)return;
 let conversation=[],history=[],phase='DRAFT',objective='',fingerprint=identity(),busy=false,initial='',lastReply='',savedPrompt='',taskFields=null,pendingMessage=null,pendingNode=null,loadingNode=null;
 const defaultPrompt=()=>queryJourney==='jobs'?'Quiero encontrar oportunidades laborales reales. Identificá vacantes verificables, requisitos y enlaces de postulación; no inventes ofertas.':action()==='novel'?'Quiero descubrir novedades y tendencias de productos con potencial de reventa. Indicá oportunidades fundamentadas, sin inventar precios.':action()==='local'?'Quiero encontrar oportunidades comerciales locales para empezar a revender productos.':'Quiero descubrir productos con potencial de reventa para iniciar mi negocio, identificar oportunidades comerciales y posibles proveedores.';
 function firstQuestion(){return queryJourney==='jobs'?'¿Qué tipo de trabajo o puesto estás buscando?':action()==='novel'?'¿Querés descubrir novedades de distintas categorías o tenés algún tipo de producto en mente?':action()==='local'?'¿Querés explorar oportunidades de reventa en tu zona o tenés algún producto en mente?':'¿Querés explorar productos de distintas categorías para revender o ya tenés alguno en mente?';}
 function bubble(role,value){const node=document.createElement('div');node.className='intent-bubble intent-'+role;node.textContent=value;messages.append(node);messages.scrollTop=messages.scrollHeight;return node;}
 function loading(show){if(loadingNode){loadingNode.remove();loadingNode=null;}if(show){loadingNode=document.createElement('div');loadingNode.className='intent-bubble intent-assistant intent-loading';loadingNode.setAttribute('role','status');loadingNode.setAttribute('aria-label','Conectando con DPIA');const spinner=document.createElement('span');spinner.className='intent-small-spinner';spinner.setAttribute('aria-hidden','true');loadingNode.append(spinner,document.createTextNode(' Conectando con DPIA…'));messages.append(loadingNode);messages.scrollTop=messages.scrollHeight;}}
 function retryError(error){const offline=typeof navigator!=='undefined'&&navigator.onLine===false;const msg=offline?'Sin conexión a Internet. Tu mensaje quedó guardado.':error.message==='openai_auth_failed'?'DPIA no pudo autenticarse con OpenAI. Tu mensaje quedó guardado.':error.message==='openai_not_configured'?'DPIA no tiene configurada la clave de OpenAI. Tu mensaje quedó guardado.':error.name==='AbortError'||error.name==='TimeoutError'?'La conexión tardó demasiado. Tu mensaje quedó guardado.':'No se pudo procesar tu respuesta. Tu mensaje quedó guardado.';const node=bubble('assistant',msg);const retry=document.createElement('button');retry.type='button';retry.className='intent-retry-button';retry.textContent='Reintentar';retry.addEventListener('click',()=>{node.remove();submit();});node.append(document.createTextNode(' '),retry);}
 function ensurePrompt(){if(!relevant())return;const value=prompt.value.trim();if(value&&!history.length&&value!==savedPrompt)savedPrompt=value;if(!savedPrompt)savedPrompt=defaultPrompt();display.textContent=(phase==='READY_TO_CONFIRM'||phase==='CONFIRMED')&&objective?objective:savedPrompt;}
 function render(){const active=relevant();section.hidden=!active;messages.hidden=!active;preview.hidden=!active;chatInput.hidden=!active;chatLabel.hidden=!active;prompt.hidden=active;
  if(!active){window.DPIAConfirmedObjective=null;return;}
  ensurePrompt();
  // Show only the next question while clarifying; reveal defined fields at confirmation.
  const heading=document.createElement('strong');heading.textContent='Vista previa de la tarea';
  const state=document.createElement('span');state.className='intent-preview-state';
  const fields=taskFields||{};
  const taskTitle=fields.task_title||(queryJourney==='jobs'?'Buscar oportunidades laborales':'Descubrir productos para empezar a revender');
  const content=document.createElement('div');content.className='intent-preview-content';
  const add=(label,value)=>{if(!value)return;const row=document.createElement('div');row.className='intent-preview-row';const name=document.createElement('strong');name.textContent=label;const detail=document.createElement('div');detail.className='intent-preview-value';detail.textContent=value;row.append(name,detail);content.append(row);};
  if(phase==='READY_TO_CONFIRM'||phase==='CONFIRMED'){
   state.textContent=phase==='CONFIRMED'?'Confirmada':'Lista para confirmar';
   add('Título',taskTitle);add('Objetivo',objective);add('Tipo de investigación',fields.search_type);
   add('Mercado de búsqueda',fields.search_market);add('Categoría o producto',fields.product_category);
   add('Presupuesto',fields.budget);add('Resultado esperado',fields.expected_result);
   const note=document.createElement('p');note.className='intent-preview-pending';note.textContent=phase==='CONFIRMED'?'Objetivo confirmado. Podés continuar.':'¿La tarea está lista? Respondé «sí» o indicá qué querés agregar.';content.append(note);
  }else{
   state.textContent='En preparación';
   const pending=document.createElement('p');pending.className='intent-preview-pending';pending.textContent='Objetivo por definir. La vista previa se completará con tus respuestas.';content.append(pending);
  }
  const wasOpen=preview.querySelector('details')?.open===true;
  const disclosure=document.createElement('details');disclosure.className='intent-preview-disclosure';disclosure.open=wasOpen;
  const summary=document.createElement('summary');summary.append(heading,state);disclosure.append(summary,content);preview.replaceChildren(disclosure);

  if(!messages.childElementCount && phase==='DRAFT')bubble('assistant',firstQuestion());
  button.title=phase==='CONFIRMED'?'Continuar con la tarea':'Enviar mensaje al chat';button.setAttribute('aria-label',button.title);button.disabled=busy;button.classList.toggle('business-confirmed',phase==='CONFIRMED');
 }

 let businessIntent=false, closeBusiness=null;
 const businessStages=[["Interpretar el objetivo comercial","Investigar mercado, demanda y tendencias","Realizar benchmarking de competidores, precios y promociones","Analizar reputación y necesidades insatisfechas","Evaluar inversión, viabilidad y riesgos","Identificar requisitos legales y habilitaciones"],["Identificar proveedores, productos e insumos","Seleccionar productos y categorías","Crear identidad y posicionamiento comercial","Crear micrositio en DPIA","Generar catálogo, imágenes y descripciones","Habilitar carrito de compras"],["Relacionar productos, insumos y proveedores","Calcular inversión inicial y capital de trabajo","Analizar costos unitarios, recetas y stock según el rubro","Establecer precios, márgenes y punto de equilibrio","Proyectar flujo de caja","Preparar presupuestos comerciales y ganancias estimadas","Configurar entregas y medios de pago"],["Optimizar SEO y posicionamiento local","Crear imágenes para redes sociales","Generar video promocional con HeyGen","Preparar campaña publicitaria","Programar calendario de marketing","Identificar potenciales clientes y oportunidades"],["Programar actualización de proveedores","Monitorear costos, precios y disponibilidad","Programar alertas de reposición y desperdicios según el rubro","Programar seguimiento de campañas y oportunidades"],["Programar benchmarking periódico","Preparar seguimiento de clientes y fidelización","Programar informes de ventas, flujo de caja y rentabilidad","Identificar oportunidades de expansión y optimización"]];
 const businessStageNames=["Investigación y viabilidad","Creación del negocio","Inteligencia comercial","Marketing y lanzamiento","Automatización operativa","Crecimiento y optimización"];
 const stageTwo = [
  [7,'Buscar proveedores'], [8,'Definir productos y categorías'], [9,'Crear identidad y posicionamiento comercial'],
  [34,'Preparar contenido comercial'], [35,'Generar imágenes del negocio'], [10,'Crear micrositio en DPIA'],
  [36,'Generar video de portada de 15 segundos'], [11,'Crear catálogo de productos y servicios'],
  [12,'Habilitar carrito de compras']
 ];
 const businessStepCount=businessStages.reduce((sum,items)=>sum+items.length,0)+3;
 const research=new Set([1,2,3,4,5,6,7,8,9,14,15,16,17,19,20,23,24,25,33]);
 const integrations={
  10:'La publicación del micrositio no está disponible.',
  35:'Falta conectar los artefactos de Codex con la galería multimedia.',
  36:'Requiere un micrositio verificado y una tarea de video autorizada.',
  11:'Catálogo de Bot421. Requiere productos, descripciones y precios verificables.',
  12:'Carrito de Bot421. Requiere micrositio y productos publicados.',
  13:'Falta una relación operativa entre proveedores, insumos y productos.',
  18:'Falta un proceso de cotización operativa vinculado al negocio.',
  21:'Falta vincular la generación de imágenes con esta campaña.',
  22:'HeyGen en Agents. Requiere una publicación, una tarea de video y un resultado fuente autorizados.',
  26:'Programaciones de Agents. Falta autorización y configuración de la recurrencia.',
  27:'Programaciones de Agents y búsqueda. Falta autorización y configuración de la recurrencia.',
  28:'Falta integrar stock, reposición y desperdicios.',
  29:'Falta vincular una campaña operativa con el sistema de programaciones.',
  30:'Programaciones de Agents. Falta autorización y configuración de la recurrencia.',
  31:'Contactos de Bot421. Falta un flujo de seguimiento y fidelización.',
  32:'Falta un origen de ventas y flujo de caja apto para informes recurrentes.'
 };
 const drafts={
  8:'Selección preliminar',9:'Borrador de identidad',15:'Estimación de costos y recetas. Stock operativo pendiente.',
  19:'Opciones de entrega y cobro. Configuración de Bot421 pendiente.',
  20:'Diagnóstico SEO. Publicación de cambios pendiente.',
  23:'Borrador de campaña. Activación pendiente.',
  24:'Borrador del calendario. Programación pendiente.'
 };
 const labels={pending:'Pendiente',scheduled:'Programada',queued:'En cola',running:'En ejecución',
  done:'Completado',error:'Fallido',integration:'Pendiente de integración',waiting:'Esperando dependencias',
  requesting:'Solicitando…',review:'En revisión',approved:'Aprobada',delivery:'Lista para entrega',unconfirmed:'Sin confirmar',blocked:'Sin resultado'};
 const businessStates={
  CREATED:'pending',PENDING:'pending',SCHEDULED:'scheduled',QUEUED:'queued',RUNNING:'running',
  COMPLETED:'done',DELIVERED:'done',FAILED:'error',CANCELLED:'error',BLOCKED_UNCERTAIN:'error',
  WAITING_DEPENDENCY:'waiting',WAITING_DEPENDENCIES:'waiting',PENDING_INTEGRATION:'integration',
  REVIEWING:'review',APPROVED:'approved',READY_FOR_DELIVERY:'delivery',CORRECTION_REQUIRED:'error'
 };
 const spinning=new Set(['scheduled','queued','running','requesting']);
 const businessErrors={business_cart_payments_missing:'El micrositio todavía no tiene un medio de pago activo en Bot421.',business_cart_catalog_not_public:'Hay pagos autorizados, pero el catálogo no tiene productos publicados o está oculto.',business_cart_unverified:'No se pudo verificar el carrito en Bot421. Se vuelve a consultar automáticamente.',insufficient_quota:'Saldo o cuota del proveedor de IA agotados. Volvé a intentar cuando haya cuota disponible.',business_image_disabled:'La generación de imágenes no está habilitada en Agents.',business_agent_required:'Necesitás un agente de B2B activo y vinculado en Mis tareas.',
  business_budget_insufficient:'El agente no tiene presupuesto suficiente para preparar el negocio.',
  agent_paused:'El agente está pausado.',session_required:'Iniciá sesión para ver el progreso.',
  business_integration_unavailable:'Agents no confirmó la conexión.',
  business_integration_not_configured:'La conexión con Agents no está configurada en este entorno.',
  business_agents_unreachable:'No se pudo llegar a Agents desde Bot421. Reintentá en unos minutos.',
  business_agents_bad_response:'Agents respondió algo que no se pudo leer. Reintentá o avisá al equipo.',
  business_dependencies_pending:'Faltan resultados de proveedores, productos o identidad comercial.',
  business_codex_unavailable:'Codex no está disponible para este agente.',
  INSUFFICIENT_POINTS:'El usuario no tiene puntos suficientes para generar el video.',
  VIDEO_PRODUCTION_APPROVAL_REQUIRED:'Habilitá la producción automática y la autorización comercial en la tarea de video.',
  VIDEO_BUDGET_INSUFFICIENT:'La cotización supera el presupuesto autorizado para el video.',
  business_video_schedule_unconfirmed:'Agents todavía no confirmó la programación del video.',
  business_video_another_request:'La tarea de video ya está asociada a otra solicitud.',
  business_video_sponsorship_unavailable:'La generación de portada todavía requiere la autorización de costo del negocio.',
  business_publication_context_missing:'Faltan datos confirmados de ubicación o categoría para publicar.',
  business_media_disabled:'La carga de imágenes del negocio está deshabilitada en B2B.',
  business_media_storage_failed:'B2B no pudo guardar las imágenes del negocio en el almacenamiento.',
  business_service_auth_failed:'B2B rechazó la autenticación del servicio de Agents.',
  business_publication_service_unavailable:'Agents no recibió una respuesta válida del servicio de publicación de B2B.',
  business_microsite_unavailable:'Bot421 todavía no confirmó que el micrositio sea accesible.',
  business_operation_continuation_unavailable:'Agents todavía no admite continuar esta operación por separado.',
  business_catalog_not_persisted:'Agents todavía no confirmó el catálogo guardado con sus imágenes definitivas.',
  business_relationships_catalog_unverified:'No se confirmó el micrositio y su catálogo persistido.',
  business_relationships_invalid_evidence:'Business devolvió datos que no se pudieron verificar.',
  business_relationships_invalid_plan:'La propuesta de relaciones comerciales no es válida.',
  business_relationships_mcp_required:'Faltan herramientas MCP autorizadas de Business para este agente.',
  business_relationships_mcp_target_changed:'La conexión de Business cambió desde el intento anterior.',
  business_relationships_pending:'Hay datos pendientes para relacionar los productos, insumos y proveedores.',
  business_relationships_unverified:'Business todavía no confirmó las relaciones comerciales guardadas.',
  invalid_business_catalog:'El catálogo que envió Agents no cumple el contrato de Bot421.',
  business_catalog_owner_mismatch:'El micrositio no pertenece a este negocio.',
  business_catalog_conflict:'El catálogo ya tiene un elemento con ese SKU y otro contenido.',
  business_catalog_limit_exceeded:'El plan del micrositio no admite más elementos en el catálogo.',
  business_catalog_unavailable:'El catálogo de Bot421 no está disponible.',
  business_operation_not_ready:'Esta operación todavía no puede continuar.',
  business_operation_already_active:'Esta operación ya está activa.'};
 function openBusiness(start){
  if(document.getElementById('businessPrototype'))return;
  const dialog=document.createElement('dialog');dialog.id='businessPrototype';dialog.className='business-prototype';
  const original=objective, account=identity();
  const requestedSchedule=new URLSearchParams(location.search).get('business_schedule');
  let timer, scheduleId=(!start&&requestedSchedule)||null, lastPlan=null, lastResponse=null, retryDelay=6000;
  let progressRequest=null, closed=false, refreshAfterRead=false;
  const submissions=new Map(), operationErrors=new Map(), renderedRows=new Map(), autoVideoRequested=new Set(), autoCatalogRequested=new Set();
  const current=()=>!closed&&dialog.isConnected&&account===identity();
  function withDeadline(controller, delay){
   return setTimeout(()=>controller.abort(),delay);
  }
  const translations={
   es:['Copiar JSON','JSON copiado','No se pudo copiar. Seleccioná el JSON manualmente.','Micrositio pendiente de creación o vinculación'],
   en:['Copy JSON','JSON copied','Could not copy. Select the JSON manually.','Microsite pending creation or linking'],
   it:['Copia JSON','JSON copiato','Copia non riuscita. Seleziona il JSON manualmente.','Microsito in attesa di creazione o collegamento'],
   pt:['Copiar JSON','JSON copiado','Não foi possível copiar. Selecione o JSON manualmente.','Microsite aguardando criação ou vinculação'],
   fr:['Copier le JSON','JSON copié','Copie impossible. Sélectionnez le JSON manuellement.','Microsite en attente de création ou de liaison'],
   de:['JSON kopieren','JSON kopiert','Kopieren fehlgeschlagen. JSON manuell auswählen.','Microsite noch nicht erstellt oder verknüpft'],
   pl:['Kopiuj JSON','Skopiowano JSON','Nie udało się skopiować. Zaznacz JSON ręcznie.','Mikrowitryna oczekuje na utworzenie lub powiązanie']
  };
  const words=translations[(document.documentElement.lang||'es').split('-')[0]]||translations.es;
  function exportJson(){
   // Preserve the server projection, not the rendered DOM. Drop credential fields recursively.
   return JSON.stringify(lastResponse,(key,value)=>{
    if(/(?:password|passwd|secret|credential|authorization|cookie|signature|api.?key|access.?token|refresh.?token|auth.?token|bearer|private.?key|session.?token)/i.test(key)||/^(token|headers)$/i.test(key))return undefined;
    if(typeof value==='string')return value.replace(/Bearer\s+[^\s,;"']+/gi,'Bearer [REDACTED]').replace(/([?&](?:token|key|signature|secret|password|code|access_token|api_key)=)[^&#\s]+/gi,'$1[REDACTED]');
    return value;
   },2);
  }
  async function copyJson(){
   if(!lastResponse||account!==identity())return;
   const value=exportJson();
   try{
    await navigator.clipboard.writeText(value);
    if(dialog.isConnected&&account===identity())dialog.querySelector('.business-copy-status')?.replaceChildren(words[1]);
   }catch{
    if(!dialog.isConnected||account!==identity())return;
    const field=node('textarea','');field.className='business-json-fallback';field.readOnly=true;field.value=value;
    field.setAttribute('aria-label',words[0]);field.focus();field.select();
    dialog.querySelector('.business-copy-status')?.replaceChildren(words[2]);
   }
  }
  const node=(tag,value,parent=dialog)=>{const n=document.createElement(tag);n.textContent=value;parent.append(n);return n;};
  const action=(label,fn,parent=dialog)=>{const b=node('button',label,parent);b.type='button';b.className='primary';b.addEventListener('click',fn);return b;};
  function close(restoreFocus=true){
   if(closed)return;
   closed=true;
   clearTimeout(timer);
   progressRequest?.abort();
   for(const controller of submissions.values())controller?.abort();
   submissions.clear();
   dialog.querySelector('.business-publication-dialog')?.close();
   dialog.close();dialog.remove();
   closeBusiness=null;
   if(restoreFocus)button.focus();
  }
  closeBusiness=close;
  dialog.addEventListener('cancel',e=>{e.preventDefault();close();});
  dialog.addEventListener('close',()=>close());
  async function pauseRequest(command){
   const controller=new AbortController();
   const timeout=withDeadline(controller,20000);
   const options={credentials:'same-origin',cache:'no-store',signal:controller.signal};
   if(command)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-DPIA-Action':'pause-agent'},body:JSON.stringify(command)});
   try{
    const response=await fetch('/api/agente/pausa',options);
    const data=await response.json();
    if(!response.ok||data.success!==true)throw Error(data.error||'No se pudo activar el agente.');
    return data.agent;
   }finally{clearTimeout(timeout);}
  }
  async function pausedPanel(){
   for(const child of [...dialog.children])if(!child.matches('.business-publication-dialog'))child.remove();
   node('h2','Preparando tu negocio');
   const message=node('p','Consultando estado…');
   action('Cerrar',close);
   try{
    const agent=await pauseRequest();
    if(!current())return;
    if(agent?.state==='admin_paused'){message.textContent='Agente bloqueado por el administrador.';return;}
    if(agent?.state==='active'){message.textContent='Agente activo.';action('Iniciar preparación',()=>load(true));return;}
    if(agent?.state!=='paused'||!Number.isSafeInteger(agent.engine_revision)){message.textContent='No se pudo activar el agente.';return;}
    message.textContent='Para continuar, activá el agente.';
    const label=node('label','');label.style.cssText='display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 0';
    node('span','Activar agente',label);
    const toggle=node('input','',label);toggle.type='checkbox';toggle.setAttribute('role','switch');toggle.setAttribute('aria-label','Activar agente');
    toggle.style.cssText='appearance:none;width:46px;height:26px;border-radius:20px;background:#777;cursor:pointer;flex:none;position:relative';
    const knob=node('span','',label);knob.style.cssText='pointer-events:none;width:20px;height:20px;border-radius:50%;background:white;position:absolute;right:49px';
    label.style.position='relative';knob.style.right='23px';
    toggle.addEventListener('change',async()=>{
     if(!toggle.checked||!current())return;
     toggle.disabled=true;toggle.style.background='#7950e8';knob.style.right='3px';message.textContent='Activando…';
     try{
      const latest=await pauseRequest();
      if(!current())return;
      if(latest?.state==='admin_paused'){await pausedPanel();return;}
      if(latest?.state==='paused'){
       const resumed=await pauseRequest({paused:false,expected_revision:latest.engine_revision,operation_id:crypto.randomUUID()});
       if(!current())return;
       if(resumed?.state!=='active')throw Error('No se confirmó la activación.');
      }else if(latest?.state!=='active')throw Error('No se confirmó la activación.');
      if(current()){dialog.replaceChildren();node('h2','Preparando tu negocio');node('p','Iniciando…');await load(true);}
     }catch(error){if(current()){toggle.checked=false;toggle.disabled=false;toggle.style.background='#777';knob.style.right='23px';message.textContent=error.message;}}
    });
   }catch(error){if(current()){message.textContent=error.message;action('Reintentar',pausedPanel);}}
  }
  function renderBusinessResult(parent,value,operation){
   const relationshipLabels=operation===13?{
    pendientes:'Pendientes de identificación o verificación',publication_id:'ID de publicación',
    product_ids:'IDs de productos',resource_ids:'IDs de insumos',idempotency_key:'Clave de idempotencia'
   }:operation===18?{
    publication_id:'ID de publicación',idempotency_key:'Clave de idempotencia',operacion_id:'Registro en Business',
    productos:'Productos presupuestados',moneda:'Moneda',ganancia_mensual_medio:'Ganancia mensual (escenario medio)',
    escenarios:'Escenarios',nombre:'Escenario',ingresos_mensuales:'Ingresos mensuales',costos_mensuales:'Costos mensuales',
    ganancia_mensual:'Ganancia mensual',evidencia:'Evidencia',pendientes:'Pendientes'
   }:{};
   const pendingPrefixes=operation===13?[
    'Proveedor sin comercio_id confirmado:', 'Composición pendiente:', 'Unidad incompatible con el recurso existente:',
    'Precio de proveedor sin evidencia:', 'Recurso pendiente:', 'Cantidad sin evidencia:'
   ]:[];
   const names={title:'Nombre comercial',identity:'Identidad y posicionamiento',description:'Descripción',category:'Categoría',country:'País',city:'Ciudad',postal_code:'Código postal',scope:'Ámbito de atención',language:'Idioma',currency:'Moneda',offers:'Productos y precios',visual_direction:'Dirección visual',video_script:'Guion del video'};
   function render(target,data){
    if(data==null||data===''){node('p','Pendiente de confirmar',target);return;}
    if(Array.isArray(data)){
     const list=node('ul','',target);
     for(const item of data)render(node('li','',list),item);
    }else if(typeof data==='object'){
     const keys=Object.keys(data);
     for(const key of [...Object.keys(names).filter(k=>keys.includes(k)),...keys.filter(k=>!Object.prototype.hasOwnProperty.call(names,k))]){
      const group=node('section','',target);group.style.cssText='margin:12px 0;overflow-wrap:anywhere';
      node('strong',relationshipLabels[key]||names[key]||key.replace(/_/g,' '),group);render(group,data[key]);
     }
    }else{
     const p=node('p','',target);
     const text=String(data);
     const prefix=pendingPrefixes.find(label=>text.startsWith(label+' '));
     if(prefix)node('span',prefix,p);
     for(const part of (prefix?text.slice(prefix.length):text).split(/(https?:\/\/[^\s|<>]+)/g)){
      if(/^https?:\/\//i.test(part)){
       try{const url=new URL(part);const a=node('a',url.hostname.replace(/^www\./,''),p);a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';}catch{p.append(document.createTextNode(part));}
      }else p.append(document.createTextNode(part));
     }
    }
   }
   let parsed=value;
   if(typeof value==='string'&&/^\s*[\[{]/.test(value)){try{parsed=JSON.parse(value);}catch{}}
   render(parent,parsed);
  }
  // Operación 11 — catálogo de Bot421. Contrato de solo lectura (no se toca Bot421):
  // POST /api/micrositios/<pid>/catalogo crea un micrositio_catalogo_elemento con
  // tipo fisico|digital|servicio, estado borrador|publicado, nombre ≤150,
  // descripcion ≤4000, precio ≥0, moneda EUR|USD|MXN|ARS|COP|CLP|PEN|BRL,
  // sku ≤100, imagenes: array JSON de ≤5 URLs HTTPS definitivas, destacado.
  // La confirmación de persistencia que Agents devuelve en la proyección de
  // la operación 11 es catalog_persisted: {publication_id, elementos:
  // [{id, nombre, precio, moneda, imagenes}]} con el id de Bot421 y al menos
  // una imagen definitiva por elemento (Agents verifica la respuesta de B2B
  // elemento por elemento antes de marcar COMPLETED). Sin ese bloque la
  // operación no se marca completada, aunque Agents devuelva el JSON o las
  // imágenes. El bloque catalog de la proyección es solo el JSON validado
  // del análisis (sin ids ni imágenes) y no confirma nada.
  function catalogPersistedBlock(evidence,plan){
   const persisted=evidence?.catalog_persisted;
   if(!persisted||!Array.isArray(persisted.elementos)||!persisted.elementos.length)return null;
   if(!Number.isSafeInteger(persisted.publication_id)||persisted.publication_id<1)return null;
   const microsite=plan?.operations?.['10']?.publication?.publication_id;
   if(Number.isSafeInteger(microsite)&&microsite>0&&persisted.publication_id!==microsite)return null;
   const items=[];
   for(const element of persisted.elementos){
    if(!Number.isSafeInteger(element?.id)||element.id<=0
     ||typeof element?.nombre!=='string'||!element.nombre.trim()
     ||!Array.isArray(element.imagenes)||!element.imagenes.length
     ||!element.imagenes.every(url=>typeof url==='string'&&/^https:\/\/[^/\s]+/.test(url)))return null;
    items.push({id:element.id,nombre:element.nombre,precio:element.precio??null,
     moneda:element.moneda??null,imagenes:element.imagenes});
   }
   return {micrositio_id:persisted.publication_id,items};
  }
  function catalogPersisted(evidence,plan){
   return catalogPersistedBlock(evidence,plan)!==null;
  }
  function catalogRequest(plan){
   // Arma el pedido COMPLETO de la operación 11 con los resultados reales de
   // las operaciones anteriores, sin inventar datos y sin truncar. Es solo
   // lectura: no proyecta estado ni bloquea el envío. El pedido se envía por
   // el continue-operation existente (operation_id 11) y Agents lo construye
   // desde su propio estado; lo que se muestra aquí son los mismos insumos.
   // Devuelve {request, missing, ready}.
   const operations=plan?.operations||{};
   const microsite=operations['10']?.publication||{};
   const commercial=operations['34']?.content||{};
   const missing=[];
   const micrositeId=microsite.publication_id;
   if(!Number.isSafeInteger(micrositeId)||micrositeId<1)missing.push('micrositio de la operación 10');
   const offers=Array.isArray(commercial.offers)?commercial.offers.filter(item=>typeof item==='string'&&item.trim()!==''):[];
   const evidenceTexts={};
   for(const operation of [8,15,16]){
    const text=operations[String(operation)]?.text;
    if(typeof text==='string'&&text.trim()!=='')evidenceTexts['operacion_'+operation]=text;
   }
   if(!offers.length&&!Object.keys(evidenceTexts).length)missing.push('productos o servicios de las operaciones 8, 15, 16 o 34');
   const commercialInfo={};
   for(const key of ['title','description','identity','scope','category','country','city','postal_code','language','visual_direction']){
    if(commercial[key]!=null&&commercial[key]!=='')commercialInfo[key]=commercial[key];
   }
   const images=(operations['35']?.images||[]).map(picture=>picture?.url).filter(url=>typeof url==='string'&&url);
   const agentsInstruction=operations['11']?.request_preview;
   const request={
    operation:'continue_business',operation_id:11,
    micrositio_id:Number.isSafeInteger(micrositeId)?micrositeId:null,
    micrositio_url:typeof microsite.url==='string'?microsite.url:null,
    moneda:typeof commercial.currency==='string'?commercial.currency:null,
    productos_servicios:offers,
    informacion_comercial:commercialInfo,
    evidencia_precios:evidenceTexts,
    imagenes_negocio:images,
    instrucciones_imagen:'Generar una imagen específica por cada elemento del catálogo, coherente con la dirección visual y con el producto o servicio que representa. Cada elemento guardado debe llevar su imagen definitiva.',
    destino:{metodo:'POST',url:Number.isSafeInteger(micrositeId)?'/api/micrositios/'+micrositeId+'/catalogo':null,
     contrato:'micrositio_catalogo_elemento: tipo fisico|digital|servicio, estado borrador|publicado, nombre ≤150, descripcion ≤4000, precio ≥0, precio_promocional ≤ precio, moneda EUR|USD|MXN|ARS|COP|CLP|PEN|BRL, sku ≤100, imagenes ≤5 URLs HTTPS definitivas, destacado'},
   };
   if(typeof agentsInstruction==='string'&&agentsInstruction)request.instruccion_agents=agentsInstruction;
   const hasAnything=request.micrositio_id!=null||offers.length||Object.keys(evidenceTexts).length
    ||Object.keys(commercialInfo).length||images.length||!!request.instruccion_agents;
   return {request:hasAnything?request:null,missing,ready:!missing.length};
  }
  function renderCatalogResult(parent,catalog){
   node('strong','Catálogo guardado en el micrositio',parent);
   const list=node('ul','',parent);
   for(const item of catalog.items){
    const line=node('li','',list);
    const parts=[item.nombre];
    if(item.precio!=null&&item.moneda)parts.push(item.precio+' '+item.moneda);
    else if(item.precio!=null)parts.push(String(item.precio));
    node('span',parts.join(' · '),line);
    for(const url of item.imagenes||[]){
     const link=node('a','Imagen',line);link.href=url;link.target='_blank';link.rel='noopener noreferrer';
     link.style.overflowWrap='anywhere';
    }
   }
  }
  function progress(plan,error,reconnecting=false){
   const scroll=dialog.scrollTop;
   const expanded=new Set(Array.from(dialog.querySelectorAll('details[open][data-business-detail]'),
     detail=>detail.dataset.businessDetail));
   const focused=document.activeElement?.closest('[data-business-operation]')?.dataset.businessOperation;
   const copyStatus=dialog.querySelector('.business-copy-status')?.textContent;
   for(const child of [...dialog.children])if(!child.matches('.business-publication-dialog'))child.remove();
   node('h2','Preparando tu negocio');
   if(error==='agent_paused'&&start&&!scheduleId){pausedPanel();return;}
   if(reconnecting)node('p','Reconectando automáticamente…');
   if(error)node('p',businessErrors[error]||error);
   const bar=node('progress','');bar.max=businessStepCount;bar.value=0;
   const state=plan?.job?.state;
   const failed=plan?.job?.error||plan?.error||(['FAILED','CANCELLED'].includes(state)?state:null);
   if(failed)node('p',businessErrors[failed]||failed);
   const tasksById=new Map((plan?.tasks||[]).map(task=>[task.id,task]));
   const tasksByOperation=new Map((plan?.tasks||[]).filter(task=>task.operation_id!=null)
     .map(task=>[String(task.operation_id),task]));
   let count=0,index=0;
   businessStages.forEach((items,p)=>{
    node('h3','Etapa '+(p+1)+' — '+businessStageNames[p]);
    const rows=p===1 ? stageTwo : items.map((item,offset)=>[index+offset+1,item]);
    index+=items.length;
    rows.forEach(([operation,item])=>{
     const evidence=plan?.operations?.[operation];
     const content=operation===34 ? plan?.content : null;
     const monitor=plan?.monitors?.[operation];
     const task=tasksByOperation.get(String(operation))||
       (operation!==1 && evidence?.task_id ? tasksById.get(evidence.task_id) : null);
     const state=operation===13 ? evidence?.state : evidence?.state||content?.state||task?.state;
     const hasResult=typeof evidence?.text==='string'&&evidence.text.trim()!=='';
     const catalog=operation===11?catalogRequest(plan):null;
     const hasCatalog=operation===11&&catalogPersisted(evidence,plan);
     let status=operation===36 && state==='UNCONFIRMED' ? 'unconfirmed' : businessStates[state];
     if(!status){
      if(operation===13)status=evidence?'unconfirmed':'integration';
      else if(operation===11&&hasResult)status='unconfirmed';
      else if(hasResult||monitor?.enabled)status='done';
      else if(content?.available===false)status='waiting';
      else if(integrations[operation])status='integration';
      else if(research.has(operation)&&failed)status='blocked';
      else if(research.has(operation)&&plan?.job?.result_id)status='unconfirmed';
      else status='pending';
     }
     // Operación 11: solo se completa con persistencia confirmada por Agents
     // (todos los elementos guardados en Bot421 con su imagen definitiva).
     // Un JSON o unas imágenes no bastan: si Agents dice COMPLETED sin el
     // bloque catalog, la operación queda "Sin confirmar".
     if(operation===11&&status==='done'&&!hasCatalog)status='unconfirmed';
     const mayContinue=Boolean(scheduleId && (evidence?.can_continue??content?.can_continue??task?.can_continue)===true);
     const mayRetry=operation===36 && Boolean(scheduleId && evidence?.can_retry);
     const videoError=operation===36 ? operationErrors.get(operation) : null;
     const showContinue=operation===36 ? (mayContinue||mayRetry) && Boolean(evidence?.debug||videoError||evidence?.error)
       : mayContinue || (evidence?.continuation_supported===true && ['pending','error','blocked','unconfirmed','waiting','integration'].includes(status));
     const waitingFor=evidence?.waiting_for||[];
     const submitting=submissions.has(operation) && (operation!==36 || submissions.get(36)!==null);
     if(status==='done')count++;
     const displayStatus=submitting?'requesting':status;
     const reason=(videoError?.code||(!videoError&&operationErrors.get(operation)))||evidence?.error||content?.error||task?.error||
       (operation===11&&businessStates[state]==='done'&&!hasCatalog?'business_catalog_not_persisted':null)||
       (status==='error'?state:null);
     const legacyContinuation=content?.available===true && state==null && !hasResult && !mayContinue;
     const diagnostic=operation===36 ? (videoError?.message||evidence?.diagnostic) : null;
     const assessment=evidence?.assessment;
     const ownTasks=(plan?.tasks||[]).filter(task=>String(task.operation_id)===String(operation)
       || (evidence?.task_id&&task.id===evidence.task_id));
     const site=operation===10 ? evidence?.publication?.url : null;
     const signature=JSON.stringify([displayStatus,mayContinue,mayRetry,showContinue,waitingFor,reason,diagnostic,legacyContinuation,site,evidence?.needs_confirmation,
       evidence?.text,evidence?.task_id,evidence?.result_id,monitor,assessment,evidence?.authorization,ownTasks,evidence?.request_preview,evidence?.catalog,evidence?.catalog_persisted,catalog,
       operation===12?[evidence?.payments,evidence?.needs_payment_setup,evidence?.configure_url]:null]);
     if(operation===12&&evidence?.needs_payment_setup===true&&!paymentNotices.has(scheduleId)){
      paymentNotices.add(scheduleId);queueMicrotask(()=>paymentsNotice(evidence));
     }
     const prior=renderedRows.get(operation);
     if(prior?.signature===signature){dialog.append(prior.row);return;}
     const row=node('div','');row.className='business-step';row.dataset.businessOperation=operation;
     renderedRows.set(operation,{row,signature});
     node('span',item,row).className='business-step-title';
     const controls=node('div','',row);controls.className='business-step-controls';
     if(spinning.has(displayStatus)){
      const spinner=node('span','',controls);spinner.className='business-operation-spinner';
      spinner.setAttribute('aria-hidden','true');
     }
     const badge=node('small',labels[displayStatus],controls);badge.dataset.state=displayStatus;
     badge.setAttribute('role','status');
     const needsAuthorization=operation===30&&evidence?.authorization?.state==='REQUIRED'&&evidence?.continuation_supported===true;
     if(needsAuthorization&&!submitting){
      action('Autorizar',()=>authorizeMonitor(operation,evidence),controls).disabled=!scheduleId;
     }else if(showContinue&&!submitting){
      const needsConfirmation=operation===10&&evidence?.needs_confirmation;
      const next=action(evidence?.can_regenerate===true&&mayContinue?'Generar de nuevo'
       :(operation===36 ? mayRetry : status==='error'&&!needsConfirmation)?'Reintentar':'Continuar',
       ()=>needsConfirmation?confirmMicrosite(plan):continueOperation(operation),controls);
      next.disabled=(!mayContinue&&!mayRetry)||(operation===11&&catalog&&!catalog.ready);
     }
     const detail=node('div','',row);detail.className='business-step-detail';
     if(monitor){
      node('small','Programación '+monitor.id+' · '+(monitor.next_run_at?
       new Date(monitor.next_run_at).toLocaleString(document.documentElement.lang||'es'):'Sin próxima corrida'),detail);
     }else if(hasResult||hasCatalog){
      const section=node('details','',detail);section.dataset.businessDetail=operation;
      section.open=expanded.has(String(operation));
      node('summary','Ver resultado',section);
      node('strong',drafts[operation]||'Resultado de Agents',section);
      if(operation===10 && typeof site==='string' && /^https:\/\/dpia\.site\/publicacion\/[1-9]\d*$/.test(site)){
       const link=node('a',site,section);link.href=site;link.style.overflowWrap='anywhere';
      }else{
       if(hasResult)renderBusinessResult(section,evidence.text,operation);
       if(hasCatalog)renderCatalogResult(section,catalogPersistedBlock(evidence,plan));
      }
     }else if(waitingFor.length){
      node('small','Esperando operaciones: '+waitingFor.join(', '),detail);
     }else if((status==='integration'||!state)&&(integrations[operation]||drafts[operation])){
      node('small',integrations[operation]||drafts[operation],detail);
     }
     const requestPreview=operation===11&&catalog?.request ? JSON.stringify(catalog.request,null,2)
       : (operation===13||operation===18)&&typeof evidence?.request_preview==='string' ? evidence.request_preview : null;
     if(requestPreview){
      const preview=node('details','',detail);preview.dataset.businessDetail='request-'+operation;
      preview.open=expanded.has(preview.dataset.businessDetail);
      node('summary','Ver solicitud a Agents',preview);
      const raw=node('pre',requestPreview,preview);
      if(operation===13||operation===18)raw.setAttribute('data-i18n-verbatim','');
      raw.style.whiteSpace='pre-wrap';raw.style.overflowWrap='anywhere';
      if(catalog?.missing.length)node('small','Falta para el catálogo: '+catalog.missing.join('; ')+'.',preview);
     }
     if(assessment){
      const evaluationDetail=node('details','',detail);evaluationDetail.dataset.businessDetail='evaluation-'+operation;
      evaluationDetail.open=expanded.has(evaluationDetail.dataset.businessDetail);
      node('summary','Evaluación del resultado',evaluationDetail);
      const reviewLabels={PENDING_REVIEW:'Pendiente de revisión humana',ACCEPTED:'Aceptado por el usuario',REJECTED:'Rechazado por el usuario'};
      const classificationLabels={INSUFFICIENT_EVIDENCE:'Evidencia insuficiente',SATISFIED:'Objetivo satisfecho',
        PARTIAL:'Resultado parcial',DIVERGENT:'Resultado divergente',NO_MATCH:'Sin coincidencias',TECHNICAL_ERROR:'Error técnico'};
      const evaluation=[assessment.manager_decision&&'Manager · '+assessment.manager_decision,
        classificationLabels[assessment.result_classification],reviewLabels[assessment.review_status]].filter(Boolean);
      if(evaluation.length)node('p',evaluation.join(' · '),evaluationDetail);
      if(assessment.classification_reason)node('p',assessment.classification_reason,evaluationDetail);
     }
     if(ownTasks.some(task=>task.attempts?.length)||(operation===36&&ownTasks.length)){
      const trace=node('details','',detail);trace.dataset.businessDetail='attempts-'+operation;
      trace.open=expanded.has(trace.dataset.businessDetail);
      node('summary','Tareas e intentos',trace);
      if(evidence?.task_id)node('p','Tarea '+evidence.task_id+(evidence.result_id?' · Resultado '+evidence.result_id:''),trace);
      for(const task of ownTasks){
       node('p',task.tool+' · '+(labels[businessStates[task.state]]||task.state),trace);
       for(const attempt of task.attempts||[]){
        const timing=[attempt.started_at,attempt.finished_at].filter(Boolean)
         .map(value=>new Date(value).toLocaleString(document.documentElement.lang||'es'));
        node('p',[attempt.worker_id&&'Worker '+attempt.worker_id,attempt.provider_id,...timing,
         attempt.duration_seconds!=null&&attempt.duration_seconds+' s',(businessErrors[attempt.error_code]||attempt.error_code)].filter(Boolean).join(' · '),trace);
       }
      }
     }
     if(typeof site==='string' && /^https:\/\/dpia\.site\/publicacion\/[1-9]\d*$/.test(site)){
      const link=node('a','Abrir micrositio',detail);link.href=site;
     }
     if(legacyContinuation)node('small',businessErrors.business_operation_continuation_unavailable,detail);
     if(typeof reason==='string'){
      node('small',businessErrors[reason]||reason,detail);
      if(operation===36&&businessErrors[reason])node('small',reason,detail);
     }
     if(diagnostic&&diagnostic!==reason&&diagnostic!==businessErrors[reason])node('small',diagnostic,detail);
     // Operación 12: Agents verifica en Bot421; el tipo de pago se configura en el micrositio.
     if(operation===12&&evidence?.needs_payment_setup===true){
      node('small','Configurá el tipo de pago desde tu micrositio. La tarea se completa sola cuando Bot421 confirma el pago activo.',detail);
      const url=paymentsUrl(evidence.configure_url);
      if(url){
       const link=node('a','Abrir medios de pago del micrositio',detail);
       link.href=url;link.target='_blank';link.rel='noopener noreferrer';link.className='business-payments-link';
      }
     }
    });
   });
   bar.value=count;bar.setAttribute('aria-label',count+' de '+businessStepCount+' operaciones completadas');
   if(plan?.job){
    const summary=node('details','');summary.dataset.businessDetail='execution';summary.open=expanded.has('execution');node('summary','Ejecución, tareas y consumo',summary);
    const usages=plan.consumption||[];
    const fmt=value=>value==null?'—':Number(value).toLocaleString('es-AR');
    const total=key=>usages.reduce((sum,u)=>sum+(Number(u[key])||0),0);
    const input=total('input_tokens'),output=total('output_tokens');
    node('h3','Consumo de recursos',summary);
    const wrap=node('div','',summary);wrap.style.overflowX='auto';
    const table=node('table','',wrap);table.style.cssText='width:100%;border-collapse:collapse;font-size:13px';
    const addRow=(parent,values,header=false)=>{
     const tr=node('tr','',parent);
     values.forEach((value,i)=>{const cell=node(header?'th':'td',String(value),tr);cell.style.cssText='padding:9px 6px;border-bottom:1px solid #e1e3ea;text-align:'+(i===0?'left':'right');if(header)cell.style.fontWeight='700';});
    };
    addRow(node('thead','',table),['Proveedor','Llamadas','Entrada','Salida','Medición'],true);
    const tbody=node('tbody','',table);
    for(const u of usages)addRow(tbody,[u.provider_id==='openai.codex'?'Codex':u.provider_id==='mcp'?'MCP':u.provider_id,fmt(u.calls),fmt(u.input_tokens),fmt(u.output_tokens),u.verified?'Verificado':'Estimado']);
    addRow(node('tfoot','',table),['Total',fmt(total('calls')),fmt(input),fmt(output),''],true);
    const card=node('div','',summary);card.style.cssText='background:#fff;border:1px solid #d9dce5;border-radius:12px;padding:16px;margin:16px 0';
    node('p',usages.some(u=>!u.verified&&(u.input_tokens!=null||u.output_tokens!=null))?'Consumo total de tokens (incluye estimaciones)':'Consumo total de tokens registrados',card);
    const amount=node('strong',fmt(input+output)+' tokens',card);amount.style.fontSize='24px';
    if(input+output>0){
     const track=node('div','',card);track.style.cssText='display:flex;height:12px;border-radius:8px;overflow:hidden;margin:12px 0';
     const left=node('div','',track);left.style.cssText='background:#ffb719;width:'+(100*input/(input+output))+'%';
     const right=node('div','',track);right.style.cssText='background:#55518c;flex:1';
     track.setAttribute('role','img');track.setAttribute('aria-label','Entrada '+fmt(input)+' tokens; salida '+fmt(output)+' tokens');
     node('p','Entrada: '+fmt(input)+' · Salida: '+fmt(output),card);
    }
    node('small','Los tokens estimados no representan un cargo confirmado.',card);
    for(const u of usages.filter(u=>u.cost!=null))node('p',u.provider_id+' · Costo registrado: '+u.cost+' '+(u.currency||'')+' · '+(u.verified?'Verificado':'Estimado'),card);
    const technical=node('details','',summary);technical.dataset.businessDetail='execution-technical';technical.open=expanded.has('execution-technical');
    node('summary','Detalle técnico de ejecuciones y tareas',technical);
    for(const run of plan.executions?.length?plan.executions:[plan.job]){
     node('p','Ejecución '+run.id+' · '+(run.state||'')+' · '+(run.engine||''),technical);
     for(const task of (run.tasks||plan.tasks||[]))node('p',task.tool+' · '+(labels[businessStates[task.state]]||task.state)+' · '+task.id+(task.error?' · '+task.error:''),technical);
    }
   }
   if(plan?.schedule)node('p','Programación '+plan.schedule.id+' · '+(plan.schedule.next_run_at?
     new Date(plan.schedule.next_run_at).toLocaleString('es-AR'):'Sin próxima corrida'));
   if(!plan&&!error)node('p','Todavía no hay un negocio en preparación.');
   if(plan&&!plan.operations?.[10]?.publication)node('p',words[3]);
   if(lastResponse){
    action(words[0],copyJson);
    const feedback=node('p',copyStatus||'');
    feedback.className='business-copy-status';
    feedback.setAttribute('role','status');
   }
   if(error&&!reconnecting)action('Reintentar',()=>load(start&&!scheduleId));
   action('Ver mis tareas',()=>{close();show('agentPage');});
   action('Cerrar',close);
   if(focused)dialog.querySelector('[data-business-operation="'+focused+'"] :is(button,summary)')?.focus({preventScroll:true});
   dialog.scrollTop=scroll;
  }
  function scheduleRead(delay){
   clearTimeout(timer);
   if(current())timer=setTimeout(()=>{if(current())load();},delay);
  }
  const paymentsUrl=url=>typeof url==='string'&&
   /^https:\/\/dpia\.site\/(p\/[a-z0-9]+(?:-[a-z0-9]+)*\/administrar#micro-payment-editor|publicacion\/[1-9]\d*)$/.test(url)?url:null;
  const paymentNotices=new Set();
  function paymentsNotice(evidence){
   if(dialog.querySelector('.business-payments-dialog'))return;
   const tr=text=>window.DPIAI18N?.translate(text)||text;
   const notice=node('dialog','');notice.className='business-payments-dialog';
   notice.addEventListener('close',()=>notice.remove());
   const heading=node('h2',tr('Configurá el tipo de pago'),notice);
   heading.id='business-payments-heading';notice.setAttribute('aria-labelledby',heading.id);
   node('p',tr('Para habilitar el carrito, configurá el tipo de pago desde tu micrositio. Las claves se cargan ahí, no en B2B.'),notice);
   node('p',tr('La tarea se completa sola cuando Bot421 confirma el pago activo.'),notice);
   const actions=node('div','',notice);actions.className='business-payments-actions';
   const url=paymentsUrl(evidence.configure_url);
   if(url){const open=node('a',tr('Abrir medios de pago del micrositio'),actions);
    open.href=url;open.target='_blank';open.rel='noopener noreferrer';open.className='primary';}
   action(tr('Cerrar'),()=>notice.close(),actions).className='secondary';
   notice.showModal();
  }
  async function confirmMicrosite(plan){
   if(dialog.querySelector('.business-publication-dialog')||submissions.has(10))return;
   const tr=text=>window.DPIAI18N?.translate(text)||text;
   const editor=node('dialog','');editor.className='business-publication-dialog';
   const controller=new AbortController();
   editor.addEventListener('close',()=>{controller.abort();editor.remove();});
   const heading=node('h2',tr('Confirmá los datos del micrositio'),editor);
   heading.id='business-publication-heading';editor.setAttribute('aria-labelledby',heading.id);
   const form=node('form','',editor);
   const draft=plan.operations?.[10]?.confirmed_context||plan.operations?.[34]?.content||{};
   const objective=plan.schedule?.configuration?.request?.objective||'';
   const key=value=>String(value??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').trim().toLowerCase();
   const mentions=value=>key(value)&&(' '+key(objective).replace(/[^\p{L}\p{N}]+/gu,' ')+' ')
     .includes(' '+key(value).replace(/[^\p{L}\p{N}]+/gu,' ')+' ');
   const choose=(items,predicate)=>{const matches=items.filter(predicate);return matches.length===1?matches[0]:null;};
   const field=(label,tag='select')=>{
    const wrapper=node('label',tr(label),form);
    const input=node(tag,'',wrapper);input.required=true;return input;
   };
   const country=field('País'),city=field('Ciudad'),postal=field('Código postal'),language=field('Idioma');
   const scope=field('Ámbito'),suggestScope=node('small','',form);
   const category=field('Categoría'),suggestCategory=node('small','',form);
   const title=field('Título de la publicación','input'),description=field('Descripción','textarea');
   title.maxLength=120;title.value=draft.title||'';
   description.maxLength=1000;description.value=draft.description||'';
   const gallery=node('div','',form);gallery.className='business-publication-gallery';
   for(const picture of plan.operations?.[35]?.images||[]){
    if(!/^https:\/\/storage\.googleapis\.com\/bucket_202404\/business\/[1-9]\d*\/[0-9a-f-]{36}-[0-9a-f]{64}\.png$/.test(picture.url))continue;
    const image=node('img','',gallery);image.alt=tr('Imagen comercial ilustrativa');
    image.referrerPolicy='no-referrer';image.src=picture.url;
   }
   const message=node('p','',form);message.setAttribute('role','status');
   const confirm=node('button',tr('Confirmar y crear micrositio'),form);confirm.className='primary';
   const cancel=action(tr('Cancelar'),()=>editor.close(),form);
   let countries=[],locations=[],revision=0;
   const options=(select,items,selected)=>{
    select.replaceChildren(new Option(tr('Seleccioná una opción'),''),
      ...items.map(([id,label])=>new Option(label,id)));
    select.value=String(selected??'');
   };
   const reset=(...fields)=>fields.forEach(select=>options(select,[]));
   reset(country,city,postal,language,scope,category);
   async function fetchData(url){
    const response=await fetch(url,{credentials:'same-origin',cache:'no-store',signal:controller.signal});
    if(!response.ok)throw Error('catalog');
    return response.json();
   }
   function refresh(update){
    const id=++revision;confirm.disabled=true;message.textContent='';
    return Promise.resolve().then(()=>update(id)).catch(()=>{
     if(id===revision&&!controller.signal.aborted)message.textContent=tr('No se pudieron cargar los datos comerciales.');
    }).finally(()=>{if(id===revision)confirm.disabled=!form.checkValidity();});
   }
   async function loadCategories(id,initial){
    reset(category);suggestCategory.textContent='';
    if(!scope.value)return;
    const args=new URLSearchParams({idioma:language.value,codigo_postal_id:postal.value,ambito_id:scope.value});
    const {items:rows}=await fetchData('/api/consultas/negocio/catalogo-micrositio?'+args);
    if(id!==revision)return;
    const categoryHint=key(draft.category||objective).includes('empanadas')?'Empanadas':draft.category;
    const match=initial&&choose(rows,item=>item.id===draft.categoria_id||
     key(item.nombre)===key(draft.category)||key(item.nombre)===key(categoryHint));
    if(!match&&categoryHint)suggestCategory.textContent=tr('Categoría sugerida')+' · '+categoryHint;
    options(category,rows.map(item=>[item.id,item.nombre]),match?.id);
   }
   async function loadScopes(id,initial){
    reset(scope,category);suggestScope.textContent=suggestCategory.textContent='';
    if(!postal.value||!language.value)return;
    const args=new URLSearchParams({idioma:language.value,codigo_postal_id:postal.value});
    const {items:ambitos}=await fetchData('/api/consultas/negocio/catalogo-micrositio?'+args);
    if(id!==revision)return;
    const hint=choose(ambitos,item=>mentions(item.nombre) || (/empanadas/.test(key(draft.category||objective))
      && /^(alimentos|gastronomia)$/.test(key(item.nombre))));
    const match=initial&&(choose(ambitos,item=>item.id===draft.ambito_id||key(item.nombre)===key(draft.scope))||hint);
    const scopeHint=draft.scope||(/empanadas/.test(key(draft.category||objective))?'Gastronomía':'');
    if(!match&&scopeHint)suggestScope.textContent=tr('Ámbito sugerido')+' · '+scopeHint;
    options(scope,ambitos.map(item=>[item.id,item.nombre]),match?.id);
    await loadCategories(id,initial);
   }
   async function chooseCity(id,initial){
    const rows=locations.filter(row=>key(row.ciudad)===city.value);
    const match=initial&&choose(rows,row=>row.id===draft.codigo_postal_id||row.codigoPostal===String(draft.postal_code??''));
    options(postal,rows.map(row=>[row.id,row.codigoPostal]),match?.id||(rows.length===1?rows[0].id:null));
    await loadScopes(id,initial);
   }
   async function loadCountry(id,initial){
    reset(city,postal,language,scope,category);locations=[];
    suggestScope.textContent=suggestCategory.textContent='';
    const selected=countries.find(item=>item.pais===country.value);
    if(!selected)return;
    const {locations:rows}=await fetchData('/api/consultas/negocio/ubicaciones?'+new URLSearchParams({country:country.value}));
    if(id!==revision)return;
    locations=rows;
    const normalizeLanguage=value=>({in:'en',espanol:'es',english:'en',italiano:'it',polski:'pl'}[key(value)]||value);
    const codes=[...new Set([...(selected.idiomas||[]), ...rows.map(row=>row.idioma)]
     .map(normalizeLanguage).filter(code=>/^[a-z]{2,3}(?:-[a-zA-Z0-9]{2,8})?$/.test(code)))];
    const names=typeof Intl.DisplayNames==='function' ?
     new Intl.DisplayNames([document.documentElement.lang||'es'],{type:'language',fallback:'code'}) : null;
    const preferred=initial&&normalizeLanguage(draft.language);
    options(language,codes.map(code=>[code,names?.of(code)||code]),
     codes.includes(preferred)?preferred:codes.length===1?codes[0]:null);
    const grouped=new Map();
    for(const row of rows){
     const cityKey=key(row.ciudad);
     if(!grouped.has(cityKey))grouped.set(cityKey,{name:row.ciudad,postcodes:[]});
     grouped.get(cityKey).postcodes.push(row.codigoPostal);
    }
    const match=initial&&(choose([...grouped],([value])=>value===key(draft.city))||
      choose([...grouped],([,value])=>mentions(value.name)));
    options(city,[...grouped].sort((a,b)=>a[1].name.localeCompare(b[1].name)).map(([id,value])=>
     [id,value.name+' · '+value.postcodes.slice(0,3).join(', ')+(value.postcodes.length>3?'…':'')]),match?.[0]);
    await chooseCity(id,initial);
   }
   country.onchange=()=>refresh(id=>loadCountry(id,false));
   city.onchange=()=>refresh(id=>chooseCity(id,false));
   postal.onchange=language.onchange=()=>refresh(id=>loadScopes(id,true));
   scope.onchange=()=>refresh(id=>loadCategories(id,true));
   form.addEventListener('input',()=>{if(!submissions.has(10)&&!cancel.disabled)confirm.disabled=!form.checkValidity();});
   form.addEventListener('submit',async event=>{
    event.preventDefault();
    if(confirm.disabled||submissions.has(10))return;
    confirm.disabled=cancel.disabled=true;
    const controls=[...form.elements].filter(control=>control!==confirm&&control!==cancel);
    controls.forEach(control=>control.disabled=true);
    const indicator=node('span','',message);indicator.className='business-operation-spinner';
    indicator.setAttribute('aria-hidden','true');message.append(' '+tr('Creando micrositio…'));
    try{
     if(await continueOperation(10,{codigo_postal_id:Number(postal.value),ambito_id:Number(scope.value),
      categoria_id:Number(category.value),language:language.value,title:title.value,description:description.value}))editor.close();
    }catch(error){
     message.textContent=tr(businessErrors[error.message]||'No se pudo confirmar la creación del micrositio.');
    }finally{
     indicator.remove();controls.forEach(control=>control.disabled=false);confirm.disabled=cancel.disabled=false;
    }
   });
   editor.addEventListener('cancel',event=>{event.stopPropagation();if(cancel.disabled)event.preventDefault();});
   editor.showModal();
   await refresh(async id=>{
    ({locations:countries}=await fetchData('/api/consultas/negocio/ubicaciones'));
    if(id!==revision)return;
    const match=choose(countries,item=>mentions(item.pais))||
     choose(countries,item=>key(item.pais)===key(draft.country));
    options(country,countries.map(item=>[item.pais,item.pais]),match?.pais);
    await loadCountry(id,true);
   });
  }
  const authorizeTitles={30:'Programar benchmarking periódico'};
  function newUuid(){
   const bytes=crypto.getRandomValues(new Uint8Array(16));
   bytes[6]=(bytes[6]&0x0f)|0x40;bytes[8]=(bytes[8]&0x3f)|0x80;
   const hex=Array.from(bytes,byte=>byte.toString(16).padStart(2,'0')).join('');
   return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);
  }
  function authorizeMonitor(operation, evidence){
   const revision=evidence?.authorization?.revision;
   if(!current()||!scheduleId||submissions.has(operation))return;
   if(!Number.isSafeInteger(revision)||revision<1){operationErrors.set(operation,'business_integration_unavailable');progress(lastPlan);return;}
   // One id per dialog: a retry of the same click reuses it, so Agents answers the same grant.
   const authorizationId=newUuid();
   const wizard=document.createElement('dialog');
   wizard.className='business-authorize-dialog';
   const heading=document.createElement('h3');
   heading.textContent='Autorizar: '+(authorizeTitles[operation]||'operación del negocio');
   const body=document.createElement('p');
   const problem=document.createElement('p');problem.setAttribute('role','alert');
   const footer=document.createElement('div');footer.className='business-authorize-actions';
   const button=(label,fn,kind)=>{const b=document.createElement('button');b.type='button';b.textContent=label;
    if(kind)b.className=kind;b.addEventListener('click',fn);footer.append(b);return b;};
   const close=()=>{wizard.close();wizard.remove();};
   const showStepOne=()=>{
    body.textContent='Se repite todos los días a las 09:00, según la zona horaria del agente. Respeta el presupuesto de puntos del agente y se detiene si no alcanza.';
    footer.replaceChildren();
    button('Cancelar',close);
    button('Siguiente',showStepTwo,'primary');
   };
   const showStepTwo=()=>{
    body.textContent='Al autorizar, el dueño permite esta programación para este negocio. Sigue activa hasta que la pauses o la revoques. Si cambian las condiciones, hay que volver a autorizarla.';
    footer.replaceChildren();
    button('Volver',showStepOne);
    button('Cancelar',close);
    const confirm=button('Autorizar',()=>submit(confirm),'primary');
   };
   const submit=async(confirm)=>{
    confirm.disabled=true;problem.textContent='';
    try{
     const response=await fetch('/api/consultas/negocio/progreso',{method:'POST',credentials:'same-origin',cache:'no-store',
      headers:{'Content-Type':'application/json','X-DPIA-Action':'authorize-operation'},
      body:JSON.stringify({schedule_id:scheduleId,operation_id:operation,authorization_id:authorizationId,expected_revision:revision})});
     const data=await response.json();
     if(!response.ok)throw Error(data.error||'business_integration_unavailable');
     close();
     if(current()&&data.business){lastPlan=data.business;progress(lastPlan);}
     await continueOperation(operation);
    }catch(error){
     problem.textContent=businessErrors[error.message]||'No se pudo registrar la autorización. Revisá el estado e intentá de nuevo.';
     confirm.disabled=false;
    }
   };
   wizard.append(heading,body,problem,footer);
   document.body.append(wizard);
   wizard.addEventListener('close',()=>wizard.remove());
   showStepOne();
   wizard.showModal();
  }
  async function continueOperation(operation, publicationContext){
   if(!current()||submissions.has(operation)||!scheduleId)return;
   const controller=new AbortController();
   const timeout=withDeadline(controller,operation===36 ? 120000 : 18000);
   submissions.set(operation,controller);
   operationErrors.delete(operation);
   progress(lastPlan);
   try{
    const response=await fetch('/api/consultas/negocio/progreso',{
     method:'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,
     headers:{'Content-Type':'application/json','X-DPIA-Action':'continue-operation'},
     body:JSON.stringify({schedule_id:scheduleId,operation_id:operation,
      ...(publicationContext&&{publication_context:publicationContext})})
    });
    const data=await response.json();
    if(operation===36&&current()&&data.business?.schedule?.id===scheduleId){
     lastResponse=data;
     lastPlan=data.business;
    }
    if(!response.ok){
     const error=Error(data.error||'business_integration_unavailable');
     error.detail=data.message;
     throw error;
    }
    return true;
   }catch(error){
    if(publicationContext)throw error;
    if(current()&&operation===36)operationErrors.set(operation,{code:error.name==='AbortError'||error.name==='TimeoutError'||error instanceof TypeError
      ? 'business_video_schedule_unconfirmed' : error.message,message:error.detail});
    else if(current())operationErrors.set(operation,error.name==='AbortError'||error instanceof TypeError ?
      'No se confirmó la solicitud. Consultá el estado.' : error.message);
   }finally{
    clearTimeout(timeout);
    if(current()){
     // Hold this operation's control until a GET begun after its POST settles.
     submissions.set(operation,null);
     if(operation===36)progress(lastPlan);
     if(progressRequest)refreshAfterRead=true;
     else scheduleRead(0);
    }
   }
  }
  async function load(create=false){
   if(progressRequest||!current())return;
   clearTimeout(timer);
   const controller=new AbortController();
   progressRequest=controller;
   const settled=[...submissions].filter(([,request])=>request===null).map(([operation])=>operation);
   const timeout=withDeadline(controller,18000);
   let nextDelay;
   try{
    const options={credentials:'same-origin',cache:'no-store',signal:controller.signal};
    if(create)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-DPIA-Action':'start-business'},body:JSON.stringify({objective:original})});
    const query=!create&&scheduleId?'?schedule_id='+encodeURIComponent(scheduleId):'';
    const response=await fetch('/api/consultas/negocio/progreso'+query,options);
    const data=await response.json();
    if(!response.ok){const failure=Error(data.error||'business_integration_unavailable');failure.httpStatus=response.status;throw failure;}
    if(!current())return;
    if(refreshAfterRead&&submissions.get(36)===null&&!settled.includes(36))return;
    scheduleId=data.business?.schedule?.id||scheduleId;
    for(const operation of settled)submissions.delete(operation);
    lastResponse=data;lastPlan=data.business;retryDelay=6000;
    const video=lastPlan?.operations?.['36'];
    if(['SCHEDULED','QUEUED','RUNNING','REVIEWING','APPROVED','READY_FOR_DELIVERY','COMPLETED','DELIVERED'].includes(video?.state))operationErrors.delete(36);
    progress(lastPlan);
    if(scheduleId&&video?.can_start_automatically&&!autoVideoRequested.has(scheduleId)&&!submissions.has(36)){
     autoVideoRequested.add(scheduleId);
     void continueOperation(36);
    }
    // Operación 11: proceso automático, sin intervención humana. Cuando una
    // etapa termina (el análisis, las imágenes o la persistencia) Agents la
    // deja en REVIEWING/APPROVED con can_continue y catalog_stage en la
    // etapa siguiente; el modal encadena solo a la siguiente sin esperar el
    // clic en «Continuar». Una vez por etapa y por negocio, y solo con el
    // pedido completo en la primera etapa (el mismo criterio que deshabilita
    // el botón manual). El botón manual queda como reintento. No se toca el
    // comportamiento de las demás operaciones (10, 35, 36): solo se
    // auto-continúa la 11, y solo mientras el modal está abierto y sondea.
    const catalogOp=lastPlan?.operations?.['11'];
    if(scheduleId&&catalogOp?.can_continue===true&&!submissions.has(11)){
     const stage=catalogOp.catalog_stage;
     const ready=stage==='catalog'?catalogRequest(lastPlan).ready:stage==='images'||stage==='persist';
     if(ready&&!autoCatalogRequested.has(scheduleId+':'+stage)){
      autoCatalogRequested.add(scheduleId+':'+stage);
      void continueOperation(11);
     }
    }
    if(lastPlan)nextDelay=6000;
   }catch(error){
    if(!current())return;
    const transient=error.name==='TimeoutError'||error.name==='AbortError'||error instanceof TypeError||error.httpStatus>=500||error.httpStatus===429;
    if(transient){
     progress(lastPlan,create?'No se confirmó la solicitud. Consultá el estado.':null,true);
     nextDelay=retryDelay;
     retryDelay=Math.min(retryDelay*2,30000);
    }else progress(lastPlan,error.message);
   }finally{
    clearTimeout(timeout);
    progressRequest=null;
    if(refreshAfterRead){refreshAfterRead=false;scheduleRead(0);}
    else if(nextDelay!=null)scheduleRead(nextDelay);
   }
  }
  document.body.append(dialog);dialog.showModal();
  if(start){
   node('h2','Vamos a preparar tu negocio');node('p',original);
   node('p','Tu agente investigará el negocio con las herramientas autorizadas y su presupuesto actual.');
   action('Aceptar',event=>{event.currentTarget.disabled=true;load(true);});
   action('Cancelar',close);
  }else load();
 }
 const agentHead=document.querySelector('#agentPage .page-head');
 if(agentHead){
  const resume=document.createElement('button');resume.type='button';resume.className='action-button';
  resume.textContent='Preparando tu negocio';resume.onclick=()=>openBusiness(false);agentHead.append(resume);
  if(new URLSearchParams(location.search).get('office_plan')==='1'){
   window.addEventListener('DOMContentLoaded',async()=>{
    const me=await window.DPIAAuthReady?.catch(()=>null);
    if(!me?.authenticated)return;
    fingerprint=identity();
    openBusiness(false);
   },{once:true});
  }
 }
 function reset(){closeBusiness?.(false);businessIntent=false;preview.replaceChildren();loading(false);pendingMessage=null;pendingNode=null;conversation=[];history=[];phase='DRAFT';objective='';initial='';lastReply='';savedPrompt='';taskFields=null;window.DPIAConfirmedObjective=null;messages.replaceChildren();chatInput.value='';fingerprint=identity();render();}
 async function request(text,confirmed){const proposed=confirmed?history:[...history,text];const first=savedPrompt;const response=await fetch('/api/consultas/resolver-intencion',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({situation:queryJourney,action:action(),message:first,answers:proposed,messages:confirmed?conversation:[...conversation,{role:'user',content:text}],confirmed,proposed_objective:confirmed?objective:null}),signal:AbortSignal.timeout(12000)});const data=await response.json();if(!response.ok)throw Error(data.error||'No se pudo interpretar el pedido');return data;}
 async function submit(){
  if(busy)return;
  if(fingerprint!==identity())reset();
  const fresh=chatInput.value.trim();
  if(!pendingMessage&&!fresh)return;
  // Render the user's answer synchronously, before any network activity.
  if(!pendingMessage){pendingMessage=fresh;pendingNode=bubble('user',fresh);chatInput.value='';}
  const text=pendingMessage,previous=phase;
  busy=true;loading(true);render();
  try{
   if(previous==='READY_TO_CONFIRM'&&/^(no|cancelar)$/i.test(text)){
    phase='NEEDS_CLARIFICATION';lastReply='¿Qué querés cambiar del objetivo?';bubble('assistant',lastReply);
   }else{
    const confirming=previous==='READY_TO_CONFIRM'&&/^(s[ií]|confirmo|confirmar|empez[aá]|adelante|ok|dale|est[aá] lista|la tarea est[aá] lista|lista)$/i.test(text);
    const data=await request(text,confirming);businessIntent=data.intent==='business_creation';
    if(confirming){if(data.state!=='CONFIRMED')throw Error('El objetivo todavía no está confirmado');phase='CONFIRMED';objective=data.objective||objective;taskFields=data.task_preview||taskFields;window.DPIAConfirmedObjective=objective;bubble('assistant','Objetivo confirmado. Pulsá el botón del chat para continuar.');}
    else{history.push(text);initial=history[0];conversation.push({role:'user',content:text});phase=data.state;objective=data.objective||objective;taskFields=data.task_preview||taskFields;lastReply=data.question||'';const reply=phase==='NEEDS_CLARIFICATION'?(data.question||'¿Podés contarme un poco más?'):(data.confirmation||`${objective} ¿La tarea está lista o querés agregar algo más?`);bubble('assistant',reply);conversation.push({role:'assistant',content:reply});}
   }
   pendingMessage=null;pendingNode=null;
  }catch(error){retryError(error);}
  finally{loading(false);busy=false;render();}
 }
 button.addEventListener('click',event=>{if(!relevant())return;if(fingerprint!==identity())reset();if(phase==='CONFIRMED'&&!chatInput.value.trim()&&!pendingMessage){event.preventDefault();event.stopImmediatePropagation();if(businessIntent)openBusiness(true);else window.DPIAOpenConfirmedSubmit?.();return;}
  event.preventDefault();event.stopImmediatePropagation();if(phase==='CONFIRMED'&&chatInput.value.trim()){phase='NEEDS_CLARIFICATION';window.DPIAConfirmedObjective=null;}submit();},true);
 chatInput.addEventListener('keydown',event=>{if(relevant()&&event.key==='Enter'&&!event.shiftKey){event.preventDefault();button.click();}});
 document.getElementById('consultAgent')?.addEventListener('click',event=>{if(!relevant())return;
 if(phase!=='CONFIRMED'||businessIntent){event.preventDefault();event.stopImmediatePropagation();
 if(phase==='CONFIRMED')openBusiness(true);else bubble('assistant','Primero confirmá el objetivo en el chat.');}},true);
 // Only reset when the actual situation/action/account changes, never on ordinary clicks.
 document.addEventListener('click',event=>{if(fingerprint!==identity())reset();else if(!preview.contains(event.target))render();},true);
 window.DPIAIntentGateState=()=>relevant()?phase:'NOT_APPLICABLE';window.DPIAConfirmedObjective=null;render();
})();

