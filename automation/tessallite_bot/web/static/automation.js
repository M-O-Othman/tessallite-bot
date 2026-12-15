import { iconButton } from './controls.js';
import { editTemplates } from './personal-templates.js';
import { stepTemplates, supportsProjects } from './step-templates.js';
import { insertDialog } from './loop-insert.js';
// The Automation page: each routine drawn as a flow.  Select a box to change its step;
// with no box selected the side panel holds the routine's settings.  Nothing is saved
// until Save, and every save goes through the same check as the configuration file.
import { api, esc, initTheme } from './common.js';
import { createCanvas } from './loop-canvas.js';
import { walk, problems } from './loop-walk.js';
import { words } from './flow.js';
import { initToolLibrary, renderToolList } from './tool-library.js';

const get = id => document.getElementById(id);
let state = { definitions: [], projects: [], tools: [], catalogue: { tools: [] } };
let draft = null;        // the routine being edited
let savedId = null;      // its name as saved (null for a new routine)
let selected = null;     // the selected step's event
let showSettings=false;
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

const snapshot=document.body.classList.contains('draft-only');
const undo=[],redo=[];
let saved,checkpoint,invalidPolicy=false;
const canvas=createCanvas({
  host:get('routineFlow'),
  select(event){showSettings=false;selected=event===selected?null:event;drawFlow();renderInspector();},
  connect(event,outcome,target){
    stepOf(event).outcomes[outcome]=target;
    selected=event;
    changedDraft();renderInspector();
  },
  add:addStep
});
function changedDraft() {
  const value=JSON.stringify(draft);
  if(checkpoint!==value) {
    undo.push(checkpoint); redo.length=0; checkpoint=value;
  }
  dirty=saved!==value;
  drawFlow();renderList();
}
function restore(previous,next) {
  if(!previous.length) return;
  next.push(checkpoint);
  checkpoint=previous.pop();
  draft=JSON.parse(checkpoint);
  dirty=checkpoint!==saved;
  invalidPolicy=false;
  if(!stepOf(selected)) selected=null;
  get('routineName').value=draft.id;
  drawFlow();renderInspector();renderList();
}
get('undoStep').onclick=()=>restore(undo,redo);
get('redoStep').onclick=()=>restore(redo,undo);
get('inspectRoutine').onclick=()=>{showSettings=true;selected=null;drawFlow();renderInspector();};
get('walkOpen').onclick=()=>walk(draft,state.catalogue,canvas.highlight);
get('routineExport').onclick=()=>{
  if(invalidPolicy){notice('Correct the routine rules before downloading.',true);return;}
  const file=new Blob([JSON.stringify({...draft,name:draft.id},null,2)],{type:'application/json'});
  const link=document.createElement('a');
  link.href=URL.createObjectURL(file);
  link.download=(draft.id || 'loop')+'.json';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),0);
};
get('routineClone').onclick=()=>{
  if(dirty || invalidPolicy){notice('Save or discard your draft before duplicating.',true);return;}
  const copy=clone(draft);
  open(null);
  draft={...copy,id:'',name:'',enabled:false};
  showSection('flow');canvas.reset(null);changedDraft();renderInspector();
  get('routineName').focus();
};
window.addEventListener('beforeunload',e=>{
  if(dirty || invalidPolicy) {e.preventDefault();e.returnValue='';}
});


// ------------------------------------------------------------------ routine list
function renderList() {
  const host = get('routineList');
  host.replaceChildren();
  if(!savedId) host.add(new Option('New routine',''));
  for (const d of state.definitions) {
    host.add(new Option(words(d.id)+' · '+d.steps.length+' steps',d.id));
  }
  host.value=savedId || '';
  if(dirty && host.selectedOptions.length) host.selectedOptions[0].textContent+=' · unsaved';
}
get('routineList').addEventListener('change',event=>{
  open(event.target.value);
  renderList();
});
function showSection(name) {
  for(const section of document.querySelectorAll('[data-editor]')) section.hidden=section.dataset.editor!==name;
  for(const button of document.querySelectorAll('[data-show]')) button.setAttribute('aria-pressed',String(button.dataset.show===name));

  if(name==='tools') get('toolCatalogPanel').open=true;
  if(name==='flow' && draft) drawFlow();
}
for(const button of document.querySelectorAll('[data-show]')) button.onclick=()=>showSection(button.dataset.show);

