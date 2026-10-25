// tessallite-bot — the Live Operations panel beside the chat.
// Everything shown comes from GET /api/operations (the coordinator's own records).
// The topology is a small picture of the work that is running or waiting now; the
// operator cards, attention list, branches and timeline are the evidence.  Motion is
// event-driven: dots move only along paths whose job is RUNNING.

import { api, esc, shortTime } from './common.js';
import { avatar } from './avatars.js';
import { currentProject } from './project-selector.js';

const panel = document.getElementById('opsPanel');
const workspace = document.getElementById('workspace');
const toggle = document.getElementById('btnOps');
const pill = document.getElementById('opsAttention');
const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const COLLAPSE_KEY = 'tessallite_bot_ops_collapsed';
const MAX_NODES = 7;

let data = null;
let filter = null;
let view = 'timeline';
let timer = null;
let lastStatus = new Map();
let error = '';

const chat = (text) => window.dispatchEvent(new CustomEvent('chat:send', { detail: { text } }));
const act = async (body) => {
  try { await api('/api/chat/action', { method: 'POST', body }); } catch (e) { error = e.message; }
  poll();
};

// ---------------------------------------------------------------- helpers
function operatorName(id, fallback) {
  const op = data && data.operators.find((o) => o.id === id);
  return op ? op.name : (fallback || id || '');
}

function elapsed(utc) {
  if (!utc) return '';
  const s = Math.max(0, (Date.now() - new Date(utc).getTime()) / 1000);
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  return `${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m`;
}

function ago(utc) {
  const e = elapsed(utc);
  return e ? `${e} ago` : '';
}

const EVENT_TEXT = {
  job_started: 'started',
  job_finished: 'finished',
  job_blocked: 'blocked',
  job_failed: 'failed',
  job_stopped: 'was stopped',
  approval_required: 'waits for approval',
  review_artifact_saved: 'saved a review',
  git_sha_observed: 'committed',
  machine_unreachable: 'does not answer',
  machine_reachable: 'answers again',
};

function eventText(e) {
  if (e.kind.startsWith('machine_')) return `${e.machine} ${EVENT_TEXT[e.kind]}`;
  const who = e.operator ? operatorName(e.operator) : `${e.machine || ''}`;
  const job = (e.job_id || '').split(':')[1] || e.job_id || '';
  let text = `${who} ${EVENT_TEXT[e.kind] || e.kind} ${job}`;
  if (e.kind === 'git_sha_observed' && e.detail.end_sha) text += ` ${e.detail.end_sha.slice(0, 9)}`;
  if (e.branch) text += ` on ${e.branch}`;
  return text;
}

// ---------------------------------------------------------------- sections
function summary() {
  const c = data.counts;
  const items = [
    ['running', c.running, 'Running', false],
    ['waiting', c.waiting, 'Waiting', c.waiting > 0],
    ['blocked', c.blocked + c.unreachable, 'Attention', c.blocked + c.unreachable > 0],
    ['branches', c.active_branches, 'Branches', false],
  ];
  return `<div class="ops-summary" role="group" aria-label="Filter the operators">${items.map(([key, n, label, warn]) =>
    `<button type="button" class="ops-count${warn ? ' warn' : ''}" data-filter="${key}" aria-pressed="${filter === key}">
      <b>${n}</b><span>${label}</span></button>`).join('')}</div>
    <div class="op-counters" style="margin-top:6px">Today: ${data.today.completed} jobs finished · ${data.today.reviews} reviews saved ·
      ${data.today.branches_touched} branches touched · ${data.today.approvals_requested} approvals requested</div>`;
}

