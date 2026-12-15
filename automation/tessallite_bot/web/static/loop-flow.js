import { openBranches } from './routine-branches.js';
// tessallite-bot — the running loop as a flowchart (owner, 20 Nov 2026: "a new button at the
// right panel to display the flowchart graph of the running loop as popup dialogue box").
// Each routine that is switched on, or still has branches in it, is drawn with flow.js (the
// same picture as the Automation page); the branches now at each step sit on that step.
// A routine that takes change tasks from the queue starts with the step that makes the change
// (a Bot, before the first review), so the whole path of a task is on the chart.
// Each step that can bring the owner in shows that route first ("Needs your decision → You");
// the owner's box, the reasons and the limits in force are under the chart (owner, 21 Nov 2026:
// arrows from every such step into one box crossed the chart and could not be read).

import { api, esc, projectDialog } from './common.js';
import { startProcess } from './process-map.js';
import { renderFlow, words } from './flow.js';
import { nameParts } from './task-board.js';
import { currentProject } from './project-selector.js';

const MAKE = 'make_the_change';   // drawn as "Make the change"
let dialog = null;
const home=document.getElementById('flowHome');
const process=home.querySelector('[data-process]');
const assignments=document.querySelector('.dash-flow');
const showFlow=document.getElementById('showFlow');
const showAssignments=document.getElementById('showAssignments');
function view(flow) {
  home.hidden=!flow;
  assignments.hidden=flow;
  showFlow.setAttribute('aria-pressed',String(flow));
  showAssignments.setAttribute('aria-pressed',String(!flow));
  process.dispatchEvent(new Event('visibility'));
}
showFlow.onclick=()=>view(true);
showAssignments.onclick=()=>view(false);
let controller,updateProcess;
function mount(){
  controller?.abort();
  controller=new AbortController();
  const {signal}=controller;
  process.textContent='Loading loop activity…';
  updateProcess=null;
  startProcess(process,currentProject(),signal,()=>currentWork,{
    expand(){if(!dialog) openLoopFlow(currentWork);},
    reload:mount
  }).then(update=>{if(!signal.aborted){updateProcess=update;showRoutine();}}).catch(error=>{
    if(!signal.aborted) process.textContent='Unable to display activity. '+error.message;
  });
}

let currentWork = null;
let definitions = null;   // routines and tools change rarely: read once per opening

function marker(label, title, tone) { return { label, title, tone }; }

// the definition with the make step in front, when the routine has change tasks
function withMake(definition, tools, hasChanges) {
  if (!hasChanges) return definition;
  const fixer = tools.find(t => t.adapter === 'fixer_bot' && t.enabled !== false);
  return {
    ...definition,
    start_event: MAKE,
    steps: [{ event: MAKE, tool: fixer?.id || '', outcomes: { pushed: definition.start_event },
      task: 'A Bot takes the next change from its track in the queue, makes it on its branch and pushes it.' },
    ...definition.steps],
  };
}

// each step that can bring the owner in gets that route as its first ending; the step's own
// pause ending is the same route, so it is replaced
function withOwner(definition, owner) {
  const routes = owner?.routes?.[definition.id] || {};
  if (!Object.keys(routes).length) return definition;
  const steps = definition.steps.map(s => {
    if (!routes[s.event]) return s;
    const kept = Object.entries(s.outcomes || {}).filter(([, next]) => next !== '$pause');
    return { ...s, outcomes: { [routes[s.event]]: '$owner', ...Object.fromEntries(kept) } };
  });
  return { ...definition, steps };
}

function ownerNotes(owner, limits) {
  const notes = document.createElement('div');
  notes.className = 'loop-flow-notes';
  const reasons = (owner?.when_asked || []).map(r => `<li>${esc(r)}</li>`).join('');
  const rows = (limits || []).map(l =>
    `<tr><td>${esc(l.label)}</td><td>${esc(String(l.value))}${l.unit ? ' ' + esc(l.unit) : ''}</td></tr>`).join('');
  notes.innerHTML = (reasons ? `<section class="loop-flow-owner"><h4>${esc(owner.owner_box)}</h4>`
      + `<p>${esc(owner.owner_task)}</p><ul>${reasons}</ul></section>` : '')
    + (rows ? `<section><h4>Limits</h4><table class="loop-flow-limits"><tbody>${rows}</tbody></table></section>` : '');
  return notes;
}

function markersFor(id, data) {
  const at = {};
  const add = (event, m) => (at[event] ||= []).push(m);
  const names = Object.fromEntries((data.bots || []).map(b => [b.id, b.name]));
  for (const t of data.board?.tasks || []) {
    const make = t.stages?.make;
    if (t.routine !== id || !make || !['running', 'waiting'].includes(make.state)) continue;
    add(MAKE, marker(nameParts(t.branch)[0], `${t.branch}: ${t.status}`, 'active'));
  }
  for (const e of data.loop || []) {
    if (e.routine !== id || e.tone === 'done' || !e.step) continue;
    const who = e.bot ? ` (${names[e.bot] || e.bot})` : '';
    add(e.step, marker(nameParts(e.branch)[0], `${e.branch}${who}: ${e.line}`, e.tone));
  }
  return at;
}