function open(id) {
  if (dirty || invalidPolicy) { notice('This routine has unsaved changes: Save or Discard changes first.', true); return; }
  const found = state.definitions.find(d => d.id === id);
  draft = found ? clone(found) : blank();
  savedId = found ? found.id : null;
  showSettings=false; selected = null; dirty = false; invalidPolicy=false;
  saved=checkpoint=JSON.stringify(draft);
  undo.length=redo.length=0;
  canvas.reset(savedId);
  get('routineClone').disabled=!savedId;
  get('routineName').value = draft.id;
  get('routineName').disabled = Boolean(savedId);
  notice('');
  drawFlow(); renderInspector(); renderList();
}

// ------------------------------------------------------------------ canvas
function drawFlow() {
  canvas.render(draft,state.catalogue,selected);
  if(!get('stepList').hidden) drawList();
  get('undoStep').disabled=!undo.length;
  get('redoStep').disabled=!redo.length;
  const errors=problems(draft,state.catalogue);
  const summary=get('loopProblems');
  summary.querySelector('summary').textContent=errors.length ? errors.length+' items to review' : 'All steps connected';
  summary.querySelector('ul').innerHTML=errors.map(message=>'<li>'+esc(message)+'</li>').join('');
}

function drawList(){
  const list=get('stepList');
  list.replaceChildren();
  for(const step of draft.steps){
    const row=document.createElement('section');
    const edit=document.createElement('button');
    edit.textContent=(step.event===draft.start_event?'Start · ':'')+words(step.event)+' · '+(toolOf(step.tool)?.label||'Choose tool');
    edit.onclick=()=>{selected=step.event;renderInspector();};
    row.append(edit);
    for(const [name,to] of Object.entries(step.outcomes)){
      const button=document.createElement('button');
      button.textContent=words(name)+' → '+(state.catalogue.terminals[to]||words(to)||'Unconnected')+'   + Insert';
      button.onclick=()=>addStep({event:step.event,name});
      row.append(button);
    }
    row.dataset.event=step.event;
    list.append(row);
  }
}
function displayList(list){
  get('canvasMode').setAttribute('aria-pressed',String(!list));
  get('listMode').setAttribute('aria-pressed',String(list));
  get('stepList').hidden=!list;
  get('routineFlow').classList.toggle('list-mode',list);
  if(draft) drawFlow();
}
get('canvasMode').onclick=()=>displayList(false);
get('listMode').onclick=()=>displayList(true);

// ------------------------------------------------------------------ side panel
function field(label, control, help = '') {
  return `<label class="routine-field"><span>${label}</span>${control}${help ? `<small>${help}</small>` : ''}</label>`;
}
function targetOptions(current) {
  const steps = draft.steps.map(s => `<option value="${esc(s.event)}"${s.event === current ? ' selected' : ''}>${esc(words(s.event))}</option>`);
  const ends = Object.entries(state.catalogue.terminals).map(([k, v]) => `<option value="${k}"${k === current ? ' selected' : ''}>End: ${v}</option>`);
  return `<option value=""${current ? '' : ' selected'}>Choose where it leads</option>${steps.join('')}${ends.join('')}`;
}

function renderInspector() {
  const host = get('routineInspector');
  const step = selected && stepOf(selected);
  host.hidden=!step && !showSettings;
  if(host.hidden){host.replaceChildren();return;}
  host.scrollTop=0;
  host.innerHTML='<button type="button" class="link-button" data-close-panel>Close panel</button>'+(step ? stepPanel(step) : settingsPanel());
  host.querySelector('[data-close-panel]').onclick=()=>{selected=null;showSettings=false;drawFlow();renderInspector();};
  (step ? wireStep : wireSettings)(host, step);
}