function topologyModel() {
  const order = { RUNNING: 0 };
  const jobs = [...data.active].sort((a, b) => (order[a.state] ?? 1) - (order[b.state] ?? 1));
  const nodes = new Map();
  const edges = [];
  let hidden = 0;
  const add = (id, node) => { if (!nodes.has(id)) nodes.set(id, node); return id; };
  for (const job of jobs) {
    const opKey = job.operator || `${job.machine}/${job.harness}`;
    const needed = [`plan:${job.plan_id}`, `op:${opKey}`, job.branch ? `br:${job.repository}/${job.branch}` : null,
      ['review', 'test'].includes(job.purpose) ? `res:${job.id}` : null].filter(Boolean).filter((k) => !nodes.has(k));
    if (nodes.size + needed.length > MAX_NODES) { hidden += 1; continue; }
    const tone = job.state === 'RUNNING' ? 'active' : (job.waiting_approval ? 'waiting' : 'idle');
    const plan = add(`plan:${job.plan_id}`, { col: 0, label: 'Plan', sub: job.plan_id, mono: true, tone, click: () => chat(`show plan ${job.plan_id}`) });
    const op = add(`op:${opKey}`, {
      col: 1, label: operatorName(job.operator, job.machine), sub: `${job.machine} · ${job.harness}`, tone,
      click: () => openDrawer(job.operator || opKey),
    });
    let last = op;
    if (job.branch) {
      last = add(`br:${job.repository}/${job.branch}`, { col: 2, label: job.branch, sub: job.repository, mono: true, tone,
        click: () => { view = 'branches'; render(); } });
    }
    edges.push({ from: plan, to: op, tone });
    if (last !== op) edges.push({ from: op, to: last, tone });
    if (['review', 'test'].includes(job.purpose)) {
      const res = add(`res:${job.id}`, { col: 3, label: job.purpose === 'review' ? 'Review' : 'Test', sub: job.short_id, tone,
        click: () => chat(`show job ${job.id}`) });
      edges.push({ from: last, to: res, tone });
    }
    // the most advanced node of this job takes the strongest tone
    for (const key of [plan, op, last]) {
      const n = nodes.get(key);
      if (tone === 'active' || (tone === 'waiting' && n.tone === 'idle')) n.tone = tone;
    }
  }
  return { nodes, edges, hidden };
}

function topology() {
  return `<div class="topology" id="topology" aria-label="Active work: ${data.counts.running} running, ${data.counts.waiting} waiting">
    ${data.active.length ? '' : '<div class="ops-empty" style="padding-top:80px;text-align:center">No work is running or waiting in this project.</div>'}</div>`;
}

function drawTopology() {
  const box = document.getElementById('topology');
  if (!box || !data.active.length) return;
  const { nodes, edges, hidden } = topologyModel();
  const width = box.clientWidth || 320;
  const height = box.clientHeight || 210;
  const columns = [[], [], [], []];
  nodes.forEach((n, id) => columns[n.col].push(id));
  const used = columns.filter((c) => c.length).length;
  const xs = used <= 3 ? [0.14, 0.5, 0.86, 0.86] : [0.12, 0.38, 0.64, 0.9];
  const pos = new Map();
  columns.forEach((ids, col) => ids.forEach((id, i) => {
    pos.set(id, { x: xs[col] * width, y: ((i + 1) / (ids.length + 1)) * height });
  }));
  const path = (a, b) => {
    const p = pos.get(a); const q = pos.get(b);
    const mid = (p.x + q.x) / 2;
    return `M${p.x.toFixed(1)},${p.y.toFixed(1)} C${mid.toFixed(1)},${p.y.toFixed(1)} ${mid.toFixed(1)},${q.y.toFixed(1)} ${q.x.toFixed(1)},${q.y.toFixed(1)}`;
  };
  const svg = `<svg viewBox="0 0 ${width} ${height}" aria-hidden="true">${edges.map((e, i) => {
    const d = path(e.from, e.to);
    const dot = e.tone === 'active' && !reduceMotion
      ? `<circle class="topo-dot" r="3"><animateMotion dur="2.6s" begin="${(i * 0.4).toFixed(1)}s" repeatCount="indefinite" path="${d}"/></circle>` : '';
    return `<path class="topo-edge ${e.tone}" d="${d}"/>${dot}`;
  }).join('')}</svg>`;
  box.innerHTML = svg + [...nodes.entries()].map(([id, n]) => {
    const p = pos.get(id);
    return `<button type="button" class="topo-node ${n.tone}" data-node="${esc(id)}" style="left:${p.x}px;top:${p.y}px">
      <span class="${n.mono ? 'mono' : ''}">${esc(n.label)}</span><small>${esc(n.sub || '')}</small></button>`;
  }).join('') + (hidden ? `<span class="topo-node idle" style="left:${width - 34}px;top:${height - 14}px">+${hidden} active</span>` : '');
  box.querySelectorAll('[data-node]').forEach((b) => b.addEventListener('click', () => nodes.get(b.dataset.node).click()));
  if (document.hidden) { const s = box.querySelector('svg'); if (s && s.pauseAnimations) s.pauseAnimations(); }
}

