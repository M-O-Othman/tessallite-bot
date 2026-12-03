// tessallite-bot — the task list (owner, 20 Nov 2026: "punchcard style dialog box with all
// planned, completed tasks ... and history ... in compact format").
// One row per task, one column per stage (make, review, fix, merge).  Each cell is a mark
// (done, running, waiting, planned, failed) with its duration; the review cell adds the
// review count and the latest findings by severity.  The mark's shape and the words in each
// cell's tooltip carry the state, so colour is never the only cue.  Data: /api/tasks/board.

import { api, esc } from './common.js';
import { openHistory } from './loop-history.js';
import { currentProject } from './project-selector.js';

const STAGES = [['make', 'Make'], ['review', 'Review'], ['fix', 'Fix'], ['merge', 'Merge']];
const SEVERITIES = [['CRITICAL', 'C', 'critical'], ['HIGH', 'H', 'high'], ['MEDIUM', 'M', 'medium'], ['LOW', 'L', 'low']];
const WORDS = { done: 'done', running: 'running now', waiting: 'waiting to start', planned: 'planned',
  failed: 'did not finish', cancelled: 'cancelled', none: 'not part of this task' };
const REFRESH_MS = 10000;

// one format for every elapsed time in the pages: HH:MM (owner, 20 Nov 2026)
export function duration(minutes) {
  if (minutes === undefined || minutes === null) return '';
  const m = Math.max(0, Math.round(minutes));
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
}
export const since = (utc) => (utc ? (Date.now() - new Date(utc).getTime()) / 60000 : null);
export const clock = (utc) => (utc ? new Date(utc).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '');

export function findings(counts) {
  if (!counts) return '';
  const chips = SEVERITIES.filter(([s]) => counts[s]).map(([s, letter, cls]) =>
    `<span class="tb-sev sev-${cls}" title="${counts[s]} ${s}">${letter}${counts[s]}</span>`);
  return chips.length ? chips.join('') : '<span class="tb-clean" title="no findings">clean</span>';
}

function cell(name, stage) {
  const state = stage?.state || 'none';
  if (state === 'none') return '<td class="tb-cell tb-none" title="not part of this task">–</td>';
  let text = '';
  let tip = `${name}: ${WORDS[state] || state}`;
  if (name === 'merge') {
    text = state === 'done' ? clock(stage.utc) : '';
  } else if (state === 'running' || state === 'waiting') {
    const spent = since(stage.since);
    text = spent !== null ? duration(spent) : '';
    if (stage.minutes) text = `${duration(stage.minutes)}+${text}`;
  } else {
    text = duration(stage.minutes);
  }
  if (stage.count > 1) { text += ` ×${stage.count}`; tip += `, ${stage.count} times`; }
  if (stage.minutes) tip += `, ${duration(stage.minutes)} in total`;
  if (stage.bot) tip += `, ${stage.bot}`;
  if (name === 'review' && stage.history?.length) {
    tip += '; reviews: ' + stage.history.map((r, i) =>
      `#${i + 1} ${duration(r.minutes) || '?'} ` + (SEVERITIES.filter(([s]) => r.counts[s]).map(([s, l]) => l + r.counts[s]).join(' ') || 'clean')).join(', ');
  }
  const extra = name === 'review' ? `<span class="tb-findings">${findings(stage.counts)}</span>` : '';
  return `<td class="tb-cell" title="${esc(tip)}"><span class="tb-mark tb-${state}" aria-hidden="true"></span>`
    + `<span class="tb-time">${esc(text)}</span>${extra}<span class="sr-only">${esc(tip)}</span></td>`;
}

