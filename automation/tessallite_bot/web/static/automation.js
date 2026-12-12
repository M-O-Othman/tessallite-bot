// The Automation page: each routine drawn as a flow.  Select a box to change its step;
// with no box selected the side panel holds the routine's settings.  Nothing is saved
// until Save, and every save goes through the same check as the configuration file.
import { api, esc, initTheme } from './common.js';
import { ENDS, renderFlow, words } from './flow.js';
import { initToolLibrary, renderToolList } from './tool-library.js';

const get = id => document.getElementById(id);
let state = { definitions: [], projects: [], runs: [], tools: [], catalogue: { tools: [] } };
let draft = null;        // the routine being edited
let savedId = null;      // its name as saved (null for a new routine)
let selected = null;     // the selected step's event
let dirty = false;

function notice(message, error = false) {
  const box = get('routineNotice');
  box.textContent = message;
  box.className = message ? (error ? 'notice notice-error' : 'notice') : '';
}
const clone = value => JSON.parse(JSON.stringify(value));
const stepOf = event => draft.steps.find(s => s.event === event);
const toolOf = id => state.catalogue.tools.find(t => t.id === id);

function blank() {
  return { id: '', enabled: true, projects: state.projects.length === 1 ? [state.projects[0].id] : [],
    description: '', integration_branch: null, policy: null, max_fixers: null,
    start_event: 'first_step', steps: [{ event: 'first_step', task: '', tool: '', outcomes: {} }] };
}

function changedDraft() { dirty = true; drawFlow(); renderList(); }

// ------------------------------------------------------------------ routine list
function renderList() {
  const host = get('routineList');
  host.replaceChildren();
  for (const d of state.definitions) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'routine-pick' + (d.id === savedId ? ' is-current' : '');
    b.innerHTML = `<strong>${esc(words(d.id))}</strong><span>${esc(d.steps.length)} steps · ${esc(d.projects.join(', ') || 'no project')}</span>`;
    if (d.id === savedId && dirty) b.querySelector('span').textContent += ' · unsaved';
    b.addEventListener('click', () => open(d.id));
    host.appendChild(b);
  }
  if (!state.definitions.length) host.innerHTML = '<p class="routine-empty">No routines yet.</p>';
}

function open(id) {
  if (dirty) { notice('This routine has unsaved changes: Save or Discard changes first.', true); return; }
  const found = state.definitions.find(d => d.id === id);
  draft = found ? clone(found) : blank();
  savedId = found ? found.id : null;
  selected = null; dirty = false;
  get('routineName').value = draft.id;
  get('routineName').disabled = Boolean(savedId);
  notice('');
  drawFlow(); renderInspector(); renderList(); showRuns();
}

// ------------------------------------------------------------------ canvas
function drawFlow() {
  const host = get('routineFlow');
  host.replaceChildren(renderFlow(draft, {
    tools: state.catalogue.tools, selected,
    onSelect: event => { selected = selected === event ? null : event; drawFlow(); renderInspector(); },
  }));
}

// ------------------------------------------------------------------ side panel
function field(label, control, help = '') {
  return `<label class="routine-field"><span>${label}</span>${control}${help ? `<small>${help}</small>` : ''}</label>`;
}
function targetOptions(current) {
  const steps = draft.steps.map(s => `<option value="${esc(s.event)}"${s.event === current ? ' selected' : ''}>${esc(words(s.event))}</option>`);
  const ends = Object.entries(ENDS).map(([k, v]) => `<option value="${k}"${k === current ? ' selected' : ''}>End: ${v}</option>`);
  return `<option value=""${current ? '' : ' selected'}>Choose where it leads</option>${steps.join('')}${ends.join('')}`;
}

function renderInspector() {
  const host = get('routineInspector');
  const step = selected && stepOf(selected);
  host.innerHTML = step ? stepPanel(step) : settingsPanel();
  (step ? wireStep : wireSettings)(host, step);
}

