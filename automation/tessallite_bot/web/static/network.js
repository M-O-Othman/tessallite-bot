// tessallite-bot — the Live Agent Network: Workplan → Operator (machine · harness) → Branch.
// Data: GET /api/operations (the coordinator's own records).  Every configured Operator is
// always on the canvas; paths glow and particles move only while that Operator's job is
// RUNNING.  The SVG is rebuilt only when the picture changes, so particles keep moving
// through the regular polls.  "Preview motion" shows clearly labelled sample data.

import { api, esc } from './common.js';
import { glyph } from './avatars.js';
import { currentProject } from './project-selector.js';

const root = document.getElementById('network');
const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const MAX_ROWS = 4;
const W = 980;
const H = 530;

let data = null;
let error = '';
let timer = null;
let builtKey = '';
let selected = null;
let demo = false;
let demoTimer = null;

const SAMPLE = {
  demo: true,
  counts: { running: 1, waiting: 1 },
  stats: { active: 2, fixes: 5, reviews: 3 },
  plan: { id: 'SAMPLE', label: 'Fix & review', sub: '2 parallel jobs' },
  rows: [
    { id: 'sample-a', name: 'Atlas', avatar: 'compass', status: 'Working', machine: 'build-01', harness: 'codex',
      branch: 'issue-group-10-FIELDLIST', counters: { fixes: 3, reviews: 1, tests_passed: 2, tests_failed: 0 }, job: null },
    { id: 'sample-b', name: 'Mira', avatar: 'prism', status: 'Working', machine: 'build-02', harness: 'claude',
      branch: 'issue-group-17-PERIOD', counters: { fixes: 2, reviews: 2, tests_passed: 1, tests_failed: 0 }, job: null },
  ],
  hidden: 0,
  latest: 'Sample data: nothing here is real work.',
};

// ---------------------------------------------------------------- model from live data
function model() {
  const ops = data.operators;
  const working = (o) => ({ Working: 0, Waiting: 1, Blocked: 2, Unknown: 3, Queued: 4, Completed: 5, Idle: 6 }[o.status] ?? 9);
  const sorted = [...ops].sort((a, b) => working(a) - working(b) || a.name.localeCompare(b.name));
  const rows = sorted.slice(0, MAX_ROWS).map((o) => {
    const last = data.branches.find((b) => b.operators.includes(o.id) || b.operators.includes(o.name));
    const branch = (o.current && o.current.branch) || (last && last.branch) || null;
    const counters = (data.branches.find((b) => b.branch === branch) || {}).counters || o.counters;
    return {
      id: o.id, name: o.name, avatar: o.avatar, status: o.status, machine: o.machine,
      harness: o.active_harness || (o.harnesses || [])[0] || '', branch, counters, job: o.current, operatorCounters: o.counters,
    };
  });
  const active = data.active.filter((j) => j.state === 'RUNNING');
  const plans = [...new Set(data.active.map((j) => j.plan_id))];
  const plan = plans.length
    ? { id: plans[0], label: plans.length > 1 ? `${plans.length} workplans` : plans[0],
        sub: `${data.active.filter((j) => j.plan_id === plans[0]).length} job(s) in progress` }
    : { id: null, label: 'No active workplan', sub: 'waiting for instructions' };
  const totals = data.operators.reduce((t, o) => ({ fixes: t.fixes + o.counters.fixes, reviews: t.reviews + o.counters.reviews }), { fixes: 0, reviews: 0 });
  const latest = data.events[0];
  return {
    demo: false,
    stats: { active: data.operators.filter((o) => o.status === 'Working').length, fixes: totals.fixes, reviews: totals.reviews },
    plan, rows, hidden: Math.max(0, sorted.length - MAX_ROWS), running: active.length,
    latest: latest ? eventLine(latest) : 'No activity recorded yet for this project.',
  };
}

const EVENT_TEXT = {
  job_started: 'started', job_finished: 'finished', job_blocked: 'was blocked', job_failed: 'failed',
  job_stopped: 'was stopped', approval_required: 'waits for approval', review_artifact_saved: 'saved a review',
  git_sha_observed: 'committed', machine_unreachable: 'does not answer', machine_reachable: 'answers again',
};