function showRoutine() {
  if(!dialog || !definitions) return;
  const id=process.querySelector('[data-routine]')?.value;
  const selected=definitions.routines.find(r=>r.id===id);
  const summary=dialog.querySelector('[data-state]');
  const branches=dialog.querySelector('[data-routine-branches]');
  branches.hidden=!selected;
  summary.textContent=selected ? [selected.state,selected.running && selected.running+' in progress',
    selected.queued && selected.queued+' waiting',selected.on && currentWork?.service?.routine].filter(Boolean).join(' · ') : '';
  summary.title=selected?.description || '';
  branches.onclick=()=>openBranches(selected,currentProject());
}

function draw(data) {
  if (!dialog || !definitions || !dialog.querySelector('details').open) return;
  const body = dialog.querySelector('[data-body]');
  if (!data) { body.textContent = 'Live status unavailable. Waiting for the next update.'; return; }
  const on = new Set(definitions.routines.filter(r=>r.on).map(r=>r.id));
  const board = data.board?.tasks || [];
  const shown = definitions.list.filter(d => on.has(d.id) || (data.loop || []).some(e => e.routine === d.id && e.tone !== 'done'));
  if (!shown.length) { body.textContent = 'No routine is switched on for this project.'; return; }
  body.replaceChildren();
  for (const definition of shown) {
    const changes = board.some(t => t.routine === definition.id && t.stages?.make?.state !== 'none');
    const queued = board.filter(t => t.routine === definition.id && t.state === 'planned').length;
    const section = document.createElement('section');
    section.className = 'loop-flow-routine';
    section.innerHTML = `<h3>${esc(words(definition.id))}<span class="net-dialog-note">`
      + `${on.has(definition.id) ? 'switched on' : 'paused'}${queued ? ` · ${queued} changes queued` : ''}</span></h3>`;
    section.appendChild(renderFlow(withOwner(withMake(definition, definitions.tools, changes), definitions.owner),
      { tools: definitions.tools, markers: markersFor(definition.id, data) }));
    body.appendChild(section);
  }
  body.appendChild(ownerNotes(definitions.owner, definitions.limits));
}

export async function openLoopFlow(data) {
  if(dialog) return;
  currentWork = data;
  if(!controller) mount();
  const opened = document.createElement('dialog');
  dialog = opened;
  dialog.className = 'history-dialog loop-flow';
  dialog.setAttribute('aria-label', 'Loop flowchart');
  dialog.innerHTML = `<div class="net-dialog-head"><strong>Loop flowchart</strong>
      <span class="net-dialog-note" data-state></span>
      <button class="link-button" type="button" data-routine-branches hidden>Branches</button>
      <button class="btn" type="button" data-close>Close</button></div><div data-expanded></div>
      <details><summary>Configured paths, current branches and limits</summary><div data-body></div></details>`;
  document.body.appendChild(dialog);
  dialog.querySelector('[data-expanded]').append(process);
  const {signal} = projectDialog(opened);
  signal.addEventListener('abort', () => {
    if (dialog === opened) { home.append(process);
      dialog = null; definitions = null;
      process.dispatchEvent(new Event('visibility')); }
  });
  dialog.querySelector('details').ontoggle=()=>draw(currentWork);
  process.addEventListener('change',event=>{if(event.target.matches('[data-routine]')) showRoutine();},{signal});
  dialog.showModal();
  process.dispatchEvent(new Event('visibility'));
  try {
    const project = currentProject();
    const q = project ? '?project=' + encodeURIComponent(project) : '';
    const [scenarios, routines] = await Promise.all([api('/api/scenarios' + q, {signal}), api('/api/routines' + q, {signal})]);
    if (dialog !== opened || project !== currentProject()) return;
    definitions = { list: scenarios.definitions || [], tools: scenarios.tools || [],
      owner: scenarios.owner || null, limits: scenarios.limits || [],
      routines:routines.routines || [] };
    showRoutine();
    let refreshing=false;
    window.addEventListener('ops:branches',async()=>{
      if(refreshing) return;
      refreshing=true;
      try {
        const updated=await api('/api/routines'+q,{signal});
        if(signal.aborted) return;
        definitions.routines=updated.routines;
        showRoutine();
      } catch(error) {
        if(!signal.aborted) opened.querySelector('[data-state]').textContent=error.message;
      } finally {refreshing=false;}
    },{signal});
    draw(currentWork);
  } catch (err) {
    if (dialog === opened) dialog.querySelector('[data-body]').textContent = 'Could not read the routines: ' + err.message;
  }
}

// the panel's refresh calls this; the open chart follows the recorded work
export function updateLoopFlow(data) {
  currentWork = data;
  if(!data){
    controller?.abort();
    controller=null;
    updateProcess=null;
    process.textContent='Waiting for fleet data…';
    if(dialog) draw(null);
    return;
  }
  if(!controller) mount();
  updateProcess?.(data);
  draw(currentWork);
}
