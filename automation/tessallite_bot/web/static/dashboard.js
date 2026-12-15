import { updateAgentDetails, openAgentDetails } from './agent-details.js';
import { iconButton } from './controls.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { updateMachines } from './machines.js';
import { esc } from './common.js';
import { drawAssignments, resetAssignments } from './assignments.js';
import { navigate } from './navigation.js';
import { openJob } from './attention.js';
import { openHistory } from './loop-history.js';

const byId = id=>document.getElementById(id);
const dashboard = byId('dashboard');
const snapshot = document.body.classList.contains('snapshot');
const motion = byId('motionControl');
const preference = matchMedia('(prefers-reduced-motion: reduce)');
const stamp = new Intl.DateTimeFormat(undefined,{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const label = value=>String(value || '').replace(/^lane\//,'');
const time = value=>Number.isFinite(Date.parse(value)) ? stamp.format(new Date(value)) : '';
const keys = new Map();

function setMotion(paused) {
  dashboard.classList.toggle('still',paused);
  dashboard.dispatchEvent(new Event('motionchange'));
  iconButton(motion,paused?'play':'pause',paused?'Play motion':'Pause motion');
}
setMotion(preference.matches);
preference.addEventListener('change',event=>setMotion(event.matches));
motion.onclick=()=>setMotion(!dashboard.classList.contains('still'));

function branches(detail) {
  navigate('branches');
  document.querySelector('.fb-board')?.dispatchEvent(new CustomEvent('branch-filter',{detail}));
}

function paint(id,html,click) {
  const target=byId(id);
  target.onclick=click;
  if(keys.get(id)===html) return;
  const focused=target.contains(document.activeElement) && document.activeElement.dataset.key;
  keys.set(id,html);
  target.innerHTML=html;
  if(focused) [...target.querySelectorAll('button')].find(b=>b.dataset.key===focused)?.focus({preventScroll:true});
}

function lines(id, entries, empty) {
  const html=entries.map(({title,note},index)=>
    `<button type="button" data-row="${index}" data-key="${esc(title)}" title="${esc(title+' · '+note)}">
      <strong>${esc(title)}</strong><span>${esc(note)}</span></button>`).join('');
  paint(id,html || `<p>${esc(empty)}</p>`,event=>{
    const button=event.target.closest('[data-row]');
    if(button) entries[button.dataset.row].open();
  });
}

export function dashboardInbox(questions,approvals,issues,failure) {
  const items=questions.map(q=>({title:q.text || 'Decision requested',note:'Review in Inbox',
    open:()=>{
      navigate('inbox');
      document.querySelector(`#attentionFeed [data-question="${CSS.escape(String(q.id))}"]`)?.focus();
    }}));
  for(const job of approvals) items.push({title:label(job.branch || job.purpose || job.id),
    note:'Review approval · '+(job.operator || job.harness),open:()=>openJob(job.plan_id)});
  const first=items[0];
  const second=issues ? {title:issues+' operational issue'+(issues===1?'':'s'),
    note:failure?.branch ? label(failure.branch) : 'Review in inbox',open:()=>navigate('inbox')} : items[1];
  lines('dashInbox',[first,second].filter(Boolean),'No outstanding decisions or issues.');
}

export function dashboardResults(results,project) {
  const entries=(results || []).slice(0,2).map(r=>({
    title:[!project && r.project,label(r.branch || r.title)].filter(Boolean).join(' / '),
    note:[r.state.toLowerCase(),r.verification,r.end_sha?.slice(0,8),time(r.updated_utc)].filter(Boolean).join(' · '),
    open:()=>openJob(r.plan_id)
  }));
  lines('dashResults',entries,results?'No recorded results.':'Results unavailable.');
}

function metrics(data,rows) {
  const count=group=>rows.filter(row=>row.group===group).length;
  const totals=[
    ['Planned',count('queued'),'queued'],['Working',count('running'),'running'],
    ['Waiting',count('waiting'),'waiting'],['Stopped',count('attention'),'attention'],
    ['Reviews today',data.today?.reviews ?? '—','results'],
    ['Merged today',data.today?.merged?.length ?? '—','results']
  ];
  paint('fleetTotals',totals.map(([name,value,group])=>
    `<button type="button" data-key="${name}" data-group="${group}"><strong>${value}</strong><span>${name}</span></button>`).join(''),
    event=>{
      const group=event.target.closest('button')?.dataset.group;
      if(group==='results') navigate('results');
      else if(group) branches({group});
    });
}

export function drawDashboard(data,rows,chief) {
  updateMachines(data);
  const bots=(data.bots||[]).filter(bot=>bot.configured);
  const working=bots.filter(b=>b.current?.state==='RUNNING').length;
  byId('agentCount').textContent=working+' active bot'+(working===1?'':'s');
  byId('agentCount').title=working+' of '+bots.length+' configured bots running';
  const people=[{...chief,id:'chief',isChief:true},...bots];
  updateAgentDetails(people,data.service);
  paint('botRail',people.map((bot,i)=>{
    const running=bot.current?.state==='RUNNING';
    const job=bot.current;
    const machine=job?.machine||bot.machine;
    const branch=label(job?.branch);
    const ref=branch.match(/^[a-z]+[0-9]+-[0-9]+/i)?.[0]||branch;
    const action=bot.isChief?'Chief of Staff':running?job.purpose||bot.status:bot.status||'Unknown';
    const status=[action.charAt(0).toUpperCase()+action.slice(1),running && ref].filter(Boolean).join(' · ');
    const tip=[bot.name,...(bot.roles||[]),machine,action,branch,bot.active_harness||bot.preferred_harness||bot.harness,bot.model].filter(Boolean).join(' · ');
    return `<button aria-haspopup="dialog" data-status="${esc(bot.status)}" data-key="${esc(bot.id)}" data-bot="${i}" data-host="${esc(machine)}" class="${bot.isChief?'chief':running?'on-job':''}" title="${esc(tip)}" aria-label="${esc(tip)}">
      <span class="agent-image">${botAvatarMarkup(bot.id,bot.avatar,bot.name)}</span><strong>${esc(bot.name)}</strong><small>${esc(status)}</small></button>`;
  }).join(''),event=>{
    const person=people[event.target.closest('[data-bot]')?.dataset.bot];
    if(person) openAgentDetails(person);
  });
  hydrateBotAvatars(byId('botRail'));
  metrics(data,rows);
  drawAssignments(data,rows,chief,branches);
  const state=data.service?.label || data.loop_off?.label;
  const infra=data.test_infra;
  const health=[!snapshot && data.test_queue && data.test_queue.waiting.length+' waiting for tests',
    infra && 'Stack '+(infra.stack?.state || 'unknown'),infra && !infra.deploy?.answered && 'Deploy offline']
    .filter(Boolean).join(' · ');
  byId('dashHealth').textContent=health;
  byId('dashHealth').hidden=!health;
  byId('fleetState').textContent=[snapshot?'Recorded assignments':state || 'Current assignments',
    snapshot && state].filter(Boolean).join(' · ');
  const waiting=rows.filter(r=>r.group==='waiting').sort((a,b)=>(Date.parse(a.since)||Infinity)-(Date.parse(b.since)||Infinity));
  lines('dashWait',waiting.slice(0,2).map(row=>({
    title:label(row.branch),note:[time(row.since),row.line].filter(Boolean).join(' · '),
    open:()=>row.routine?openHistory(row):branches({branch:row.branch})
  })),'No branches waiting.');
}

export function resetDashboard(message='Reading assignments…') {
  updateAgentDetails([],null);
  updateMachines(null);
  resetAssignments();
  keys.clear();
  for(const id of ['fleetTotals','botRail','fleetState','dashInbox','dashWait','dashResults']) {
    byId(id).replaceChildren();
    byId(id).onclick=null;
  }
  byId('dashHealth').hidden=true;
  byId('fleetTotals').textContent=message;
}
