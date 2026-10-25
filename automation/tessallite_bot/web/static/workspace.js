// Tessallite workspace: named Bot team, real work and evidence, one Chief of Staff chat.
// This module never manufactures progress or dispatches work.
import { api, esc } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { currentProject } from './project-selector.js';

const $ = (id) => document.getElementById(id);
let selectedBot = null;
let latest = null;
let handle = null;

function titleState(status) {
  return ({
    Working:'Working', Waiting:'Waiting for approval', Queued:'Queued',
    Completed:'Recently finished', Blocked:'Needs attention',
    Unknown:'Connection uncertain', Idle:'Available'
  })[status] || status || 'Unknown';
}
function sentence(text, length=160) {
  const value=String(text||'').trim().replace(/\s+/g,' ');
  return value.length>length ? value.slice(0,length-1).trimEnd()+'…' : value;
}
function el(tag, cls, text) {
  const item=document.createElement(tag);
  if(cls) item.className=cls;
  if(text!==undefined)item.textContent=text;
  return item;
}
function empty(text) { return el('p','live-empty',text); }

function renderTeam(ops) {
  const roster=$('teamRoster');
  const configured=ops.filter(op=>op.configured);
  $('teamCount').textContent=configured.length ? String(configured.length) : '';
  roster.replaceChildren();
  if(!configured.length) {
    const e=el('div','team-empty');
    e.textContent='No Bots configured yet.';
    const link=el('a','', 'Create a Bot');
    link.href='/setup#operators';e.appendChild(link);
    roster.appendChild(e);return;
  }
  for(const bot of configured) {
    const button=el('button','member-row');
    button.type='button';
    button.dataset.botId=bot.id;
    button.dataset.status=bot.status;
    button.setAttribute('aria-pressed',String(bot.id===selectedBot));
    button.setAttribute('aria-label',bot.name+', '+titleState(bot.status)+'. Show current work.');
    const portrait=el('span','member-portrait');
    portrait.innerHTML=botAvatarMarkup(bot.id,bot.avatar,bot.name);
    const labels=el('span','member-labels');
    const name=el('strong','member-name',bot.name);
    const role=el('span','member-role',bot.description||'Coding team member');
    const detail=el('span','member-update',bot.current?.branch
      ? sentence(bot.current.branch,38)
      : bot.personality ? sentence(bot.personality.split(/[.!?]/)[0],48) : titleState(bot.status));
    labels.append(name,role,detail);
    const dot=el('span','member-state-dot');
    dot.setAttribute('aria-hidden','true');
    button.append(portrait,labels,dot);
    button.addEventListener('click',()=>{
      selectedBot=selectedBot===bot.id?null:bot.id;
      renderFocus(latest?.bots||latest?.operators||[]);
      roster.querySelectorAll('.member-row').forEach(n=>n.setAttribute('aria-pressed',String(n.dataset.botId===selectedBot)));
    });
    roster.appendChild(button);
  }
  hydrateBotAvatars(roster);
}
function appendFact(parent,label,value) {
  const line=el('div','focus-fact');
  const key=el('span','focus-key',label);
  const content=el('span','',value||'Not specified');
  line.append(key,content);parent.appendChild(line);
}
function renderFocus(bots) {
  const section=$('focusSection'),slot=$('teamFocus');
  const bot=bots.find(b=>b.id===selectedBot);
  section.hidden=!bot;slot.replaceChildren();
  if(!bot)return;
  const top=el('div','focus-heading');
  const avatar=el('span','member-portrait');
  avatar.innerHTML=botAvatarMarkup(bot.id,bot.avatar,bot.name);
  const labels=el('div','');
  labels.append(el('strong','',bot.name),el('div','focus-subtitle',bot.description||titleState(bot.status)));
  top.append(avatar,labels);
  slot.appendChild(top);
  appendFact(slot,'Status',titleState(bot.status));
  appendFact(slot,'Machine',bot.machine||'Unassigned');
  appendFact(slot,'Harness',bot.active_harness||bot.preferred_harness||'Unassigned');
  if(bot.current?.branch)appendFact(slot,'Branch',bot.current.branch);
  if(bot.personality)slot.appendChild(el('p','focus-personality',sentence(bot.personality,220)));
  const link=el('a','focus-edit','Edit Bot');
  link.href='/settings#operators/'+encodeURIComponent(bot.id);
  slot.appendChild(link);
  hydrateBotAvatars(slot);
}
function updateSummary(data) {
  const report=data.task_brief||{}, c=report.counts||{}, today=data.today||{};
  const taskToday=report.today||{};
  const counts=data.counts||{};
  const summary=$('liveSummary');
  summary.replaceChildren();
  const running=Number(c.running||0);
  const active=el('div','live-headline');
  active.appendChild(el('span','live-indicator'+(running?' is-active':'')));
  active.appendChild(el('strong','',running?
    running+' active task'+(running===1?'':'s'):'No tasks running'));
  summary.appendChild(active);
  const bits=[];
  if(c.blocked||c.failed)bits.push((c.blocked||0)+(c.failed||0)+' blocked or failed');
  if(counts.waiting)bits.push(counts.waiting+' awaiting approval');
  if(taskToday.completed)bits.push(taskToday.completed+' tasks finished today');
  if(today.reviews)bits.push(today.reviews+' review reports saved');
  summary.appendChild(el('p','live-secondary',
    bits.join(' · ')||'The team is ready for its next assignment.'));
}
function renderAttention(data) {
  const box=$('attentionFeed');box.replaceChildren();
  const blocked=(data.task_brief?.blocked||[]).slice(0,5);
  const machines=(data.attention||[]).filter(a=>a.kind==='unreachable');
  if(!blocked.length&&!machines.length){
    box.appendChild(empty('No recorded blockers.'));return;
  }
  for(const task of blocked){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',sentence(task.title,130)));
    row.appendChild(el('p','',sentence(task.blocker||'Reason not recorded',175)));
    row.appendChild(el('span','live-item-meta','Owner: '+task.owner));
    box.appendChild(row);
  }
  for(const item of machines.slice(0,2)){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',sentence(item.text,160)));
    box.appendChild(row);
  }
}
function renderRunning(data) {
  const box=$('runningFeed');box.replaceChildren();
  const tasks=(data.task_brief?.running||[]).slice(0,5);
  if(!tasks.length){box.appendChild(empty('No work executing at the moment.'));return;}
  for(const task of tasks){
    const row=el('div','live-item');
    row.appendChild(el('strong','',sentence(task.title,130)));
    const place=task.machine?' on '+task.machine:'';
    const who=task.executor||'Executor not assigned';
    row.appendChild(el('p','',sentence(who+place,140)));
    row.appendChild(el('span','live-item-meta','Owner: '+task.owner+
      (task.progress?' · '+sentence(task.progress,80):'')));
    box.appendChild(row);
  }
}
function renderQueue(data) {
  const box=$('queueFeed');box.replaceChildren();
  const report=data.task_brief||{};
  const branches=report.branches||[];
  const next=report.next||[];
  const trust=report.integration_trust||[];
  if(!branches.length&&!next.length&&!trust.length){
    box.appendChild(empty('No queued tasks or branch progress to report.'));return;
  }
  for(const b of branches.slice(0,6)){
    const row=el('div','live-item');
    row.appendChild(el('strong','',sentence(b.branch||'Unknown branch',85)));
    const parts=[];
    if(b.merged_into)parts.push('Merged into '+b.merged_into);
    if(b.reviews)parts.push(b.reviews+' completed review'+(b.reviews===1?'':'s'));
    if(b.convergence&&!b.merged_into)parts.push(b.convergence);
    row.appendChild(el('p','',sentence(parts.join(' · ')||'Awaiting first review',190)));
    if(b.next)row.appendChild(el('span','live-item-meta','Next: '+sentence(b.next,110)));
    box.appendChild(row);
  }
  for(const gate of trust.filter(t=>!t.trusted).slice(0,2)){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','','Integration '+gate.branch+' is not trusted'));
    row.appendChild(el('p','',sentence(gate.reason||'Awaiting verification',160)));
    box.appendChild(row);
  }
  for(const task of next.filter(t=>!t.branch).slice(0,3)){
    const row=el('div','live-item');
    row.appendChild(el('strong','',sentence(task.title,125)));
    row.appendChild(el('p','','Next for '+task.owner));
    box.appendChild(row);
  }
}
function describeEvent(event,data) {
  const kind=event.kind||'';
  const detail=event.detail||{};
  const bot=(data.bots||data.operators||[]).find(b=>b.id===event.operator);
  const who=bot?.name||(event.machine?'Machine '+event.machine:'Coordinator');
  const branch=event.branch?' on '+event.branch:'';
  if(kind==='loop_activity')return sentence(detail.text||'Automation progressed',115)+branch;
  if(kind==='scenario_enqueued')return 'Branch queued for automation'+branch;
  if(kind==='scenario_tool_claimed')return (detail.tool||'Tool')+' started its next step'+branch;
  if(kind==='scenario_outcome')return (detail.tool||'Tool')+' reported '+(detail.outcome||'an outcome')+branch;
  if(kind==='review_artifact_saved')return 'Review report saved'+branch;
  if(kind==='git_sha_observed')return 'A commit was observed'+branch;
  if(kind==='job_started')return who+' started work'+branch;
  if(kind==='job_finished')return who+' finished a task'+branch;
  if(kind==='job_blocked')return who+' was blocked'+branch;
  if(kind==='job_failed')return who+' encountered a failure'+branch;
  if(kind==='approval_required')return 'Your approval is needed'+branch;
  if(kind==='machine_unreachable')return (event.machine||'A machine')+' is unreachable';
  if(kind==='machine_reachable')return (event.machine||'A machine')+' is reachable again';
  if(kind==='tool_executed')return (detail.tool||'A tool')+' completed its action';
  if(kind==='work_task_changed'){
    const label=detail.title||'Task';
    if(detail.state==='BLOCKED'||detail.state==='FAILED')return label+
      ' is blocked: '+(detail.blocker||'reason not recorded');
    if(detail.state==='COMPLETED')return label+' completed: '+(detail.outcome||'result recorded');
    if(detail.state==='RUNNING')return label+' is in progress';
    if(detail.action==='created')return label+' was added to the worklist';
    return '';
  }
  return '';
}
function renderActivity(data) {
  const box=$('activityFeed');box.replaceChildren();
  const items=(data.events||[]).map(e=>describeEvent(e,data)).filter(Boolean).slice(0,6);
  if(!items.length){box.appendChild(empty('No recent activity recorded.'));return;}
  for(const message of items) {
    const item=el('div','event-row');
    item.append(el('span','event-pin'),el('p','',message));
    box.appendChild(item);
  }
}
async function refresh() {
  clearTimeout(handle);
  try{
    const project=currentProject();
    const suffix=project?'?project='+encodeURIComponent(project):'';
    latest=await api('/api/operations'+suffix);
    $('livePanel').classList.remove('is-offline');
    renderTeam(latest.bots||latest.operators||[]);
    renderFocus(latest.bots||latest.operators||[]);
    updateSummary(latest);
    renderAttention(latest);
    renderRunning(latest);
    renderQueue(latest);
    renderActivity(latest);
  } catch(e){
    $('livePanel').classList.add('is-offline');
    $('liveSummary').textContent=e.status===401?
      'Open Settings and enter the access token.':'Could not read live status: '+e.message;
  }
  handle=setTimeout(refresh,document.hidden?15000:5000);
}
window.addEventListener('projectchange',()=>{selectedBot=null;refresh();});
window.addEventListener('ops:refresh',refresh);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
refresh();
