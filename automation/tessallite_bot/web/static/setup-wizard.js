// tessallite-bot — the guided setup: the Setup page's own forms, one step at a time, from
// nothing (or the current configuration) to a validated configuration file.
// The steps and their fields come from data/settings_pages.toml (page "setup") through
// /api/setup/state, so the guided setup has no fields of its own (owner, 20 Nov 2026,
// questions_setup-pages.md Q2).  The values stay in this browser until the last step sends them
// together: a first configuration is valid only once it has projects, machines and Bots.
// Saving goes through the server's validation; a rejected save changes nothing.
// The kept values carry the settings they were made from (base): they are offered again only
// while the settings are unchanged, and the server refuses a save made from older settings
// (12 Dec 2026: a draft kept here for three weeks put three-week-old values back).

import { api, esc, initTheme } from './common.js';
import { offerRehearsal } from './setup-rehearsal.js';
import { collect, formHtml } from './settings-form.js';

const DRAFT_KEY = 'tessallite_bot_setup_draft_v2';
const REVIEW = { id: 'review', title: 'Review and save' };
// shown on the Setup page in a frame: no top bar of its own, and leaving the guided setup moves
// the whole window, not the frame
const EMBEDDED = new URLSearchParams(window.location.search).has('embedded');
if (EMBEDDED) document.body.classList.add('embedded');
const WINDOW = EMBEDDED ? window.top : window;
const nav = document.getElementById('setupSteps');
const main = document.getElementById('setupMain');
let state = null;
// work: { singles: {table: values}, lists: {table: [{name, values, isNew}]} }
let work = null;
// set when kept values were dropped because the settings changed since they were made
let discarded = false;