function matchesFilter(op) {
  if (!filter) return true;
  if (filter === 'running') return op.status === 'Working';
  if (filter === 'waiting') return op.status === 'Waiting';
  if (filter === 'blocked') return ['Blocked', 'Unknown'].includes(op.status);
  if (filter === 'branches') return !!(op.current && op.current.branch);
  return true;
}

function operatorCard(op) {
  const cur = op.current;
  const settle = lastStatus.has(op.id) && lastStatus.get(op.id) !== 'Completed' && op.status === 'Completed';
  const k = op.counters;
  return `<button type="button" class="op-card ${op.status === 'Working' ? 'working' : ''} ${settle ? 'settle' : ''}" data-op="${esc(op.id)}">
    ${avatar(op.avatar, op.name)}
    <span>
      <span class="op-name">${esc(op.name)} <span class="status-pill status-${esc(op.status)}">${esc(op.status)}</span></span>
      <span class="op-line">${esc(op.machine)}${op.machine_reachable ? '' : ' (not answering)'} · ${esc(op.active_harness || '')}</span>
      ${cur ? `<span class="op-line mono">${esc(cur.branch || cur.repository || '')}${cur.started_utc ? ' · ' + elapsed(cur.started_utc) : ''}</span>
               <span class="op-line">${esc(cur.task || cur.id)}</span>` : ''}
      ${op.last_event ? `<span class="op-line">Last: ${esc(EVENT_TEXT[op.last_event.kind] || op.last_event.kind)} ${ago(op.last_event.utc)}</span>` : ''}
      <span class="op-counters">fix jobs ${k.fixes} · reviews ${k.reviews} · tests ${k.tests_passed}/${k.tests_passed + k.tests_failed} · errors ${k.errors}</span>
    </span></button>`;
}

function attention() {
  if (!data.attention.length) return '<div class="ops-empty">Nothing needs attention.</div>';
  return data.attention.map((a, i) => {
    const button = a.kind === 'approval' ? 'Approve' : (a.kind === 'unreachable' ? 'Probe' : 'Show');
    return `<div class="attention-item"><span class="status-pill status-${a.kind === 'approval' ? 'Waiting' : 'Blocked'}">${esc(a.kind.toUpperCase())}</span>
      <span>${esc(a.text)}</span><button class="btn" type="button" data-attention="${i}">${button}</button></div>`;
  }).join('');
}

function branchesView() {
  if (!data.branches.length) return '<div class="ops-empty">No branch has work in this project.</div>';
  return data.branches.slice(0, 12).map((b) => {
    const k = b.counters;
    return `<div class="branch-card"><div class="mono">${esc(b.repository)} / ${esc(b.branch)}</div>
      <div class="op-line">${esc(b.operators.map((o) => operatorName(o, o)).join(', '))}</div>
      <div class="op-counters">active ${k.active} · finished ${k.completed} · fix jobs ${k.fixes} · reviews ${k.reviews} ·
        tests ${k.tests_passed}/${k.tests_passed + k.tests_failed}${b.latest_sha ? ' · ' + esc(b.latest_sha.slice(0, 9)) : ''}
        ${b.last_activity_utc ? ' · ' + ago(b.last_activity_utc) : ''}</div></div>`;
  }).join('');
}

function timelineView() {
  if (!data.events.length) return '<div class="ops-empty">No activity recorded yet.</div>';
  return data.events.slice(0, 25).map((e) =>
    `<div class="timeline-item"><time datetime="${esc(e.utc)}">${esc(e.utc.slice(11, 16))}</time><span>${esc(eventText(e))}</span></div>`).join('');
}

