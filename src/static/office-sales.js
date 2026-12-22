// Cada vendedor tiene su propio room_key. Las ventas sin box solo afectan al total.
window.createOfficeSales = function({isDemo, visit, canWalk, publication}) {
  // Cada negocio tiene sus propios boxes; sin negocio elegido se usa la oficina del usuario.
  const scope = () => publication() ? {publicacion_id:publication()} : {};
  const $ = id => document.getElementById(id);
  const dialog = $('salesDialog');
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const number = n => new Intl.NumberFormat('es-AR').format(n);
  const text = (tag,value) => {
    const node = document.createElement(tag);
    node.textContent = value;
    return node;
  };
  let report, selected = '', room = null, version = 0, timer, example;
  const labels = {venta:'Venta', cobro:'Cobro', pedido:'Pedido', atencion:'Atención',
    derivacion:'Derivación', calificacion:'Calificación', alerta:'Alerta', auditoria:'Auditoría'};
  const weekdays=['Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo'];
  const clocks=new Map();
  function availability(schedule, now=new Date()){
    if(!schedule)return {status:'Sin horario',detail:'Definir horario',active:false};
    const {zone,days}=schedule;
    if(!clocks.has(zone))clocks.set(zone,new Intl.DateTimeFormat('en-GB',{
      timeZone:zone,weekday:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'
    }));
    const parts=Object.fromEntries(clocks.get(zone).formatToParts(now).map(p=>[p.type,p.value]));
    const i=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].indexOf(parts.weekday);
    const time=parts.hour+':'+parts.minute;
    const prev=days[(i+6)%7], today=days[i];
    const carry=prev && prev[0]>prev[1] && time<prev[1];
    const active=!!(carry || (today && time>=today[0] && (today[0]>today[1] || time<today[1])));
    const detail=carry?'Hasta '+prev[1]:weekdays[i].slice(0,3)+' · '+(today?today.join('–'):'Cerrado');
    return {active,status:active?'En horario':'Fuera de horario',detail};
  }
  function preview(key) {
    if (!example) {
      const now = new Date();
      const names = [['Local Centro','Lucía Pérez'],['Tienda online','Martín Ruiz'],
        ['Local Norte','Carla Díaz'],['WhatsApp','Julián Vega']];
      const events = [];
      const boxes = names.map(([point,seller],i) => {
        const sales = [4,3,2,1][i], key = 'demo_'+i, price = 1800+i*450;
        for(let n=0;n<=sales;n++) events.push({id:events.length+1,key,
          kind:n?'venta':'atencion',summary:n?'Venta confirmada':'Consulta de disponibilidad',
          at:new Date(Math.max(new Date(now).setHours(0,0,0,0),now-(i+1+n*5)*60000)).toISOString(),
          amount:n?price:null});
        const schedule={zone,days:weekdays.map((_,d)=>d<5?[i%2?'14:00':'09:00',i%2?'22:00':'17:00']:null)};
        return {key,point,seller,schedule,sales,actions:sales+1,amount:sales*price,priced:sales};
      });
      const totals = {sales:10,priced:10,amount:boxes.reduce((sum,b)=>sum+b.amount,0),unassigned:0};
      example = {boxes,totals,events:events.sort((a,b)=>b.at.localeCompare(a.at)),zone,
        day:now.toLocaleDateString('sv-SE')};
    }
    return {...example,events:example.events.filter(e=>key?e.key===key:e.kind==='venta')};
  }
  async function fetchReport(key,before) {
    if(isDemo())return preview(key);
    const query=new URLSearchParams({tz:zone,box:key,...scope()});
    if(before)query.set('before',before);
    const response=await fetch('/api/oficina/ventas?'+query,{cache:'no-store',signal:AbortSignal.timeout(10000)});
    if(!response.ok)throw Object.assign(new Error('Ventas'),{status:response.status});
    return response.json();
  }
  const lookup = key => report?.boxes.find(b=>b.key===key);
  const amount = obj => obj.sales && !obj.priced ? 'Sin importe' : number(obj.amount);
  function paintBadge(){
    const badge=$('salesBadge');
    badge.hidden=!room;
    const box=lookup(room?.key);
    const data=box||report?.totals;
    badge.textContent=data ? (isDemo()?'Demo · ':'')+(box?box.seller+' · '+availability(box.schedule).status:'Hoy')+' · '+data.sales+' ventas · '+amount(data)+' ↗' : 'Resumen de ventas ↗';
  }
  function render(){
    const box=lookup(selected), summary=box||report.totals;
    $('salesHeading').textContent=box?box.seller:'Ventas de hoy';
    $('salesDay').textContent=(isDemo()?'DEMOSTRACIÓN · ':'')+report.day+' · '+report.zone;
    $('salesDirectory').hidden=!!box;
    $('salesAll').hidden=!box;
    $('salesVisit').hidden=!report.boxes.length||!canWalk();
    $('salesVisit').textContent=box?'Entrar al box →':'Recorrer boxes →';
    $('salesCreate').hidden=isDemo();
    $('salesActivity').textContent=box?'Auditoría · '+box.point:'Ventas registradas';
    const stats=[[summary.sales,'Ventas cerradas'],[amount(summary),'Importe registrado'],
      box?[summary.actions,'Acciones']:[summary.unassigned,'Sin vendedor']];
    $('salesStats').replaceChildren(...stats.map(([value,label])=>{
      const tile=document.createElement('div');
      tile.append(text('strong',value),text('small',label));return tile;
    }));
    $('salesStatus').textContent=[
      box&&!isDemo()?'Clave de eventos (room_key): '+box.key:'',
      summary.sales>summary.priced?(summary.sales-summary.priced)+' ventas sin importe.':'',
      isDemo()?'Datos de ejemplo.':''
    ].filter(Boolean).join(' ');
    $('salesRoster').replaceChildren(...report.boxes.map(b=>{
      const btn=document.createElement('button');
      btn.append(text('strong',b.seller),text('span',b.point+' · '+availability(b.schedule).status),text('b',b.sales+' ventas · '+amount(b)+' ›'));
      btn.onclick=()=>open(b.key);
      return btn;
    }));
    if(!report.boxes.length)$('salesRoster').append(text('p','Agregá un punto y su vendedor para crear el primer box.'));
    $('salesEvents').replaceChildren(...report.events.map(e=>{
      const li=document.createElement('li');
      const time=new Date(e.at).toLocaleTimeString('es-AR',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
      li.append(text('time',time),text('strong',(labels[e.kind]||e.kind)+' · #'+e.id),
        text('span',e.summary),text('b',e.amount==null?'':number(e.amount)));
      if(!box)li.append(text('small',lookup(e.key)?.seller||'Sin vendedor asignado'));
      return li;
    }));
    if(!report.events.length)$('salesEvents').append(text('li','Sin actividad registrada hoy.'));
    $('salesMore').hidden=!report.next_before;
  }
  async function load(key='',before=null) {
    const request=++version;
    try {
      const data=await fetchReport(key,before);
      if(request!==version)return false;
      if(before&&report.day===data.day)data.events=[...report.events,...data.events];
      report=data;
      paintBadge();
      if(dialog.open)render();
      return true;
    } catch(error) {
      if(request!==version)return false;
      $('salesStatus').textContent=error.status===404 && !key
        ? 'El servidor no tiene disponible la ruta de Ventas. Si estás en local, reiniciá Flask y reintentá.'
        : error.status===401 ? 'Iniciá sesión para consultar Ventas.' : 'No se pudo cargar Ventas. Volvé a intentarlo.';
      $('salesRetry').hidden=false;
      $('salesBadge').textContent='Ventas · Reintentar';
      return false;
    }
  }
  async function open(key='',enterBoxes=false){
    selected=key;
    for(const id of ['salesRetry','salesDirectory','salesAll','salesVisit','salesMore']) $(id).hidden=true;
    if(!dialog.open)dialog.showModal();
    $('salesHeading').textContent=enterBoxes?'Boxes de vendedores':'Ventas';
    $('salesRetry').onclick=()=>open(key,enterBoxes);
    $('salesStatus').textContent='Cargando…';
    $('salesDay').textContent='';
    $('salesDirectory').hidden=$('salesVisit').hidden=$('salesMore').hidden=true;
    $('salesStats').replaceChildren();$('salesEvents').replaceChildren();
    $('salesActivity').textContent='';
    dialog.querySelector('.sales-content').scrollTop=0;
    if(!await load(key) || !enterBoxes || !dialog.open || !report.boxes.length)return;
    dialog.close();
    visit(report.boxes.map((b,i)=>({...b,name:b.seller,role:'sales-box',index:i,
      color:['#5c30e9','#148571','#cb6244','#32769e'][i%4]})),key);
  }
  const boxes=(key='')=>open(key,true);
  $('salesCreate').onsubmit=async e=>{
    e.preventDefault();
    if(isDemo())return;
    const form=e.target, button=form.querySelector('button');
    button.disabled=true;
    try {
      const response=await fetch('/api/oficina/ventas',{method:'POST',
        headers:{'Content-Type':'application/json','X-DPIA-Action':'create-sales-box'},
        body:JSON.stringify({...Object.fromEntries(new FormData(form)),...scope()})});
      const data=await response.json();
      if(!response.ok)throw Error(data.error);
      form.reset();await open(data.box.key);
    } catch(err){$('salesStatus').textContent=err.message||'No se pudo crear el box.';}
    finally{button.disabled=false;}
  };
  $('salesMore').onclick=()=>load(selected,report.next_before);
  $('salesAll').onclick=()=>open();
  $('salesVisit').onclick=()=>boxes(selected);
  $('salesOverview').onclick=()=>open();
  $('salesBadge').onclick=()=>open(room?.role==='sales-box'?room.key:'');
  function paint(target,c,w,h){
    if (!room || target.key!==room.key || !report) return false;
    const data=lookup(room.key)||report.totals;
    c.fillStyle='#19243a'; c.fillRect(0,0,w,h);
    c.fillStyle='#d5def2';c.font='bold 24px Arial';
    c.fillText((isDemo()?'DEMO · ':'')+(data.point||'VENTAS DE HOY'),28,42,w-56);
    c.fillStyle='#79edbd';c.font='bold 68px Arial';c.fillText(String(data.sales),26,125);
    c.font='bold 22px Arial';c.fillText('VENTAS',28,165);
    c.fillStyle='#ffffff';c.font='bold 43px Arial';c.fillText(amount(data),220,120,w-240);
    c.font='20px Arial';c.fillText('IMPORTE',220,165);
    c.fillStyle='#a8b7d4';c.fillText(data.seller||report.day,28,215,w-56);
    return true;
  }
  const editor=$('sellerEdit'), input=$('sellerName');
  $('sellerCancel').onclick=()=>editor.close();
  const zoneSelect=$('sellerZone');
  const zones=Intl.supportedValuesOf?.('timeZone')||[];
  const shifts=weekdays.map(day=>{
    const row=document.createElement('div'), label=document.createElement('label');
    const check=document.createElement('input');
    check.type='checkbox';
    label.append(check,day);
    row.append(label);
    const times=['Apertura','Cierre'].map(title=>{
      const field=document.createElement('input');
      field.type='time';field.required=true;field.setAttribute('aria-label',title+' · '+day);
      row.append(field);return field;
    });
    check.onchange=()=>times.forEach(t=>t.disabled=!check.checked);
    $('sellerDays').append(row);
    return {check,times};
  });
  function rename(target){
    const demo=isDemo();
    input.value=target.seller;
    const local=target.schedule?.zone||zone;
    zoneSelect.replaceChildren(...Array.from(new Set([local,zone,'UTC',...zones]),z=>new Option(z.replaceAll('_',' '),z)));
    shifts.forEach(({check,times},i)=>{
      const shift=target.schedule?.days[i];
      check.checked=!!shift;
      check.onchange();
      times[0].value=shift?.[0]||'09:00';
      times[1].value=shift?.[1]||'18:00';
    });
    const hours=availability(target.schedule);
    $('sellerPoint').textContent=target.point+' · '+hours.status+(target.schedule?' · '+hours.detail:'')+(demo?' · Demo. El cambio dura hasta recargar la página.':'');
    $('sellerError').textContent='';
    editor.showModal();
    input.select();
    editor.querySelector('form').onsubmit=async e=>{
      e.preventDefault();
      let seller=input.value.trim().replace(/\s+/g,' ');
      if(!seller){$('sellerError').textContent='Ingresá un nombre.';return;}
      const days=shifts.map(({check,times})=>check.checked?times.map(t=>t.value):null);
      if(days.some(d=>d && d[0]===d[1])){
        $('sellerError').textContent='La apertura y el cierre deben ser diferentes.';return;
      }
      const schedule=days.some(Boolean)?{zone:zoneSelect.value,days}:null;
      const save=e.target.querySelector('[type=submit]');
      save.disabled=$('sellerCancel').disabled=true;
      editor.oncancel=event=>event.preventDefault();
      try {
        if(demo){
          Object.assign(example.boxes.find(b=>b.key===target.key),{seller,schedule});
        }else{
          const response=await fetch('/api/oficina/ventas',{method:'PATCH',
            headers:{'Content-Type':'application/json','X-DPIA-Action':'rename-sales-box'},
            body:JSON.stringify({key:target.key,seller,schedule,...scope()}),signal:AbortSignal.timeout(10000)});
          if(!response.ok){
            $('sellerError').textContent=(await response.json()).error||'No se pudo guardar el nombre.';
            return;
          }
          seller=(await response.json()).box.seller;
        }
        version++;
        Object.assign(target,{name:seller,seller,schedule});
        const row=lookup(target.key);
        if(row)Object.assign(row,{seller,schedule});
        paintBadge();
        editor.close();
      }catch{
        $('sellerError').textContent='No se pudo guardar. Volvé a intentarlo.';
      }finally{
        save.disabled=$('sellerCancel').disabled=false;
        editor.oncancel=null;
      }
    };
  }
  return {open,boxes,paint,rename,availability,show(next){
    room=next;
    clearInterval(timer);version++;
    report=null;paintBadge();
    if(room){
      const update=()=>{if(!dialog.open&&!document.hidden)load(room.role==='sales-box'?room.key:'');};
      update();timer=setInterval(update,30000);
    }
  }};
};