function eventLine(e) {
  const op = e.operator && data.operators.find((o) => o.id === e.operator);
  const who = e.kind.startsWith('machine_') ? `Machine ${e.machine}` : (op ? op.name : (e.machine || 'A job'));
  const job = (e.job_id || '').split(':')[1] || '';
  return `${e.utc.slice(11, 16)} UTC · ${who} ${EVENT_TEXT[e.kind] || e.kind}${job ? ' ' + job : ''}${e.branch ? ' on ' + e.branch : ''}`
    + (e.kind === 'git_sha_observed' && e.detail.end_sha ? ` (${e.detail.end_sha.slice(0, 9)})` : '');
}

// ---------------------------------------------------------------- drawing
function tone(status) {
  return { Working: 'active', Waiting: 'waiting', Blocked: 'blocked', Unknown: 'blocked' }[status] || 'idle';
}

function wrap(text, size) {
  if (!text) return ['no branch', ''];
  if (text.length <= size) return [text, ''];
  // break after the last hyphen or slash that fits, else at the width
  const cut = Math.max(text.lastIndexOf('-', size - 1), text.lastIndexOf('/', size - 1));
  const at = cut > size / 3 ? cut + 1 : size;
  const rest = text.slice(at);
  return [text.slice(0, at), rest.length > size ? rest.slice(0, size - 1) + '…' : rest];
}

function geometry(m) {
  const n = Math.max(1, m.rows.length);
  const top = 82;
  const space = (H - top - 30) / n;
  const nodeH = Math.min(132, space - 18);
  return { n, rowY: (i) => top + space * (i + 0.5), nodeH, midY: top + (H - top - 30) / 2 };
}

function particle(d, i, gold) {
  if (reduceMotion) return '';
  const cls = gold ? 'gold' : '';
  const dur = (3.4 + (i % 3) * 0.3).toFixed(1);
  const begin = ((i * 0.45) % 1.8).toFixed(2);
  return `<circle class="net-halo ${cls}" r="11"><animateMotion dur="${dur}s" begin="${begin}s" repeatCount="indefinite" path="${d}"/></circle>
    <circle class="net-particle ${cls}" r="4"><animateMotion dur="${dur}s" begin="${begin}s" repeatCount="indefinite" path="${d}"/></circle>`;
}

function counterText(c) {
  if (!c) return '';
  const tests = c.tests_passed + c.tests_failed;
  return `${c.fixes} fix job${c.fixes === 1 ? '' : 's'} · ${c.reviews} review${c.reviews === 1 ? '' : 's'}${tests ? ` · tests ${c.tests_passed}/${tests}` : ''}`;
}

