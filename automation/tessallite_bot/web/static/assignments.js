// Keep the activity illustration independent of progress. Only coordinator
// records determine the worker, branch, status and evidence shown beside it.
import { esc } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { stages } from './fleet-board.js';
import { openHistory, reviewColumns } from './loop-history.js';
import { openJob } from './attention.js';
import { navigate } from './navigation.js';

const host=document.getElementById('assignmentMap');
const templates=document.getElementById('workMotion').content;
const join=(...values)=>values.filter(Boolean).join(' · ');
const branchName=row=>String(row.branch||row.title||'').replace(/^lane\//,'');
const title=row=>branchName(row).replace(/^(\w+[-_]\d+)[-_]/,'$1 · ').replace(/[-_](?=[a-zA-Z])/g,' ');
const clock=utc=>Number.isFinite(Date.parse(utc))?new Date(utc).toLocaleString([],
  {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}):'';
let selected,signature;

function assignments(data,rows,chief){
  const bots=data.bots||[];
  const jobs=bots.filter(b=>b.current?.state==='RUNNING');
  const claimed=new Set(),groups=new Map();
  function add(actor,stage,row,job){
    const id=JSON.stringify([actor.id||actor.name,stage]);
    if(!groups.has(id)) groups.set(id,{id,actor,stage,items:[]});
    groups.get(id).items.push({row,job});
  }
  for(const row of rows.filter(r=>r.group==='running')){
    const worker=jobs.find(b=>row.plan_id && b.current.plan_id===row.plan_id &&
      (!b.current.branch || b.current.branch===row.branch) && (!row.bot || row.bot===b.id))
      || jobs.find(b=>!row.plan_id && b.current.repository===row.project && b.current.branch===row.branch &&
        (!row.bot || row.bot===b.id));
    if(worker) claimed.add(worker.id);
    const isChief=['chief_merge','chief_of_staff'].includes(row.adapter);
    const actor=worker || bots.find(b=>b.id===row.bot) || (isChief?chief:null) || {name:row.owner||'Unassigned'};
    add(actor,row.stage,row,worker?.current);
  }
  for(const worker of jobs.filter(b=>!claimed.has(b.id))){
    const job=worker.current;
    add(worker,'other',{branch:job.branch,project:job.repository,title:job.purpose,
      line:job.task||job.purpose,plan_id:job.plan_id,since:job.started_utc},job);
  }
  const order=Object.keys(stages);
  return [...groups.values()].sort((a,b)=>order.indexOf(a.stage)-order.indexOf(b.stage));
}

function motion(stage){
  return templates.querySelector('[data-motion="'+stage+'"]').outerHTML;
}

function portrait(actor){
  if(actor.configured===false && actor.current?.harness) return botAvatarMarkup(actor.current.harness,null,actor.name,'harnesses');
  return botAvatarMarkup(actor.id,actor.avatar,actor.name);
}

function roster(group,i){
  const {actor,stage,items}=group;
  const subjects=items.map(({row})=>branchName(row));
  const task=items.length===1?title(items[0].row):items.length+' branches · '+subjects.join(', ');
  const action=stages[stage]||items[0].job?.purpose||'Working';
  return `<button type="button" data-worker="${i}" aria-pressed="${selected===group.id}"
    aria-label="${esc(join(actor.name,action,...subjects))}" title="${esc(join(actor.name,actor.machine,action,...subjects))}">
    ${portrait(actor)}<strong>${esc(actor.name)}</strong>
    ${motion(stage)}<b>${esc(action)}</b><span>${esc(task)}</span></button>`;
}

function subject({row,job},index){
  const evidence=Object.entries(row.findings||{}).filter(([,n])=>n).map(([level,n])=>n+' '+level);
  const last=job?.last_event;
  const detail=join(row.project,clock(last?.utc||row.since),last?.kind?.replaceAll('_',' '),
    row.findings?'Last review · '+(evidence.join(', ')||'clean'):null,job?.latest_sha?.slice(0,8));
  return `<div class="work-subject">
    <button type="button" data-subject="${index}" title="${esc(branchName(row))}">${esc(title(row)||row.plan_id||'Job details')}</button>
    ${row.routine && row.branch? `<button type="button" data-history="${index}">History</button>`:''}
    <small>${esc(detail)}</small></div>`;
}

function inspect(group,branches){
  const panel=host.querySelector('.work-focus');
  const {actor,stage,items}=group;
  const first=items[0];
  const machine=first.job?.machine||actor.machine;
  const harness=first.job?.harness||actor.active_harness||actor.harness;
  const action=items.length>1 && !items.every(i=>i.row.line===first.row.line)?
    (stages[stage]||'Working')+' · '+items.length+' branches':first.row.line;
  panel.innerHTML=`<header>${portrait(actor)}<div><strong>${esc(actor.name)}</strong>
    <small>${esc(join(machine,harness,actor.model))}</small></div>${motion(stage)}</header>
    <p>${esc(action||first.job?.purpose||first.row.label)}</p>
    <div class="work-subjects">${items.map(subject).join('')}</div>`;
  panel.scrollTop=0;
  panel.querySelectorAll('.work-subject').forEach((node,i)=>{
    const series=items[i].row.series;
    if(!series?.length)return;
    const total=counts=>Object.values(counts).reduce((a,b)=>a+b,0);
    const trend=document.createElement('div');
    trend.className='work-trend';
    const recent=series.at(-1);
    const change=series.length===1?total(recent):total(series[0])+' → '+total(recent);
    trend.append(reviewColumns(series,{width:124,height:30,bar:10}),
      change+' findings · '+series.length+(series.length===1?' review':' reviews'));
    node.append(trend);
  });
  hydrateBotAvatars(panel);
  panel.onclick=e=>{
    const button=e.target.closest('button');
    if(!button)return;
    const {history,subject}=button.dataset;
    const {row,job}=items[history??subject];
    if(history!==undefined) return openHistory(row);
    if(job?.plan_id || row.plan_id) return openJob(job?.plan_id||row.plan_id);
    if(row.routine && row.branch) return openHistory(row);
    if(row.branch) return branches({branch:row.branch});
    navigate('reports');
  };
}

export function drawAssignments(data,rows,chief,branches){
  const groups=assignments(data,rows,chief);
  const counts=Object.entries(stages).map(([stage,name])=>{
    const here=rows.filter(r=>r.stage===stage);
    return {stage,name,working:here.filter(r=>r.group==='running').length,waiting:here.filter(r=>r.group==='waiting').length};
  });
  const current=JSON.stringify([groups,counts]);
  if(current===signature)return;
  signature=current;
  const focused=host.querySelector('[data-worker]:focus');
  const detailScroll=host.querySelector('.work-focus')?.scrollTop||0;
  const scroll=host.querySelector('.work-list')?.scrollTop||0;
  const group=groups.find(g=>g.id===selected)||groups[0];
  const keepDetail=selected===group?.id;
  selected=group?.id;
  host.innerHTML=groups.length?`<div class="work-list" aria-label="Select an assignment">${groups.map(roster).join('')}</div>
    <section class="work-focus" aria-label="Assignment details"></section>`:'<p>No active assignments in this selection.</p>';
  const filters=document.getElementById('stageFilters');
  filters.innerHTML=counts.map(({stage,name,working,waiting})=>
    `<button data-stage="${stage}" title="${working} working · ${waiting} waiting" aria-label="${name}, ${working} working, ${waiting} waiting">
      ${name} <b>${working}</b>${waiting?`<em>${waiting} waiting</em>`:''}</button>`).join('');
  filters.onclick=e=>{
    const stage=e.target.closest('[data-stage]')?.dataset.stage;
    if(stage) branches({stage});
  };
  if(!group)return;
  const list=host.querySelector('.work-list');
  list.scrollTop=scroll;
  hydrateBotAvatars(list);
  inspect(group,branches);
  if(keepDetail)host.querySelector('.work-focus').scrollTop=detailScroll;
  if(focused) list.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
  list.onclick=e=>{
    const button=e.target.closest('[data-worker]');
    if(!button)return;
    const chosen=groups[button.dataset.worker];
    selected=chosen.id;
    for(const other of list.children) other.setAttribute('aria-pressed',String(other===button));
    inspect(chosen,branches);
  };
}

export function resetAssignments(){
  selected=signature=null;
  host.replaceChildren();
  const filters=document.getElementById('stageFilters');
  filters.replaceChildren();
  filters.onclick=null;
}
