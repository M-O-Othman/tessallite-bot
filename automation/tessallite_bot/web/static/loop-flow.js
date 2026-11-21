// tessallite-bot — the running loop as a flowchart (owner, 20 Nov 2026: "a new button at the
// right panel to display the flowchart graph of the running loop as popup dialogue box").
// Each routine that is switched on, or still has branches in it, is drawn with flow.js (the
// same picture as the Automation page); the branches now at each step sit on that step.
// A routine that takes change tasks from the queue starts with the step that makes the change
// (a Bot, before the first review), so the whole path of a task is on the chart.
// Each step that can bring the owner in shows that route first ("Needs your decision → You");
// the owner's box, the reasons and the limits in force are under the chart (owner, 21 Nov 2026:
// arrows from every such step into one box crossed the chart and could not be read).

import { api, esc } from './common.js';
import { renderFlow, words } from './flow.js';
import { nameParts } from './task-board.js';
import { currentProject } from './project-selector.js';

const MAKE = 'make_the_change';   // drawn as "Make the change"
let dialog = null;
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

function draw(data) {
  if (!dialog || !definitions) return;
  const body = dialog.querySelector('[data-body]');
  const on = new Set(definitions.on);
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
  dialog = document.createElement('dialog');
  dialog.className = 'history-dialog loop-flow';
  dialog.setAttribute('aria-label', 'Loop flowchart');
  dialog.innerHTML = `<div class="net-dialog-head"><strong>Loop flowchart</strong>
      <span class="net-dialog-note">Each step with the branches at it now. Lit: work there now.</span>
      <button class="btn" type="button" data-close>Close</button></div><div data-body>Loading the routines…</div>`;
  document.body.appendChild(dialog);
  const gone = () => { dialog?.remove(); dialog = null; definitions = null; };
  dialog.querySelector('[data-close]').addEventListener('click', () => { dialog.close(); gone(); });
  dialog.addEventListener('cancel', gone);
  dialog.addEventListener('click', (e) => { if (e.target === dialog) { dialog.close(); gone(); } });
  dialog.showModal();
  try {
    const project = currentProject();
    const q = project ? '?project=' + encodeURIComponent(project) : '';
    const [scenarios, routines] = await Promise.all([api('/api/scenarios' + q), api('/api/routines' + q)]);
    if (!dialog) return;
    definitions = { list: scenarios.definitions || [], tools: scenarios.tools || [],
      owner: scenarios.owner || null, limits: scenarios.limits || [],
      on: (routines.routines || []).filter(r => r.on).map(r => r.id) };
    draw(data);
  } catch (err) {
    if (dialog) dialog.querySelector('[data-body]').textContent = 'Could not read the routines: ' + err.message;
  }
}

// the panel's refresh calls this; the open chart follows the recorded work
export function updateLoopFlow(data) { if (dialog?.open) draw(data); }
