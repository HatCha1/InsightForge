// Project-scoped report workspace. Definitions persist on the server, drafts stay in this view.
function createProduct(api) {
  const $ = id => document.getElementById(id);
  const labels = {comparison:'Compare',funnel:'Funnels',retention:'Retention',journeys:'Journeys',
    sources:'Sources',forecast:'Forecast',anomalies:'Anomalies',report:'Reports',alert:'Alerts'};
  const metrics = {page_views:'Page views', unique_visitors:'Visitors',sessions:'Sessions',
    converted:'Converted sessions', conversion_rate:'Conversion rate (%)',avg_session_seconds:'Mean duration (s)'};
  const sections = Object.keys(labels).slice(0,7);
  const editor = $('product-editor'), output = $('product-output'), status = $('product-status');
  const exportButton = $('product-export');
  const rangeKeys = ['start','end','baseline_start','baseline_end'];
  const iso = stamp => new Date(stamp).toISOString().slice(0,10);
  const day = 86400000;
  let project=null, tab='comparison', definitions=[], selected={}, generation=0, runId=0, alertId=0;
  let snapshot=null, reportOptions=null, funnelDirty=false;
  const num = n => typeof n==='number' ? n.toLocaleString(undefined,{maximumFractionDigits:2}) : n ?? '—';

  function node(tag,text,cls) {
    const e=document.createElement(tag);
    if (text!=null) e.textContent=text;
    if (cls) e.className=cls;
    return e;
  }
  function button(label,action,cls='button button-quiet') {
    const b=node('button',label,cls);
    b.type='button';
    b.onclick=action;
    return b;
  }
  function input(value,type='text') {
    const field=node('input');
    field.type=type;
    field.value=value;
    if (type==='text') field.maxLength=80;
    return field;
  }
  function dropdown(options,value) {
    const e=node('select');
    for (const [id,label] of Object.entries(options)) e.add(new Option(label,id));
    if (value!=null) e.value=String(value);
    return e;
  }
  function field(label,control) {
    const e=node('label',label);
    e.append(control);
    return e;
  }
  function message(text,error=false) {
    status.hidden=!text;
    status.className='state-panel '+(error?'error':'');
    status.textContent=text;
  }
  function clear() {
    ++runId;
    output.replaceChildren();
    snapshot=null;
    exportButton.disabled=true;
    message('');
  }
  function dates() {
    return Object.fromEntries(rangeKeys.map(k=>[k,$('range-'+k).value]));
  }
  function setDates(cfg) {
    for (const k of rangeKeys) $('range-'+k).value=cfg[k];
  }
  function previous() {
    const {start,end}=dates();
    if (!start || !end || start>end) return;
    $('range-baseline_end').value=iso(Date.parse(start)-day);
    $('range-baseline_start').value=iso(2*Date.parse(start)-Date.parse(end)-day);
  }
  function defaultDates() {
    const now=Date.now();
    setDates({start:iso(now-30*day),end:iso(now-day),baseline_start:iso(now-60*day),baseline_end:iso(now-31*day)});
  }
  function reset(p) {
    generation++;
    alertId++;
    project=p;
    definitions=[];
    selected={};
    tab='comparison';
    clear();
    editor.replaceChildren();
    $('alert-banner').hidden=$('alert-badge').hidden=true;
    $('product-workspace').hidden=!p;
    $('product-project').textContent=p ? p.name+' · '+p.domain : 'Create a project to analyze recorded events.';
    defaultDates();
  }
  const base=()=>'/api/projects/'+project.id+'/';
  const saved=kind=>definitions.filter(d=>d.kind===kind);
  const current=kind=>definitions.find(d=>d.kind===kind && d.id===selected[kind]);
  const choices=kind=>Object.fromEntries(saved(kind).map(d=>[d.id,d.name]));

  async function open() {
    if (!project) return;
    const id=++generation;
    clear();
    editor.replaceChildren();
    message('Opening project…');
    try {
      const data=await api(base()+'definitions');
      if (id!==generation) return;
      definitions=data;
      for (const kind of ['report','funnel']) {
        if (!current(kind) && selected[kind]!==0) selected[kind]=saved(kind)[0]?.id || 0;
      }
      show(tab);
    } catch (e) { if(id===generation) message(e.message,true); }
  }
  async function change(kind,name,config,existing,remove=false) {
    const id=generation;
    const suffix=existing?'/'+existing.id:'';
    try {
      const response=await api(base()+'definitions'+suffix,{
        method:remove?'DELETE':existing?'PUT':'POST',
        body:remove?undefined:JSON.stringify({kind,name,config})
      });
      if (id!==generation) return;
      selected[kind]=remove?undefined:response.id;
      if (kind==='alert') selected.alert=0;
      open();
    } catch(e) { if(id===generation) message(e.message,true); }
  }
  function removeButton(entry) {
    return button('Delete',()=>{
      if (confirm('Delete “'+entry.name+'” from this project?')) change(entry.kind,null,null,entry,true);
    },'text-button product-delete');
  }
  function selector(kind,box) {
    const list=dropdown({0:'New '+kind,...choices(kind)},selected[kind] || 0);
    list.onchange=()=>{selected[kind]=Number(list.value);show(kind);};
    box.append(field('Saved '+kind,list));
    return current(kind);
  }
  function show(key) {
    tab=key;
    funnelDirty=false;
    generation++;
    clear();
    editor.replaceChildren();
    reportOptions=null;
    for (const b of $('product-tabs').children) b.setAttribute('aria-pressed',String(b.dataset.key===key));
    const compare=['comparison','sources','report'].includes(key);
    $('product-range').hidden=key==='alert';
    $('baseline-fields').hidden=$('baseline-fields').disabled=!compare;
    $('range-previous').hidden=!compare;
    exportButton.hidden=key==='alert';
    if (key==='alert') {
      alertEditor();
      checkAlerts();
      return;
    }
    if (key==='funnel') funnelEditor();
    if (key==='report') reportEditor();
    if (key==='forecast') {
      const h=dropdown({7:'7 days',14:'14 days'},7);
      h.onchange=()=>run();
      const bar=node('div',null,'product-inline');
      bar.append(field('Forecast horizon',h));
      editor.append(bar);
      reportOptions=()=>({sections:['forecast'],horizon:Number(h.value)});
    }
    if (key==='funnel' && !current('funnel')) {
      message('Choose an ordered set of steps and save it to see conversion and drop-off.');
    } else if (key!=='report' || current('report')) run();
  }
  function draftFunnel() {
    funnelDirty=true;
    clear();
    message('Save the funnel to calculate the edited steps.');
  }
  function funnelEditor() {
    const box=node('div',null,'panel builder');
    const top=node('div',null,'builder-row');
    const entry=selector('funnel',top);
    const name=input(entry?.name || '');
    name.placeholder='e.g. Product to purchase';
    top.append(field('Funnel name',name));
    const steps=node('div',null,'steps');
    const types={page_view:'Page view',custom:'Custom event',conversion:'Conversion'};
    function renumber(){
      Array.from(steps.children).forEach((row,i)=>row.firstChild.textContent=String(i+1));
    }
    function addStep(step={type:'custom',value:''}) {
      if (steps.children.length>=8) return;
      const row=node('div',null,'step-row');
      const type=dropdown(types,step.type);
      const value=input(step.value);
      type.setAttribute('aria-label','Action type');
      value.setAttribute('aria-label','Path or event name');
      function update() {
        value.maxLength=type.value==='page_view'?1024:100;
        value.placeholder=type.value==='page_view'?'/path or any page':'Event name or any';
      }
      update();
      type.onchange=()=>{ value.value='';update(); };
      row.append(node('b'),type,value,button('Remove',()=>{row.remove();renumber();draftFunnel();},'text-button'));
      steps.append(row);
      renumber();
    }
    (entry?.config.steps || [{type:'page_view',value:''},{type:'conversion',value:''}]).forEach(addStep);
    const tools=node('div',null,'builder-row');
    tools.append(button('+ Add step',()=>{addStep();draftFunnel();}),button(entry?'Update funnel':'Save funnel',()=>{
      const config={steps:Array.from(steps.children,row=>({
        type:row.querySelector('select').value,value:row.querySelector('input').value.trim()
      }))};
      change('funnel',name.value,config,entry);
    },'button button-primary'));
    if(entry) tools.append(removeButton(entry));
    box.append(top,node('p','Match exact paths or event names. Leave a value blank for any action of that type.','product-note'),steps,tools);
    editor.append(box);
  }
  function checks(title,items,defaults) {
    const group=node('fieldset',null,'product-checks');
    group.append(node('legend',title));
    for (const [key,label] of Object.entries(items)) {
      const control=input(key,'checkbox');
      control.checked=defaults.includes(key);
      const wrapper=node('label');
      wrapper.append(control,document.createTextNode(label));
      group.append(wrapper);
    }
    return group;
  }
  const checked=group=>Array.from(group.querySelectorAll(':checked'),el=>el.value);
  function reportEditor() {
    const box=node('div',null,'panel builder');
    const top=node('div',null,'builder-row');
    const entry=selector('report',top);
    const cfg=entry?.config;
    if(cfg) setDates(cfg);
    const name=input(entry?.name || '');
    name.placeholder='e.g. Weekly acquisition';
    const funnels=dropdown(choices('funnel'),cfg?.funnel_id);
    if (!funnels.options.length) funnels.add(new Option('Create a funnel first',''));
    const horizon=dropdown(Object.fromEntries(Array.from({length:14},(_,i)=>[i+1,(i+1)+(i?' days':' day')])),cfg?.horizon||7);
    const limit=input(cfg?.limit||10,'number');
    limit.min=1;limit.max=50;
    top.append(field('Report name',name),field('Funnel',funnels),field('Horizon',horizon),field('Top rows',limit));
    const parts=checks('Report sections',Object.fromEntries(sections.map(k=>[k,labels[k]])),cfg?.sections||['comparison','sources']);
    const fields=checks('Comparison metrics',metrics,cfg?.metrics||Object.keys(metrics));
    reportOptions=()=>{
      const chosen=checked(parts);
      if (!chosen.length) throw Error('Choose a report section.');
      if (chosen.includes('funnel') && !funnels.value) throw Error('Create a funnel under Funnels first.');
      return {sections:chosen,metrics:chosen.includes('comparison')?checked(fields):Object.keys(metrics),
        horizon:Number(horizon.value),limit:Number(limit.value),
        ...(chosen.includes('funnel')?{funnel_id:Number(funnels.value)}:{})};
    };
    const tools=node('div',null,'builder-row');
    tools.append(button('Generate report',()=>run(),'button button-primary'),
      button(entry?'Update report':'Save report',()=>{
        try { change('report',name.value,{...dates(),...reportOptions()},entry); }
        catch(e){ message(e.message,true); }
      }));
    if (entry) tools.append(removeButton(entry));
    box.append(top,parts,fields,tools);
    editor.append(box);
  }
  function alertEditor() {
    const entry=current('alert'),cfg=entry?.config;
    const box=node('div',null,'panel builder');
    const top=node('div',null,'builder-row');
    const name=input(entry?.name||'');
    name.placeholder='e.g. Slow week';
    const metric=dropdown(metrics,cfg?.metric);
    const op=dropdown({below:'Below',above:'Above'},cfg?.op);
    const threshold=input(cfg?.threshold??100,'number');
    threshold.min=0;threshold.step='any';
    const days=input(cfg?.days||7,'number');
    days.min=1;days.max=90;
    top.append(field('Alert name',name),field('Metric',metric),field('Condition',op),
      field('Threshold',threshold),field('Days',days));
    const actions=node('div',null,'builder-row');
    actions.append(button(entry?'Save changes':'Create alert',()=>{
      if (!threshold.value || !days.value) return message('Enter a threshold and number of days.',true);
      change('alert',name.value,{metric:metric.value,op:op.value,threshold:Number(threshold.value),
        days:Number(days.value),enabled:cfg?.enabled??true},entry);
    },'button button-primary'));
    if(entry)actions.append(button('Cancel',()=>{selected.alert=0;show('alert');}));
    box.append(top,node('p','In-app alerts use the last 1–90 complete UTC days. Checked on refresh and every minute while this workspace is visible.','product-note'),actions);
    editor.append(box);
  }
  async function checkAlerts() {
    if (!project) return;
    const id=++alertId;
    try {
      const rules=await api(base()+'alerts');
      if (id!==alertId) return;
      const fired=rules.filter(r=>r.status==='triggered');
      const banner=$('alert-banner'), badge=$('alert-badge');
      badge.hidden=banner.hidden=!fired.length;
      badge.textContent=String(fired.length);
      banner.textContent=fired.length+' active metric alert'+(fired.length===1?'':'s')+' · '+fired.map(r=>r.name).join(', ')+' →';
      if(tab!=='alert')return;
      output.replaceChildren();
      if(!rules.length)output.append(node('p','No rules yet. Add a metric threshold above.','state-panel'));
      for (const rule of rules) {
        const cfg=rule.config;
        const box=node('article',null,'panel rule');
        const about=node('div');
        about.append(node('h3',rule.name),node('p',metrics[cfg.metric]+' '+cfg.op+' '+num(cfg.threshold)+' · '+rule.start+' – '+rule.end,'product-note'));
        box.append(about,node('strong',num(rule.value)),node('span',rule.status,'rule-state '+rule.status.replace(' ','-')),
          button('Edit',()=>{selected.alert=rule.id;show('alert');}),
          button(cfg.enabled?'Pause':'Resume',()=>change('alert',rule.name,{...cfg,enabled:!cfg.enabled},rule)),removeButton(rule));
        output.append(box);
      }
    }catch(e){if(id===alertId && tab==='alert') message(e.message,true);}
  }
  async function run() {
    if (!project || tab==='alert')return;
    clear();
    const id=runId;
    try {
      const cfg=dates();
      if (!['comparison','sources','report'].includes(tab)) {
        delete cfg.baseline_start;delete cfg.baseline_end;
      }
      if (tab==='funnel' && (!current(tab) || funnelDirty)) throw Error('Save the funnel to calculate these steps.');
      Object.assign(cfg,reportOptions?reportOptions():{sections:[tab]});
      if (tab==='funnel') cfg.funnel_id=selected.funnel;
      message('Calculating from stored events…');
      const report=await api(base()+'reports',{method:'POST',body:JSON.stringify(cfg)});
      if(id!==runId)return;
      message('');
      renderReport(output,report);
      snapshot=report.config;
      exportButton.disabled=false;
    } catch(e){ if (id===runId) message(e.message,true); }
  }
  async function download() {
    if (!snapshot) return;
    const id=runId;
    exportButton.disabled=true;
    try {
      const response=await fetch(base()+'reports.csv',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(snapshot)});
      if (!response.ok) throw Error('Unable to export. Refresh the report and try again.');
      const blob=await response.blob();
      if(id!==runId)return;
      const link=node('a');
      link.href=URL.createObjectURL(blob);
      link.download='InsightForge-'+project.id+'-'+snapshot.start+'-'+snapshot.end+'.csv';
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),3000);
    }catch(e){if(id===runId)message(e.message,true);}
    finally{if(id===runId)exportButton.disabled=false;}
  }
  for (const [key,label] of Object.entries(labels)){
    const b=button(label,()=>show(key),'product-tab');
    b.dataset.key=key;
    $('product-tabs').append(b);
  }
  $('product-range').onsubmit=e=>{e.preventDefault();run();};
  $('range-previous').onclick=()=>{previous();clear();};
  $('product-range').oninput=()=>clear();
  editor.addEventListener('input',()=>{
    if(tab==='report')clear();
    if(tab==='funnel')draftFunnel();
  });
  exportButton.onclick=download;
  $('alert-banner').onclick=()=>{tab='alert';document.querySelector('[data-section="product"]').click();};
  setInterval(()=>{ if(!document.hidden)checkAlerts(); },60000);
  defaultDates();
  return {open,reset,checkAlerts};
}