function stepPanel(step) {
  const tool = toolOf(step.tool);
  const fixed = tool ? tool.outcomes : [];
  const tools = state.catalogue.tools.map(t => `<option value="${esc(t.id)}"${t.id === step.tool ? ' selected' : ''}>${esc(t.label)}${t.enabled ? '' : ' (disabled)'}</option>`).join('');
  const rows = Object.entries(step.outcomes).map(([name, next], i) => `
    <div class="outcome-row" data-row="${i}">
      ${fixed.length
        ? `<select data-outcome-name aria-label="Outcome">${fixed.map(o => `<option${o === name ? ' selected' : ''} value="${esc(o)}">${esc(words(o))}</option>`).join('')}</select>`
        : `<input type="text" data-outcome-name value="${esc(name)}" aria-label="Outcome name" placeholder="e.g. needs_fix">`}
      <span aria-hidden="true">leads to</span>
      <select data-outcome-target aria-label="Leads to">${targetOptions(next)}</select>
      <button type="button" class="btn" data-outcome-remove aria-label="Remove this outcome">Remove</button>
    </div>`).join('');
  return `<h2>${esc(words(step.event))}</h2>
    ${step.event === draft.start_event ? '<p class="routine-hint">The routine starts here.</p>' : ''}
    ${field('Step name', `<input type="text" data-step-name value="${esc(step.event)}">`, 'Letters, digits, - and _.')}
    ${field('Task', `<textarea class="input" data-step-task rows="4" placeholder="What must happen in this step?">${esc(step.task)}</textarea>`)}
    ${field('Done by', `<select data-step-tool><option value="">Choose a tool or Bot</option>${tools}</select>`,
      tool ? esc(tool.description) : 'The tools are listed under Tools below.')}
    <div class="routine-field"><span>Outcomes</span>
      ${rows || '<small>No outcomes yet: add one so the step leads somewhere.</small>'}
      <button type="button" class="btn" data-outcome-add${fixed.length && Object.keys(step.outcomes).length >= fixed.length ? ' disabled' : ''}>Add outcome</button>
      ${fixed.length ? `<small>${esc(tool.label)} reports ${fixed.map(words).join(' or ')}.</small>` : '<small>A Chief of Staff step names its own outcomes.</small>'}
    </div>
    <div class="routine-step-actions">
      ${step.event === draft.start_event ? '' : '<button type="button" class="btn" data-step-start>Start here</button>'}
      <button type="button" class="btn btn-danger" data-step-delete>Delete step</button>
      <button type="button" class="btn" data-step-close>Routine settings</button>
    </div>`;
}

function wireStep(host, step) {
  const q = sel => host.querySelector(sel);
  q('[data-step-name]').addEventListener('change', e => {
    const name = e.target.value.trim();
    if (!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(name) || (name !== step.event && stepOf(name))) {
      notice('A step name starts with a letter, uses letters, digits, - or _, and is unique.', true);
      e.target.value = step.event; return;
    }
    for (const s of draft.steps) for (const [o, n] of Object.entries(s.outcomes)) if (n === step.event) s.outcomes[o] = name;
    if (draft.start_event === step.event) draft.start_event = name;
    if (draft.policy?.integration_start_event === step.event) draft.policy.integration_start_event = name;
    step.event = name; selected = name;
    changedDraft(); renderInspector();
  });
  q('[data-step-task]').addEventListener('input', e => { step.task = e.target.value; dirty = true; });
  q('[data-step-task]').addEventListener('change', () => changedDraft());
  q('[data-step-tool]').addEventListener('change', e => {
    step.tool = e.target.value;
    const fixed = toolOf(step.tool)?.outcomes || [];
    if (fixed.length) {   // keep the targets of outcomes the new tool also reports
      const kept = {};
      for (const o of fixed) if (step.outcomes[o] !== undefined) kept[o] = step.outcomes[o];
      step.outcomes = kept;
    }
    changedDraft(); renderInspector();
  });
  host.querySelectorAll('.outcome-row').forEach(row => {
    const names = Object.keys(step.outcomes);
    const name = names[Number(row.dataset.row)];
    row.querySelector('[data-outcome-name]').addEventListener('change', e => {
      const fresh = e.target.value.trim();
      if (!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(fresh) || (fresh !== name && step.outcomes[fresh] !== undefined)) {
        notice('An outcome name starts with a letter and is unique within its step.', true);
        e.target.value = name; return;
      }
      const rebuilt = {};
      for (const [k, v] of Object.entries(step.outcomes)) rebuilt[k === name ? fresh : k] = v;
      step.outcomes = rebuilt;
      changedDraft(); renderInspector();
    });
    row.querySelector('[data-outcome-target]').addEventListener('change', e => {
      step.outcomes[name] = e.target.value; changedDraft();
    });
    row.querySelector('[data-outcome-remove]').addEventListener('click', () => {
      delete step.outcomes[name]; changedDraft(); renderInspector();
    });
  });
  q('[data-outcome-add]').addEventListener('click', () => {
    const fixed = toolOf(step.tool)?.outcomes || [];
    const unused = fixed.find(o => step.outcomes[o] === undefined);
    let name = unused;
    for (let i = 1; !name; i++) if (step.outcomes['outcome_' + i] === undefined) name = 'outcome_' + i;
    step.outcomes[name] = '';
    changedDraft(); renderInspector();
  });
  q('[data-step-start]')?.addEventListener('click', () => { draft.start_event = step.event; changedDraft(); renderInspector(); });
  q('[data-step-delete]').addEventListener('click', () => {
    if (draft.steps.length === 1) { notice('A routine needs at least one step.', true); return; }
    draft.steps = draft.steps.filter(s => s !== step);
    for (const s of draft.steps) for (const [o, n] of Object.entries(s.outcomes)) if (n === step.event) s.outcomes[o] = '';
    if (draft.start_event === step.event) draft.start_event = draft.steps[0].event;
    selected = null; changedDraft(); renderInspector();
    notice('Step deleted. Outcomes that led to it now need a new destination.');
  });
  q('[data-step-close]').addEventListener('click', () => { selected = null; drawFlow(); renderInspector(); });
}

