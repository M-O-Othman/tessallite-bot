// tessallite-bot — a branch's progress in the loop: the findings chart on its card, and the
// history dialog (every step, review, retry, question and answer) opened from the card.
// Severity in Tessallite colours: LOW to HIGH is one green ramp (mint to deep green; in dark
// mode light to bright), and CRITICAL is brand gold, an alarm outside the ramp (--sev-*
// tokens: the greens validated as an ordinal ramp, gold checked against its neighbour, in
// light and dark); a legend and the history table carry it too, so colour is never the only cue.

import { api, esc } from './common.js';

const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
const SVG = 'http://www.w3.org/2000/svg';
const total = (c) => SEVERITIES.reduce((n, s) => n + (c?.[s] || 0), 0);
const said = (c) => SEVERITIES.filter((s) => c?.[s]).map((s) => c[s] + ' ' + s).join(', ') || 'no findings';

function make(tag, attrs, parent) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}

// Stacked columns, one per review, oldest left.  4px rounded tops, 2px surface gap between
// segments, a hairline baseline; each column's <title> is its tooltip.
function columns(series, { width, height, bar }) {
  const step = Math.min(bar + 4, width / Math.max(series.length, 1));
  width = Math.max(step * series.length, 40);   // drawn at its own size, left-aligned, never stretched
  const svg = make('svg', { viewBox: `0 0 ${width} ${height}`, width, height, class: 'findings-chart', role: 'img' });
  make('title', {}, svg).textContent = 'Findings per review, oldest left';
  const most = Math.max(1, ...series.map(total));
  const w = Math.min(bar, step - 2);
  make('line', { x1: 0, x2: width, y1: height - 0.5, y2: height - 0.5, class: 'findings-axis' }, svg);
  series.forEach((counts, i) => {
    const g = make('g', { class: 'findings-col' }, svg);
    make('title', {}, g).textContent = `Review ${i + 1}: ${said(counts)}`;
    const x = i * step + (step - w) / 2;
    let y = height - 1;   // stack upward from the baseline
    const parts = [...SEVERITIES].reverse().filter((s) => counts[s]);   // LOW at the base
    parts.forEach((s, k) => {
      const h = Math.max(3, (counts[s] / most) * (height - 4));
      const gap = k ? 2 : 0;   // 2px surface gap between segments
      const top = y - h, bottom = y - gap;
      const r = k === parts.length - 1 ? Math.min(4, w / 2, (bottom - top) / 2) : 0;   // rounded data end only
      make('path', { d: `M${x},${bottom}V${top + r}Q${x},${top} ${x + r},${top}H${x + w - r}Q${x + w},${top} ${x + w},${top + r}V${bottom}Z`,
        class: 'sev-' + s.toLowerCase() }, g);
      y = top;
    });
    if (!parts.length) make('rect', { x, y: height - 3, width: w, height: 2, class: 'findings-none' }, g);
    make('rect', { x: i * step, y: 0, width: step, height, class: 'findings-hit' }, g);   // hover target
  });
  return svg;
}

// The small chart on a branch card: findings per review, newest right.
export function cardChart(series) {
  if (!series || !series.length) return null;
  const box = document.createElement('div');
  box.className = 'card-chart';
  box.appendChild(columns(series, { width: Math.min(160, series.length * 14), height: 26, bar: 10 }));
  const last = series[series.length - 1];
  const note = document.createElement('span');
  note.className = 'live-item-meta';
  note.textContent = `Last review: ${said(last)}`;
  box.appendChild(note);
  return box;
}

function legend() {
  return '<div class="findings-legend">' + SEVERITIES.map((s) =>
    `<span><i class="swatch sev-${s.toLowerCase()}"></i>${s.charAt(0) + s.slice(1).toLowerCase()}</span>`).join('') + '</div>';
}

const STEP_WORDS = {
  gpt_bridge: { reported: 'Reviewed', failed: 'Review failed' },
  chief_of_staff: {},
  fixer_bot: { pushed: 'Fix pushed', failed: 'Fix failed' },
  chief_merge: { merged: 'Merged into the integration branch', failed: 'Merge failed', change_requested: 'Sent back for the owner\'s change' },
};

