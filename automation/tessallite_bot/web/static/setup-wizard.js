// tessallite-bot — the Setup Wizard: five steps from nothing (or the current
// configuration) to a validated configuration file.
// The draft lives in this browser until it is saved, so the wizard can be left and
// resumed.  Saving goes through the server's validation; a rejected save changes nothing.

import { api, esc, initTheme } from './common.js';
import { avatar } from './avatars.js';

const DRAFT_KEY = 'tessallite_bot_setup_draft';
const STEPS = [
  ['project', 'Projects'],
  ['machines', 'Machines'],
  ['operators', 'Your Bots'],
  ['tools', 'Automation'],
  ['review', 'Review and save'],
];
// shown on the Settings page's Setup Wizard tab (in a frame): no top bar of its own, and
// leaving the wizard moves the whole window, not the frame
const EMBEDDED = new URLSearchParams(window.location.search).has('embedded');
if (EMBEDDED) document.body.classList.add('embedded');
const WINDOW = EMBEDDED ? window.top : window;
const nav = document.getElementById('setupSteps');
const main = document.getElementById('setupMain');
let state = null;
let draft = null;

function saveDraft() {
  try { localStorage.setItem(DRAFT_KEY, JSON.stringify({ mode: state.mode, path: state.config_path, draft })); } catch (e) { /* storage unavailable */ }
}

function loadDraft() {
  try {
    const stored = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
    if (stored && stored.path === state.config_path && stored.mode === state.mode) return stored.draft;
  } catch (e) { /* none */ }
  return null;
}

function step() {
  const id = window.location.hash.replace('#', '');
  return STEPS.some(([s]) => s === id) ? id : 'project';
}

function field(label, control, help = '') {
  return `<div class="field"><label>${esc(label)}</label>${control}${help ? `<div class="help">${esc(help)}</div>` : ''}</div>`;
}

const text = (key, value, attrs = '') => `<input type="text" data-key="${key}" value="${esc(value ?? '')}" ${attrs}>`;
const listText = (v) => (Array.isArray(v) ? v.join(', ') : (v || ''));
const splitList = (v) => String(v || '').split(',').map((x) => x.trim()).filter(Boolean);

// ---------------------------------------------------------------- steps
function projectsStep() {
  const rows = draft.projects.map((p, i) => `<div class="entry" data-index="${i}">
    <div class="grid-2">
      ${field('Project id', text('id', p.id, p._new ? '' : 'disabled'), 'Short, stable: letters, digits, hyphens.')}
      ${field('Name', text('display_name', p.display_name), 'As the project selector shows it.')}
      ${field('Git URL', text('remote_url', p.remote_url), 'The authoritative remote; workers refuse other origins.')}
      ${field('Base branch', text('base_branch', p.base_branch), 'Where new branches start.')}
      ${field('Protected branches', text('protected_branches', listText(p.protected_branches)), 'Comma separated; patterns like issue-group-* work. main is always protected.')}
      ${field('CI command', text('ci_command', p.ci_command), 'Optional: the project\'s own test command.')}
      ${field('Local deployment command', text('deploy_command', p.deploy_command), 'Optional.')}
      <div class="field"><label class="check"><input type="radio" name="default-project" data-key="default" ${p.default ? 'checked' : ''}> Default project</label></div>
    </div></div>`).join('');
  return `<p class="page-intro">A project is one Git repository the team works on. The source of truth is its remote.</p>
    ${rows || '<div class="card-sub">No project yet.</div>'}
    <button class="btn" type="button" data-add="projects">Add a project</button>`;
}