function build(m) {
  const g = geometry(m);
  const planTone = m.rows.some((r) => r.status === 'Working') ? 'active' : (m.plan.id || m.demo ? 'waiting' : 'idle');
  let edges = '';
  let particles = '';
  let nodes = '';
  m.rows.forEach((r, i) => {
    const y = g.rowY(i);
    const t = tone(r.status);
    const d1 = `M 222 ${g.midY} C 270 ${g.midY}, 270 ${y}, 338 ${y}`;
    const d2 = `M 610 ${y} C 655 ${y}, 668 ${y}, 706 ${y}`;
    edges += `<path class="net-flow ${t}" d="${d1}"/><path class="net-flow ${t}" d="${d2}"/>`;
    if (r.status === 'Working') particles += particle(d1, i * 2, i % 2 === 1 && m.demo) + particle(d2, i * 2 + 1, i % 2 === 1 && m.demo);
    const top = y - g.nodeH / 2;
    const compact = g.nodeH < 110;
    const [b1, b2] = wrap(r.branch, 27);
    nodes += `<g class="net-node ${t}${selected === r.id ? ' selected' : ''}" data-row="${esc(r.id)}" tabindex="0" role="button"
        aria-label="${esc(`${r.name}, ${r.status}, ${r.harness} on ${r.machine}, branch ${r.branch || 'none'}`)}">
      <rect class="net-card ${t}${t === 'active' && !reduceMotion ? ' lift' : ''}" x="338" y="${top}" width="272" height="${g.nodeH}" rx="18"/>
      <g class="net-avatar" transform="translate(${358} ${top + 14}) scale(1.5)">${glyph(r.avatar, r.name)}</g>
      <text x="409" y="${top + 30}" class="net-title">${esc(r.name)}</text>
      <text x="409" y="${top + 49}" class="net-state" data-field="status">${esc(r.status.toUpperCase())}</text>
      ${compact ? `<text x="356" y="${top + g.nodeH - 14}" class="net-mono">${esc(r.machine)} → ${esc(r.harness)}</text>` : `
      <rect x="356" y="${top + g.nodeH - 51}" width="104" height="36" rx="8" class="net-pill"/>
      <text x="408" y="${top + g.nodeH - 37}" text-anchor="middle" class="net-pill-label">MACHINE</text>
      <text x="408" y="${top + g.nodeH - 23}" text-anchor="middle" class="net-mono">${esc(r.machine)}</text>
      <text x="472" y="${top + g.nodeH - 27}" class="net-arrow">→</text>
      <rect x="488" y="${top + g.nodeH - 51}" width="104" height="36" rx="8" class="net-pill"/>
      <text x="540" y="${top + g.nodeH - 37}" text-anchor="middle" class="net-pill-label">HARNESS</text>
      <text x="540" y="${top + g.nodeH - 23}" text-anchor="middle" class="net-mono">${esc(r.harness)}</text>`}
    </g>
    <g class="net-node ${t}" data-row="${esc(r.id)}" role="button" tabindex="0" aria-label="${esc(`Branch ${r.branch || 'none'}: ${counterText(r.counters)}`)}">
      <rect class="net-card ${t}" x="706" y="${top}" width="240" height="${g.nodeH}" rx="18"/>
      <text x="724" y="${top + 26}" class="net-label">BRANCH</text>
      <text x="724" y="${top + 48}" class="net-mono">${esc(b1)}</text>
      ${b2 && !compact ? `<text x="724" y="${top + 65}" class="net-mono">${esc(b2)}</text>` : ''}
      <text x="724" y="${top + g.nodeH - 16}" class="net-counter" data-field="counters">${esc(counterText(r.counters))}</text>
    </g>`;
  });
  if (!m.rows.length) {
    nodes += `<text x="474" y="${g.midY}" text-anchor="middle" class="net-empty">No Operators configured yet: add them in Settings.</text>`;
  }
  const plan = `<g class="net-node ${planTone}" ${m.plan.id && !m.demo ? `data-plan="${esc(m.plan.id)}" role="button" tabindex="0"` : ''}>
      <rect class="net-card plan ${planTone}" x="46" y="${g.midY - 53}" width="176" height="106" rx="18"/>
      <text x="66" y="${g.midY - 23}" class="net-label">WORKPLAN</text>
      <text x="66" y="${g.midY + 4}" class="net-title small">${esc(m.plan.label)}</text>
      <text x="66" y="${g.midY + 29}" class="net-mono">${esc(m.plan.sub)}</text></g>`;
  const more = m.hidden ? `<text x="826" y="${H - 14}" text-anchor="middle" class="net-label">+${m.hidden} more Operators</text>` : '';
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Live agent network: ${m.rows.length} Operators${m.demo ? ', sample data' : ''}">
    <text x="50" y="47" class="net-label">WORKPLAN</text>
    <text x="346" y="47" class="net-label">OPERATORS · MACHINES · HARNESSES</text>
    <text x="719" y="47" class="net-label">BRANCHES</text>
    ${edges}<g class="net-particles">${particles}</g>${plan}${nodes}${more}</svg>`;
}

function keyOf(m) {
  return JSON.stringify([m.demo, m.plan.label, m.hidden, m.rows.map((r) => [r.id, r.name, r.avatar, r.status, r.machine, r.harness, r.branch])]);
}

// ---------------------------------------------------------------- page regions
function render() {
  const m = demo ? SAMPLE : (data ? model() : null);
  const stats = document.getElementById('netStats');
  const canvas = document.getElementById('netCanvas');
  const status = document.getElementById('netStatus');
  const badge = document.getElementById('netBadge');
  const previewButton = document.getElementById('btnPreview');
  if (!m) {
    status.textContent = error || 'Loading';
    return;
  }
  stats.innerHTML = [[m.stats.active, 'Operators working'], [m.stats.fixes, 'Fix jobs completed'], [m.stats.reviews, 'Reviews completed']]
    .map(([n, label]) => `<div class="net-stat"><b>${n}</b><span>${label}</span></div>`).join('');
  const key = keyOf(m);
  if (key !== builtKey) {
    canvas.querySelector('.net-svg-host').innerHTML = build(m);
    builtKey = key;
    wire(m);
  } else {
    // same picture: update text only, so moving particles are not restarted
    m.rows.forEach((r) => {
      canvas.querySelectorAll(`[data-row="${CSS.escape(r.id)}"] [data-field="counters"]`).forEach((n) => { n.textContent = counterText(r.counters); });
    });
  }
  canvas.classList.toggle('demo', m.demo);
  badge.hidden = !m.demo;
  previewButton.textContent = m.demo ? 'Back to live' : 'Preview motion';
  const row = selected && m.rows.find((r) => r.id === selected);
  status.innerHTML = error ? esc(error) : (row ? detailLine(row, m) : esc(m.latest));
  status.classList.toggle('clickable', !!(row && row.job));
  if (document.hidden) pause(true);
}

function detailLine(r, m) {
  const job = r.job ? ` · job ${r.job.id} (${r.job.state.toLowerCase()}${r.job.purpose ? ', ' + r.job.purpose : ''})` : '';
  const c = r.operatorCounters || r.counters;
  return `<b>${esc(r.name)}</b> · ${esc(r.harness)} on ${esc(r.machine)} · ${esc(r.branch || 'no branch')}${esc(job)} · ${esc(counterText(c))}`
    + (r.job && !m.demo ? ' · <u>show logs</u>' : '') + (m.demo ? ' · sample data' : '');
}

function wire(m) {
  root.querySelectorAll('[data-row]').forEach((n) => {
    const choose = () => {
      selected = selected === n.dataset.row ? null : n.dataset.row;
      // selection only changes a class and the detail line; the particles keep running
      root.querySelectorAll('[data-row]').forEach((x) => x.classList.toggle('selected', x.dataset.row === selected));
      render();
    };
    n.addEventListener('click', choose);
    n.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(); } });
  });
  root.querySelectorAll('[data-plan]').forEach((n) => n.addEventListener('click', () => chat(`show plan ${n.dataset.plan}`)));
}

function chat(text) {
  window.dispatchEvent(new CustomEvent('chat:send', { detail: { text } }));
}

function pause(hidden) {
  const svg = root.querySelector('svg');
  if (svg && svg.pauseAnimations) { if (hidden) svg.pauseAnimations(); else svg.unpauseAnimations(); }
}

async function poll() {
  clearTimeout(timer);
  try {
    const project = currentProject();
    data = await api(`/api/operations${project ? `?project=${encodeURIComponent(project)}` : ''}`);
    error = '';
  } catch (e) {
    error = e.status === 401 ? 'The server needs the access token: open Settings (gear, top right) and enter it.' : e.message;
  }
  if (!demo) render();
  timer = setTimeout(poll, document.hidden ? 15000 : 4000);
}

function setDemo(on) {
  demo = on;
  clearTimeout(demoTimer);
  selected = null;
  builtKey = '';
  if (on) demoTimer = setTimeout(() => setDemo(false), 30000);
  render();
}

document.getElementById('btnPreview').addEventListener('click', () => setDemo(!demo));
document.getElementById('netStatus').addEventListener('click', () => {
  const row = data && !demo && selected && model().rows.find((r) => r.id === selected);
  if (row && row.job) chat(`logs ${row.job.plan_id} ${row.job.short_id}`);
});
document.addEventListener('visibilitychange', () => { pause(document.hidden); if (!document.hidden) poll(); });
window.addEventListener('projectchange', () => { selected = null; builtKey = ''; poll(); });
window.addEventListener('ops:refresh', () => poll());
