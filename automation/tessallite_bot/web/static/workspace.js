// Tessallite workspace: named Bot team, real work and evidence, one Chief of Staff chat.
// This module never manufactures progress or dispatches work.
import { api, esc } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars, runtimeLine } from './avatars.js';
import { openEditor } from './bot-editor.js';
import { openHistory } from './loop-history.js';
import { cardFor, goToCard } from './attention.js';
import { duration, findings, nameParts, openTaskBoard, since } from './task-board.js';
import { currentProject } from './project-selector.js';
import { renderMarkdown } from './markdown.js';
import { renderFleet } from './fleet-view.js';
import { initPaneResize } from './pane-resize.js';
import { openLoopFlow, updateLoopFlow } from './loop-flow.js';
import { openQuestionLedger } from './question-ledger.js';

const $ = (id) => document.getElementById(id);
let latest = null;
let handle = null;
let chiefProfile = null;
// A section is drawn again only when its data changed: keyboard focus and screen
// readers are not disturbed by a refresh that brings nothing new.
const shown = new Map();
function changed(key, value) {
  const text = JSON.stringify(value);
  if (shown.get(key) === text) return false;
  shown.set(key, text);
  return true;
}

function titleState(status) {
  return ({
    Working:'Working', Waiting:'Waiting for approval', Queued:'Queued',
    Completed:'Recently finished', Blocked:'Needs attention',
    Unknown:'Connection uncertain', Elsewhere:'Working on another project', Idle:'Available'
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

const PENCIL='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-4-4L4 16v4z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M13.5 6.5l4 4" stroke="currentColor" stroke-width="1.7"/></svg>';
function editButton(label, open) {
  const button=el('button','icon-button member-edit');
  button.type='button';
  button.title=label;
  button.setAttribute('aria-label',label);
  button.innerHTML=PENCIL;
  button.addEventListener('click',open);
  return button;
}
// after a save the team and the Chief of Staff are drawn again from the server
function edited() {
  chiefProfile=null;
  shown.clear();
  window.dispatchEvent(new CustomEvent('chief:changed'));
  refresh();
}
// the drain or pause in force (operations "service"), else the project's loop switched off
// (operations "loop_off"): the flag in the top bar
function renderService(service, loopOff) {
  const flag=$('serviceFlag');
  service=service||loopOff;
  flag.hidden=!service;
  if(!service) return;
  flag.textContent=service.label;
  flag.classList.toggle('is-paused',service.mode==='pause'||service.mode==='off');
  const when=service.since?new Date(service.since).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):'';
  flag.title=service.text+'.'+(when?' Since '+when+(service.by?', asked from '+service.by:'')+'.':'');
}
function renderTeam(ops, service) {
  const roster=$('teamRoster');
  const configured=ops.filter(op=>op.configured);
  $('teamCount').textContent=configured.length ? `${configured.length} Agent${configured.length===1?'':'s'}` : '';
  roster.replaceChildren();
  if(!configured.length) {
    const e=el('div','team-empty');
    e.textContent='No Bots configured yet.';
    const add=el('button','link-button','Create a Bot');
    add.type='button';
    add.addEventListener('click',()=>openEditor({onSaved:edited}));
    e.appendChild(add);
    roster.appendChild(e);return;
  }
  for(const bot of configured) {
    // the status is the ring around the picture: no separate dot
    const row=el('div','member-row');
    row.dataset.botId=bot.id;
    row.dataset.status=bot.status;
    row.title=bot.name+': '+titleState(bot.status);
    const portrait=el('span','member-portrait');
    portrait.innerHTML=botAvatarMarkup(bot.id,bot.avatar,bot.name);
    const labels=el('span','member-labels');
    const name=el('strong','member-name',bot.name);
    if(service?.bot){   // every Bot is held during a pause (a restart holds only decisions and merges)
      const held=el('span','drain-tag',service.label);
      held.title=service.bot;
      name.append(' ',held);
    }
    const role=el('span','member-role role-badge',(bot.roles||[]).join(' · ')||bot.description||'Team member');
    const runtime=el('span','runtime-line',runtimeLine(bot));
    const detail=el('span','member-update');
    detail.innerHTML=renderMarkdown(bot.activity||titleState(bot.status)).replace(/^<p>|<\/p>$/g,'');
    labels.append(name,role,runtime,detail);
    row.append(portrait,labels,editButton('Edit '+bot.name,()=>openEditor({id:bot.id,onSaved:edited})));
    roster.appendChild(row);
  }
  hydrateBotAvatars(roster);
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
  const merged=today.merged||[];
  if(merged.length)bits.push(merged.length+' branch'+(merged.length===1?'':'es')+' merged today');
  if(data.service) summary.appendChild(el('p','live-secondary drain-line',data.service.text));
  summary.appendChild(el('p','live-secondary',
    bits.join(' · ')||'The team is ready for its next assignment.'));
}
// The right panel speaks in the same plain sentences as the conversation: every
// branch line comes from the server's loop board (narrator.loop_board).
// A compact card: the task's id and name on one line with its track and stage, the
// narrator's line beneath it (one line, in full on hover), then the Bot, the time at this
// stage and the latest review's findings.
const STAGE_OF={gpt_bridge:'Review',fixer_bot:'Fix',chief_merge:'Merge',chief_of_staff:'Chief'};
function stageOf(entry) {
  if(entry.tone==='attention') return entry.state==='PAUSED'?'Needs you':'Blocked';
  if(entry.tone==='done') return entry.merged?'Merged':'Done';
  if(entry.state==='QUEUED') return 'Queued';
  return (entry.waiting?'Waiting: ':'')+(STAGE_OF[entry.adapter]||'Running');
}
function card({branch, track, stage, tone, line, bot, since:at, counts, reviews, urgent, integration}) {
  const row=el('div','live-item live-card is-'+tone+(urgent?' urgency':''));
  const [id,rest]=nameParts(branch);
  const head=el('div','live-card-head');
  head.appendChild(el('span','live-card-mark','')).setAttribute('aria-hidden','true');
  head.appendChild(el('strong','live-card-id',id));
  const name=el('span','live-card-name',rest||'');
  name.title=branch;
  head.appendChild(name);
  if(integration) head.appendChild(el('span','live-chip','integration'));
  if(track) head.appendChild(el('span','live-chip','Track '+track));
  head.appendChild(el('span','live-chip live-chip-stage',stage));
  row.appendChild(head);
  if(line){ const said=el('p','live-card-line',line); said.title=line; row.appendChild(said); }
  const meta=el('div','live-card-meta');
  const bits=[bot, at?'elapsed: '+duration(since(at)):'', reviews?reviews+' review'+(reviews===1?'':'s'):''].filter(Boolean);
  meta.appendChild(el('span','',bits.join(' · ')));
  if(counts){ const chips=el('span','live-card-findings'); chips.innerHTML=findings(counts); meta.appendChild(chips); }
  if(bits.length||counts) row.appendChild(meta);
  return row;
}
function opens(row, label, open) {
  row.classList.add('live-item-open');
  row.tabIndex=0;
  row.setAttribute('role','button');
  row.setAttribute('aria-label',label);
  row.addEventListener('click',open);
  row.addEventListener('keydown',e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); open(); } });
  return row;
}
const boardRow=(data,branch)=>(data.board?.tasks||[]).find(t=>t.branch===branch);
function loopRow(entry, urgent, data=latest) {
  // the whole card opens the branch's history: steps, reviews, findings, questions
  const task=boardRow(data,entry.branch);
  const names=Object.fromEntries((data.bots||[]).map(b=>[b.id,b.name]));
  const row=card({branch:entry.branch, track:task?.track, stage:stageOf(entry), tone:entry.tone, line:entry.line,
    bot:entry.bot?names[entry.bot]||entry.bot:'', since:entry.tone==='done'?'':entry.updated,
    counts:entry.series?.length?entry.series[entry.series.length-1]:null, reviews:entry.reviews, urgent,
    integration:entry.integration});
  // a branch waiting on the owner's answer leads to the question card first
  const question=cardFor(entry.branch);
  if(question) return opens(row, entry.branch+': go to the question waiting for you', ()=>goToCard(question.id)||openHistory(entry));
  return opens(row, entry.branch+': show its history in the loop', ()=>openHistory(entry));
}
// a change being made: no routine history yet, so the card opens the task list
function makingRow(task) {
  const make=task.stages.make;
  const row=card({branch:task.branch, track:task.track, stage:make.state==='running'?'Making':'Waiting: Make',
    tone:'active', line:'', bot:make.bot, since:make.since});
  return opens(row, task.branch+': open the task list', openTaskBoard);
}
const making=data=>(data.board?.tasks||[]).filter(t=>['running','waiting'].includes(t.stages.make.state));
// the conversation's open question cards (chat.js sends them; the bell counts the same list):
// a question whose run is parked rather than paused showed nowhere in Needs you (27 Nov 2026)
let openQuestions=[];
window.addEventListener('attention:decisions',e=>{
  openQuestions=e.detail?.cards||[];
  if(latest) renderAttention(latest);
});
function renderAttention(data) {
  const box=$('attentionFeed');box.replaceChildren();
  const questions=openQuestions;
  // a change whose Bot stopped before pushing holds its track until the owner says how to go on
  const stopped=(data.board?.tasks||[]).filter(t=>t.stages?.make?.state==='failed');
  const stuck=(data.loop||[]).filter(e=>e.tone==='attention');
  const waiting=Number(data.counts?.waiting||0);
  const machines=(data.attention||[]).filter(a=>a.kind==='unreachable');
  const paused=(data.attention||[]).filter(a=>a.kind==='paused');
  // a job that failed or was blocked and has not been done since: who, what, and the tool's reason
  const names=Object.fromEntries((data.bots||[]).map(b=>[b.id,b.name]));
  const failures=(data.attention||[]).filter(a=>a.kind==='failed'||a.kind==='blocked');
  const failed=failures.slice().reverse();
  const failLine=a=>{
    const j=a.job||{};
    const who=names[j.operator]||j.operator||((j.harness||'a tool')+' on '+(j.machine||'?'));
    return who+': '+(j.purpose||'job')+(j.branch?' on '+j.branch:'')+(a.kind==='failed'?' failed':' is blocked');
  };
  // the bell in the top bar counts the same things
  window.dispatchEvent(new CustomEvent('attention:items',{detail:{items:[
    ...stuck.map(e=>({text:e.branch+': '+(e.line||'needs attention'),target:'attentionFeed',branch:e.branch})),
    ...(waiting?[{text:waiting+' task'+(waiting===1?' is':'s are')+' waiting for your approval',target:'attentionFeed'}]:[]),
    ...stopped.map(s=>({text:s.branch+': stopped before pushing; tell the Chief of Staff how to go on',target:'attentionFeed',branch:s.branch})),
    ...paused.map(p=>({text:p.text,target:'attentionFeed'})),
    ...machines.map(m=>({text:m.machine+' is not answering; work there waits',target:'attentionFeed'})),
    ...failed.map(a=>({text:failLine(a),target:'attentionFeed'})),
  ]}}));
  if(!questions.length&&!stopped.length&&!stuck.length&&!waiting&&!machines.length&&!failed.length&&!paused.length){box.appendChild(empty('Nothing needs you right now.'));return;}
  for(const q of questions){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','','Question'+(q.branches?.[0]?' on '+q.branches[0]:'')+': '+q.text));
    box.appendChild(opens(row,'Go to the question in the conversation',()=>goToCard(q.id)));
  }
  for(const s of stopped){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',s.branch+': stopped before pushing'));
    row.appendChild(el('p','','Its track waits. Read the Bot\u2019s reason in the conversation and tell the Chief of Staff how to go on.'));
    box.appendChild(opens(row,s.branch+': open the task list',openTaskBoard));
  }
  for(const p of paused){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',p.text));
    if(p.since) row.appendChild(el('span','live-item-meta','elapsed: '+duration(since(p.since))));
    box.appendChild(row);
  }
  for(const entry of stuck) box.appendChild(loopRow(entry,true));   // waiting for you: always listed
  if(waiting){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',waiting+' task'+(waiting===1?' is':'s are')+' waiting for your approval'));
    box.appendChild(row);
  }
  overflowList(box,'failed',failed.map(a=>()=>{
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',failLine(a)));
    const why=el('p','',sentence(a.reason||'',220));
    why.title=a.reason||'';
    row.appendChild(why);
    if(a.job?.last_event?.utc) row.appendChild(el('span','live-item-meta','last activity, elapsed: '+duration(since(a.job.last_event.utc))));
    row.appendChild(closeButton('Close',[a],'Remove from Needs you. The task keeps its state and history.'));
    return row;
  }),data,()=>renderAttention(data));
  if(failures.length>1){
    const row=el('div','live-item');
    row.appendChild(el('span','live-item-meta',failures.length+' failed or blocked jobs'));
    row.appendChild(closeButton('Close all '+failures.length,failures,'Remove every failed or blocked job from Needs you. The tasks keep their state and history.'));
    box.appendChild(row);
  }
  overflowList(box,'machines',machines.map(item=>()=>{
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',item.machine+' is not answering; work there waits'));
    return row;
  }),data,()=>renderAttention(data));
}
// A list shows its first [web] visible_cards rows (Settings; 0 shows every row) and opens the rest
// from its "+N more" button; an opened list stays open across refreshes (owner, 12 Dec 2026: the
// cap is on the cards visible, the rest is in the overflow).  rows: functions that draw one row.
// Lanes at work or waiting for an event are never in it: they are always listed (owner, 12 Dec 2026).
const openLists=new Set();
function overflowList(box,name,rows,data,redraw) {
  const limit=Math.max(Number(data.visible_cards)||0,0);
  const open=!limit||openLists.has(name);
  for(const row of open?rows:rows.slice(0,limit)) box.appendChild(row());
  if(!limit||rows.length<=limit) return;
  const button=el('button','link-button live-more',open?'Show fewer':'+'+(rows.length-limit)+' more');
  button.type='button';button.setAttribute('aria-expanded',String(open));
  button.addEventListener('click',()=>{if(open)openLists.delete(name);else openLists.add(name);redraw();});
  box.appendChild(button);
}
// The owner closes failed or blocked jobs: they leave Needs you (and the watch) until the same
// kind of job on the branch fails again.
function closeButton(label,items,title) {
  const button=el('button','link-button',label);
  button.type='button';button.title=title;
  button.addEventListener('click',async()=>{
    button.disabled=true;
    try{ for(const a of items) await api('/api/operations/close/'+encodeURIComponent(a.job.id),{method:'POST'}); }
    catch(e){ button.disabled=false; button.textContent='Could not close: '+e.message; return; }
    refresh();
  });
  return button;
}
function renderRunning(data) {
  const box=$('runningFeed');box.replaceChildren();
  const active=(data.loop||[]).filter(e=>e.tone==='active');
  const made=making(data);
  // configured Bots only: a tool's machine (the reviewer) is not a team member
  const busy=(data.bots||data.operators||[]).filter(b=>b.configured&&b.status==='Working'
    &&!active.some(e=>e.bot===b.id)&&!made.some(t=>t.stages.make.bot_id===b.id));
  if(!active.length&&!made.length&&!busy.length){box.appendChild(empty('Nobody is working on anything right now.'));return;}
  const botRow=bot=>{
    const row=el('div','live-item');
    row.appendChild(el('strong','',bot.name));
    const line=el('p','');line.innerHTML=renderMarkdown(bot.activity||'Working').replace(/^<p>|<\/p>$/g,'');
    row.appendChild(line);
    return row;
  };
  // at work now: always listed
  for(const task of made) box.appendChild(makingRow(task));
  for(const entry of active) box.appendChild(loopRow(entry,false,data));
  for(const bot of busy) box.appendChild(botRow(bot));
}
function renderQueue(data) {
  const box=$('queueFeed');box.replaceChildren();
  const rest=(data.loop||[]).filter(e=>e.tone==='waiting'||e.tone==='done');
  $('loopClear').hidden=!rest.some(e=>e.tone==='done');
  // the change queue: how many wait to be made, and the next one in each track
  const planned=(data.board?.tasks||[]).filter(t=>t.state==='planned');
  if(planned.length){
    const next={};
    for(const t of planned) if(t.track&&!next[t.track]) next[t.track]=nameParts(t.branch)[0];
    const line=el('p','live-queue-line',planned.length+' change'+(planned.length===1?'':'s')+' queued'
      +(Object.keys(next).length?' · next: '+Object.entries(next).sort().map(([k,v])=>k+' '+v).join(', '):''));
    box.appendChild(opens(line,'Open the task list',openTaskBoard));
  }
  if(!rest.length){box.appendChild(empty((data.loop||[]).length?'Every branch in the loop is shown above.':'No branches in a routine yet. Ask the Chief of Staff to add one.'));return;}
  for(const entry of rest.filter(e=>e.tone==='waiting')) box.appendChild(loopRow(entry,false));   // waiting: always listed
  overflowList(box,'queue-done',rest.filter(e=>e.tone==='done').map(entry=>()=>loopRow(entry,false)),data,()=>renderQueue(data));
}
// Up next: the next change in each track of the queue (the board lists them in queue order),
// then other work waiting to be picked up.  A queued change names its branch before it is made,
// so the tasks below are only those without one.
function queuedChanges(data) { return (data.board?.tasks||[]).filter(t=>t.state==='planned'); }
function renderNext(data) {
  const box=$('nextFeed');box.replaceChildren();
  const planned=queuedChanges(data);
  const heads=[];   // the first queued change of each track
  const seen=new Set();
  for(const t of planned) if(!seen.has(t.track||'')){ seen.add(t.track||''); heads.push(t); }
  const next=(data.task_brief?.next||[]).filter(t=>!t.branch);
  if(!planned.length&&!next.length){box.appendChild(empty('Nothing else is queued.'));return;}
  overflowList(box,'next-tracks',heads.map(task=>()=>opens(card({branch:task.branch, track:task.track,
    stage:'Next', tone:'waiting', line:task.status}), task.branch+': open the task list', openTaskBoard)),data,()=>renderNext(data));
  if(planned.length>heads.length){
    const more=el('p','live-queue-line','+'+(planned.length-heads.length)+' more queued · open the task list');
    box.appendChild(opens(more,'Open the task list',openTaskBoard));
  }
  overflowList(box,'next-tasks',next.map(task=>()=>{
    const row=el('div','live-item');
    row.appendChild(el('strong','',sentence(task.title,125)));
    const yours=/owner/i.test(task.owner||'');
    row.appendChild(el('p','',yours?'Waiting for you':'Next for '+task.owner));
    return row;
  }),data,()=>renderNext(data));
}
function renderRoutines(list, service) {
  const box=$('routineFeed');box.replaceChildren();
  if(!list.length){box.appendChild(empty('No routines for this project.'));return;}
  for(const routine of list) {
    const row=el('div','routine-row');
    const text=el('div','routine-text');
    const title=el('span','routine-title',routine.title);
    if(routine.description) title.title=routine.description;
    text.append(title);
    const waiting=routine.queued?` · ${routine.queued} waiting`:'';
    const busy=routine.running?` · ${routine.running} in progress`:'';
    const held=service&&routine.on?` · ${service.routine}`:'';
    const state=el('span','routine-state',routine.state+busy+waiting+held);
    if(held) state.title=service.text;
    text.append(state);
    const label=el('label','switch');
    label.title=routine.available?(routine.on?'Pause this routine':'Switch this routine on'):'Disabled in the configuration';
    const box_=document.createElement('input');
    box_.type='checkbox';box_.checked=routine.on;box_.disabled=!routine.available;
    box_.setAttribute('aria-label',(routine.on?'Pause ':'Switch on ')+routine.title);
    box_.addEventListener('change',async()=>{
      box_.disabled=true;
      try{
        await api('/api/routines/'+encodeURIComponent(routine.id),{method:'PUT',body:{on:box_.checked}});
        window.dispatchEvent(new CustomEvent('ops:refresh'));
      }catch(err){
        box_.checked=!box_.checked;
        shown.delete('routines');
        row.querySelector('.routine-error')?.remove();
        text.append(el('span','routine-error','Could not switch: '+err.message));
      }
      finally{box_.disabled=!routine.available;}
    });
    label.append(box_,el('span','switch-track'));
    row.append(text,label);
    box.appendChild(row);
  }
}
async function refresh() {
  clearTimeout(handle);
  try{
    const project=currentProject();
    const suffix=project?'?project='+encodeURIComponent(project):'';
    latest=await api('/api/operations'+suffix);
    if(!chiefProfile) chiefProfile=await api('/api/chief').catch(()=>null);
    $('livePanel').classList.remove('is-offline');
    const bots=latest.bots||latest.operators||[];
    renderService(latest.service, latest.loop_off);
    if(changed('team',[bots,latest.service])) renderTeam(bots,latest.service);
    if(changed('summary',[latest.task_brief?.counts,latest.task_brief?.today,latest.today,latest.counts,latest.service])) updateSummary(latest);
    if(changed('attention',[latest.loop,latest.counts?.waiting,latest.attention,latest.board?.tasks?.map(t=>[t.branch,t.state,t.track])])) renderAttention(latest);
    if(changed('running',[latest.loop,bots,making(latest)])) renderRunning(latest);
    if(changed('queue',[latest.loop,latest.board?.tasks?.map(t=>[t.branch,t.state,t.track])])) renderQueue(latest);
    if(changed('next',[latest.task_brief?.next,queuedChanges(latest).map(t=>t.branch)])) renderNext(latest);
    renderFleet($('liveNetwork'),latest,chiefProfile);
    if($('netDialog').open) renderFleet($('liveNetworkLarge'),latest,chiefProfile,{size:'large'});
    updateLoopFlow(latest);
    const routines=await api('/api/routines'+suffix);
    if(changed('routines',[routines.routines,latest.service])) renderRoutines(routines.routines||[],latest.service);
  } catch(e){
    shown.clear();
    $('livePanel').classList.add('is-offline');
    $('liveSummary').textContent=e.status===401?
      'Open Settings and enter the access token.':'Could not read live status: '+e.message;
  }
  // a hidden tab asks nothing; it catches up when it is shown again
  handle=document.hidden?null:setTimeout(refresh,5000);
}
window.addEventListener('projectchange',()=>{shown.clear();refresh();});
// completed branches leave the panel; their histories and today's counts keep them
$('loopClear').addEventListener('click',async()=>{
  const project=currentProject();
  try{ await api('/api/loop/clear'+(project?'?project='+encodeURIComponent(project):''),{method:'POST'}); }
  catch(e){ $('liveSummary').textContent='Could not clear completed branches: '+e.message; return; }
  shown.clear();refresh();
});
$('chiefEdit').addEventListener('click',()=>openEditor({chief:true,onSaved:edited}));
$('tasksOpen').addEventListener('click',openTaskBoard);
$('questionsOpen').addEventListener('click',openQuestionLedger);
$('flowOpen').addEventListener('click',()=>openLoopFlow(latest||{}));
$('botAdd').addEventListener('click',()=>openEditor({onSaved:edited}));
// the live network, enlarged in a dialog; it follows the same refreshes while open
$('netEnlarge').addEventListener('click',()=>{
  $('netDialog').showModal();
  if(latest) renderFleet($('liveNetworkLarge'),latest,chiefProfile,{size:'large'});
});
$('netClose').addEventListener('click',()=>$('netDialog').close());
$('netDialog').addEventListener('click',e=>{ if(e.target===$('netDialog')) $('netDialog').close(); });
window.addEventListener('ops:refresh',refresh);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
initPaneResize(document.querySelector('.shell.team-workspace'));
refresh();
