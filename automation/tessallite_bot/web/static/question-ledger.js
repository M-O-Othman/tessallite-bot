// tessallite-bot — the question ledger (owner, 22 Nov 2026: "a ledger of questions and answers
// raised from bots or chief of staff and answered by chief of staff or owner, including owner
// selection of option ... in an easy readable form").
// One entry per question, newest first: who asked, on which task, the question, the options with
// the one chosen, the answer and who gave it, and any follow-up typed on the card.  The state is
// written in words on every entry, so colour is never the only cue.  Data: /api/questions.

import { api, esc, projectDialog } from './common.js';
import { goToCard } from './attention.js';
import { renderMarkdown } from './markdown.js';
import { currentProject } from './project-selector.js';
import { nameParts } from './task-board.js';

const REFRESH_MS = 15000;
const LONG_QUESTION = 420;   // characters; a longer question is shortened until opened

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace('T', ' ');
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function task(branch) {
  if (!branch) return 'No task';
  const [id, rest] = nameParts(branch);
  return `<strong>${esc(id)}</strong>${rest ? ' ' + esc(rest) : ''}`;
}

function status(row) {
  if (row.state === 'open') return ['open', 'Waiting for an answer'];
  if (row.state === 'replaced') return ['replaced', 'Replaced by a newer question'];
  if (row.state === 'withdrawn') return ['replaced', 'Withdrawn: what it asked about changed'];
  return ['answered', `Answered by ${row.answered_by || 'unknown'}, ${when(row.answered_utc)}`];
}

function options(row) {
  if (!row.options.length) return '';
  const items = row.options.map((label) => {
    const chosen = row.choice && label === row.choice;
    return `<li class="${chosen ? 'qa-chosen' : ''}">${esc(label)}${chosen ? ' <span class="qa-tag">Chosen</span>' : ''}</li>`;
  }).join('');
  return `<div class="qa-label">Options</div><ul class="qa-options">${items}</ul>`;
}

// The question stands on its own (owner, 24 Nov 2026): a Bot's own message, its working notes
// with file names and earlier work, folds away under the card; the owner's and the Chief's
// follow-ups stay in view.
const PLAIN_VOICES = ['owner', 'chief'];

function threadItems(items) {
  return '<ol class="qa-thread">' + items.map((t) =>
    `<li><span class="qa-meta">${esc(t.by || '')}, ${esc(when(t.utc))}</span><div class="md">${renderMarkdown(t.text)}</div></li>`).join('') + '</ol>';
}

function thread(row) {
  const plain = row.thread.filter((t) => PLAIN_VOICES.includes(t.by));
  const notes = row.thread.filter((t) => !PLAIN_VOICES.includes(t.by));
  const shown = plain.length ? '<div class="qa-label">Follow-up</div>' + threadItems(plain) : '';
  const folded = notes.length
    ? `<details class="qa-notes"><summary>Technical notes (${notes.length})</summary>${threadItems(notes)}</details>` : '';
  return shown + folded;
}

function entry(row, expanded) {
  const [tone, words] = status(row);
  const long = (row.question || '').length > LONG_QUESTION;
  const answer = row.state === 'open' ? ''
    : `<div class="qa-label">Answer</div><div class="qa-answer md">${renderMarkdown(row.answer || '(no words recorded)')}</div>`;
  const go = row.state === 'open' && row.entry_id
    ? `<button type="button" class="btn qa-go" data-go="${row.entry_id}">Go to its card</button>` : '';
  return `<article class="qa-entry qa-${tone}" data-id="${row.id}">
    <div class="qa-head"><span class="qa-num">#${row.id}</span><span class="qa-task">${task(row.branch)}</span>
      <span class="qa-meta">asked by ${esc(row.asked_by || 'unknown')}, ${esc(when(row.asked_utc))}</span>
      <span class="qa-state">${esc(words)}</span>${go}</div>
    <div class="qa-question md${long && !expanded ? ' qa-clamp' : ''}">${renderMarkdown(row.question)}</div>
    ${long ? `<button type="button" class="link-button qa-more" data-more="${row.id}">${expanded ? 'Show less' : 'Show the whole question'}</button>` : ''}
    ${options(row)}${answer}${thread(row)}</article>`;
}