function stepPanel(step) {
  const tool = toolOf(step.tool);
  const fixed = tool ? [...tool.outcomes,...(tool.optional_outcomes || [])] : [];
  const tools = state.catalogue.tools.map(t => `<option value="${esc(t.id)}"${supportsProjects(t,draft.projects)?'':' disabled'}${t.id === step.tool ? ' selected' : ''}>${esc(t.label)}${!supportsProjects(t,draft.projects)?' (other project)':t.enabled ? '' : ' (disabled)'}</option>`).join('');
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
    <button type="button" class="btn" data-save-template>Save as template</button>
    ${step.event === draft.start_event ? '<p class="routine-hint">The routine starts here.</p>' : ''}
    ${field('Step name', `<input type="text" data-step-name value="${esc(step.event)}">`, 'Letters, digits, - and _.')}
    ${field('Task', `<textarea class="input" data-step-task rows="4" placeholder="What must happen in this step?">${esc(step.task)}</textarea>`)}
    ${field('Done by', `<select data-step-tool><option value="">Choose a tool or Bot</option>${tools}</select>`,
      tool ? esc(tool.description) : 'Choose an installed tool or configure one under Tools.')}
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
  q('[data-save-template]').onclick=()=>editTemplates({step,tool:toolOf(step.tool),terminals:state.catalogue.terminals,
    afterClose(result){if(result==='saved') notice('Saved in this browser. Open Templates to reuse this step.');}});
  q('[data-step-name]').addEventListener('change', e => {
    const name = e.target.value.trim();
    if (!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(name) || (name !== step.event && stepOf(name))) {
      notice('A step name starts with a letter, uses letters, digits, - or _, and is unique.', true);
      e.target.value = step.event; return;
    }
    for (const s of draft.steps) for (const [o, n] of Object.entries(s.outcomes)) if (n === step.event) s.outcomes[o] = name;
    if (draft.start_event === step.event) draft.start_event = name;
    if (draft.policy?.integration_start_event === step.event) draft.policy.integration_start_event = name;
    canvas.rename(step.event,name);
    step.event = name; selected = name;
    changedDraft(); renderInspector();
  });
  q('[data-step-task]').addEventListener('input', e => { step.task = e.target.value; changedDraft(); });
  q('[data-step-task]').addEventListener('change', () => changedDraft());
  q('[data-step-tool]').addEventListener('change', e => {
    step.tool = e.target.value;
    const tool=toolOf(step.tool);
    const fixed=tool?.outcomes || [];
    if (fixed.length) {   // keep the targets of outcomes the new tool also reports
      const kept = {};
      for(const o of fixed) kept[o]=step.outcomes[o] || '';
      for(const o of tool.optional_outcomes || []) if(Object.hasOwn(step.outcomes,o)) kept[o]=step.outcomes[o];
      for(const o of Object.keys(step.required_evidence || {})) if(!Object.hasOwn(kept,o)) delete step.required_evidence[o];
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
      if(step.required_evidence?.[name] && name!==fresh) {
        step.required_evidence[fresh]=step.required_evidence[name];
        delete step.required_evidence[name];
      }
      step.outcomes = rebuilt;
      changedDraft(); renderInspector();
    });
    row.querySelector('[data-outcome-target]').addEventListener('change', e => {
      step.outcomes[name] = e.target.value; changedDraft();
    });
    row.querySelector('[data-outcome-remove]').addEventListener('click', () => {
      delete step.outcomes[name];
      if(step.required_evidence) delete step.required_evidence[name]; changedDraft(); renderInspector();
    });
  });
  q('[data-outcome-add]').addEventListener('click', () => {
    const tool=toolOf(step.tool);
    const fixed=[...(tool?.outcomes || []),...(tool?.optional_outcomes || [])];
    const unused = fixed.find(o => step.outcomes[o] === undefined);
    let name = unused;
    for (let i = 1; !name; i++) if (step.outcomes['outcome_' + i] === undefined) name = 'outcome_' + i;
    step.outcomes[name] = '';
    changedDraft(); renderInspector();
  });
  q('[data-step-start]')?.addEventListener('click', () => { draft.start_event = step.event; changedDraft(); renderInspector(); });
  q('[data-step-delete]').addEventListener('click', () => {
    if (draft.steps.length === 1) { notice('A routine needs at least one step.', true); return; }
    if(step.event===draft.policy?.integration_start_event){notice('Choose another integration start in the routine rules first.',true);return;}
    draft.steps = draft.steps.filter(s => s !== step);
    for (const s of draft.steps) for (const [o, n] of Object.entries(s.outcomes)) if (n === step.event) s.outcomes[o] = '';
    if (draft.start_event === step.event) draft.start_event = draft.steps[0].event;
    selected = null; changedDraft(); renderInspector();
    notice('Step deleted. Outcomes that led to it now need a new destination.');
  });
  q('[data-step-close]').addEventListener('click', () => { showSettings=true; selected = null; drawFlow(); renderInspector(); });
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
      <p class="routine-hint">Bots fixing at once: ${esc(draft.max_fixers ?? 'every free Bot')}. ${snapshot?'':'Change this in <a href="/settings#limits">Environment setup under Limits and pacing</a>.'}</p>
      <label class="check"><input type="checkbox" data-enabled${draft.enabled ? ' checked' : ''}> Allowed to run at all</label>
      <p class="routine-hint">Allow this routine before enabling it in Environment setup.</p>
      ${field('Rules (JSON)', `<textarea class="input code-small" data-policy rows="8" spellcheck="false">${esc(invalidPolicy || (draft.policy ? JSON.stringify(draft.policy, null, 2) : ''))}</textarea>`,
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
    try { draft.policy = e.target.value.trim() ? JSON.parse(e.target.value) : null; invalidPolicy=false; changedDraft(); notice(''); }
    catch (err) { invalidPolicy=e.target.value; notice('The rules are not valid JSON: ' + err.message, true); }
  });
}

