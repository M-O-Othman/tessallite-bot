// Tessallite workspace: named Bot team, real work and evidence, one Chief of Staff chat.
// This module never manufactures progress or dispatches work.
import { api } from './common.js';
import { openHistory } from './loop-history.js';
import { goToCard, openJob } from './attention.js';
import { duration, openTaskBoard, since } from './task-board.js';
import { monitor } from './monitor.js';
import { currentProject } from './project-selector.js';
import { refreshReports, resetReports } from './fleet-reports.js';
import { dashboardInbox, resetDashboard } from './dashboard.js';
import { renderFleet } from './fleet-view.js';
import { openLoopFlow, updateLoopFlow } from './loop-flow.js';
import { openQuestionLedger } from './question-ledger.js';

const $ = (id) => document.getElementById(id);
let latest = null;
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
function opens(row, label, open) {
  row.classList.add('live-item-open');
  row.tabIndex=0;
  row.setAttribute('role','button');
  row.setAttribute('aria-label',label);
  row.addEventListener('click',open);
  row.addEventListener('keydown',e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); open(); } });
  return row;
}
// Decisions belong to the original conversation. A paused branch alone
// does not imply a question for the owner.
let openQuestions=[];
window.addEventListener('attention:decisions',e=>{
  const cards=e.detail?.cards||[];
  if(!changed('decisions',cards)) return;
  openQuestions=cards;
  if(latest) renderAttention(latest);
});
function renderAttention(data) {
  const box=$('attentionFeed');box.replaceChildren();
  const questions=openQuestions;
  // a change whose Bot stopped before pushing holds its track until the owner says how to go on
  const stopped=(data.board?.tasks||[]).filter(t=>t.stages?.make?.state==='failed');
  const stuck=(data.loop||[]).filter(e=>e.tone==='attention' &&
    !questions.some(q=>Number(q.id)===Number(e.decision_id) || (data.project && q.branches.includes(e.branch))));
  const approvals=(data.attention||[]).filter(a=>a.kind==='approval').map(a=>a.job);
  const waiting=approvals.length;
  const approvalTitle=job=>[!data.project && job.repository,job.branch||job.purpose||job.id,job.operator||job.harness].filter(Boolean).join(' · ');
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
  const decisions=questions.length+waiting;
  const issues=stopped.length+stuck.length+machines.length+failed.length+paused.length;
  dashboardInbox(questions,approvals,issues,failed[0]?.job);
  $('attentionCount').hidden=!decisions;
  $('attentionCount').textContent=String(decisions);
  $('attentionCount').title='Questions and approvals';
  $('issueCount').hidden=!issues;
  $('issueCount').textContent=issues+' issue'+(issues===1?'':'s');
  $('issueCount').title='Operational issues';
  $('inboxLink').setAttribute('aria-label',`Inbox, ${decisions} decisions and ${issues} operational issues`);
  box.append(el('h2','','Decisions'));
  if(!decisions) box.appendChild(empty('No questions or approvals waiting.'));
  for(const q of questions){
    const row=el('div','live-item urgency');
    row.dataset.question=q.id;
    row.appendChild(el('strong','','Question'+(q.branches?.[0]?' on '+q.branches[0]:'')+': '+q.text));
    box.appendChild(opens(row,'Go to the question in the conversation',()=>goToCard(q.id)));
  }
  for(const job of approvals){
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',approvalTitle(job)));
    row.appendChild(el('p','',[job.machine,job.purpose,'Review approval request'].filter(Boolean).join(' · ')));
    box.appendChild(opens(row,'Review '+approvalTitle(job),()=>openJob(job.plan_id)));
  }
  if(!issues) return;
  box.append(el('h2','','Operational issues'));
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
  for(const entry of stuck) {
    const row=el('div','live-item');
    row.append(el('strong','',entry.branch),el('p','',entry.line));
    box.appendChild(opens(row,'Open history for '+entry.branch,()=>openHistory(entry)));
  }
  overflowList(box,'failed',failed.map(a=>()=>{
    const row=el('div','live-item urgency');
    row.appendChild(el('strong','',failLine(a)));
    const why=el('p','',sentence(a.reason||'',220));
    why.title=a.reason||'';
    row.appendChild(why);
    if(a.job?.plan_id) {
      const report=el('button','link-button report-open','Open report');
      report.type='button';
      report.onclick=()=>openJob(a.job.plan_id);
      row.appendChild(report);
    }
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
function queuedChanges(data) { return (data.board?.tasks||[]).filter(t=>t.state==='planned'); }
function renderNext(data) {
  const box=$('nextFeed');box.replaceChildren();
  const planned=queuedChanges(data);
  const heads=[];   // the first queued change of each track
  const seen=new Set();
  for(const t of planned) {
    const key=JSON.stringify([t.project,t.track]);
    if(!seen.has(key)){ seen.add(key); heads.push(t); }
  }
  const next=(data.task_brief?.next||[]).filter(t=>!t.branch);
  if(!planned.length&&!next.length){box.appendChild(empty('Nothing else is queued.'));return;}
  overflowList(box,'next-tracks',heads.map(task=>()=>{
    const row=el('div','live-item');
    row.append(el('strong','',[!data.project && task.project,task.branch].filter(Boolean).join(' / ')),
      el('p','',[task.track,task.status].filter(Boolean).join(' · ')));
    return opens(row,task.branch+': open the task list',openTaskBoard);
  }),data,()=>renderNext(data));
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
function clearFleet() {
  latest=null;
  resetDashboard();
  resetReports();
  $('liveNetworkLarge').scrollTop=0;
  shown.clear();
  openLists.clear();
  renderService(null,null);
  $('loopClear').hidden=true;
  $('liveSummary').textContent='Loading current work…';
  for(const id of ['liveNetworkLarge',
                   'attentionFeed','nextFeed']) $(id).replaceChildren();
  $('liveNetworkLarge').textContent='Loading work…';
  $('inboxLink').removeAttribute('aria-label');
  $('attentionCount').hidden=$('issueCount').hidden=true;
  $('attentionFeed').textContent='Reading decisions…';
  updateLoopFlow(null);
}

async function readFleet({suffix,signal,stale}) {
  try {
    const snapshot=await api('/api/operations'+suffix+(suffix?'&':'?')+'live=true',{signal});
    if(stale()) return;
    if(!chiefProfile){
      const profile=await api('/api/chief',{signal}).catch(()=>null);
      if(stale()) return;
      chiefProfile=profile;
    }
    latest=snapshot;
    $('livePanel').classList.remove('is-offline');
    renderService(latest.service, latest.loop_off);
    if(changed('summary',[latest.task_brief?.counts,latest.task_brief?.today,latest.today,latest.counts,latest.service])) updateSummary(latest);
    if(changed('attention',[latest.loop,latest.counts?.waiting,latest.attention,latest.board?.tasks?.map(t=>[t.project,t.branch,t.state,t.track])])) renderAttention(latest);
    $('loopClear').hidden=!(latest.loop||[]).some(e=>e.tone==='done');
    if(changed('next',[latest.task_brief?.next,queuedChanges(latest).map(t=>t.branch)])) renderNext(latest);
    renderFleet($('liveNetworkLarge'),latest,chiefProfile);
    updateLoopFlow(latest);
    await refreshReports({suffix,signal,stale});
    if(stale()) return;
    window.dispatchEvent(new Event("ops:branches"));
  } catch(e){
    if(stale()) return;
    clearFleet();
    resetDashboard('Fleet unavailable. Reconnecting…');
    $('livePanel').classList.add('is-offline');
    for(const id of ['liveNetworkLarge','attentionFeed','jobReports','resultReports']) {
      $(id).textContent='Fleet data unavailable. Reconnecting…';
    }
    $('liveSummary').textContent=e.status===401?
      'Open Environment setup and enter the access token.':'Could not read live status: '+e.message;
  }
}
const refresh = monitor(readFleet, clearFleet);
// completed branches leave the panel; their histories and today's counts keep them
$('loopClear').addEventListener('click',async()=>{
  const project=currentProject();
  try{ await api('/api/loop/clear'+(project?'?project='+encodeURIComponent(project):''),{method:'POST'}); }
  catch(e){ $('liveSummary').textContent='Could not clear completed branches: '+e.message; return; }
  shown.clear();refresh();
});
$('tasksOpen').addEventListener('click',openTaskBoard);
$('questionsOpen').addEventListener('click',openQuestionLedger);
$('flowOpen').onclick=()=>openLoopFlow(latest||{});
refresh();