// "lane/L05-query-log-access" -> ["L05", "query log access"]; other names whole
export function nameParts(branch) {
  const name = String(branch || '').replace(/^lane\//, '');
  const match = name.match(/^([A-Za-z]+\d+)-(.*)$/);
  return match ? [match[1], match[2].replace(/-/g, ' ')] : [name, ''];
}

function shortName(row) {
  const [id, rest] = nameParts(row.branch);
  return `<strong>${esc(id)}</strong> ${esc(rest)}`;
}

function table(rows) {
  if (!rows.length) return '<p class="live-empty">No task matches this filter.</p>';
  const head = STAGES.map(([, label]) => `<th>${label}</th>`).join('');
  const body = rows.map((row) => `<tr class="tb-row tb-is-${row.state}" data-branch="${esc(row.branch)}"`
      + `${row.in_routine ? ` data-routine="${esc(row.routine)}" data-project="${esc(row.project)}" title="Open its history"` : ''}>`
      + `<td class="tb-name" title="${esc(row.title || row.branch)}"><span class="tb-mark tb-row-${row.state}" aria-hidden="true"></span>${shortName(row)}`
      + `<span class="tb-status">${esc(row.status || '')}</span></td>`
      + `<td class="tb-track">${esc(row.track || '')}</td>`
      + STAGES.map(([name]) => cell(name, row.stages[name])).join('') + '</tr>').join('');
  return `<table class="tb-table"><thead><tr><th>Task</th><th title="Track">Trk</th>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

export function openTaskBoard() {
  const dialog = document.createElement('dialog');
  dialog.className = 'history-dialog task-board';
  dialog.setAttribute('aria-label', 'All tasks');
  dialog.innerHTML = `<div class="net-dialog-head"><strong>All tasks</strong>
      <span class="net-dialog-note" data-totals></span><button class="btn" type="button" data-close>Close</button></div>
    <div class="tb-filters" role="toolbar" aria-label="Filter the tasks">
      <span data-states></span><span class="tb-sep"></span><span data-tracks></span></div>
    <div class="tb-legend"><span><span class="tb-mark tb-done"></span>done</span><span><span class="tb-mark tb-running"></span>running</span>
      <span><span class="tb-mark tb-waiting"></span>waiting</span><span><span class="tb-mark tb-planned"></span>planned</span>
      <span><span class="tb-mark tb-failed"></span>did not finish</span><span>C H M L: findings of the latest review by severity</span></div>
    <div data-body>Loading the tasks…</div>`;
  document.body.appendChild(dialog);
  let timer = null;
  let data = null;
  const filter = { state: 'all', track: 'all' };
  const close = () => { clearTimeout(timer); dialog.close(); dialog.remove(); };
  dialog.querySelector('[data-close]').addEventListener('click', close);
  dialog.addEventListener('cancel', () => { clearTimeout(timer); dialog.remove(); });
  dialog.addEventListener('click', (e) => { if (e.target === dialog) close(); });
  const body = dialog.querySelector('[data-body]');

  function buttons(where, options, key) {
    where.innerHTML = options.map(([value, label]) =>
      `<button type="button" class="tb-filter" data-${key}="${esc(value)}" aria-pressed="${filter[key] === value}">${esc(label)}</button>`).join('');
  }
  function paint() {
    if (!data) return;
    const t = data.totals;
    dialog.querySelector('[data-totals]').textContent =
      `planned ${t.planned} · active ${t.active} · done ${t.done}` + (t.attention ? ` · needs you ${t.attention}` : '');
    buttons(dialog.querySelector('[data-states]'), [['all', 'All'], ['planned', 'Planned'], ['active', 'Active'],
      ['done', 'Done'], ['attention', 'Needs you']], 'state');
    const tracks = [...new Set(data.tasks.map((r) => r.track).filter(Boolean))].sort();
    buttons(dialog.querySelector('[data-tracks]'), [['all', 'All tracks'], ...tracks.map((x) => [x, 'Track ' + x])], 'track');
    const rows = data.tasks.filter((r) => (filter.state === 'all' || r.state === filter.state)
      && (filter.track === 'all' || r.track === filter.track));
    body.innerHTML = table(rows);
  }
  async function load() {
    try {
      const project = currentProject();
      data = await api('/api/tasks/board' + (project ? '?project=' + encodeURIComponent(project) : ''));
      paint();
    } catch (err) {
      body.textContent = 'Could not read the tasks: ' + err.message;
    }
    if (dialog.open) timer = setTimeout(load, REFRESH_MS);
  }
  dialog.addEventListener('click', (e) => {
    const choice = e.target.closest('[data-state],[data-track]');
    if (choice) {
      if (choice.dataset.state) filter.state = choice.dataset.state;
      if (choice.dataset.track) filter.track = choice.dataset.track;
      paint();
      return;
    }
    const row = e.target.closest('.tb-row[data-routine]');   // a task in a routine: its full history
    if (row) openHistory({ branch: row.dataset.branch, routine: row.dataset.routine, project: row.dataset.project });
  });
  dialog.showModal();
  load();
}