function render() {
  if (!data) {
    panel.innerHTML = `<div class="ops-head"><span class="ops-title">Live operations</span></div>
      <div class="ops-empty">${esc(error || 'Loading')}</div>`;
    return;
  }
  const label = currentProject() ? ((data.projects.find((p) => p.id === currentProject()) || {}).label || currentProject()) : 'All projects';
  const ops = data.operators.filter(matchesFilter);
  panel.innerHTML = `
    <div class="ops-head"><span class="ops-title">Live operations · ${esc(label)}</span>
      <span class="card-sub" title="${esc(data.last_updated_utc)}">${esc(shortTime(data.last_updated_utc).slice(11, 19))}</span></div>
    ${error ? `<div class="notice notice-error">${esc(error)}</div>` : ''}
    <div>${summary()}</div>
    <div class="ops-section"><h3>Active work</h3>${topology()}</div>
    <div class="ops-section"><h3>Operators${filter ? ` (${esc(filter)})` : ''}</h3>
      ${ops.length ? ops.map(operatorCard).join('') : '<div class="ops-empty">No operator matches.</div>'}</div>
    <div class="ops-section"><h3>Attention</h3>${attention()}</div>
    <div class="ops-section"><div class="switcher" role="group" aria-label="Recent work">
      <button class="btn" type="button" data-view="timeline" aria-pressed="${view === 'timeline'}">Timeline</button>
      <button class="btn" type="button" data-view="branches" aria-pressed="${view === 'branches'}">Branches</button></div>
      ${view === 'branches' ? branchesView() : timelineView()}</div>`;
  drawTopology();
  panel.querySelectorAll('[data-filter]').forEach((b) => b.addEventListener('click', () => {
    filter = filter === b.dataset.filter ? null : b.dataset.filter;
    render();
  }));
  panel.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => { view = b.dataset.view; render(); }));
  panel.querySelectorAll('[data-op]').forEach((b) => b.addEventListener('click', () => openDrawer(b.dataset.op)));
  panel.querySelectorAll('[data-attention]').forEach((b) => b.addEventListener('click', () => {
    const a = data.attention[Number(b.dataset.attention)];
    if (a.kind === 'approval') act({ action: 'approve', plan_id: a.job.plan_id, job_id: a.job.short_id });
    else if (a.kind === 'unreachable') chat(`probe ${a.machine}`);
    else chat(`show job ${a.job.id}`);
  }));
  const waiting = data.counts.waiting + data.counts.blocked + data.counts.unreachable;
  pill.hidden = waiting === 0;
  pill.textContent = String(waiting);
  lastStatus = new Map(data.operators.map((o) => [o.id, o.status]));
}

// ---------------------------------------------------------------- operator drawer
function closeDrawer() {
  document.querySelectorAll('.drawer, .drawer-backdrop').forEach((n) => n.remove());
}