function settingsPanel() {
  const projects = state.projects.map(p => `<label class="check"><input type="checkbox" data-project="${esc(p.id)}"${draft.projects.includes(p.id) ? ' checked' : ''}> ${esc(p.label)}</label>`).join('');
  const starts = draft.steps.map(s => `<option value="${esc(s.event)}"${s.event === draft.start_event ? ' selected' : ''}>${esc(words(s.event))}</option>`).join('');
  return `<h2>Routine settings</h2>
    <p class="routine-hint">Select a step in the flow to change it.</p>
    ${field('What it is for', `<textarea class="input" data-description rows="3">${esc(draft.description || '')}</textarea>`)}
    <div class="routine-field"><span>Projects</span>${projects || '<small>No projects configured.</small>'}</div>
    ${field('Starts at', `<select data-start>${starts}</select>`)}
    ${field('Integration branch', `<input type="text" data-integration value="${esc(draft.integration_branch || '')}" placeholder="Only for routines that merge branches">`)}
    <details class="routine-advanced"><summary>Advanced</summary>
      <p class="routine-hint">Bots fixing at once: ${esc(draft.max_fixers ?? 'every free Bot')}. Change it under
        <a href="/settings#limits" target="_top">Setup, Loop, Limits and pacing</a>.</p>
      <label class="check"><input type="checkbox" data-enabled${draft.enabled ? ' checked' : ''}> Allowed to run at all</label>
      <p class="routine-hint">Off: the routine cannot be switched on in the workspace. On: the workspace switch starts and pauses it.</p>
      ${field('Rules (JSON)', `<textarea class="input code-small" data-policy rows="8" spellcheck="false">${esc(draft.policy ? JSON.stringify(draft.policy, null, 2) : '')}</textarea>`,
        'Which findings block, which outcomes approve or waive, and the fallback. Leave empty for none.')}
    </details>`;
}

function wireSettings(host) {
  const q = sel => host.querySelector(sel);
  q('[data-description]').addEventListener('change', e => { draft.description = e.target.value; changedDraft(); });
  host.querySelectorAll('[data-project]').forEach(box => box.addEventListener('change', () => {
    draft.projects = [...host.querySelectorAll('[data-project]:checked')].map(b => b.dataset.project);
    changedDraft();
  }));
  q('[data-start]')?.addEventListener('change', e => { draft.start_event = e.target.value; changedDraft(); });
  q('[data-integration]').addEventListener('change', e => { draft.integration_branch = e.target.value.trim() || null; changedDraft(); });
  q('[data-enabled]').addEventListener('change', e => { draft.enabled = e.target.checked; changedDraft(); });
  q('[data-policy]').addEventListener('change', e => {
    try { draft.policy = e.target.value.trim() ? JSON.parse(e.target.value) : null; changedDraft(); notice(''); }
    catch (err) { notice('The rules are not valid JSON: ' + err.message, true); }
  });
}