const allSteps = () => [...state.steps, REVIEW];
const slug = (text) => String(text || '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '');

function fromDraft(draft) {
  const out = { singles: {}, lists: {} };
  for (const step of state.steps) {
    for (const section of step.sections) {
      const values = draft[section.table] || {};
      if (section.kind === 'collection') {
        out.lists[section.table] = Object.entries(values).map(([name, v]) => ({ name, values: v, isNew: false }));
        if (!out.lists[section.table].length && step.new) {
          out.lists[section.table].push({ name: '', values: { ...step.new }, isNew: true });
        }
      } else {
        out.singles[section.table] = values;
      }
    }
  }
  return out;
}

// the draft the server reads: values by table, entries by name; a secret's "is set" marker
// is display only (an empty secret keeps the stored one)
const values = (v) => Object.fromEntries(Object.entries(v || {}).filter(([k]) => !k.endsWith('__set')));
function toDraft() {
  const draft = Object.fromEntries(Object.entries(work.singles).map(([t, v]) => [t, values(v)]));
  for (const [table, entries] of Object.entries(work.lists)) {
    const section = state.steps.flatMap(step => step.sections).find(s => s.table === table);
    const names = new Set();
    for (const entry of entries) {
      if (!entry.name) throw new Error(`${section.title} needs a name for each entry. Remove any unused entries.`);
      if (names.has(entry.name)) throw new Error(`${section.title} contains the name “${entry.name}” twice.`);
      names.add(entry.name);
    }
    draft[table] = Object.fromEntries(entries.map(e => [e.name, values(e.values)]));
  }
  return draft;
}

function saveWork() {
  try {
    const secrets = new Set(state.steps.flatMap(step => step.sections.flatMap(section =>
      section.fields.filter(field => field.type === 'secret').map(field => field.key))));
    localStorage.setItem(DRAFT_KEY, JSON.stringify(
      { mode: state.mode, path: state.config_path, base: state.draft, work },
      (key, value) => secrets.has(key) && typeof value === 'string' ? '' : value));
  } catch (e) { /* storage unavailable */ }
}

function loadWork() {
  try {
    const stored = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
    if (stored && stored.path === state.config_path && stored.mode === state.mode) {
      if (JSON.stringify(stored.base) === JSON.stringify(state.draft)) return stored.work;
      localStorage.removeItem(DRAFT_KEY);
      discarded = true;
    }
  } catch (e) { /* none */ }
  return null;
}

// choices that come from the draft itself (a Bot's machine is one of the machines entered here)
function options() {
  const names = (table) => (work.lists[table] || []).map(e => e.name).filter(Boolean);
  return { ...state.options, machines: names('machines'), repositories: names('repositories'), operators: names('operators') };
}

function current() {
  const id = window.location.hash.replace('#', '');
  return allSteps().find(s => s.id === id) || allSteps()[0];
}

// ---------------------------------------------------------------- one step
function guidedFields(step, section, values, opts) {
  const visible = field => !step.primary || step.primary.includes(field.key) ||
    (section.table === 'machines' && !values.local && field.key === 'ssh');
  const primary = section.fields.filter(visible);
  const advanced = section.fields.filter(field => !visible(field));
  const fields = list => formHtml({ ...section, fields: list }, values, opts);
  return fields(primary) + (advanced.length ? `<details class="setup-advanced">
    <summary>Advanced settings</summary>${fields(advanced)}</details>` : '');
}

function entryHtml(step, section, entry, i, opts) {
  const detected = entry.values.local && opts.local_agents?.length
    ? `<p>Available on this computer · ${esc(opts.local_agents.join(', '))}</p>
       <button class="btn" type="button" data-local>Use detected harnesses</button>` : '';
  const test = step.test ? `${detected}<div class="actions"><button class="btn" type="button" data-test="${i}">Test connection</button></div>
    <div class="notice" data-result="${i}" hidden></div>` : '';
  return `<div class="entry" data-table="${esc(section.table)}" data-index="${i}">
    <div class="field"><label>Name</label><input type="text" data-name value="${esc(entry.name)}" ${entry.isNew ? '' : 'disabled'}>
      <div class="help">Short and stable: letters, digits, hyphens and underscores.${entry.isNew ? ' Empty: made from the name below.' : ''}</div></div>
    ${guidedFields(step, section, entry.values, opts)}${test}
    ${entry.isNew ? '<button class="btn" type="button" data-remove>Remove entry</button>' : ''}</div>`;
}

function stepHtml(step) {
  const opts = options();
  return step.sections.map(section => {
    if (section.kind !== 'collection') {
      return `<div class="section"><h2>${esc(section.title)}</h2>${section.help ? `<p class="page-intro">${esc(section.help)}</p>` : ''}
        <div class="entry" data-table="${esc(section.table)}">${guidedFields(step, section, work.singles[section.table] || {}, opts)}</div></div>`;
    }
    const entries = work.lists[section.table] || [];
    return `<div class="section"><h2>${esc(section.title)}</h2>
      ${entries.map((e, i) => entryHtml(step, section, e, i, opts)).join('') || '<p class="card-sub">None yet.</p>'}
      <button class="btn" type="button" data-add="${esc(section.table)}">Add entry</button></div>`;
  }).join('');
}

function reviewHtml() {
  return `<p class="page-intro">This checks the settings and local checkout paths. Use Test connection under Machines to check access. Saving keeps a backup and does not run a trial job.</p>
    <div class="notice" id="checkResult">Checking...</div>
    <section id="rehearsal"></section>
    <div class="actions"><button class="btn btn-primary" type="button" id="btnSave" disabled>Save configuration</button>
    <button class="btn" type="button" id="btnReset">Start over from the current configuration</button></div>
    <div class="notice" id="saveResult" hidden></div>`;
}

function collectStep() {
  const step = current();
  if (step === REVIEW) return;
  main.querySelectorAll('.entry[data-table]').forEach((node) => {
    const section = step.sections.find(s => s.table === node.dataset.table);
    const values = collect(node, section);
    if (node.dataset.index === undefined) { work.singles[section.table] = values; return; }
    const entry = work.lists[section.table][Number(node.dataset.index)];
    entry.values = values;
    if (entry.isNew) entry.name = node.querySelector('[data-name]').value.trim() || slug(values.display_name);
  });
  saveWork();
}

function render() {
  const step = current();
  const steps = allSteps();
  const index = steps.indexOf(step);
  nav.innerHTML = steps.map((s, i) =>
    `<a href="#${esc(s.id)}" ${s === step ? 'aria-current="step"' : ''}>${i + 1}. ${esc(s.title)}</a>`).join('');
  main.innerHTML = `<div class="step-progress">Step ${index+1} of ${steps.length}
    <progress aria-label="Setup step" value="${index+1}" max="${steps.length}"></progress></div><h1>${esc(step.title)}</h1>
    ${state.mode === 'bootstrap' ? `<div class="notice">First run: ${esc(state.reason)}. Setup mode is reachable from this machine only and runs no work.</div>` : ''}
    ${discarded ? '<div class="notice">Values left here on an earlier visit were not kept: the settings have changed since. The steps show the current settings.</div>' : ''}
    <details class="setup-path"><summary>Configuration file</summary><code>${esc(state.config_path)}</code></details>${step === REVIEW ? reviewHtml() : stepHtml(step)}
    <div class="actions step-actions">
      ${index > 0 ? `<a class="btn" href="#${esc(steps[index - 1].id)}">Back</a>` : ''}
      ${index < steps.length - 1 ? `<a class="btn btn-primary" href="#${esc(steps[index + 1].id)}">Next · ${esc(steps[index+1].title)}</a>` : ''}</div>`;
  wire(step);
  window.scrollTo(0,0);
}

function wire(step) {
  main.querySelectorAll('input, select, textarea').forEach(n => n.addEventListener('change', collectStep));
  main.querySelectorAll('[data-local]').forEach(button => button.onclick = () => {
    collectStep();
    const {table, index} = button.closest('.entry').dataset;
    const entry = work.lists[table][index];
    if (entry.values.local) {
      const selected = Array.isArray(entry.values.agents) ? entry.values.agents : String(entry.values.agents || '').split('\n');
      entry.values.agents = [...new Set([...selected.filter(Boolean), ...state.options.local_agents])];
      saveWork();
    }
    render();
  });
  main.querySelectorAll('[name="f-local"]').forEach(field => field.addEventListener('change', render));
  main.querySelectorAll('[data-remove]').forEach(button => button.onclick = () => {
    collectStep();
    const {table, index} = button.closest('.entry').dataset;
    work.lists[table].splice(Number(index), 1);
    saveWork();
    render();
  });
  main.querySelectorAll('[data-add]').forEach(b => b.addEventListener('click', () => {
    collectStep();
    const owner = state.steps.find(s => s.sections.some(x => x.table === b.dataset.add));
    const values = { ...(owner.new || {}) };
    const machines = options().machines;
    if (b.dataset.add === 'operators' && machines.length === 1) values.machine = machines[0];
    work.lists[b.dataset.add].push({ name: '', values, isNew: true });
    saveWork();
    render();
  }));
  main.querySelectorAll('[data-test]').forEach(b => b.addEventListener('click', async () => {
    collectStep();
    const table = b.closest('.entry').dataset.table;
    const entry = work.lists[table][Number(b.dataset.test)];
    const box = main.querySelector(`[data-result="${b.dataset.test}"]`);
    box.hidden = false;
    box.className = 'notice';
    box.textContent = 'Testing...';
    try {
      const r = await api('/api/setup/test-machine', { method: 'POST', body: { machine: { id: entry.name, ...entry.values } } });
      const found = Object.entries(r.harnesses || {}).filter(([, ok]) => ok).map(([h]) => h);
      box.className = `notice ${r.ok ? 'notice-ok' : 'notice-error'}`;
      box.innerHTML = `${r.ok ? 'Reachable.' : 'Not reachable.'} ${found.length ? 'Harnesses found: ' + esc(found.join(', ')) + '. ' : ''}
        ${found.length ? '<button class="btn" type="button" data-use>Use the harnesses found</button>' : ''}<pre class="block">${esc([r.output, r.error].filter(Boolean).join('\n'))}</pre>`;
      box.querySelector('[data-use]')?.addEventListener('click', () => { entry.values.agents = found.join('\n'); saveWork(); render(); });
    } catch (e) { box.className = 'notice notice-error'; box.textContent = e.message; }
  }));
  if (step === REVIEW) review();
}

async function review() {
  const box = document.getElementById('checkResult');
  const trial = document.getElementById('rehearsal');
  const reset = document.getElementById('btnReset');
  const save = document.getElementById('btnSave');
  try {
    const draft = toDraft();
    const r = await api('/api/setup/check', { method: 'POST', body: { draft, base: state.draft } });
    box.className = `notice ${r.ok ? (r.warnings.length ? '' : 'notice-ok') : 'notice-error'}`;
    box.innerHTML = r.ok
      ? `<strong>Settings can be saved.</strong> ${esc(r.summary)}${r.warnings.length ? '<ul>' + r.warnings.map(w => `<li>${esc(w)}</li>`).join('') + '</ul>' : ''}`
      : `Not ready: ${esc(r.error)}`;
    save.disabled = !r.ok;
    if (r.ok && trial.isConnected) offerRehearsal(trial, r.projects, draft, state.draft);
    if (r.ok && r.warnings.length) save.textContent = 'Save with warnings';
  } catch (e) { box.className = 'notice notice-error'; box.textContent = e.message; }
  save.addEventListener('click', async () => {
    const out = document.getElementById('saveResult');
    out.hidden = false;
    out.className = 'notice';
    save.disabled = true;
    out.textContent = 'Saving...';
    try {
      const r = await api('/api/setup/save', { method: 'POST', body: { draft: toDraft(), base: state.draft } });
      try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ }
      save.textContent = 'Saved';
      out.className = 'notice notice-ok';
      out.innerHTML = `Saved: ${esc(r.summary)}.${r.token_created ? ' An access token was created in ~/.config/tessallite-bot/.env; enter it under Setup, System, Access.' : ''}
        ${r.restarting ? ' The server is restarting in normal mode...' : ' <a href="/" target="_top">Open the workspace</a> (upload Bot pictures with the pencil on each Bot).'}`;
      if (r.restarting) waitForRestart();
    } catch (e) { save.disabled = false; out.className = 'notice notice-error'; out.textContent = e.message; }
  });
  reset.addEventListener('click', async () => {
    try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ }
    // the settings as they are now, not as they were when this page opened
    try { state = await api('/api/setup/state'); } catch (e) { box.className = 'notice notice-error'; box.textContent = e.message; return; }
    discarded = false;
    work = fromDraft(state.draft);
    render();
  });
}

function waitForRestart() {
  const started = Date.now();
  const check = async () => {
    try {
      const resp = await fetch('/', { redirect: 'manual' });
      if (resp.status === 200) { WINDOW.location.href = '/'; return; }
    } catch (e) { /* still restarting */ }
    if (Date.now() - started < 60000) setTimeout(check, 1500);
  };
  setTimeout(check, 2000);
}

async function start() {
  try {
    state = await api('/api/setup/state');
  } catch (e) {
    main.innerHTML = `<div class="notice notice-error">${esc(e.status === 401 ? 'Enter the server access token under Settings, System, Access.' : e.message)}</div>`;
    return;
  }
  if (state.mode === 'bootstrap') document.querySelectorAll('[data-configured-only]').forEach(n => n.remove());
  work = loadWork() || fromDraft(state.draft);
  render();
}

window.addEventListener('hashchange', () => { if (work) render(); });
window.addEventListener('beforeunload', () => { if (work) collectStep(); });
nav.addEventListener('click', () => { if (work) collectStep(); });
main.addEventListener('click', (e) => { if (e.target.matches('a[href^="#"]') && work) collectStep(); });
initTheme(document.getElementById('themeSwitch'));
start();