function when(utc) {
  const d = new Date(utc);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

let chiefName = 'the Chief of Staff';   // the current name, from the history response

function describe(e) {
  const d = e.detail || {}, ev = e.evidence || {};
  if (e.kind === 'step') {
    const words = STEP_WORDS[e.adapter] || {};
    if (e.adapter === 'gpt_bridge' && e.outcome === 'reported') return ['Reviewed', said(ev.counts)];
    if (e.adapter === 'chief_of_staff') return [chiefName + ' decided: ' + String(ev.final || e.outcome).replace(/_/g, ' '), ev.reason || ''];
    if (e.adapter === 'chief_merge' && e.outcome === 'merged') {
      const how = { chief: chiefName + ' resolved the conflicts', owner: 'merged with your choices', none: 'no conflict' };
      return ['Merged by ' + chiefName, (how[ev.resolved_by] || '') + ((ev.conflicts || []).length ? ': ' + ev.conflicts.join(', ') : '')];
    }
    if (e.adapter === 'fixer_bot' && e.outcome === 'pushed')
      return ['Fix pushed' + (ev.bot ? ' by ' + ev.bot : ''), (ev.previous_sha || '').slice(0, 8) + ' → ' + (ev.pushed_sha || '').slice(0, 8)];
    return [words[e.outcome] || (e.step + ': ' + e.outcome).replace(/_/g, ' '), ev.error || ''];
  }
  if (e.kind === 'scenario_enqueued') return [d.resumed ? 'Queued again' : 'Added to the loop', ''];
  if (e.kind === 'scenario_task_released') return ['Postponed', d.reason || ''];
  if (e.kind === 'scenario_paused') return ['Waiting for you', d.reason || ''];
  if (e.kind === 'fixer_question') {
    const head = d.needs_owner ? 'Fixer asked; sent to you' : 'Fixer asked; ' + chiefName + ' answered';
    const answer = d.needs_owner ? 'Options: ' + (d.options || []).join(' | ')
      : `${d.answer} (confidence ${d.confidence || '?'}${d.change && d.change !== 'none' ? ', changes ' + d.change : ''})`;
    return [head, 'Question: ' + (d.question || '').slice(-600) + '\n' + answer];
  }
  if (e.kind === 'fixer_answered') return ['You answered', d.answer || ''];
  if (e.kind === 'merge_owner_asked') return ['Merge needs your decision', (d.files || []).join(', ')];
  return [e.kind, ''];
}

function historyTable(entries) {
  const rows = entries.map((e) => {
    const [what, more] = describe(e);
    const findings = (e.findings || []).length ? `<details><summary>${e.findings.length} finding${e.findings.length === 1 ? '' : 's'}</summary><ul>`
      + e.findings.map((f) => `<li><span class="sev-label">${esc(f.severity)}</span> ${esc(f.id)} <code>${esc(f.where)}</code> ${esc(f.title)}</li>`).join('')
      + '</ul></details>' : '';
    // the steps the Bot or reviewer reported on its task, in its own words
    const steps = (e.task_steps || []).length ? `<details><summary>${e.task_steps.length} step${e.task_steps.length === 1 ? '' : 's'}</summary><ul>`
      + e.task_steps.map((t) => `<li><strong>${esc(t.step)}</strong>: ${esc(t.state)}${t.note ? ' - ' + esc(t.note) : ''}</li>`).join('')
      + '</ul></details>' : '';
    return `<tr><td class="nowrap">${esc(when(e.utc))}</td><td><strong>${esc(what)}</strong>`
      + (more ? `<div class="history-more">${esc(more)}</div>` : '') + findings + steps + '</td></tr>';
  });
  return `<table class="history-table"><thead><tr><th>When</th><th>What happened</th></tr></thead><tbody>${rows.join('')}</tbody></table>`;
}

// The dialog for one branch: summary, findings per review, and the full history.
export async function openHistory(entry) {
  const dialog = document.createElement('dialog');
  dialog.className = 'history-dialog';
  dialog.setAttribute('aria-label', 'History of ' + entry.branch);
  dialog.innerHTML = `<div class="net-dialog-head"><strong>${esc(entry.branch)}</strong>
    <span class="net-dialog-note">${esc((entry.routine || '').replace(/_/g, ' '))}</span>
    <button class="btn" type="button" data-close>Close</button></div><div data-body>Loading the history…</div>`;
  document.body.appendChild(dialog);
  const close = () => { dialog.close(); dialog.remove(); };
  dialog.querySelector('[data-close]').addEventListener('click', close);
  dialog.addEventListener('cancel', () => dialog.remove());
  dialog.addEventListener('click', (e) => { if (e.target === dialog) close(); });
  dialog.showModal();
  const body = dialog.querySelector('[data-body]');
  try {
    const q = new URLSearchParams({ project: entry.project, routine: entry.routine, branch: entry.branch });
    const h = await api('/api/loop/history?' + q);
    const s = h.summary;
    chiefName = h.chief || chiefName;
    body.innerHTML = `<div class="history-facts">
        <div><span>Now</span><strong>${esc((h.step || '').replace(/_/g, ' '))} · ${esc((h.state || '').toLowerCase())}</strong></div>
        <div><span>Fix cycles</span><strong>${h.cycles}</strong></div>
        <div><span>Reviews</span><strong>${s.reviews}</strong></div>
        <div><span>Findings raised</span><strong>${total(s.findings)}</strong></div>
        <div><span>Fixes pushed</span><strong>${s.fixes_pushed}</strong></div>
        <div><span>Retries</span><strong>${s.retries}</strong></div>
        <div><span>Questions</span><strong>${s.questions}${s.owner_answers ? ' (' + s.owner_answers + ' answered by you)' : ''}</strong></div>
      </div>
      <h3>Findings per review</h3><div data-chart></div>${legend()}
      <h3>History</h3>${historyTable(h.entries)}`;
    const chart = body.querySelector('[data-chart]');
    if (h.series.length) chart.appendChild(columns(h.series.map((x) => x.counts), { width: 640, height: 120, bar: 24 }));
    else chart.textContent = 'No review yet.';
  } catch (err) {
    body.textContent = 'Could not read the history: ' + err.message;
  }
}