function machinesStep(harnesses) {
  const projects = draft.projects.map((p) => p.id).filter(Boolean);
  const rows = draft.machines.map((m, i) => `<div class="entry" data-index="${i}">
    <div class="grid-2">
      ${field('Machine name', text('id', m.id, m._new ? '' : 'disabled'), 'Its host name, for example build-01.')}
      <div class="field"><label class="check"><input type="checkbox" data-key="local" ${m.local ? 'checked' : ''}> Runs on this host (no SSH)</label></div>
      ${field('SSH host name', text('ssh', m.ssh), 'A host name, never an IP address. Key-based login must already work.')}
      ${field('SSH user', text('ssh_user', m.ssh_user))}
      ${field('Python command', text('python', m.python || 'python3'))}
      ${field('Job limit', `<input type="number" min="1" data-key="max_jobs" value="${esc(m.max_jobs ?? '')}">`, 'One job per checkout runs at a time regardless.')}
      ${projects.map((p) => field(`Checkout of ${p}`, `<input type="text" data-checkout="${esc(p)}" value="${esc((m.checkouts || {})[p] || '')}">`, 'Path on that machine.')).join('')}
      ${field('Worktree folder', text('worktree_root', m.worktree_root), 'Each job can get its own worktree here; needed for new branches.')}
      <div class="field"><label class="check"><input type="checkbox" data-key="create_worktree" ${m.create_worktree ? 'checked' : ''}> Give each job its own worktree</label></div>
    </div>
    <div class="field"><label>Harnesses installed</label><div class="check-list">${Object.keys(harnesses).map((h) =>
      `<label class="check"><input type="checkbox" data-harness="${esc(h)}" ${(m.agents || []).includes(h) ? 'checked' : ''}> ${esc(h)}</label>`).join('')}</div></div>
    <div class="actions"><button class="btn" type="button" data-test="${i}">Test connection</button></div>
    <div class="notice" data-result="${i}" hidden></div></div>`).join('');
  return `<p class="page-intro">Machines are where jobs really run. Testing only checks reachability, Python, the checkouts' remotes and which harnesses exist; it changes nothing.</p>
    ${rows || '<div class="card-sub">No machine yet.</div>'}
    <button class="btn" type="button" data-add="machines">Add a machine</button>`;
}

