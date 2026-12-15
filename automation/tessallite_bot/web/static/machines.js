import {botAvatarMarkup,hydrateBotAvatars} from './avatars.js';
import { api, esc, projectDialog } from './common.js';
import { openJob } from './attention.js';

const strip=document.getElementById('machines');
const machineList=document.getElementById('machineList');
const stackList=document.getElementById('stackList');
const demo=document.getElementById('demoStacks');
const snapshot=document.body.classList.contains('snapshot');
let data, example, panel;
const join=(...parts)=>parts.filter(Boolean).join(' · ');
const when=stamp=>stamp ? new Date(stamp).toLocaleString() : '';
const jobTitle=job=>join(job.purpose,job.branch || job.repository);
const hosts=()=>example?.hosts || data?.test_infra?.hosts || [];
const running=m=>m.jobs.filter(job=>job.state==='RUNNING');
function machineStatus(m) {
  const active=running(m);
  if(active.length){
    const activity=active[0].purpose||'Working';
    return join(activity.charAt(0).toUpperCase()+activity.slice(1),active.length>1 && '+'+(active.length-1));
  }
  if(!m.enabled) return 'Disabled';
  if(m.unreachable) return 'Unreachable';
  if(m.jobs.length) return 'Queued';
  if(m.previous?.state==='DONE') return 'Idle';
  return m.previous ? 'Last '+m.previous.state.toLowerCase() : 'No job shown';
}
function stackStatus(host,stack) {
  if(stack.services.some(s=>s.status.includes('unhealthy'))) return 'Unhealthy';
  if(stack.check==='failed') return 'Check failed';
  if(!host.answered) return join(stack.state,'Unconfirmed');
  if(stack.state==='up' && !stack.services.length) return 'No running services';
  return stack.state || (stack.services.length?'Running':'Unknown');
}
function chip(type,index,title,sub,tone,tip) {
  return `<button type="button" data-${type}="${index}" class="${tone}" title="${esc(tip)}">
    <strong>${esc(title)}</strong><span>${esc(sub)}</span></button>`;
}
function replace(target,html) {
  if(target.dataset.signature===html) return;
  const focused=target.contains(document.activeElement) ? [...target.children].indexOf(document.activeElement) : -1;
  target.dataset.signature=html;
  target.innerHTML=html;
  target.children[focused]?.focus({preventScroll:true});
}
function drawStacks() {
  strip.classList.toggle('demo',!!example);
  demo.textContent=example?'Exit simulation':'Simulate stacks';
  const chips=hosts().flatMap((host,i)=>host.stacks.length ? host.stacks.map((s,j)=>{
    const state=stackStatus(host,s);
    return chip('stack',i+'-'+j,host.name+' / '+s.project,state,
      /failed|unhealthy|unconfirmed|gone/i.test(state)?'fault':'',join(s.branch,s.step,state));
  }) : [chip('stack',i,host.name,host.answered?'No active stack':'Unavailable','','Host details')]);
  replace(stackList,chips.join('') || '<span>Stack telemetry unavailable</span>');
}
export function updateMachines(next) {
  data=next;
  strip.hidden=!data;
  if(!data) {example=null;panel?.close();return;}
  const inventory=data.machines||[];
  const busy=inventory.filter(m=>running(m).length).length;
  document.getElementById('machineCount').textContent=busy+' of '+inventory.length+' busy';
  const ordered=inventory.map((m,index)=>({m,index})).sort((a,b)=>
    Number(a.m.test_slot)-Number(b.m.test_slot) || a.m.name.localeCompare(b.m.name,undefined,{numeric:true}));
  replace(machineList,ordered.map(({m,index})=>{
    const work=running(m);
    const status=machineStatus(m);
    const used=m.capacity?Math.min(100,100*work.length/m.capacity):0;
    const tone=m.unreachable?'fault':!m.enabled?'offline':work.length?'busy':m.jobs.length?'queued':'';
    const tip=join(m.name,m.test_slot?'Test slot':'Worker',m.operators.join(', '),status,
      work.length+' of '+m.capacity+' slots used',m.jobs.length-work.length+' queued',...work.map(jobTitle));
    return `<button type="button" class="${tone}" data-machine="${index}" data-host="${esc(m.name)}"
      data-kind="${m.test_slot?'test':'worker'}" title="${esc(tip)}" aria-label="${esc(tip)}">
      <strong>${botAvatarMarkup(m.name,null,m.name,'machines')}${esc(m.name)}</strong><span>${esc(status)}</span>
      <i aria-hidden="true"><i style="width:${used}%"></i></i></button>`;
  }).join('') || '<span>No configured machines</span>');
  hydrateBotAvatars(machineList);
  drawStacks();
  panel?.refresh();
}