// Render the same typed cells the server exports. No user content is parsed as HTML.
function renderReport(host,report) {
  const cfg=report.config;
  const fmt=value=>typeof value==='number'?value.toLocaleString(undefined,{maximumFractionDigits:2}):value??'—';
  function add(parent,tag,text,cls) {
    const e=document.createElement(tag);
    if(text!=null)e.textContent=text;
    if(cls)e.className=cls;
    parent.append(e);
    return e;
  }
  let caption=cfg.start+' – '+cfg.end+' UTC';
  if(cfg.sections.some(k=>['comparison','sources'].includes(k))) {
    caption+='   /   Baseline '+cfg.baseline_start+' – '+cfg.baseline_end;
    if(Date.parse(cfg.end)-Date.parse(cfg.start)!==Date.parse(cfg.baseline_end)-Date.parse(cfg.baseline_start))
      caption+=' · Unequal lengths, compare totals with care';
  }
  add(host,'p',caption,'product-caption');
  for(const item of report.sections) {
    const box=add(host,'article',null,'panel product-result');
    add(box,'h2',item.title);
    add(box,'p',item.note,'product-note');
    if (item.key==='forecast') forecastPlot(box,item);
    if(!item.rows.length) {
      add(box,'p',item.key==='anomalies'?'No eligible outliers.':'No records match these dates.','product-empty');
      continue;
    }
    if (item.key==='comparison') {
      const cards=add(box,'div',null,'compare-cards');
      for (const [metric,now,prior,delta,relative] of item.rows) {
        const card=add(cards,'div');
        add(card,'span',metric);
        add(card,'strong',fmt(now));
        const note=add(card,'div',null,'compare-foot');
        add(note,'span','vs '+fmt(prior));
        if (relative!==null) add(note,'b',(relative>0?'+':'')+fmt(relative)+'%',relative<0?'negative':'positive');
      }
    }
    const wrapper=add(box,'div',null,'table-wrap');
    const table=add(wrapper,'table',null,'product-table '+item.key);
    const head=table.createTHead().insertRow();
    for(const label of item.columns)add(head,'th',label);
    const body=table.createTBody();
    const barColumn=({funnel:1,sources:4,journeys:1,transitions:2})[item.key];
    const high=item.key==='sources'?100:Math.max(1,...item.rows.map(row=>row[barColumn]||0));
    item.rows.forEach((row,i)=>{
      const tr=body.insertRow();
      row.forEach((value,j)=>{
        const td=tr.insertCell();
        td.textContent=fmt(value);
        if (j===barColumn && value!=null) {
          td.className='product-bar';
          const track=add(td,'div');
          add(track,'i').style.width=(100*value/high)+'%';
        }
        if(item.key==='retention' && j>=2 && value!=null) {
          td.style.background='color-mix(in srgb,var(--chart) '+Math.min(55,5+value*.9)+'%,var(--surface))';
          const count=item.returning[i][j-2];
          td.title=count+' of '+row[1]+' returned';
          add(td,'small',count+' / '+row[1]);
        }
        if (item.key==='anomalies' && j===4) td.className=value==='Surge'?'positive':'negative';
        if (item.key==='comparison' && j>2 && value!==null) td.className=value<0?'negative':value>0?'positive':'';
      });
    });
  }

  function forecastPlot(box,item) {
    if (!item.rows.some(r=>r[1]!=null)) {
      add(box,'p','Insufficient observations for calibrated predictions. Extend the selected period or check tracking gaps.','product-empty');
      return;
    }
    const ns='http://www.w3.org/2000/svg';
    const svg=document.createElementNS(ns,'svg');
    svg.setAttribute('viewBox','0 0 800 245');
    svg.setAttribute('role','img');
    svg.setAttribute('aria-label','Observed daily page views and seasonal forecasts with nominal 90% prediction intervals');
    svg.classList.add('forecast-plot');
    function shape(tag,attrs,text) {
      const e=document.createElementNS(ns,tag);
      for(const [key,v] of Object.entries(attrs))e.setAttribute(key,v);
      if(text!=null)e.textContent=text;
      svg.append(e);
      return e;
    }
    const days=item.history.concat(item.rows);
    const max=Math.max(1,...days.map(r=>r[3]??r[1]??0));
    const split=item.history.length;
    const x=i=>60+i*710/(days.length-1), y=v=>205-183*v/max;
    for(let i=0;i<=4;i++){
      const v=max*i/4;
      shape('line',{x1:55,x2:777,y1:y(v),y2:y(v),stroke:'var(--border)','stroke-dasharray':'4 4'});
      shape('text',{x:48,y:y(v)+4,'text-anchor':'end'},fmt(Math.round(v)));
    }
    const cut=(x(split)+x(split-1))/2;
    shape('line',{x1:cut,x2:cut,y1:12,y2:210,stroke:'var(--subtle)','stroke-dasharray':'4 5'});
    days.forEach(([date,value,low,upper],i)=>{
      if(i%4===0||i===days.length-1 && i%4>1)shape('text',{x:x(i),y:229,'text-anchor':'middle'},date.slice(5));
      if(value==null)return;
      const prev=days[i-1], forecast=i>=split;
      const color=forecast?'var(--mint)':'var(--chart)';
      if (forecast) {
        if (prev?.[2]!=null) {
          shape('polygon',{points:[[x(i-1),y(prev[2])],[x(i),y(low)],[x(i),y(upper)],[x(i-1),y(prev[3])]].map(p=>p.join(',')).join(' '),fill:color,opacity:.18});
        }
        shape('line',{x1:x(i),x2:x(i),y1:y(low),y2:y(upper),stroke:color,opacity:.55});
      }
      if(prev && prev[1]!=null) shape('line',{x1:x(i-1),x2:x(i),y1:y(prev[1]),y2:y(value),stroke:color,'stroke-width':2.6,'stroke-dasharray':forecast?'6 3':'none'});
      const point=shape('circle',{cx:x(i),cy:y(value),r:4,fill:color,stroke:'var(--surface)'});
      const title=document.createElementNS(ns,'title');
      title.textContent=date+' · '+fmt(value)+' views'+(forecast?' ('+low+' – '+upper+')':'');
      point.append(title);
    });
    const legend=add(box,'div',null,'forecast-key');
    add(legend,'span','● Observed');
    add(legend,'span','● Forecast and 90% interval');
    const scroll=add(box,'div',null,'plot-scroll');
    scroll.append(svg);
  }
}