export function openQuestionLedger() {
  const dialog = document.createElement('dialog');
  dialog.className = 'history-dialog qa-ledger';
  dialog.setAttribute('aria-label', 'Questions and answers');
  dialog.innerHTML = `<div class="net-dialog-head"><strong>Questions and answers</strong>
      <span class="net-dialog-note" data-totals></span><button class="btn" type="button" data-close>Close</button></div>
    <p class="qa-daily" data-daily hidden></p>
    <div class="tb-filters" role="toolbar" aria-label="Filter the questions"><span data-states></span>
      <span class="tb-sep"></span><input type="search" class="qa-search" placeholder="Search questions, answers and tasks" aria-label="Search"></div>
    <div data-body class="qa-list">Loading the questions…</div>`;
  document.body.appendChild(dialog);
  let timer = null;
  let rows = null;
  let filter = 'all';
  let search = '';
  const expanded = new Set();
  const body = dialog.querySelector('[data-body]');
  const project = currentProject();
  const {signal, close} = projectDialog(dialog);
  signal.addEventListener('abort', () => clearTimeout(timer));
  const FILTERS = [['all', 'All', () => true], ['open', 'Waiting', (r) => r.state === 'open'],
    ['owner', 'Answered by you', (r) => r.state === 'answered' && r.answered_by_id === 'owner'],
    ['others', 'Answered by the Chief of Staff', (r) => r.state === 'answered' && r.answered_by_id === 'chief'],
    ['replaced', 'Replaced or withdrawn', (r) => r.state === 'replaced' || r.state === 'withdrawn']];

  function paint() {
    if (!rows) return;
    const count = (key) => rows.filter(FILTERS.find((f) => f[0] === key)[2]).length;
    dialog.querySelector('[data-totals]').textContent =
      `${rows.length} recent questions · waiting ${count('open')} · answered by you ${count('owner')} · by the Chief of Staff ${count('others')}`;
    dialog.querySelector('[data-states]').innerHTML = FILTERS.map(([key, label]) =>
      `<button type="button" class="tb-filter" data-filter="${key}" aria-pressed="${filter === key}">${esc(label)}</button>`).join('');
    const test = FILTERS.find((f) => f[0] === filter)[2];
    const words = search.toLowerCase();
    const shown = rows.filter((r) => test(r) && (!words
      || [r.question, r.answer, r.branch, r.asked_by, r.answered_by, r.choice].join(' ').toLowerCase().includes(words)));
    body.innerHTML = shown.length ? shown.map((r) => entry(r, expanded.has(r.id))).join('')
      : '<p class="live-empty">No question matches this filter.</p>';
  }
  async function load() {
    try {
      const response = await api('/api/questions' + (project ? '?project=' + encodeURIComponent(project) : ''), {signal});
      if (signal.aborted) return;
      rows = response.questions;
      const daily = response.daily_answers;
      const summary = dialog.querySelector('[data-daily]');
      summary.hidden = !daily;
      if (daily) summary.textContent = `Answers on ${daily.day} UTC · You ${daily.owner} · Chief of Staff ${daily.chief}` +
          (project ? ' · Includes shared questions' : '');
      paint();
    } catch (err) {
      if (signal.aborted) return;
      rows = null;
      dialog.querySelector('[data-daily]').hidden = true;
      dialog.querySelector('[data-totals]').textContent = '';
      body.textContent = 'Could not read the questions: ' + err.message;
    }
    if (dialog.open) timer = setTimeout(load, REFRESH_MS);
  }
  dialog.addEventListener('click', (e) => {
    const pick = e.target.closest('[data-filter]');
    if (pick) { filter = pick.dataset.filter; paint(); return; }
    const more = e.target.closest('[data-more]');
    if (more) {
      const id = Number(more.dataset.more);
      if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
      paint();
      return;
    }
    const go = e.target.closest('[data-go]');
    if (go) { close(); goToCard(go.dataset.go); }
  });
  dialog.querySelector('.qa-search').addEventListener('input', (e) => { search = e.target.value.trim(); paint(); });
  dialog.showModal();
  load();
}
