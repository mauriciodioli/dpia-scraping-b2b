/* Configuration-only UI. No scheduler, scraping, AI, notifications or point mutations. */
(()=>{
 const root=document.getElementById('agentContent');
 let taskAgentId=null,taskExpanded=false,refreshTaskList=null;
 const TASKS={products:'Productos nuevos',prices:'Cambios de precios',suppliers:'Proveedores',local:'Oportunidades locales',jobs:'Oportunidades laborales',trends:'Tendencias'};
 const FREQUENCIES={daily:'Diario',twice:'Dos veces por semana',weekly:'Semanal'};
 const STATES={unconfigured:'No configurado',inactive:'Configurado e inactivo',active:'Activo',running:'Ejecutando',paused:'Pausado',admin_paused:'Pausado por administrador',disabled:'Deshabilitado',insufficient:'Créditos insuficientes',error:'Error'};
 const STEPS=['Qué monitorear','Dónde y sobre qué','Conexiones','Cuándo','Límites y notificaciones','Confirmación'];
 let waitingForSession=null;
 let sourceSelector=null;
 let pendingQueryContext=null,queryContext=null,wizard=false,index=0,draft=null,record=null,identity=null,scopes=[],categories=[],cities=[],loading=false,loadSerial=0,controller=null,error='',engineRevision=0,pauseReady=false,pendingPause=null,pendingDelete=null,agentPoints=null,availablePoints=null,budgetReadSerial=0,serverState='inactive',serverRevision=0,serverReady=false,serverBusy=false,readSerial=0;
 function pauseOperationId(){
  if(typeof crypto.randomUUID==='function')return crypto.randomUUID();
  const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
  const hex=[...bytes].map(b=>b.toString(16).padStart(2,'0')).join('');
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');
 }
 const tr=text=>window.DPIAI18N?.translate(text)||text;
 const who=()=>typeof currentEmail==='string'?currentEmail:null;
 const key=()=> 'dpia-agent-config:v1:'+ (who()||'guest');
 function node(tag,text,className){const el=document.createElement(tag);if(text!==undefined){el.textContent=tr(text);el.dataset.i18n=text;}if(className)el.className=className;return el;}
 function raw(tag,text,className){const el=document.createElement(tag);el.textContent=text;el.dataset.catalogName='';if(className)el.className=className;return el;}
 function button(text,handler,className='action-button'){const el=node('button',text,className);el.type='button';if(handler)el.onclick=handler;return el;}
 function inputLabel(text,control){control.setAttribute('aria-label',tr(text));control.setAttribute('data-i18n-aria-label',text);const label=node('label',undefined,'agent-field');label.append(node('span',text),control);return label;}
 function select(items,value,change){const el=document.createElement('select');for(const [id,text,translate=true] of items){const option=translate?node('option',text):raw('option',text);option.value=id;el.append(option);}el.value=value;el.onchange=()=>change(el.value);return el;}
 function timeZone(){return Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';}
 function validZone(value){try{new Intl.DateTimeFormat('en',{timeZone:value});return typeof value==='string';}catch(_){return false;}}
 function validLabels(value){return value===undefined||(Array.isArray(value)&&value.length<=500&&value.every(row=>row&&Number.isSafeInteger(row.id)&&row.id>0&&typeof row.name==='string'&&row.name.length<=500));}
 function valid(value){return value&&validLabels(value.scopeLabels)&&validLabels(value.categoryLabels)&&value.version===1&&Array.isArray(value.tasks)&&value.tasks.length>0&&value.tasks.every(t=>Object.hasOwn(TASKS,t))&&typeof value.country==='string'&&value.country.trim().length>0&&value.country.length<=100&&typeof value.city==='string'&&value.city.trim().length>0&&value.city.length<=100&&Array.isArray(value.scopes)&&(value.scopes.length>0||['explorar','novedades'].includes(value.query_context?.mode)&&value.categories?.length===0)&&value.scopes.length<=500&&value.scopes.every(v=>Number.isSafeInteger(v)&&v>0)&&Array.isArray(value.categories)&&(value.categories.length>0||['explorar','novedades'].includes(value.query_context?.mode)&&value.scopes?.length===0)&&value.categories.length<=500&&value.categories.every(v=>Number.isSafeInteger(v)&&v>0)&&Object.hasOwn(FREQUENCIES,value.frequency)&&Array.isArray(value.days)&&value.days.every(v=>Number.isInteger(v)&&v>=0&&v<=6)&&new Set(value.days).size===value.days.length&&(value.frequency==='daily'||value.days.length===(value.frequency==='twice'?2:1))&&/^\d{2}:\d{2}$/.test(value.time)&&Number(value.time.slice(0,2))<24&&Number(value.time.slice(3))<60&&validZone(value.timezone)&&Number.isSafeInteger(value.points)&&value.points>=0&&value.points<=1000000&&['week','month'].includes(value.period)&&typeof value.notifications==='boolean';}
 function readLocalDraft(){try{const result=JSON.parse(localStorage.getItem(key())||'null');return valid(result)?result:null;}catch(_){return null;}}
 function defaults(){return {version:1,tasks:[],country:typeof country==='string'?country:'',city:typeof city==='string'?city:'',scopes:[...selected].map(Number),categories:[],frequency:'weekly',days:[1],time:'09:00',timezone:timeZone(),points:0,period:'month',notifications:false};}
 function weekday(day){return new Intl.DateTimeFormat(window.DPIAI18N?.language||'es',{weekday:'long',timeZone:'UTC'}).format(new Date(Date.UTC(2026,10,1+day)));}
 function feedback(parent){if(error){const el=node('p',error,'agent-feedback');el.setAttribute('role','alert');parent.append(el);}}
 function statusBadge(state){const el=node('span',STATES[state]||STATES.error,'agent-status');el.dataset.state=state;return el;}
 function storageNotice(){return node('p','La configuración se guarda en tu cuenta DPIA. Guardarla no activa el agente.','agent-notice');}
 function engineNotice(){const el=node('p','La activación vincula tu agente con el servicio. Las búsquedas automáticas y los cargos siguen deshabilitados.','agent-notice');el.id='agentEngineNotice';return el;}
 function summary(config){
  const dl=document.createElement('dl');
  const names=(ids,list,field,saved)=>ids.map(id=>list.find(row=>row[field]===id)?.nombre||(saved||[]).find(row=>row.id===id)?.name||String(id)).join(', ');
  const rows=[['Tareas configuradas',config.tasks.map(id=>tr(TASKS[id])).join(', ')],['Ubicación',[config.city,config.country].filter(Boolean).join(', ')],['Ámbitos',names(config.scopes,scopes,'ambito_id',config.scopeLabels)],['Categorías',names(config.categories,categories,'categoria_id',config.categoryLabels)],['Frecuencia',tr(FREQUENCIES[config.frequency])],['Días',config.frequency==='daily'?tr('Todos los días'):config.days.map(weekday).join(', ')],['Horario',config.time+' · '+config.timezone],['Límite de puntos',String(config.points)+' / '+tr(config.period==='week'?'Por semana':'Por mes')],['Avisos de novedades',tr(config.notifications?'Solicitados, aún no disponibles':'Desactivados')]];
  const sources=config.execution_sources||config.query_context?.execution_sources;if(sources)rows.push(['Conexiones',sources.mode==='all'?'Todos los disponibles':sources.ids.length+' conexiones seleccionadas']);
  for(const [label,value] of rows.filter(([label])=>!config.query_context||!['Ámbitos','Categorías'].includes(label)||config.scopes.length))dl.append(node('dt',label),raw('dd',value));return dl;
 }
 function pointIndicator(){
  const wrap=node('div',undefined,'agent-point-summary');wrap.setAttribute('aria-live','polite');
  const p=record?agentPoints:null;
  if(!record&&Number.isSafeInteger(availablePoints)){
   const status=node('span',undefined,'agent-point-status'),dot=node('span',undefined,'agent-point-dot');
   dot.dataset.color=availablePoints>0?'green':'red';dot.setAttribute('aria-hidden','true');
   status.append(dot,raw('span',availablePoints+' '+tr('puntos restantes')));wrap.append(status);return wrap;
  }
  if(!p||!Number.isSafeInteger(p.effective_remaining)||!Number.isSafeInteger(p.budget)||!Number.isSafeInteger(p.budget_consumed)||!Number.isSafeInteger(p.budget_reserved)){wrap.append(node('span','Puntos no disponibles'));return wrap;}
  const status=node('span',undefined,'agent-point-status'),dot=node('span',undefined,'agent-point-dot');
  dot.dataset.color=p.color;dot.setAttribute('aria-hidden','true');status.append(dot,raw('span',p.effective_remaining+' '+tr('puntos restantes')));
  wrap.append(status);return wrap;
 }
 function executionControl(state){
  const text=state==='paused'?'Reanudar agente':['active','running'].includes(state)?'Pausar agente':'Activar agente';
  const control=button(state==='admin_paused'?'Pausado por administrador':text,state==='inactive'?activate:togglePause,'primary');control.disabled=wizard||!record||!serverReady||serverBusy||!['inactive','active','paused'].includes(state)||(state!=='inactive'&&!pauseReady);if(wizard||!record)control.setAttribute('aria-describedby','agentEngineNotice');return control;
 }
 function dashboard(){
  root.replaceChildren();refreshTaskList=null;wizard=false;queryContext=null;
  const panel=node('div',undefined,who()?'agent-summary':'agent-intro');
  if(who()&&!serverReady){
   if(serverBusy)panel.append(node('p','Cargando configuración del agente…','hint'));
   else panel.append(button('Reintentar',open));
   feedback(panel);root.append(panel);return;
  }
  if(!who()){
   panel.append(statusBadge('unconfigured'));
   panel.append(node('h3','DPIA busca por vos'),node('p','Encontrá productos nuevos, cambios de precios, proveedores y oportunidades sin buscar todos los días'),button('Configurar mi agente',()=>who()?start():openAuth(),'primary'));
   if(who()&&readLocalDraft())panel.append(button('Recuperar borrador local',()=>start(readLocalDraft())));
   if(!who())panel.append(node('p','Iniciá sesión para guardar tu agente.','agent-notice'));
  }
  else{
   const header=node('div',undefined,'agent-identity'),logo=node('div',undefined,'consult-art agent-logo'),symbol=document.createElement('img');
   logo.dataset.active=String(!!record&&['active','running'].includes(serverState));
   // El logo del agente también abre el visor de cara (avatar-flotante.js,
   // clic delegado en .consult-art/.agent-logo): por eso es botón con
   // foco, como el orbe de Consultar. No cambia su lógica de estados.
   logo.setAttribute('role','button');logo.tabIndex=0;logo.setAttribute('aria-label','Ver avatar más grande');logo.title='Ver avatar más grande';
   symbol.className='dpia-symbol avatar-img';symbol.src=window.DPIA_AVATAR_CARA_SRC||window.DPIA_AVATAR_SRC||'/static/images/avatar-asistente-cara.jpg';symbol.dataset.avatarCrop=window.DPIA_AVATAR_CARA_SRC?'cara':'cuerpo';symbol.alt='';symbol.setAttribute('aria-hidden','true');logo.append(symbol);
   const info=node('div',undefined,'agent-identity-info');info.append(raw('h3',who()),statusBadge(record?serverState:'unconfigured'));
   const pointRow=node('div',undefined,'agent-budget-row');pointRow.append(pointIndicator());
   if(record){const edit=button('✎',editBudget,'action-button agent-budget-edit');edit.setAttribute('aria-label','Editar presupuesto de puntos');edit.title='Editar presupuesto de puntos';edit.disabled=serverBusy;pointRow.append(edit);}
   info.append(pointRow);header.append(logo,info);panel.append(header);
   panel.append(button('＋ Crear tarea',()=>window.DPIACrearTarea?.open(),'primary'));
    panel.append(taskPanel());
   if(record){
   const actions=node('div',undefined,'agent-actions agent-owner-actions');if(serverState==='inactive')actions.append(button('Editar configuración',()=>start()));
   actions.append(executionControl(serverState));const remove=button('Eliminar agente',deleteAgent,'action-button agent-delete');remove.disabled=serverBusy||!!record.engine_binding&&!pauseReady;if(record.engine_binding)actions.append(button('Actualizar estado',()=>refreshPause()));actions.append(remove);panel.append(actions);
   }
  }
  if(!who())panel.append(engineNotice(),storageNotice());feedback(panel);root.append(panel);window.DPIAI18N?.refresh();
 }
 function editBudget(){
  if(!record||serverBusy)return;
  const dialog=document.createElement('dialog'),form=document.createElement('form'),input=document.createElement('input'),message=node('p',undefined,'hint'),balance=node('p','Consultando saldo disponible…','hint');
  dialog.className='agent-schedule-dialog agent-budget-dialog';dialog.setAttribute('aria-label','Editar presupuesto de puntos');form.append(node('h2','Puntos del agente'),node('p','Elegí cuántos puntos de tu saldo puede usar este agente por período.'));
  input.type='number';input.min='0';input.max='1000000';input.step='1';input.required=true;input.value=record.points;
  form.append(balance,inputLabel('Presupuesto máximo de puntos',input),node('p',record.period==='week'?'Período: por semana':'Período: por mes','hint'),message);
  const actions=node('div',undefined,'agent-actions'),recharge=button('Cargar puntos',()=>{dialog.close();document.getElementById('balanceBtn')?.click();}),cancel=button('Cancelar',()=>dialog.close()),save=node('button','Guardar','primary');save.type='submit';actions.append(recharge,cancel,save);form.append(actions);dialog.append(form);document.body.append(dialog);
  dialog.addEventListener('close',()=>dialog.remove());
  form.onsubmit=async event=>{event.preventDefault();const points=Number(input.value);if(!Number.isSafeInteger(points)||points<0||points>1000000){message.textContent='Ingresá un número válido de puntos.';return;}
   save.disabled=true;message.textContent='Guardando…';
   try{const response=await fetch('/api/agente/presupuesto',{method:'PUT',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'configure-agent'},body:JSON.stringify({points,expected_revision:serverRevision}),signal:AbortSignal.timeout(20000)});const data=await response.json();if(!response.ok||data.success!==true)throw Error(data.error||'No se pudo guardar el presupuesto.');record.points=data.points;serverRevision=data.revision;dialog.close();dashboard();await refreshPause();}
   catch(e){message.textContent=e.name==='Error'?e.message:'No se pudo guardar el presupuesto. Reintentá.';}finally{save.disabled=false;}
  };
  dialog.showModal();input.focus();
  fetch('/api/consultas/creditos',{credentials:'same-origin',cache:'no-store'}).then(r=>r.ok?r.json():Promise.reject()).then(data=>{balance.textContent=Number.isSafeInteger(data.credits?.available)?'Saldo disponible en tu cuenta: '+data.credits.available+' puntos.':'No se pudo consultar el saldo.';}).catch(()=>{balance.textContent='No se pudo consultar el saldo.';});
 }
 async function activate(){
  if(serverBusy||!record||serverState!=='inactive'||wizard)return;
  const owner=who(),serial=++readSerial;if(!owner){openAuth();return;}
  serverBusy=true;error='';dashboard();
  try{
   const response=await fetch('/api/agente/activar',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'activate-agent'},body:JSON.stringify({expected_revision:serverRevision}),signal:AbortSignal.timeout(60000)});
   const data=await response.json();if(owner!==who()||serial!==readSerial)return;
   if(response.status===401)openAuth();
   if(!response.ok||data.success!==true)throw Error(data.error||'No se confirmó la activación del agente. Reintentá.');
   if(!data.agent||data.agent.state!=='active'||data.agent.revision!==serverRevision||!valid(data.agent.configuration)||!data.agent.configuration.engine_binding?.id||data.execution_available!==false)throw Error('La respuesta del agente no es válida. Volvé a cargar su configuración.');
   record=data.agent.configuration;serverState='active';engineRevision=record.engine_binding.revision;pauseReady=false;
  }catch(e){if(owner===who()&&serial===readSerial)error=e.name==='Error'?e.message:'No se confirmó la activación del agente. Reintentá.';}
  finally{if(owner===who()&&serial===readSerial){serverBusy=false;dashboard();if(serverState==='active')refreshPause();}}
 }
 async function deleteAgent(){
  if(serverBusy||!record||record.engine_binding&&!pauseReady)return;
  if(!pendingDelete&&!window.confirm('¿Eliminar tu agente? Se conservará el historial y se cancelarán los trabajos no iniciados.'))return;
  const owner=who(),serial=readSerial;
  pendingDelete=pendingDelete||{confirm:true,expected_revision:serverRevision,engine_revision:record.engine_binding?engineRevision:null,operation_id:pauseOperationId()};
  serverBusy=true;error='';dashboard();
  try{
   const response=await fetch('/api/agente/eliminar',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'delete-agent'},body:JSON.stringify(pendingDelete),signal:AbortSignal.timeout(20000)});
   const data=await response.json();if(owner!==who()||serial!==readSerial)return;
   if(!response.ok||data.success!==true){if([400,401,403,404,409].includes(response.status))pendingDelete=null;throw Error(data.error||'No se confirmó la eliminación. Reintentá.');}
   if(data.execution_available!==false||data.agent!==null)throw Error('Volvé a cargar la configuración antes de continuar.');
   record=null;serverRevision=0;engineRevision=0;pauseReady=false;pendingPause=null;pendingDelete=null;serverState='inactive';
  }catch(e){if(owner===who()&&serial===readSerial)error=e.name==='Error'?e.message:'No se confirmó la eliminación. Reintentá.';}
  finally{if(owner===who()&&serial===readSerial){serverBusy=false;dashboard();}}
 }
 function acceptPause(data){
  const agent=data.agent;agentPoints=data.points||null;
  if(data.success===true&&data.execution_available===false&&agent===null){record=null;serverRevision=0;engineRevision=0;pauseReady=false;pendingPause=null;pendingDelete=null;serverState='inactive';return;}
  if(data.success!==true||data.execution_available!==false||!agent||!['active','paused','admin_paused','disabled'].includes(agent.state)||agent.revision!==serverRevision||agent.configuration?.engine_binding?.id!==record?.engine_binding?.id||!Number.isSafeInteger(agent.engine_revision)||agent.engine_revision<1)throw Error('No se confirmó el estado del agente.');
  serverState=agent.state;engineRevision=agent.engine_revision;pauseReady=true;
 }
 async function refreshPause(){
  if(!record||serverBusy||wizard||!who()||pendingPause)return;
  const owner=who(),serial=readSerial,before=JSON.stringify([record,serverState,engineRevision,pauseReady,agentPoints,error]);serverBusy=true;
  try{
   const response=await fetch(record.engine_binding?'/api/agente/pausa':'/api/agente/configuracion',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)});
   const data=await response.json();if(owner!==who()||serial!==readSerial)return;
   if(!response.ok||data.success!==true)throw Error(data.error||'No se confirmó el estado del agente.');
   if(record.engine_binding||data.agent===null)acceptPause(data);else{if(data.agent.revision!==serverRevision)throw Error('La configuración cambió. Volvé a cargarla.');agentPoints=data.points||null;}error='';
  }catch(e){if(owner===who()&&serial===readSerial){pauseReady=false;error=e.name==='Error'?e.message:'No se confirmó el estado del agente.';}}
  finally{if(owner===who()&&serial===readSerial){serverBusy=false;
   if(before!==JSON.stringify([record,serverState,engineRevision,pauseReady,agentPoints,error]))dashboard();
   else refreshTaskList?.();}}
 }
 async function togglePause(){
  if(serverBusy||!pauseReady||!['active','paused'].includes(serverState))return;
  const owner=who(),serial=readSerial;
  pendingPause=pendingPause||{paused:serverState==='active',expected_revision:engineRevision,operation_id:pauseOperationId()};
  serverBusy=true;error='';dashboard();
  try{
   const response=await fetch('/api/agente/pausa',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'pause-agent'},body:JSON.stringify(pendingPause),signal:AbortSignal.timeout(20000)});
   const data=await response.json();if(owner!==who()||serial!==readSerial)return;
   if(!response.ok||data.success!==true){if([401,403,409].includes(response.status)){pendingPause=null;pauseReady=false;}throw Error(data.error||'No se confirmó la pausa. Reintentá.');}
   acceptPause(data);pendingPause=null;
  }catch(e){if(owner===who()&&serial===readSerial)error=e.name==='Error'?e.message:'No se confirmó la pausa. Reintentá.';}
  finally{if(owner===who()&&serial===readSerial){serverBusy=false;dashboard();}}
 }
 async function json(url){const r=await fetch(url,{cache:'no-store',signal:controller.signal});if(!r.ok)throw Error('catalog');const data=await r.json();if(data.success!==true)throw Error('catalog');return data;}
 async function loadLocation(reloadCities=true){
  const serial=++loadSerial,owner=who();controller?.abort();controller=new AbortController();loading=true;error='';
  if(index===1&&wizard)renderStep();
  try{
   if(reloadCities){const data=await json('/api/catalogos/ciudades?'+new URLSearchParams({pais:draft.country}));if(serial!==loadSerial||owner!==who())return;cities=(data.ciudades||[]).map(row=>row.nombre);if(!cities.includes(draft.city))draft.city='';}
   if(draft.city){
    const data=await json('/api/catalogos/ubicacion?'+new URLSearchParams({pais:draft.country,ciudad:draft.city,idioma:window.DPIAI18N?.language||'es'}));
    if(serial!==loadSerial||owner!==who())return;
    scopes=data.ambitos||[];categories=data.categorias||[];
    draft.scopes=draft.scopes.filter(id=>scopes.some(row=>row.ambito_id===id));pruneCategories();
   }else{scopes=[];categories=[];draft.scopes=[];draft.categories=[];}
  }catch(e){if(e.name!=='AbortError'&&serial===loadSerial)error='No se pudo cargar el catálogo del agente. Reintentá.';}
  finally{if(serial===loadSerial&&owner===who()){loading=false;if(wizard&&index===1)renderStep();}}
 }
 function pruneCategories(){draft.categories=draft.categories.filter(id=>categories.some(row=>row.categoria_id===id&&row.ambito_ids.some(scope=>draft.scopes.includes(scope))));}
 function start(imported=null){
  if(!who()){openAuth();return;}
  if(!serverReady||serverBusy)return;
  queryContext=null;identity=who();draft=record?structuredClone(record):imported?structuredClone(imported):defaults();wizard=true;index=0;error='';
  scopes=structuredClone(catalogAmbitos);categories=structuredClone(catalogCategorias);cities=draft.city?[draft.city]:[];
  refreshBudgetLimit();renderStep();if(draft.country)loadLocation();
 }
 function fromQuery(context){
  if(!who()||context?.owner!==who()){openAuth();return false;}
  if(serverBusy){notify('Esperá a que termine la carga del agente.');return false;}
  pendingQueryContext=structuredClone(context);show('agentPage');return true;
 }
 function startQueryContext(context){
  queryContext=context;identity=who();wizard=true;index=2;error='';
  draft={...defaults(),...(record||{}),version:1,tasks:[context.taskType||((context.category?.name?.toLowerCase().includes('laboral')||context.prompt?.toLowerCase().includes('empleo'))?'jobs':'products')],query_context:structuredClone(context.query_context),country:context.country,city:context.city,scopes:context.scope?[context.scope.id]:[],categories:context.category?[context.category.id]:[],language:context.language,scopeLabels:context.scope?[context.scope]:[],categoryLabels:context.category?[context.category]:[]};
  draft.execution_sources=structuredClone(context.query_context.execution_sources||{mode:'all',ids:[]});
  draft.query_context.task_name=String(context.task_name||(typeof suggestedTaskName==='function'?suggestedTaskName(context):'')).trim().slice(0,120);
  scopes=structuredClone(catalogAmbitos);categories=structuredClone(catalogCategorias);cities=[context.city];

  refreshBudgetLimit();renderStep();root.querySelector('h3')?.focus();
 }
 function choice(parent,text,checked,change,translated=true){const label=node('label',undefined,'agent-choice'),check=document.createElement('input');check.type='checkbox';check.checked=checked;check.onchange=()=>change(check.checked);label.append(check,translated?node('span',text):raw('span',text));parent.append(label);}
 function listHeading(parent,text){parent.append(node('h4',text,'agent-label'));const choices=node('div',undefined,'agent-choices agent-catalog');parent.append(choices);return choices;}
 function toggle(list,value,checked){if(checked&&!list.includes(value))list.push(value);if(!checked){const at=list.indexOf(value);if(at>=0)list.splice(at,1);}}
 function stepLocation(panel){
  const fields=node('div',undefined,'agent-fields');
  const countries=[...document.querySelectorAll('#countryList [data-country]')].map(el=>[el.dataset.country,el.textContent,false]);
  fields.append(inputLabel('País',select([['','Elegí un país'],...countries],draft.country,value=>{draft.country=value;draft.city='';draft.scopes=[];draft.categories=[];scopes=[];categories=[];cities=[];if(value)loadLocation();else renderStep();})),inputLabel('Ciudad',select([['','Elegí tu ciudad'],...cities.map(name=>[name,name,false])],draft.city,value=>{draft.city=value;draft.scopes=[];draft.categories=[];scopes=[];categories=[];loadLocation(false);})));
  panel.append(fields);
  if(loading){panel.append(node('p','Cargando catálogo…','hint'));return;}
  if(error){panel.append(button('Reintentar',()=>loadLocation()));return;}
  if(!draft.city){panel.append(node('p','Elegí un país y una ciudad para cargar las opciones.','hint'));return;}
  const scopeList=listHeading(panel,'Ámbitos');for(const item of scopes)choice(scopeList,item.nombre,draft.scopes.includes(item.ambito_id),checked=>{toggle(draft.scopes,item.ambito_id,checked);pruneCategories();renderStep();},false);
  const categoryList=listHeading(panel,'Categorías');const available=categories.filter(item=>item.ambito_ids.some(id=>draft.scopes.includes(id)));
  for(const item of available)choice(categoryList,item.nombre,draft.categories.includes(item.categoria_id),checked=>toggle(draft.categories,item.categoria_id,checked),false);
  if(!scopes.length||!available.length)panel.append(node('p','No hay opciones disponibles para esta selección.','hint'));
 }
 function stepWhen(panel){
  const fields=node('div',undefined,'agent-fields');const time=document.createElement('input');time.type='time';time.value=draft.time;time.oninput=()=>draft.time=time.value;
  const zones=[...new Set([timeZone(),draft.timezone,'UTC',...(Intl.supportedValuesOf?Intl.supportedValuesOf('timeZone'):[])])];
  fields.append(inputLabel('Frecuencia',select(Object.entries(FREQUENCIES),draft.frequency,value=>{draft.frequency=value;draft.days=value==='twice'?[1,4]:[1];renderStep();})),inputLabel('Horario',time),inputLabel('Zona horaria',select(zones.map(z=>[z,z,false]),draft.timezone,z=>draft.timezone=z)));panel.append(fields);
  if(draft.frequency!=='daily'){
   const days=listHeading(panel,draft.frequency==='twice'?'Elegí dos días':'Elegí un día');
   for(const day of [1,2,3,4,5,6,0])choice(days,weekday(day),draft.days.includes(day),checked=>toggle(draft.days,day,checked),false);
  }
  panel.append(node('p',queryContext&&record?'La tarea se agrega pausada. Podés activarla desde Mis tareas después de guardarla.':'El horario es una preferencia. No hay tareas programadas todavía.','agent-notice'));
 }
 async function refreshBudgetLimit(){
  const owner=who(),serial=++budgetReadSerial;availablePoints=null;
  if(wizard&&index===4)renderStep();
  try{
   const response=await fetch('/api/consultas/creditos',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(15000)});
   const data=await response.json();if(owner!==who()||serial!==budgetReadSerial)return;
   if(!response.ok||data.success!==true||!Number.isSafeInteger(data.credits?.available)||data.credits.available<0)throw Error('credits');
   availablePoints=data.credits.available;
  }catch(e){if(owner===who()&&serial===budgetReadSerial)availablePoints=null;}
  finally{if(owner===who()&&serial===budgetReadSerial){
   if(wizard&&index===4)renderStep();
   else if(!record&&serverReady&&!serverBusy&&!document.getElementById('agentPage').hidden&&!wizard)dashboard();
  }}
 }
 function stepLimits(panel){
  const maximum=availablePoints===null?0:Math.min(1000000,availablePoints);
  if(availablePoints!==null&&draft.points>maximum)draft.points=maximum;
  const fields=node('div',undefined,'agent-fields'),points=document.createElement('input');points.type='number';points.min='0';points.max=String(maximum);points.step='1';points.disabled=availablePoints===null;points.value=draft.points;
  points.oninput=()=>{draft.points=points.value===''?null:Number(points.value);if(draft.points>maximum){draft.points=maximum;points.value=String(maximum);}};
  if(availablePoints===null)panel.append(node('p','Consultá el saldo para configurar el presupuesto.','hint'),button('Consultar saldo',refreshBudgetLimit));
  else panel.append(raw('p',tr('Puntos disponibles')+': '+availablePoints,'hint'));
  fields.append(inputLabel('Presupuesto máximo de puntos',points),inputLabel('Período',select([['week','Por semana'],['month','Por mes']],draft.period,value=>draft.period=value)));panel.append(fields);
  choice(panel,'Recibir avisos de novedades',draft.notifications,value=>draft.notifications=value);
  panel.append(node('p','Las búsquedas externas pueden consumir puntos. Guardar esta configuración no descuenta puntos ni reserva saldo.','agent-notice'),node('p','Los avisos se guardan como preferencia; no se solicitará permiso ni se enviarán notificaciones en esta etapa.','agent-notice'));
 }
 function check(step){

  if(queryContext&&(!draft.query_context.task_name?.trim()||draft.query_context.task_name.length>120))return 'Ingresá un nombre para la tarea de hasta 120 caracteres.';
  if(step===2){try{const preference=sourceSelector.read();draft.execution_sources=preference;if(draft.query_context)draft.query_context.execution_sources=structuredClone(preference);}catch(e){return e.message||'Elegí las conexiones de la tarea.';}}
  if(step===0&&!draft.tasks.length)return 'Seleccioná al menos una tarea.';
  if(step===1&&(loading||(!queryContext&&error)||!draft.country||!draft.city||(!queryContext&&(!draft.scopes.length||!draft.categories.length))))return 'Elegí ubicación, ámbitos y categorías disponibles.';
  if(step===3&&(!/^\d{2}:\d{2}$/.test(draft.time)||!validZone(draft.timezone)||(draft.frequency!=='daily'&&draft.days.length!==(draft.frequency==='twice'?2:1))))return 'Revisá el horario y los días seleccionados.';
  if(step===4&&!(queryContext&&record)&&availablePoints===null)return 'No se pudo consultar tu saldo. Reintentá antes de guardar.';
  if(step===4&&!(queryContext&&record)&&draft.points>availablePoints)return 'El presupuesto supera tus puntos disponibles.';
  if(step===4&&(!Number.isSafeInteger(draft.points)||draft.points<0||draft.points>1000000))return 'Ingresá un límite de puntos entero y no negativo.';
  return '';
 }
 async function save(){
  if(serverBusy)return;
  if(identity!==who()){error='La cuenta cambió. Volvé a abrir la configuración.';renderStep();return;}
  if(!who()){openAuth();return;}
  for(let step=0;step<5;step++){const issue=check(step);if(issue){index=step;error=issue;renderStep();return;}}
  const value={...structuredClone(draft),version:1,language:window.DPIAI18N?.language||'es'};
  const fields=new Set(['version','tasks','country','city','scopes','categories','frequency','days','time','timezone','points','period','notifications','language','query_context','execution_sources']);
  for(const field of Object.keys(value))if(!fields.has(field))delete value[field];
  if(!valid(value)){error='La configuración guardada no es válida. Revisala antes de guardar.';renderStep();return;}
  const owner=who(),serial=++readSerial;serverBusy=true;error='';renderStep();
  try{
   const adding=!!(queryContext&&record);
   const response=await fetch(adding?'/api/agente/tareas':'/api/agente/configuracion',{method:adding?'POST':'PUT',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':adding?'create-task':'configure-agent'},body:JSON.stringify(adding?{configuration:value}:{configuration:value,expected_revision:serverRevision}),signal:AbortSignal.timeout(60000)});
   const data=await response.json();
   if(owner!==who()||serial!==readSerial)return;
   if(response.status===401)openAuth();
   if(!response.ok||data.success!==true)throw Error(data.error||'No se confirmó el guardado del agente. Volvé a cargar su configuración.');
   if(adding){serverBusy=false;queryContext=null;dashboard();refreshPause();return;}
   if(!data.agent||!valid(data.agent.configuration)||!Number.isSafeInteger(data.agent.revision)||data.agent.revision<1||data.agent.state!=='inactive'||data.execution_available!==false)throw Error('La respuesta del agente no es válida. Volvé a cargar su configuración.');
   taskAgentId=data.agent.id;serverState=data.agent.state;record=data.agent.configuration;serverRevision=data.agent.revision;serverReady=true;loadSerial++;controller?.abort();
   agentPoints=null;serverBusy=false;dashboard();refreshPause();
  }catch(e){
   if(owner===who()&&serial===readSerial){error=e.message&&e.name==='Error'?e.message:'No se confirmó el guardado del agente. Volvé a cargar su configuración.';serverBusy=false;renderStep();}
  }finally{if(owner===who()&&serial===readSerial)serverBusy=false;}
 }
 function renderStep(){
  root.replaceChildren();const panel=node('div',undefined,'agent-wizard'),progress=document.createElement('ol');progress.className='agent-progress';progress.setAttribute('aria-label',tr('Pasos'));
  for(let i=0;i<STEPS.length;i++){const li=document.createElement('li');li.setAttribute('aria-label',(i+1)+' · '+tr(STEPS[i]));if(i===index)li.setAttribute('aria-current','step');if(i<index)li.className='agent-complete';progress.append(li);}panel.append(progress,raw('small',(index+1)+' / '+STEPS.length));const heading=node('h3',STEPS[index]);heading.tabIndex=-1;panel.append(heading);
  if(queryContext){const name=document.createElement('input');name.type='text';name.maxLength=120;name.required=true;name.value=draft.query_context.task_name||'';name.oninput=()=>{draft.query_context.task_name=name.value;};panel.append(inputLabel('Nombre de la tarea',name));if(queryContext.issue)panel.append(node('p',queryContext.issue,'agent-feedback'));}
  if(index===0){const tasks=node('div',undefined,'agent-choices');for(const [id,text] of Object.entries(TASKS))choice(tasks,text,draft.tasks.includes(id),checked=>toggle(draft.tasks,id,checked));panel.append(tasks);}
  if(index===1)stepLocation(panel);if(index===2){sourceSelector=window.DPIATaskSources.createSelector(draft.execution_sources||draft.query_context?.execution_sources||{mode:'all',ids:[]},value=>{draft.execution_sources=value;if(draft.query_context)draft.query_context.execution_sources=structuredClone(value);});panel.append(sourceSelector.element);sourceSelector.load();}if(index===3)stepWhen(panel);if(index===4)stepLimits(panel);
  if(index===5){panel.classList.add('agent-summary');panel.append(summary(draft),engineNotice(),storageNotice());}
  if(serverBusy){const status=node('p','Guardando configuración…','hint');status.setAttribute('role','status');panel.append(status);}
  feedback(panel);const actions=node('div',undefined,'agent-actions');
  actions.append(button('Cancelar',()=>{loadSerial++;controller?.abort();dashboard();}));
  if(index>(queryContext?2:0))actions.append(button('Anterior',()=>{index--;error='';renderStep();}));
  const next=button(index===5?(queryContext?(record?'Agregar tarea a mi agente':'Crear tarea'):'Crear agente'):'Siguiente',()=>{if(index===5){save();return;}const issue=check(index);if(issue){error=issue;renderStep();return;}error='';index++;renderStep();root.querySelector('h3').focus();},'primary');next.disabled=(index===1&&loading);actions.append(next);
  if(index===5)actions.append(executionControl('inactive'));
  if(error&&index===5)actions.append(button('Volver a cargar configuración',open));
  panel.append(actions);if(serverBusy)panel.querySelectorAll('button,input,select').forEach(el=>el.disabled=true);root.append(panel);window.DPIAI18N?.refresh();
 }
 async function open(){
  // show() can run before this module or before /auth/me completes on reload.
  // Coalesce navigation and the identity observer while restoring that session.
  if(window.DPIAAuthReady){
   const ready=window.DPIAAuthReady;
   if(waitingForSession===ready)return;
   waitingForSession=ready;
   const status=node('p','Restaurando sesión…','hint');status.setAttribute('role','status');
   if(!serverBusy)root.replaceChildren(status);
   try{await ready;}
   catch(e){
    if(window.DPIAAuthReady===ready&&!document.getElementById('agentPage').hidden){
     const message=node('p','No se pudo restaurar la sesión. Reintentá.','agent-feedback');message.setAttribute('role','alert');
     root.replaceChildren(message,button('Reintentar',()=>{initAuth();open();}));
    }
    return;
   }finally{if(waitingForSession===ready)waitingForSession=null;}
   if(document.getElementById('agentPage').hidden)return;
  }
  if(serverBusy&&identity===who())return;
  identity=who();const owner=who(),serial=++readSerial;agentPoints=null;availablePoints=null;budgetReadSerial++;engineRevision=0;pauseReady=false;pendingPause=null;pendingDelete=null;serverState='inactive';record=null;serverRevision=0;serverReady=false;error='';
  loadSerial++;controller?.abort();loading=false;
  if(!owner){serverBusy=false;dashboard();return;}
  serverBusy=true;dashboard();
  try{
   const response=await fetch('/api/agente/configuracion',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(15000)});
   const data=await response.json();if(owner!==who()||serial!==readSerial)return;
   if(response.status===401)openAuth();
   if(!response.ok||data.success!==true)throw Error(data.error||'No se pudo cargar la configuración del agente.');
   if(data.execution_available!==false)throw Error('La respuesta del agente no es válida. Volvé a cargar su configuración.');
   if(data.agent!==null){
   if(!data.agent||!valid(data.agent.configuration)||!Number.isSafeInteger(data.agent.revision)||data.agent.revision<1||!['inactive','active'].includes(data.agent.state))throw Error('La respuesta del agente no es válida. Volvé a cargar su configuración.');
    taskAgentId=data.agent.id;serverState=data.agent.state;record=data.agent.configuration;serverRevision=data.agent.revision;
   }
   agentPoints=data.points||null;serverReady=true;
  }catch(e){if(owner===who()&&serial===readSerial)error=e.name==='Error'?e.message:'No se pudo cargar la configuración del agente.';}
  finally{if(owner===who()&&serial===readSerial){serverBusy=false;dashboard();const context=pendingQueryContext;pendingQueryContext=null;if(serverReady&&context?.owner===owner)startQueryContext(context);else if(record?.engine_binding)refreshPause();else if(serverReady&&!record&&owner)refreshBudgetLimit();}}
 }
 setInterval(()=>{if(!document.hidden&&!document.getElementById('agentPage').hidden)refreshPause();},15000);
 new MutationObserver(()=>{if(identity!==who()){
  loadSerial++;readSerial++;controller?.abort();serverBusy=false;serverReady=false;serverRevision=0;
  pendingQueryContext=null;queryContext=null;identity=who();agentPoints=null;availablePoints=null;budgetReadSerial++;engineRevision=0;pauseReady=false;pendingPause=null;pendingDelete=null;record=null;draft=null;wizard=false;root.replaceChildren();
  if(!document.getElementById('agentPage').hidden)open();
 }}).observe(document.getElementById('userBtn'),{childList:true,subtree:true,characterData:true});
 window.addEventListener('dpia:credits-updated',()=>{if(wizard)refreshBudgetLimit();else if(!document.getElementById('agentPage').hidden){if(record)refreshPause();else if(who()&&serverReady)refreshBudgetLimit();}else agentPoints=null;});
 document.getElementById('languageSelect').addEventListener('change',()=>setTimeout(()=>{if(wizard){renderStep();if(draft.country&&draft.city)loadLocation(false);}else if(!document.getElementById('agentPage').hidden)dashboard();},0));
 function taskPanel(){
  const details=node('details',undefined,'agent-task-list'),heading=node('summary'),body=node('div');
  details.open=taskExpanded;details.ontoggle=()=>{taskExpanded=details.open;};
  heading.append(node('span','Mis tareas'),raw('span',record?' (…) ▾':' (0) ▾'));details.append(heading,body);
  if(!record){body.append(node('p','No hay tareas configuradas.'));return details;}
  const owner=who(),agentId=taskAgentId;
  let busy=false,editing=false,lastTasks=null;
  const current=()=>owner===who()&&agentId===taskAgentId&&details.isConnected;
  async function load(taskId=null,action=null,silent=false){
   if(busy||editing||!agentId)return;busy=true;body.setAttribute('aria-busy','true');
   const disabled=new Map();
   if(!silent)body.querySelectorAll('button').forEach(el=>{disabled.set(el,el.disabled);el.disabled=true;});
   const status=node('p','Cargando tareas…');status.setAttribute('role','status');if(!silent)body.append(status);
   try{
    const suffix=action?'/'+taskId+(action==='eliminar'?'':'/'+action):'';
    const response=await fetch('/api/agentes/'+agentId+'/tareas'+suffix,{method:action?(action==='eliminar'?'DELETE':'PATCH'):'GET',credentials:'same-origin',cache:'no-store',headers:{'X-DPIA-Action':'manage-task'},signal:AbortSignal.timeout(20000)});
    const data=await response.json();if(!current())return;
    if(!response.ok||data.success!==true)throw Error(data.error||'No se confirmó el cambio de tareas. Reintentá.');
    const tasks=[...data.tasks].sort((a,b)=>Number(b.state==='active')-Number(a.state==='active')||(b.created_at||'').localeCompare(a.created_at||'')||b.id-a.id);
    const fingerprint=JSON.stringify([serverState,tasks]);if(fingerprint===lastTasks)return;
    lastTasks=fingerprint;
    heading.replaceChildren(node('span','Mis tareas'),raw('span',' ('+data.count+') ▾'));body.replaceChildren();
    if(!data.tasks.length)body.append(node('p','No hay tareas configuradas.'));
    const date=value=>value?new Intl.DateTimeFormat(window.DPIAI18N?.language||'es',{dateStyle:'short',timeStyle:'short'}).format(new Date(value+'Z')):tr('Sin datos');
    const activeGroup=node('section',undefined,'agent-task-group'),pausedGroup=node('section',undefined,'agent-task-group');
    const groupHeading=(label,count)=>{const head=node('div',undefined,'agent-task-group-heading');head.append(node('h3',label),node('span',String(count)));return head;};
    const effectiveActive=task=>!task.paused_by_agent&&!['paused','admin_paused','disabled'].includes(serverState)&&(task.configured_state||task.state)==='active';
    activeGroup.append(groupHeading('Activas',tasks.filter(effectiveActive).length));
    pausedGroup.append(groupHeading('Pausadas',tasks.filter(t=>!effectiveActive(t)).length));
    body.append(activeGroup,pausedGroup);
    const types={PRODUCTOS_NUEVOS:'products',PRECIOS:'prices',PROVEEDORES:'suppliers',OPORTUNIDADES_LOCALES:'local',EMPLEOS:'jobs',TENDENCIAS:'trends',VIDEO_GENERAR:'video'};
    const taskCards=new Map();
    const frequencies={DIARIA:'Diario',DAILY:'Diario',SEMANAL:'Semanal',WEEKLY:'Semanal',ONCE:'Una vez',DOS_POR_SEMANA:'Dos veces por semana'};
    for(const task of tasks){
     const pausedByAgent=task.paused_by_agent||['paused','admin_paused','disabled'].includes(serverState),configuredState=task.configured_state||task.state;
     const effectiveState=effectiveActive(task)?'active':'paused';
     const card=node('article',undefined,'agent-task-card');
     if(task.type==='VIDEO_GENERAR')card.classList.add('agent-task-video');
     if(pausedByAgent||configuredState==='paused')card.classList.add('agent-task-is-paused');
     const title=raw('h4',task.name||tr(TASKS[types[task.type]]||task.type)),titleRow=node('div',undefined,'agent-task-title');
     const pencil=button('✎',()=>{
      if(editing||busy)return;editing=true;
      const editor=node('div',undefined,'agent-task-name-editor'),input=document.createElement('input'),error=node('p');
      input.type='text';input.maxLength=120;input.required=true;input.value=task.name||title.textContent;
      input.setAttribute('aria-label',tr('Nombre de la tarea'));error.setAttribute('role','alert');
      const counter=raw('small',''),updateCounter=()=>{counter.textContent=Array.from(input.value).length+' / 120';};
      input.oninput=()=>{input.setCustomValidity('');error.textContent='';updateCounter();};updateCounter();
      let saving=false;
      const close=async()=>{
       if(saving||!current())return;
       const name=input.value.trim();
       if(name===task.name){editor.remove();titleRow.hidden=false;editing=false;pencil.focus();return;}
       if(!name||Array.from(name).length>120){error.textContent=tr('El nombre debe tener entre 1 y 120 caracteres.');return;}
       saving=true;input.disabled=true;done.disabled=true;
       try{
        const response=await fetch('/api/agentes/'+agentId+'/tareas/'+task.id+'/renombrar',{method:'PATCH',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'manage-task'},body:JSON.stringify({name,expected_revision:task.revision||1}),signal:AbortSignal.timeout(20000)});
        const data=await response.json();if(!current())return;
        if(!response.ok||data.success!==true)throw Error(data.error||'No se guardó el nombre. Reintentá.');
        const saved=data.tasks.find(item=>item.id===task.id);task.name=saved.name;task.revision=saved.revision;title.textContent=saved.name;
        lastTasks=null;editor.remove();titleRow.hidden=false;editing=false;pencil.focus();
       }catch(e){if(current())error.textContent=e.message||tr('No se guardó el nombre. Reintentá.');}
       finally{saving=false;input.disabled=false;done.disabled=false;}
      };
      const done=button('Cerrar',close);input.onblur=close;
      input.onkeydown=event=>{if(event.key==='Enter'||event.key==='Escape'){event.preventDefault();close();}};
      editor.append(input,counter,done,error);titleRow.hidden=true;titleRow.after(editor);input.focus();input.select();
     });
     pencil.setAttribute('aria-label',tr('Cambiar nombre de la tarea'));pencil.title=tr('Cambiar nombre de la tarea');
     const menu=node('details',undefined,'agent-task-menu'),menuButton=node('summary','⋯'),menuItems=node('div',undefined,'agent-task-menu-items');
     menuButton.setAttribute('aria-label',tr('Opciones de la tarea'));
     const rename=button('Cambiar nombre',()=>{menu.open=false;pencil.click();});
     const scheduleAction=button('Editar programación',()=>{menu.open=false;editSchedule();});
     scheduleAction.dataset.editSchedule='';
     const removeAction=button('Eliminar tarea',()=>{menu.open=false;if(window.confirm(tr('¿Eliminar esta tarea? Se conservará el historial.')))load(task.id,'eliminar');},'agent-task-danger');
     // Video is a normal child task. Creation requires Agents confirmation; never fake a local task.
     if(task.type!=='VIDEO_GENERAR'){
      const videoAction=button('Crear video / stream',async()=>{
       menu.open=false;
       if(busy||editing)return;
       const dialog=node('dialog',undefined,'auth-dialog agent-video-dialog');
       const form=node('form');form.method='dialog';
       const nameInput=document.createElement('input');nameInput.type='text';nameInput.maxLength=120;nameInput.required=true;
       nameInput.value=('Video — '+(task.name||'Tarea')).slice(0,120);
       const seconds=document.createElement('select');
       for(const duration of [15,30,60])seconds.add(new Option(duration+' segundos',String(duration)));
       const message=node('p',undefined,'agent-feedback');message.setAttribute('role','alert');
       const cancel=button('Cancelar',()=>dialog.close());
       const create=button('Crear tarea de video',async()=>{
        const name=nameInput.value.trim();if(!name){message.textContent='Ingresá un nombre.';return;}
        create.disabled=true;message.textContent='Creando tarea en B2B…';
        try{
         const response=await fetch('/api/agente/tareas/video',{
          method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'create-task'},
          body:JSON.stringify({parent_task_id:task.id,name,duration_seconds:Number(seconds.value)}),signal:AbortSignal.timeout(30000)
         });
         const data=await response.json();
         if(!response.ok||data.success!==true)throw Error(data.error||'Agents todavía no permite crear tareas de video.');
         if(data.warning)window.alert(data.warning);dialog.close();lastTasks=null;load();
        }catch(e){message.textContent=e.message||'No se pudo crear la tarea de video.';}
        finally{create.disabled=false;}
       },'primary');
       form.append(inputLabel('Nombre de la nueva tarea',nameInput),inputLabel('Duración del anuncio',seconds),message,cancel,create);
       dialog.append(node('h2','Crear tarea de video'),node('p','La nueva tarea dependerá de esta tarea y usará la planificación normal de Agents.'),form);
       document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove(),{once:true});dialog.showModal();
      });
      menuItems.append(videoAction);
     }
     if(task.type==='VIDEO_GENERAR'){
      const editVideo=button('Editar video',()=>{
       menu.open=false;
       const chooser=node('dialog',undefined,'auth-dialog agent-video-preferences-dialog');
       chooser.setAttribute('aria-label','Editar tarea de video');
       const scriptButton=button('1. Configuración del guion',()=>{chooser.close();openVideoEditor('script');});
       const productionButton=button('2. Configuración del video',()=>{chooser.close();openVideoEditor('production');});
       chooser.append(node('h2',task.name),node('p','Elegí qué querés configurar.'),scriptButton,
        node('p','Contenido, instrucciones y guion personalizado.'),productionButton,
        node('p','Tipo, duración, formato, idioma, avatar, voz y presupuesto.'),
        button('Cerrar',()=>chooser.close()));
       document.body.append(chooser);chooser.addEventListener('close',()=>chooser.remove(),{once:true});chooser.showModal();
      });
      const openVideoEditor=async(section)=>{
       if(editing||busy)return;
       editing=true;
       const dialog=node('dialog',undefined,'auth-dialog agent-video-preferences-dialog');
       const form=node('form'),feedback=node('p',undefined,'agent-feedback');
       feedback.setAttribute('role','alert');form.addEventListener('submit',event=>event.preventDefault());
       dialog.append(node('h2',section==='script'?'Configuración del guion':'Configuración del video'),
        node('p',task.name),form,feedback);
       document.body.append(dialog);
       dialog.addEventListener('close',()=>{editing=false;dialog.remove();},{once:true});dialog.showModal();
       const endpoint='/api/agentes/'+agentId+'/tareas/'+task.id+'/video/'+section;
       try{
        const response=await fetch(endpoint,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)});
        const data=await response.json();if(!response.ok||!data.success)throw Error(data.error||'No se pudo cargar la configuración.');
        if(!dialog.open)return;
        const values=data.values,fields={};
        const add=(label,key,type='text',options=null)=>{
         let input;
         if(type==='textarea'){input=document.createElement('textarea');input.rows=5;}
         else if(type==='select'){input=document.createElement('select');for(const [value,text] of options)input.add(new Option(text,value));}
         else {input=document.createElement('input');input.type=type;}
         if(type==='checkbox')input.checked=Boolean(values[key]);else input.value=values[key]??'';
         fields[key]=input;form.append(inputLabel(label,input));
        };
        if(section==='script'){
         form.append(node('p','Escribí el guion que querés usar para generar tu video.'));
         add('Instrucciones adicionales para el guion','instructions','textarea');
         add('Guion personalizado (opcional)','custom_script','textarea');
         fields.instructions.maxLength=5000;fields.custom_script.maxLength=20000;
        }else{
         add('Tipo de video','video_type','select',[['news','Noticiero'],['explainer','Explicativo'],['promotion','Promocional'],['summary','Resumen'],['other','Otro']]);
         add('Duración en segundos','duration_seconds','number');fields.duration_seconds.min=1;fields.duration_seconds.max=3600;
         add('Idioma','language');add('Formato','format','select',[['16:9','Horizontal · 16:9'],['9:16','Vertical · 9:16'],['1:1','Cuadrado · 1:1']]);
         add('Proveedor','provider');
         for(const key of ['avatar_id','voice_id','background']){const input=document.createElement('input');input.type='hidden';input.value=key==='background'?JSON.stringify(values[key]||{type:'auto'}):(values[key]||'auto');fields[key]=input;form.append(input);}
         const catalog=node('section'),status=node('p','Cargando avatares y voces…');status.setAttribute('role','status');catalog.append(status);form.append(catalog);
         const tabs=node('div',undefined,'video-resource-tabs'),panels={};tabs.setAttribute('role','tablist');catalog.append(tabs);
         const summary=node('p',undefined,'video-selection-summary');summary.setAttribute('aria-live','polite');
         const selectedNames={avatar_id:fields.avatar_id.value==='auto'?'Avatar automático':'Avatar seleccionado',voice_id:fields.voice_id.value==='auto'?'Voz automática':'Voz seleccionada',background:fields.background.value===JSON.stringify({type:'auto'})?'Fondo original':'Fondo seleccionado'};
         function updateSummary(){summary.textContent=[selectedNames.avatar_id,selectedNames.voice_id,selectedNames.background].join(' · ');}
         updateSummary();
         for(const [id,title] of [['avatar','Avatares'],['voice','Voces'],['background','Fondos']]){const tab=button(title,()=>selectTab(id));tab.setAttribute('role','tab');tab.id='video-tab-'+id;const panel=node('div');panel.id='video-panel-'+id;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',tab.id);tab.setAttribute('aria-controls',panel.id);tabs.append(tab);catalog.append(panel);panels[id]={tab,panel};}
         function selectTab(id){for(const [key,entry] of Object.entries(panels)){entry.tab.setAttribute('aria-selected',String(key===id));entry.panel.hidden=key!==id;}}
         selectTab('avatar');
         const renderChoices=(title,key,items,kind,target)=>{
          const group=node('fieldset',undefined,'video-choice-group'),legend=node('legend',title),grid=node('div',undefined,'video-choice-grid');group.append(legend,grid);
          const unique=new Map();for(const item of items)if(item&&typeof item.id==='string'&&item.id!=='auto'&&!unique.has(item.id))unique.set(item.id,item);
          const automatic=kind==='background'?JSON.stringify({type:'auto'}):'auto';
          const options=[{id:automatic,name:'Automático'},...unique.values()];
          if(fields[key].value!==automatic&&!options.some(item=>item.id===fields[key].value))options.push({id:fields[key].value,name:'Selección guardada'});
          const cards=[];let visible=kind==='background'?3:6;const pageSize=visible;
          for(const item of options){const label=document.createElement('label');label.className='video-choice-card';
           const radio=document.createElement('input');radio.type='radio';radio.name='choice-'+key;radio.value=item.id;radio.checked=item.id===fields[key].value;
           const summaryName=()=>item.id===automatic?({'avatar_id':'Avatar automático','voice_id':'Voz automática','background':'Fondo original'}[key]):({'avatar_id':'Avatar: ','voice_id':'Voz: ','background':'Fondo: '}[key]+item.name);
           if(radio.checked){selectedNames[key]=summaryName();updateSummary();}
           radio.onchange=()=>{fields[key].value=item.id;selectedNames[key]=summaryName();updateSummary();};label.append(radio);
           if((kind==='avatar'||kind==='background')&&item.preview_image_url){const img=document.createElement('img');img.src=item.preview_image_url;img.alt='';img.loading='lazy';label.append(img);}
           if(item.color){const swatch=node('span',undefined,'video-background-swatch');swatch.style.backgroundColor=item.color;label.append(swatch);}
           label.append(node('span',item.name||item.id));if(item.language)label.append(node('small',item.language));
           if(kind==='voice'&&item.preview_audio_url){const audio=document.createElement('audio');audio.controls=true;audio.preload='none';audio.src=item.preview_audio_url;label.append(audio);}
           grid.append(label);if(item.id!==automatic)cards.push(label);
          }
          const controls=node('div',undefined,'video-choice-controls');
          const more=button('Mostrar más',()=>{visible+=pageSize;refresh();});
          const less=button('Mostrar menos',()=>{visible=pageSize;refresh();});
          controls.append(more,less);group.append(controls);
          function refresh(){cards.forEach((card,index)=>{card.hidden=index>=visible;});more.hidden=visible>=cards.length;less.hidden=visible<=pageSize;}
          refresh();target.append(group);
         };
         const colorBackgrounds=[['Azul oscuro','#18233D'],['Blanco','#ffffff'],['Negro','#000000'],['Azul','#1d4ed8'],['Violeta','#6d28d9'],['Verde','#047857']].map(([name,color])=>({name,color,id:JSON.stringify({type:'color',value:color})}));
         renderChoices('Fondo','background',colorBackgrounds,'background',panels.background.panel);
         panels.background.panel.append(node('p','Imágenes: todavía no hay fondos configurados para Noticiero, Oficina, Tecnología, Ferretería, Belleza o Estudio.','help'));
         fetch('/api/agentes/'+agentId+'/tareas/'+task.id+'/video-recursos',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(45000)})
          .then(async response=>{const body=await response.json();if(!response.ok||!body.success)throw Error(body.error||'No se pudo cargar el catálogo.');return body;})
          .then(data=>{if(!dialog.open)return;status.textContent=data.errors?.length?'Algunos recursos no están disponibles: '+data.errors.join(', '):(!data.catalog_complete?'Se muestra una selección parcial del catálogo.':'Elegí un avatar, una voz y un fondo.');renderChoices('Avatar','avatar_id',data.avatars,'avatar',panels.avatar.panel);renderChoices('Voz','voice_id',data.voices,'voice',panels.voice.panel);})
          .catch(error=>{if(dialog.open){status.textContent=error.message||'No se pudo cargar el catálogo.';renderChoices('Avatar','avatar_id',[],'avatar',panels.avatar.panel);renderChoices('Voz','voice_id',[],'voice',panels.voice.panel);}});
         add('Límite de créditos DPIA','budget_credits','number');fields.budget_credits.min=0;fields.budget_credits.max=1000000;
         add('Autorizar producción automática dentro del presupuesto','automatic_production','checkbox');
         add('Autorizar el cobro a la tarifa vigente por la duración entregada, hasta el límite de créditos indicado','commercial_approval','checkbox');
         form.append(summary);
        }
        const cancel=button('Cancelar',()=>dialog.close());
        const save=button('Guardar configuración',async()=>{
         const updated={};for(const [key,input] of Object.entries(fields)){
          updated[key]=key==='background'?JSON.parse(input.value):input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value;
         }
         save.disabled=true;feedback.textContent='Guardando…';
         try{
          const result=await fetch(endpoint,{method:'PATCH',credentials:'same-origin',
           headers:{'Content-Type':'application/json','X-DPIA-Action':'manage-task'},
           body:JSON.stringify({expected_revision:data.revision,values:updated}),signal:AbortSignal.timeout(20000)});
          const saved=await result.json();if(!result.ok||!saved.success)throw Error(saved.error||'No se guardó.');
          task.revision=saved.revision;lastTasks=null;dialog.close();
         }catch(error){feedback.textContent=error.message||'No se guardó la configuración.';}
         finally{save.disabled=false;}
        },'primary');
        form.append(cancel,save);
       }catch(error){feedback.textContent=error.message||'No se pudo cargar la configuración.';
        form.append(button('Cerrar',()=>dialog.close()));}
      };
      menuItems.append(editVideo);
     // Acceso directo a las dos configuraciones, visible en la propia tarjeta.
     const videoSettings=node('div',undefined,'agent-video-settings');
     const scriptSettings=button('1. Configuración del guion',()=>openVideoEditor('script'),'agent-video-setting-button');
     const productionSettings=button('2. Configuración del video',()=>openVideoEditor('production'),'agent-video-setting-button');
     videoSettings.append(scriptSettings,productionSettings);
     card.append(videoSettings);
     const runFeedback=node('p',undefined,'agent-feedback');runFeedback.setAttribute('role','status');
     const runVideo=button('Generar video ahora',async()=>{
      if(busy||editing||!current())return;
      if(!window.confirm(tr('Se generará el video con la configuración de esta tarea y se descontarán los puntos correspondientes. ¿Continuar?')))return;
      const requestKey='dpia-video-run:'+owner+':'+agentId+':'+task.id;
      let requestId=sessionStorage.getItem(requestKey);
      if(!requestId){requestId=pauseOperationId();sessionStorage.setItem(requestKey,requestId);}
      runVideo.disabled=true;runFeedback.textContent=tr('Solicitando generación…');
      try{
       const response=await fetch('/api/agentes/'+agentId+'/tareas/'+task.id+'/ejecutar',{
        method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'execute-task'},
        body:JSON.stringify({request_id:requestId}),signal:AbortSignal.timeout(30000)});
       const data=await response.json();
       if(!response.ok||!data.success){if(response.status<500)sessionStorage.removeItem(requestKey);throw Error(data.error||'No se pudo solicitar el video.');}
       sessionStorage.removeItem(requestKey);
       runFeedback.textContent=tr('Video solicitado. Consultá su resultado en el historial.');
      }catch(error){runFeedback.textContent=error.message||tr('No se pudo confirmar la solicitud. Reintentá.');}
      finally{runVideo.disabled=effectiveState!=='active';}
     },'primary');
     runVideo.disabled=effectiveState!=='active';card.append(runVideo,runFeedback);
     }
     menuItems.append(rename,scheduleAction,removeAction);menu.append(menuButton,menuItems);
     titleRow.append(title,menu);
     const meta=node('div',undefined,'agent-task-meta'),kind=node('span',(task.type==='VIDEO_GENERAR'?'Generación de video':TASKS[types[task.type]]||task.type),'agent-task-type'),badge=node('span',effectiveState==='active'?'Activa':'Pausada','agent-task-state');
     badge.classList.add(effectiveState==='active'?'is-active':'is-paused');meta.append(kind,badge);card.prepend(titleRow,meta);
     if(pausedByAgent&&configuredState==='active')card.append(node('p','Se reanudará cuando actives el agente.','agent-notice'));
     const editSchedule=()=>{
      if(editing||busy)return;
      if(task.schedules.length>1){window.alert(tr('Hay más de una programación vinculada.'));return;}
      editing=true;
      const timing=task.schedules[0]||{},dialog=node('dialog',undefined,'auth-dialog agent-schedule-dialog'),form=node('form'),grid=node('div',undefined,'agent-fields'),error=node('p',undefined,'agent-feedback');error.setAttribute('role','alert');
      dialog.setAttribute('aria-label',tr('Editar programación'));dialog.append(node('h2','Editar programación'),raw('p',task.name),form);form.append(grid);
      dialog.addEventListener('cancel',event=>{if(save.disabled)event.preventDefault();});
      dialog.addEventListener('close',()=>{editing=false;dialog.remove();if(current())card.querySelector('.agent-task-highlight[data-edit-schedule]')?.focus();});
      const input=(label,type,value)=>{const wrap=node('label',undefined,'agent-field'),el=document.createElement(type==='select'?'select':'input');wrap.append(node('span',label));if(type!=='select')el.type=type;el.value=value||'';el.setAttribute('aria-label',tr(label));wrap.append(el);grid.append(wrap);return el;};
      const frequency=input('Frecuencia','select','');
      for(const [value,label] of [['ONCE','Una vez'],['DAILY','Diario'],['WEEKLY','Semanal']]){const option=node('option',label);option.value=value;frequency.append(option);}frequency.value=timing.frequency||'DAILY';
      const date=input('Fecha de ejecución','date',timing.execution_date),time=input('Horario','time',timing.time||'09:00'),zone=input('Zona horaria','select','');
      const savedZone=timing.timezone||timeZone();
      const knownZones=['Europe/Rome','America/Mexico_City','UTC'];
      let browserZones=[];
      try{browserZones=Intl.supportedValuesOf?Intl.supportedValuesOf('timeZone'):[];}catch(_){}
      const zones=[...new Set([savedZone,timeZone(),...knownZones,...browserZones])].filter(validZone);
      const names={'Europe/Rome':'Italia · Roma','America/Mexico_City':'México · Guadalajara / Ciudad de México','UTC':'UTC · Hora universal'};
      for(const value of zones){const option=document.createElement('option');option.value=value;option.textContent=names[value]||value.replaceAll('_',' ');zone.append(option);}
      zone.value=savedZone;
      const days=node('fieldset',undefined,'agent-schedule-days'),choices=node('div',undefined,'agent-choices'),checks=[];
      days.append(node('legend','Días de la semana'),choices);form.append(days);
      for(let day=1;day<=7;day++){const label=node('label',undefined,'agent-choice'),check=document.createElement('input');check.type='checkbox';check.onchange=()=>{error.textContent='';};check.value=day;check.checked=(timing.days||[1]).includes(day);label.append(check,raw('span',weekday(day%7)));choices.append(label);checks.push(check);}
      time.required=true;zone.required=true;
      const visibility=()=>{date.parentElement.hidden=frequency.value!=='ONCE';date.required=frequency.value==='ONCE';days.hidden=frequency.value!=='WEEKLY';};frequency.onchange=visibility;visibility();
      const save=node('button','Guardar programación','primary');save.type='submit';
      const cancel=button('Cancelar',()=>dialog.close());
      const actions=node('div',undefined,'agent-actions');actions.append(cancel,save);
      form.append(node('p','Para una fecha concreta, seleccioná Una vez. La hora se interpreta en la zona horaria indicada.','agent-notice'),error,actions);document.body.append(dialog);dialog.showModal();frequency.focus();
      form.onsubmit=async event=>{event.preventDefault();if(save.disabled)return;error.textContent='';if(frequency.value==='WEEKLY'&&!checks.some(check=>check.checked)){error.textContent=tr('Seleccioná al menos un día.');checks[0].focus();return;}save.disabled=true;cancel.disabled=true;
       const command={enabled:timing.enabled??configuredState==='active',expected_revision:timing.revision||0,frequency:frequency.value,
        weekdays:frequency.value==='DAILY'?[1,2,3,4,5,6,7]:frequency.value==='WEEKLY'?checks.filter(check=>check.checked).map(check=>Number(check.value)):[],
        execution_time:time.value,delivery_time:timing.delivery_time||time.value,timezone:zone.value.trim(),dst_policy:'REJECT_AMBIGUOUS_OR_NONEXISTENT'};
       if(frequency.value==='ONCE')command.execution_date=date.value;
       try{const response=await fetch('/api/agentes/'+agentId+'/tareas/'+task.id+'/programar',{method:'PATCH',credentials:'same-origin',headers:{'Content-Type':'application/json','X-DPIA-Action':'manage-task'},body:JSON.stringify(command),signal:AbortSignal.timeout(20000)});
        const data=await response.json();if(!current())return;
        if(!response.ok||data.success!==true)throw Error(data.error||tr('No se guardó la programación. Reintentá.'));
        editing=false;dialog.close();lastTasks=null;await load();
       }catch(e){if(current())error.textContent=e.message;}finally{save.disabled=false;cancel.disabled=false;}
      };
     };
     const schedules=task.schedules||[];
     const summary=node('div',undefined,'agent-task-schedule-summary');
     const daysShort=['D','L','M','X','J','V','S'];
     const displayDate=(value,zone)=>{if(!value)return null;const parsed=new Date(value.endsWith('Z')||/[+-]\d\d:\d\d$/.test(value)?value:value+'Z');return Number.isNaN(parsed.getTime())?null:new Intl.DateTimeFormat(window.DPIAI18N?.language||'es',{dateStyle:'medium',timeStyle:'short',timeZone:validZone(zone)?zone:'UTC'}).format(parsed);};
     for(const timing of schedules){
      const freq=tr(frequencies[timing.frequency]||timing.frequency||'Sin programación');
      const timingLine=[freq,timing.time,timing.timezone].filter(Boolean).join(' · ');
      summary.append(node('p',timingLine,'agent-task-schedule-line'));
      if(timing.frequency==='WEEKLY'||timing.frequency==='DAILY'||timing.frequency==='DIARIA'){
       const chips=node('div',undefined,'agent-task-day-chips');
       const selectedDays=timing.frequency==='WEEKLY'?(timing.days||[]):[1,2,3,4,5,6,7];
       for(let day=1;day<=7;day++){
        const chip=node('span',daysShort[day%7]);chip.title=weekday(day%7);
        if(selectedDays.includes(day))chip.classList.add('selected');chips.append(chip);
       }
       summary.append(chips);
      }
     }
     if(!schedules.length)summary.append(node('p','Sin programación'));
     const info=node('div',undefined,'agent-task-highlights');
     const nextSchedule=!pausedByAgent&&configuredState==='active'?schedules.filter(t=>t.next_run_at).sort((a,b)=>Date.parse(a.next_run_at)-Date.parse(b.next_run_at))[0]:null;
     const nextTimestamp=nextSchedule?.next_run_at;
     const zone=validZone(nextSchedule?.timezone)?nextSchedule.timezone:validZone(schedules[0]?.timezone)?schedules[0].timezone:'UTC';
     const next=displayDate(nextTimestamp,zone);
     const last=displayDate(task.last_run_at,zone);
     const nextBox=node('div',undefined,'agent-task-highlight'),lastBox=node('div',undefined,'agent-task-highlight');
     nextBox.append(node('span','Próxima ejecución'),node('strong',next||(pausedByAgent||configuredState==='paused'?'En pausa':'Aún no programada')));
     if(nextTimestamp)nextBox.append(node('small',zone));
     else if(pausedByAgent||configuredState==='paused')nextBox.append(node('small','Activala para programarla'));
     lastBox.append(node('span','Última ejecución'),node('strong',last||'Aún no se ejecutó'));
     if(last)lastBox.append(node('small',zone));
     lastBox.setAttribute('role','button');lastBox.tabIndex=0;lastBox.setAttribute('aria-label',tr('Editar programación de la tarea'));lastBox.dataset.editSchedule='';lastBox.style.cursor='pointer';
     lastBox.onclick=()=>editSchedule();lastBox.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();editSchedule();}};
     info.append(nextBox,lastBox);
     const runs=task.execution_history||[];
     if(runs.length){
      const states={SCHEDULED:'Programada',QUEUED:'En espera',RUNNING:'En ejecución',REVIEWING:'Revisión automática',APPROVED:'Revisada',READY_FOR_DELIVERY:'Pendiente de entrega',DELIVERED:'Entregada',FAILED:'Fallida',CANCELLED:'Cancelada',CORRECTION_REQUIRED:'En corrección'};
      const reasons={TASK_ATTEMPT_BUDGET_EXCEEDED:'Se alcanzó el límite de intentos antes de completar todos los pasos.',TASK_ATTEMPTS_EXHAUSTED:'Se agotaron los reintentos.',HANDLER_FAILED:'Falló un paso de ejecución. El registro anterior no conserva la causa exacta.',analysis_input_limit:'Los datos recibidos superaron el tamaño permitido para el análisis.',provider_timeout:'El proveedor no respondió a tiempo.',provider_deadline_insufficient:'No quedó tiempo suficiente para llamar al proveedor.',output_token_budget_exceeded:'No quedó presupuesto de salida suficiente para el análisis.'};
      lastBox.append(node('small',states[runs[0].state]||runs[0].state));
      const history=node('details',undefined,'agent-task-run-history');history.append(node('summary','Ver últimas ejecuciones'));
      for(const run of runs){const entry=node('article',undefined,'agent-task-run');entry.append(raw('strong',(displayDate(run.started_at||run.created_at,zone)||tr('Sin fecha'))+' · '+zone+' · '+tr(states[run.state]||run.state)));
       if(run.state==='DELIVERED'){
        const status=node('p',undefined,'agent-feedback');status.setAttribute('role','status');
        const view=button(task.type==='VIDEO_GENERAR'?'Ver video':'Ver resultado',async()=>{
         if(!window.DPIAOpenAgentResult){status.textContent=tr('No se pudo abrir el resultado.');return;}
         view.disabled=true;status.textContent=tr('Cargando resultado…');
         try{await window.DPIAOpenAgentResult(run.id,undefined,message=>{status.textContent=message;});if(status.textContent===tr('Cargando resultado…'))status.textContent='';}
         finally{view.disabled=false;}
        });entry.append(view,status);
       }
       if(run.state==='FAILED'){entry.append(node('p','La ejecución falló y no se entregó una respuesta final.','agent-task-run-error'));if((run.steps||[]).some(step=>step.state==='COMPLETED'))entry.append(node('p','Hubo pasos completados antes del fallo.'));}
       if(run.reason_code)entry.append(node('p',reasons[run.reason_code]||'No se pudo completar la ejecución.'));
       const steps=node('ul');
       for(const step of run.steps||[]){const label=step.tool==='openai.analysis'?'Análisis con OpenAI':step.tool.startsWith('mcp.')?'Búsqueda de información':step.tool==='dpia.amazon.search'?'Búsqueda de productos':'Paso de herramienta';
        const state=step.state==='COMPLETED'?'Completado':step.state==='FAILED'?'Fallido':step.state==='RUNNING'?'En ejecución':'No completado';const row=node('li');row.append(raw('strong',tr(label)+' · '+tr(state)));
        if(step.reason_code){row.append(node('p',reasons[step.reason_code]||'El paso no se completó.'));if(!step.submitted)row.append(node('p','No se confirmó el envío de esta solicitud al proveedor.'));}steps.append(row);
       }entry.append(steps);
       const technical=node('details');technical.append(node('summary','Detalle técnico'));technical.append(raw('p','ID: '+run.id));if(run.reason_code)technical.append(raw('p','Código: '+run.reason_code));for(const step of run.steps||[])if(step.reason_code)technical.append(raw('p',step.tool+': '+step.reason_code));entry.append(technical);history.append(entry);
      }info.append(history);
     }

     if(task.points_consumed!==null)info.append(node('p','Puntos consumidos: '+String(task.points_consumed),'agent-task-points'));
     const actions=node('div',undefined,'agent-task-controls');
     const toggle=button('',()=>load(task.id,configuredState==='active'?'pausar':'activar'),'agent-task-toggle');
     toggle.append(node('span',undefined,'agent-task-switch-track'),node('span',effectiveState==='active'?'Activa':'Pausada','agent-task-switch-label'));
     toggle.setAttribute('role','switch');toggle.setAttribute('aria-checked',effectiveState==='active'?'true':'false');
     toggle.disabled=Boolean(pausedByAgent);
     if(toggle.disabled)toggle.title='Primero activá el agente';
     actions.append(toggle);
     taskCards.set(String(task.id),card);
     card.append(summary,info,actions);(effectiveState==='active'?activeGroup:pausedGroup).append(card);
    }
    // Reorder only the DOM: task states, actions and scheduling stay independent.
    const families=new Map();
    for(const child of tasks){
     if(child.type!=='VIDEO_GENERAR')continue;
     const parentId=child.video_configuration?.parent_task_id||child.parent_task_id;
     const parent=tasks.find(t=>String(t.id)===String(parentId)&&t.type!=='VIDEO_GENERAR');
     if(!parent)continue; // Keep orphaned/filtered tasks visible as ordinary cards.
     const parentCard=taskCards.get(String(parent.id)),childCard=taskCards.get(String(child.id));
     let family=families.get(String(parent.id));
     if(!family){family=node('div',undefined,'agent-task-family');parentCard.before(family);family.append(parentCard);families.set(String(parent.id),family);}
     childCard.classList.add('agent-task-child');
     childCard.prepend(raw('small','↳ Video de: '+parent.name,'agent-task-parent-label'));
     family.append(childCard);
    }
   }catch(e){if(current()&&!silent){const message=node('p',e.message||'No se confirmó el cambio de tareas. Reintentá.');message.setAttribute('role','alert');body.append(message,button('Reintentar',()=>load()));}}
   finally{busy=false;status.remove();for(const [el,value] of disabled)if(el.isConnected)el.disabled=value;body.removeAttribute('aria-busy');}
  }
  refreshTaskList=()=>{if(current())load(null,null,true);};
  // Read once mounted; detached responses are discarded on account or dashboard changes.
  setTimeout(()=>{if(current())load();},0);
  return details;
 }
 // Future service may reuse these visual state definitions. No state can activate a task here.
 window.DPIAAgent={open,fromQuery,presentationFor:state=>({label:tr(STATES[state]||STATES.error),canEdit:state!=='running',showPause:['active','running'].includes(state),showResume:state==='paused',executionControlsEnabled:false})};
 // The initial show() may have preceded registration of DPIAAgent.
 if(!document.getElementById('agentPage').hidden)open();
 if(typeof syncQueryConversation==='function')syncQueryConversation();
})();