// ------------------------------------------------------------------ toolbar
get('stepAdd').addEventListener('click', () => {
  let n = draft.steps.length + 1;
  while (stepOf('step_' + n)) n++;
  draft.steps.push({ event: 'step_' + n, task: '', tool: '', outcomes: {} });
  selected = 'step_' + n;
  changedDraft(); renderInspector();
  notice('Step added. Choose who does it, then point an outcome of another step at it.');
});
get('routineNew').addEventListener('click', () => {
  if (dirty) { notice('This routine has unsaved changes: Save or Discard changes first.', true); return; }
  open(null); get('routineName').focus();
});
get('routineDiscard').addEventListener('click', () => { dirty = false; open(savedId); notice('Changes discarded.'); });
get('routineName').addEventListener('change', e => { draft.id = e.target.value.trim(); dirty = true; });
get('routineSave').addEventListener('click', async () => {
  const name = savedId || get('routineName').value.trim();
  const unlinked = Object.entries(Object.fromEntries(draft.steps.map(s => [s.event, s.outcomes])))
    .flatMap(([event, outs]) => Object.entries(outs).filter(([, n]) => !n).map(([o]) => `${words(event)}: ${words(o)}`));
  if (!name) { notice('Give the routine a name first.', true); get('routineName').focus(); return; }
  if (unlinked.length) { notice('Choose where these outcomes lead: ' + unlinked.join(', ') + '.', true); return; }
  try {
    const saved = await api('/api/scenarios/' + encodeURIComponent(name), { method: 'PUT', body: { ...draft, id: undefined } });
    dirty = false;
    await refresh();
    open(saved.definition.id);
    notice('Saved. Switch it on or off in the workspace\'s Routines panel, or ask the Chief of Staff.');
  } catch (err) { notice(err.message, true); }
});

// ------------------------------------------------------------------ branches
// Open runs (at work or waiting) are always listed; finished ones show [web] visible_cards rows and
// open the rest from "+N more" (owner, 12 Dec 2026).
const FINISHED = new Set(['DONE', 'SUPERSEDED']);
let finishedOpen = false;
function showRuns() {
  const host = get('scenarioRuns');
  const relevant = state.runs.filter(r => r.scenario === savedId);
  host.replaceChildren();
  if (!savedId) { host.textContent = 'Save the routine before adding branches.'; return; }
  if (!relevant.length) { host.textContent = 'No branches in this routine.'; return; }
  const ended = relevant.filter(r => FINISHED.has(r.state));
  const limit = Math.max(Number(state.visible_cards) || 0, 0);
  const extra = limit ? Math.max(ended.length - limit, 0) : 0;
  const shown = [...relevant.filter(r => !FINISHED.has(r.state)), ...(extra && !finishedOpen ? ended.slice(0, limit) : ended)];
  for (const run of shown) {
    const row = document.createElement('div');
    row.className = 'scenario-run';
    row.innerHTML = `<strong>${esc(run.subject)}</strong><span>${esc(words(run.event))}</span><span class="scenario-state">${esc(run.state)}</span>`;
    host.appendChild(row);
  }
  if (!extra) return;
  const more = document.createElement('button');
  more.type = 'button'; more.className = 'link-button live-more';
  more.textContent = finishedOpen ? 'Show fewer' : `+${extra} more`;
  more.setAttribute('aria-expanded', String(finishedOpen));
  more.addEventListener('click', () => { finishedOpen = !finishedOpen; showRuns(); });
  host.appendChild(more);
}
get('scenarioEnroll').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    if (!savedId) throw Error('Save the routine before adding a branch.');
    const run = await api('/api/scenarios/enroll', { method: 'POST', body: {
      scenario: savedId, project: draft.projects[0] || '', branch: get('scenarioBranch').value.trim(),
      sha: get('scenarioSha').value.trim() || null } });
    notice('Branch ' + run.subject + ' queued. It starts at its turn while the routine is switched on.');
    get('scenarioBranch').value = ''; get('scenarioSha').value = '';
    await refresh();
  } catch (err) { notice(err.message, true); }
});

async function refresh() {
  try {
    state = await api('/api/scenarios');
    renderToolList(state.tools);
    renderList(); showRuns();
  } catch (err) { notice(err.message, true); }
}

const params = new URLSearchParams(location.search);
// inside Setup (Loop, Routines) the page's own header is left out
if (params.get('embedded')) document.body.classList.add('is-embedded');
initTheme(null);
initToolLibrary({ notice, onChange: async () => { await refresh(); if (draft) { drawFlow(); renderInspector(); } } });
refresh().then(() => {
  const wanted = params.get('routine');
  open(state.definitions.some(d => d.id === wanted) ? wanted : state.definitions[0]?.id ?? null);
});
setInterval(async () => {
  if (document.hidden) return;
  try { const updated = await api('/api/scenarios'); state.runs = updated.runs; state.visible_cards = updated.visible_cards; showRuns(); } catch (e) { /* keep the last view */ }
}, 5000);