function details(machine,host,stack) {
  const modal=document.createElement('dialog');
  modal.className='machine-panel';
  modal.innerHTML='<header><h2></h2><button type="button" data-close class="btn">Close</button></header><div data-content></div>';
  document.body.append(modal);
  const {signal,close}=projectDialog(modal);
  signal.addEventListener('abort',()=>{panel=null;});
  const content=modal.querySelector('[data-content]');
  function refresh() {
    let jobs=[];
    let html='';
    if(machine) {
      const m=data.machines.find(item=>item.name===machine);
      if(!m) return close();
      modal.querySelector('h2').innerHTML=botAvatarMarkup(m.name,null,m.name,'machines')+esc(m.name);
      hydrateBotAvatars(modal);
      const active=running(m);
      html=`<p>${esc(join(m.test_slot?'Test slot':'Worker',m.enabled?'Enabled':'Disabled',m.unreachable && 'Unreachable',snapshot && 'Recorded snapshot'))}</p>
        <p>${esc(join(m.operators.join(', '),m.agents.join(', '),m.capabilities.join(', ')))}</p>
        <h3>${active.length} running · ${m.jobs.length-active.length} queued · ${m.capacity} capacity</h3>`;
      jobs=[...active,...m.jobs.filter(j=>j.state!=='RUNNING')];
      if(!jobs.length) html+='<p>No active job in this selection.</p>';
      if(m.previous) jobs.push(m.previous);
      jobs.forEach((job,i)=>{
        if(job===m.previous) html+='<h3>Last recorded job</h3>';
        html+=`<button class="machine-job" type="button" data-plan="${i}"><strong>${esc(jobTitle(job))}</strong>
          <span>${esc(join(job.state,job.operator || job.harness,job.repository,when(job.last_event?.utc || job.started_utc)))}</span></button>`;
      });
      const windows=data.test_infra?.windows;
      if(m.capabilities.includes('windows-excel')) html+='<h3>Windows testing</h3><p>'+esc(join(windows?.run_scenario,windows?.run_state,windows?.run_result,when(windows?.checked)) || 'Telemetry unavailable')+'</p>';
    } else {
      const h=hosts().find(item=>item.name===host);
      if(!h) return close();
      modal.querySelector('h2').textContent=join(example && 'Simulation',host,stack);
      html='<p>'+esc(h.answered?'Container status available':'Container status unavailable')+'</p>';
      for(const s of h.stacks.filter(item=>!stack || item.project===stack)) {
        html+=`<h3>${esc(s.project)} · ${esc(stackStatus(h,s))}</h3>
          <p>${esc(join(s.branch,s.commit,s.step,s.check,s.who,when(s.updated)))}</p>`;
        for(const service of s.services) html+=`<p class="machine-service"><strong>${esc(service.name)}</strong> ${esc(service.status)}</p>`;
      }
      if(!example) for(const group of ['holding','waiting']) {
        for(const item of data.test_queue?.[group] || []) if(item.where===h.name)
          html+='<p>'+esc(join(group,item.who,item.label,when(item.since)))+'</p>';
      }
    }
    replace(content,html);
    content.onclick=event=>{
      const button=event.target.closest('[data-plan]');
      if(button){close();openJob(jobs[button.dataset.plan].plan_id);}
    };
  }
  panel={refresh,close};
  modal.showModal();
  refresh();
}
machineList.onclick=e=>{
  const b=e.target.closest('[data-machine]');
  if(b) details(data.machines[b.dataset.machine].name);
};
stackList.onclick=e=>{
  const b=e.target.closest('[data-stack]');
  if(!b) return;
  const [i,j]=b.dataset.stack.split('-');
  const h=hosts()[i];
  details(null,h.name,h.stacks[j]?.project);
};
demo.onclick=async()=>{
  demo.disabled=true;
  const source=data;
  try {
    const loaded=example?null:await api('/static/machine-demo.json');
    if(data && data.project===source.project) {example=loaded;drawStacks();}
  } catch(err) {demo.textContent='Retry simulation';demo.title=err.message;}
  finally {demo.disabled=false;}
};

// An agent may share a host with other agents. Relate them by host identity,
// independently of display order or the selected project.
function highlightHost(target){
  const name=target?.closest?.('[data-host]')?.dataset.host;
  for(const item of strip.querySelectorAll('[data-host]'))
    item.classList.toggle('related',!!name && item.dataset.host===name);
}
strip.addEventListener('pointerover',e=>highlightHost(e.target));
strip.addEventListener('pointerleave',()=>highlightHost(document.activeElement));
strip.addEventListener('focusin',e=>highlightHost(e.target));
strip.addEventListener('focusout',e=>highlightHost(e.relatedTarget));