function operatorsStep(avatars) {
  const machines = draft.machines.map((m) => m.id).filter(Boolean);
  const rows = draft.operators.map((o, i) => {
    const machine = draft.machines.find((m) => m.id === o.machine);
    const available = machine ? (machine.agents || []) : [];
    const allowed = o.allowed_harnesses && o.allowed_harnesses.length ? o.allowed_harnesses : available;
    return `<div class="entry" data-index="${i}">
      <div class="grid-2">
        ${field('Name', text('display_name', o.display_name), 'A recognisable name, for example Atlas or Mira.')}
        ${field('Machine', `<select data-key="machine"><option value=""></option>${machines.map((m) => `<option ${m === o.machine ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select>`)}
      </div>
      <div class="field"><label>PNG avatar</label><div class="bot-setup-avatar">${avatar(o.avatar, o.display_name)} <span class="help">Upload a custom PNG on the Bot profile after saving. The symbol is only a fallback.</span></div></div>
      ${field('Fallback symbol', `<select data-key="avatar">${avatars.map((a) => `<option value="${esc(a)}" ${a === o.avatar ? 'selected' : ''}>${esc(a)}</option>`).join('')}</select>`)}
      <div class="field"><label>Harnesses it may use</label><div class="check-list">${available.map((h) =>
        `<label class="check"><input type="checkbox" data-allowed="${esc(h)}" ${allowed.includes(h) ? 'checked' : ''}> ${esc(h)}</label>`).join('') || '<span class="card-sub">Choose a machine with harnesses first.</span>'}</div></div>
      <div class="grid-2">
        ${field('Preferred harness', `<select data-key="preferred_harness"><option value=""></option>${available.map((h) => `<option ${h === o.preferred_harness ? 'selected' : ''}>${esc(h)}</option>`).join('')}</select>`)}
        ${field('Role', text('description', o.description))}
      </div>
      ${field('Personality and attitude', `<textarea class="input" rows="2" data-key="personality" placeholder="Sceptical reviewer, concise, asks for evidence...">${esc(o.personality || '')}</textarea>`, 'Give this Bot a recognisable style. Workplan rules always take precedence.')}
      ${field('Working instructions', `<textarea class="input" rows="3" data-key="instructions" placeholder="How should this Bot approach its tasks?">${esc(o.instructions || '')}</textarea>`, 'This Bot keeps these guidelines across assignments. Workplan instructions take precedence.')}</div>`;
  }).join('');
  return `<p class="page-intro">Each Bot has its own persistent identity, machine, harnesses and working instructions. A Bot keeps its name and avatar when tasks or harnesses change.</p>
    ${rows || '<div class="card-sub">No Bots configured. Create your first coding Bot below.</div>'}
    <button class="btn btn-primary" type="button" data-add="operators">Add Bot</button>`;
}

function toolsStep() {
  const t = draft.tools;
  const harnesses = [...new Set(draft.machines.flatMap((m) => m.agents || []))];
  const network = t.web_host && !['127.0.0.1', 'localhost', '::1'].includes(t.web_host);
  return `<p class="page-intro">The Chief of Staff coordinates your Bots. Reviews, merges and deployment still follow your instructions, not a fixed workflow.</p>
    <div class="grid-2">
      ${field('Chief of Staff harness', `<select data-tool="planner_agent">${harnesses.map((h) => `<option ${h === t.planner_agent ? 'selected' : ''}>${esc(h)}</option>`).join('')}</select>`, 'Reads each plan and turns it into jobs.')}
      ${field('Review agent command', `<input type="text" data-tool="gpt_command" value="${esc(t.gpt_command || '')}">`, 'Optional, for example GPT.')}
      ${field('Port', `<input type="number" data-tool="web_port" value="${esc(t.web_port || 8123)}">`)}
      <div class="field"><label class="check"><input type="checkbox" data-tool="background_tick" ${t.background_tick !== false ? 'checked' : ''}> Run the scheduler inside the web server</label></div>
    </div>
    <div class="field"><label>Who can open the web pages</label>
      <label class="check"><input type="radio" name="web" data-web="127.0.0.1" ${network ? '' : 'checked'}> This machine only</label>
      <label class="check"><input type="radio" name="web" data-web="0.0.0.0" ${network ? 'checked' : ''}> Other machines on the network (a token is required and is created in the protected env file)</label></div>`;
}

function reviewStep() {
  return `<p class="page-intro">The configuration is checked by the same loader the coordinator uses. Saving keeps a backup of the current file; plans, logs, saved plans and running jobs are not touched.</p>
    <div class="notice" id="checkResult">Checking...</div>
    <div class="actions"><button class="btn btn-primary" type="button" id="btnSave" disabled>Save</button>
    <button class="btn" type="button" id="btnReset">Start over from the current configuration</button></div>
    <div class="notice" id="saveResult" hidden></div>`;
}

// ---------------------------------------------------------------- collect and render
function collect() {
  const current = step();
  main.querySelectorAll('.entry[data-index]').forEach((entry) => {
    const i = Number(entry.dataset.index);
    const list = { project: draft.projects, machines: draft.machines, operators: draft.operators }[current];
    if (!list) return;
    const item = list[i];
    entry.querySelectorAll('[data-key]').forEach((n) => {
      const key = n.dataset.key;
      if (n.type === 'checkbox') item[key] = n.checked;
      else if (n.type === 'radio') item[key] = n.checked;
      else if (key === 'protected_branches') item[key] = splitList(n.value);
      else if (!n.disabled) item[key] = n.value;
    });
    if (current === 'machines') {
      item.agents = [...entry.querySelectorAll('[data-harness]:checked')].map((n) => n.dataset.harness);
      item.checkouts = Object.fromEntries([...entry.querySelectorAll('[data-checkout]')].map((n) => [n.dataset.checkout, n.value.trim()]).filter(([, v]) => v));
    }
    if (current === 'operators') {
      item.allowed_harnesses = [...entry.querySelectorAll('[data-allowed]:checked')].map((n) => n.dataset.allowed);
      if (!item.id) item.id = String(item.display_name || '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '');
    }
  });
  if (current === 'tools') {
    main.querySelectorAll('[data-tool]').forEach((n) => { draft.tools[n.dataset.tool] = n.type === 'checkbox' ? n.checked : n.value; });
    const web = main.querySelector('[data-web]:checked');
    if (web) draft.tools.web_host = web.dataset.web;
  }
  saveDraft();
}

function render() {
  const current = step();
  nav.innerHTML = STEPS.map(([id, label], i) =>
    `<a href="#${id}" ${id === current ? 'aria-current="step"' : ''}>${i + 1}. ${esc(label)}</a>`).join('');
  const index = STEPS.findIndex(([id]) => id === current);
  const body = {
    project: projectsStep,
    machines: () => machinesStep(state.harnesses),
    operators: () => operatorsStep(state.avatars),
    tools: toolsStep,
    review: reviewStep,
  }[current]();
  main.innerHTML = `<h1 style="font-size:22px;margin:0 0 6px">${esc(STEPS[index][1])}</h1>
    ${state.mode === 'bootstrap' ? `<div class="notice">First run: ${esc(state.reason)}. Setup mode is reachable from this machine only and runs no work.</div>` : ''}
    <p class="card-sub mono">${esc(state.config_path)}</p>${body}
    <div class="actions" style="margin-top:16px">
      ${index > 0 ? `<a class="btn" href="#${STEPS[index - 1][0]}">Back</a>` : ''}
      ${index < STEPS.length - 1 ? `<a class="btn btn-primary" href="#${STEPS[index + 1][0]}">Next</a>` : ''}</div>`;
  wire(current);
}

function wire(current) {
  main.querySelectorAll('input, select, textarea').forEach((n) => n.addEventListener('change', () => {
    collect();
    if (n.dataset.key === 'machine' || n.dataset.harness !== undefined) render();
  }));
  main.querySelectorAll('[data-add]').forEach((b) => b.addEventListener('click', () => {
    collect();
    const blank = {
      projects: { id: '', display_name: '', remote_url: '', base_branch: 'main', protected_branches: ['main'], default: draft.projects.length === 0 },
      machines: { id: '', local: false, ssh: '', ssh_user: '', python: 'python3', agents: [], checkouts: {}, create_worktree: true },
      operators: { id: '', display_name: '', avatar: state.avatars[draft.operators.length % state.avatars.length], machine: '', allowed_harnesses: [], instructions: '', personality: '' },
    }[b.dataset.add];
    blank._new = true;
    draft[b.dataset.add].push(blank);
    saveDraft();
    render();
  }));
  main.querySelectorAll('[data-test]').forEach((b) => b.addEventListener('click', async () => {
    collect();
    const i = Number(b.dataset.test);
    const box = main.querySelector(`[data-result="${i}"]`);
    box.hidden = false;
    box.textContent = 'Testing...';
    try {
      const r = await api('/api/setup/test-machine', { method: 'POST', body: { machine: draft.machines[i] } });
      const found = Object.entries(r.harnesses || {}).filter(([, ok]) => ok).map(([h]) => h);
      box.className = `notice ${r.ok ? 'notice-ok' : 'notice-error'}`;
      box.innerHTML = `${r.ok ? 'Reachable.' : 'Not reachable.'} ${found.length ? 'Harnesses found: ' + esc(found.join(', ')) + '. ' : ''}
        ${found.length ? '<button class="btn" type="button" data-use>Use the harnesses found</button>' : ''}<pre class="block">${esc([r.output, r.error].filter(Boolean).join('\n'))}</pre>`;
      const use = box.querySelector('[data-use]');
      if (use) use.addEventListener('click', () => { draft.machines[i].agents = found; saveDraft(); render(); });
    } catch (e) { box.className = 'notice notice-error'; box.textContent = e.message; }
  }));
  if (current === 'review') review();
}

async function review() {
  const box = document.getElementById('checkResult');
  const save = document.getElementById('btnSave');
  const strip = (d) => JSON.parse(JSON.stringify(d, (k, v) => (k === '_new' ? undefined : v)));
  try {
    const r = await api('/api/setup/check', { method: 'POST', body: { draft: strip(draft) } });
    box.className = `notice ${r.ok ? 'notice-ok' : 'notice-error'}`;
    box.innerHTML = r.ok
      ? `<strong>${esc(r.summary)}</strong>${r.warnings.length ? '<ul>' + r.warnings.map((w) => `<li>${esc(w)}</li>`).join('') + '</ul>' : ''}`
      : `Not ready: ${esc(r.error)}`;
    save.disabled = !r.ok;
  } catch (e) { box.className = 'notice notice-error'; box.textContent = e.message; }
  save.addEventListener('click', async () => {
    const out = document.getElementById('saveResult');
    out.hidden = false;
    out.className = 'notice';
    out.textContent = 'Saving...';
    try {
      const r = await api('/api/setup/save', { method: 'POST', body: { draft: strip(draft) } });
      try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ }
      out.className = 'notice notice-ok';
      out.innerHTML = `Saved: ${esc(r.summary)}.${r.token_created ? ' A web token was created in ~/.config/tessallite-bot/.env; enter it in Settings under This browser.' : ''}
        ${r.restarting ? ' The server is restarting in normal mode...' : ' <a href="/" target="_top">Open the workspace</a> (upload Bot pictures with the pencil on each Bot).'}`;
      if (r.restarting) waitForRestart();
    } catch (e) { out.className = 'notice notice-error'; out.textContent = e.message; }
  });
  document.getElementById('btnReset').addEventListener('click', () => {
    try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ }
    draft = JSON.parse(JSON.stringify(state.draft));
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
    main.innerHTML = `<div class="notice notice-error">${esc(e.status === 401 ? 'The server needs the access token: open Settings (the gear) and enter it under This browser.' : e.message)}</div>`;
    return;
  }
  if (state.mode === 'bootstrap') document.querySelectorAll('[data-configured-only]').forEach((n) => n.remove());
  draft = loadDraft() || JSON.parse(JSON.stringify(state.draft));
  if (!draft.projects.length) draft.projects.push({ id: '', display_name: '', remote_url: '', base_branch: 'main', protected_branches: ['main'], default: true, _new: true });
  if (!draft.machines.length) draft.machines.push({ id: '', local: true, agents: [], checkouts: {}, python: 'python3', create_worktree: true, _new: true });
  render();
}

window.addEventListener('hashchange', () => { if (draft) render(); });
window.addEventListener('beforeunload', () => { if (draft) collect(); });
nav.addEventListener('click', () => { if (draft) collect(); });
main.addEventListener('click', (e) => { if (e.target.matches('a[href^="#"]') && draft) collect(); });
initTheme(null);
start();