// ------------------------------------------------------------------ toolbar
get('templateAdd').onclick=()=>addStep(null,false,true);
get('stepAdd').onclick=()=>addStep();
get('conditionAdd').onclick=()=>addStep(null,true);
async function addStep(link,condition=false,templates=false) {
  if(!draft) return;
  const original=draft;
  const presets=await stepTemplates().catch(()=>null);
  if(original!==draft || get('loopInsert').open) return;
  insertDialog({draft,state,selected,link,condition,templates,presets,commit(event){
    selected=null;showSettings=false;
    changedDraft();renderInspector();canvas.arrange();canvas.reveal(event);
    get('routineInspector').scrollTop=0;
    notice('Inserted '+words(event)+'. Use Walk through to follow the new path or Undo to restore it.');
  }});
}
get('routineNew').addEventListener('click', () => {
  if (dirty || invalidPolicy) { notice('This routine has unsaved changes: Save or Discard changes first.', true); return; }
  showSection('flow'); open(null); get('routineName').focus();
});
get('routineDiscard').addEventListener('click', () => { dirty = false; invalidPolicy=false; open(savedId); notice('Changes discarded.'); });
get('routineName').addEventListener('change', e => { draft.id = e.target.value.trim(); changedDraft(); });
get('routineSave').addEventListener('click', async () => {
  if(snapshot) return;
  const name = savedId || get('routineName').value.trim();
  if(invalidPolicy){notice('Correct the routine rules before saving.',true);return;}
  if(!savedId && state.definitions.some(d=>d.id===name)){notice('That name is in use. Choose a different name.',true);return;}
  const unlinked = Object.entries(Object.fromEntries(draft.steps.map(s => [s.event, s.outcomes])))
    .flatMap(([event, outs]) => Object.entries(outs).filter(([, n]) => !n).map(([o]) => `${words(event)}: ${words(o)}`));
  if (!name) { notice('Give the routine a name first.', true); get('routineName').focus(); return; }
  if (unlinked.length) { notice('Choose where these outcomes lead: ' + unlinked.join(', ') + '.', true); return; }
  if(!savedId && problems(draft,state.catalogue).length){get('loopProblems').open=true;notice('Resolve the items below the canvas first.',true);return;}
  try {
    const saved = await api('/api/scenarios/' + encodeURIComponent(name), { method: 'PUT', body: { ...draft, id: undefined } });
    dirty = false;
    canvas.remember(saved.definition.id);
    if(!await refresh()) return;
    open(saved.definition.id);
    notice('Saved. Use Routine activation in Environment setup to enable or pause it.');
  } catch (err) { notice(err.message, true); }
});

// ------------------------------------------------------------------ catalogue
async function refresh() {
  try {
    state = await api('/api/scenarios');
    const scopes=new Map(state.tools.map(t=>[t.id,t.projects]));
    for(const tool of state.catalogue.tools) tool.projects=scopes.get(tool.id);
    if(!snapshot) renderToolList(state.tools);
    renderList();
    return true;
  } catch (err) { notice(err.message, true); return false; }
}

const params = new URLSearchParams(location.search);
// inside Setup (Loop, Routines) the page's own header is left out
if (params.get('embedded')) document.body.classList.add('is-embedded');
initTheme(document.getElementById('themeSwitch'));
for(const [id,name] of Object.entries({undoStep:'undo',redoStep:'redo',routineClone:'copy',routineExport:'download',inspectRoutine:'settings'}))
  iconButton(get(id),name);
if(snapshot) {
  document.querySelector('.brand-title').textContent='VM1 snapshot';
  get('draftOnly').hidden=false;
  get('routineSave').hidden=true;
  document.querySelector('[data-show="tools"]').hidden=true;
}
if(!snapshot) initToolLibrary({ notice, onChange: async () => { await refresh(); if (draft) { drawFlow(); renderInspector(); } } });
refresh().then(ready => {
  if(!ready) return;
  const wanted = params.get('routine');
  open(state.definitions.some(d => d.id === wanted) ? wanted : state.definitions[0]?.id ?? null);
});