function openDrawer(id) {
  const op = data.operators.find((o) => o.id === id);
  if (!op) return;
  closeDrawer();
  const cur = op.current;
  const mine = data.events.filter((e) => (op.configured ? e.operator === op.id : (!e.operator && e.machine === op.machine))).slice(0, 12);
  const row = (k, v) => (v ? `<dt>${esc(k)}</dt><dd>${v}</dd>` : '');
  const backdrop = document.createElement('div');
  backdrop.className = 'drawer-backdrop';
  const drawer = document.createElement('aside');
  drawer.className = 'drawer';
  drawer.setAttribute('role', 'dialog');
  drawer.setAttribute('aria-label', `Operator ${op.name}`);
  drawer.innerHTML = `
    <div class="entry-head">${avatar(op.avatar, op.name)}<div style="flex:1"><h2>${esc(op.name)}</h2>
      <div class="card-sub">${esc(op.description || (op.configured ? '' : 'Not a configured Operator: shown by machine and harness'))}</div></div>
      <button class="btn" type="button" data-close>Close</button></div>
    <p><span class="status-pill status-${esc(op.status)}">${esc(op.status)}</span></p>
    <dl class="kv">
      ${row('Machine', esc(op.machine) + (op.machine_reachable ? '' : ' (not answering)'))}
      ${row('Harnesses', esc(op.harnesses.join(', ')))}
      ${row('Active harness', esc(op.active_harness || ''))}
      ${cur ? row('Job', `<span class="mono">${esc(cur.id)}</span> (${esc(cur.state.toLowerCase())}${cur.purpose ? ', ' + esc(cur.purpose) : ''}, ${esc(cur.mode)})`) : ''}
      ${cur ? row('Project / branch', `<span class="mono">${esc(cur.repository || '')} / ${esc(cur.branch || 'no branch')}</span>`) : ''}
      ${cur && cur.started_utc ? row('Started', `${esc(shortTime(cur.started_utc))} (${elapsed(cur.started_utc)})`) : ''}
      ${row('Latest commit', op.latest_sha ? `<span class="mono">${esc(op.latest_sha)}</span>` : '')}
      ${row('Counters', `fix jobs ${op.counters.fixes} · reviews ${op.counters.reviews} · tests ${op.counters.tests_passed} passed, ${op.counters.tests_failed} failed · errors ${op.counters.errors}`)}
    </dl>
    ${cur ? `<p class="job-note">${esc(cur.task)}</p>` : ''}
    <div class="actions" style="margin:10px 0">
      ${cur && cur.waiting_approval ? '<button class="btn btn-primary" type="button" data-do="approve">Approve</button>' : ''}
      ${cur && ['RUNNING', 'QUEUED'].includes(cur.state) ? '<button class="btn btn-danger" type="button" data-do="stop">Stop job</button>' : ''}
      ${cur ? '<button class="btn" type="button" data-do="show">Show in chat</button><button class="btn" type="button" data-do="logs">Logs</button>' : ''}
      ${op.configured ? `<a class="btn" href="/settings#operators/${encodeURIComponent(op.id)}">Edit Operator</a>` : ''}
    </div>
    <h3 style="font-size:13px">Recent events</h3>
    ${mine.length ? mine.map((e) => `<div class="timeline-item"><time>${esc(e.utc.slice(11, 16))}</time><span>${esc(eventText(e))}</span></div>`).join('') : '<div class="ops-empty">None recorded.</div>'}`;
  document.body.append(backdrop, drawer);
  const close = () => { closeDrawer(); toggle.focus(); };
  backdrop.addEventListener('click', close);
  drawer.querySelector('[data-close]').addEventListener('click', close);
  drawer.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
  drawer.querySelectorAll('[data-do]').forEach((b) => b.addEventListener('click', () => {
    const what = b.dataset.do;
    if (what === 'approve') act({ action: 'approve', plan_id: cur.plan_id, job_id: cur.short_id });
    if (what === 'stop') act({ action: 'stop', plan_id: cur.plan_id, job_id: cur.short_id });
    if (what === 'show') chat(`show job ${cur.id}`);
    if (what === 'logs') chat(`logs ${cur.plan_id} ${cur.short_id}`);
    close();
  }));
  drawer.querySelector('[data-close]').focus();
}

// ---------------------------------------------------------------- polling and layout
// every 4 seconds while visible, every 15 seconds while the tab is hidden
async function poll() {
  clearTimeout(timer);
  try {
    const project = currentProject();
    data = await api(`/api/operations${project ? `?project=${encodeURIComponent(project)}` : ''}`);
    error = '';
  } catch (e) {
    error = e.status === 401 ? 'The server needs the access token: set it with Token at the top.' : e.message;
  }
  render();
  timer = setTimeout(poll, document.hidden ? 15000 : 4000);
}

function wide() { return window.matchMedia('(min-width: 1101px)').matches; }

function setOpen(open) {
  if (wide()) {
    workspace.classList.toggle('ops-collapsed', !open);
    try { localStorage.setItem(COLLAPSE_KEY, open ? '0' : '1'); } catch (e) { /* storage unavailable */ }
  } else {
    workspace.classList.toggle('ops-open', open);
  }
  toggle.setAttribute('aria-expanded', String(open));
}

toggle.addEventListener('click', () => {
  const open = wide() ? workspace.classList.contains('ops-collapsed') : !workspace.classList.contains('ops-open');
  setOpen(open);
  if (open) drawTopology();
});
document.addEventListener('visibilitychange', () => {
  const s = document.querySelector('#topology svg');
  if (s && s.pauseAnimations) { if (document.hidden) s.pauseAnimations(); else s.unpauseAnimations(); }
  if (!document.hidden) poll();
});
window.addEventListener('projectchange', () => poll());
window.addEventListener('ops:refresh', () => poll());
if (window.ResizeObserver) new ResizeObserver(() => drawTopology()).observe(panel);
let collapsed = false;
try { collapsed = localStorage.getItem(COLLAPSE_KEY) === '1'; } catch (e) { collapsed = false; }
if (wide()) setOpen(!collapsed); else toggle.setAttribute('aria-expanded', 'false');
render();
