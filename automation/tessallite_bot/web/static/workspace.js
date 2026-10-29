// Tessallite workspace: named Bot team, real work and evidence, one Chief of Staff chat.
// This module never manufactures progress or dispatches work.
import { api, esc } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars, runtimeLine } from './avatars.js';
import { openEditor } from './bot-editor.js';
import { cardChart, openHistory } from './loop-history.js';
import { currentProject } from './project-selector.js';
import { renderMarkdown } from './markdown.js';
import { renderNetwork } from './live-network.js';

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
function renderTeam(ops) {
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
  summary.appendChild(el('p','live-secondary',
    bits.join(' · ')||'The team is ready for its next assignment.'));
}
// The right panel speaks in the same plain sentences as the conversation: every
// branch line comes from the server's loop board (narrator.loop_board).
function loopRow(entry, urgent) {
  // the whole card opens the branch's history: steps, reviews, findings, questions
  const row=el('div','live-item live-item-open'+(urgent?' urgency':''));
  row.tabIndex=0;
  row.setAttribute('role','button');
  row.setAttribute('aria-label',entry.branch+': show its history in the loop');
  const head=el('strong','',entry.branch);
  if(entry.integration) head.appendChild(el('span','role-badge live-tag','integration'));
  if(entry.tone==='done') head.appendChild(el('span','role-badge live-tag is-done',entry.merged?'completed and merged':'completed'));
  row.appendChild(head);
  row.appendChild(el('p','',entry.line));
  if(entry.reviews) row.appendChild(el('span','live-item-meta','Reviewed '+entry.reviews+' time'+(entry.reviews===1?'':'s')));
  const chart=cardChart(entry.series);
  if(chart) row.appendChild(chart);
  const open=()=>openHistory(entry);
  row.addEventListener('click',open);
  row.addEventListener('keydown',e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); open(); } });
  return row;
}
function renderAttention(data) {
  const box=$('attentionFeed');box.replaceChildren();
  const stuck=(data.loop||[]).filter(e=>e.tone==='attention');
  const waiting=Number(data.counts?.waiting||0);
  const machines=(data.attention||[]).filter(a=>a.kind==='unreachable');
  // the bell in the top bar counts the same things
  window.dispatchEvent(new CustomEvent('attention:items',{detail:{items:[
    ...stuck.map(e=>({text:e.branch+': '+(e.line||'needs attention'),target:'attentionFeed'})),
    ...(waiting?[{text:waiting+' task'+(waiting===1?' is':'s are')+' waiting for your approval',target:'attentionFeed'}]:[]),
    ...machines.map(m=>({text:m.machine+' is not answering; work there waits',target:'attentionFeed'})),
  ]}}));
  if(!stuck.length&&!waiting&&!machines.length){box.appendChild(empty('Nothing needs you right now.'));return;}
  for(const entry of stuck.slice(0,5)) box.appendChild(loopRow(entry,true));
  if(waiting){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',waiting+' task'+(waiting===1?' is':'s are')+' waiting for your approval'));
    box.appendChild(row);
  }
  for(const item of machines.slice(0,3)){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',item.machine+' is not answering; work there waits'));
    box.appendChild(row);
  }
}
function renderRunning(data) {
  const box=$('runningFeed');box.replaceChildren();
  const active=(data.loop||[]).filter(e=>e.tone==='active');
  // configured Bots only: a tool's machine (the reviewer) is not a team member
  const busy=(data.bots||data.operators||[]).filter(b=>b.configured&&b.status==='Working'&&!active.some(e=>e.bot===b.id));
  if(!active.length&&!busy.length){box.appendChild(empty('Nobody is working on anything right now.'));return;}
  for(const entry of active.slice(0,5)) box.appendChild(loopRow(entry,false));
  for(const bot of busy.slice(0,4)){
    const row=el('div','live-item');
    row.appendChild(el('strong','',bot.name));
    const line=el('p','');line.innerHTML=renderMarkdown(bot.activity||'Working').replace(/^<p>|<\/p>$/g,'');
    row.appendChild(line);
    box.appendChild(row);
  }
}
function renderQueue(data) {
  const box=$('queueFeed');box.replaceChildren();
  const rest=(data.loop||[]).filter(e=>e.tone==='waiting'||e.tone==='done');
  $('loopClear').hidden=!rest.some(e=>e.tone==='done');
  if(!rest.length){box.appendChild(empty((data.loop||[]).length?'Every branch in the loop is shown above.':'No branches in a routine yet. Ask the Chief of Staff to add one.'));return;}
  for(const entry of rest.slice(0,8)) box.appendChild(loopRow(entry,false));
}
function renderNext(data) {
  const box=$('nextFeed');box.replaceChildren();
  const next=(data.task_brief?.next||[]).filter(t=>!t.branch).slice(0,4);
  if(!next.length){box.appendChild(empty('Nothing else is queued.'));return;}
  for(const task of next){
    const row=el('div','live-item');
    row.appendChild(el('strong','',sentence(task.title,125)));
    const yours=/owner/i.test(task.owner||'');
    row.appendChild(el('p','',yours?'Waiting for you':'Next for '+task.owner));
    box.appendChild(row);
  }
}
function renderRoutines(list) {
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
    text.append(el('span','routine-state',routine.state+busy+waiting));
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
    if(changed('team',bots)) renderTeam(bots);
    if(changed('summary',[latest.task_brief?.counts,latest.task_brief?.today,latest.today,latest.counts])) updateSummary(latest);
    if(changed('attention',[latest.loop,latest.counts?.waiting,latest.attention])) renderAttention(latest);
    if(changed('running',[latest.loop,bots])) renderRunning(latest);
    if(changed('queue',latest.loop)) renderQueue(latest);
    if(changed('next',latest.task_brief?.next)) renderNext(latest);
    renderNetwork($('liveNetwork'),latest,chiefProfile);
    if($('netDialog').open) renderNetwork($('liveNetworkLarge'),latest,chiefProfile,{size:'large'});
    const routines=await api('/api/routines'+suffix);
    if(changed('routines',routines.routines)) renderRoutines(routines.routines||[]);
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
$('botAdd').addEventListener('click',()=>openEditor({onSaved:edited}));
// the live network, enlarged in a dialog; it follows the same refreshes while open
$('netEnlarge').addEventListener('click',()=>{
  $('netDialog').showModal();
  if(latest) renderNetwork($('liveNetworkLarge'),latest,chiefProfile,{size:'large'});
});
$('netClose').addEventListener('click',()=>$('netDialog').close());
$('netDialog').addEventListener('click',e=>{ if(e.target===$('netDialog')) $('netDialog').close(); });
window.addEventListener('ops:refresh',refresh);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
refresh();
