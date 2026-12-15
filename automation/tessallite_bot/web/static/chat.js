import { navigate } from './navigation.js';
// tessallite-bot — the chat page.
// One conversation column with the Chief of Staff.  Its proposals arrive as cards:
// a plan preview (Start work), the plan card (Stop, Resume, Approve) and a routine drawn
// as a flow (Save, Change, Discard on its decision buttons).

import { api, badge, decodeAnsi, el, esc, initTheme, openLogStream, projectDialog, shortTime } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars, runtimeLine } from './avatars.js';
import { currentProject, initProjectSelector } from './project-selector.js';
import { renderMarkdown } from './markdown.js';
import { renderFlow } from './flow.js';

const log = document.getElementById('chatLog');
const input = document.getElementById('chatInput');
const sendButton = document.getElementById('btnSend');
const welcome = document.getElementById('welcome');
const pane = document.getElementById('chatPane');
const snapshot=document.body.classList.contains('snapshot');
const scroller = document.getElementById('chatScroll');
const sent = [];
let recall = -1;
const timers = new Set();
const POLL_MS = 2500;
let lastId = 0;
let archivedUpto = null;   // the view's archive point; a change made elsewhere reloads the chat
let polling = null;
let conversationGeneration = 0;
let thinking = null;

// ---------------------------------------------------------------- conversation
// The conversation lives on the server (one per project): the owner's messages,
// the Chief of Staff's replies, event lines from recorded work, and decisions.
function started() {
  welcome.hidden = true;
  pane.classList.remove('empty');
}

// The Chief of Staff's identity comes from its profile (Settings, Chief of Staff).
let chief = { id: 'chief', name: 'Chief of Staff', role: '', avatar: 'keystone' };
const byline = () => `<div class="message-byline">${botAvatarMarkup('chief', chief.avatar, chief.name)}<span>${esc(chief.name)}</span></div>`;

async function loadChief() {
  try { chief = await api('/api/chief'); } catch (e) { return; }
  document.querySelectorAll('[data-chief-name]').forEach(n => { n.textContent = chief.name; });
  document.querySelectorAll('[data-chief-avatar]').forEach(n => { n.innerHTML = botAvatarMarkup('chief', chief.avatar, chief.name); });
  document.querySelectorAll('[data-chief-runtime]').forEach(n => { n.textContent = runtimeLine(chief); });
  document.getElementById('chatInput').placeholder = snapshot?'Ask about the fleet…':`Message ${chief.name}…`;
  hydrateBotAvatars(document);
}

function addUser(text) {
  started();
  log.appendChild(el(`<div class="msg msg-user"><div class="bubble">${esc(text)}</div></div>`));
  scrollDown();
}

// A reply shown only in this browser (card buttons, plan details); not stored.
function addReply(reply) {
  started();
  const node = el(`<div class="msg msg-bot ${reply.intent === 'error' ? 'msg-error' : ''}">${byline()}
    <div class="text md">${renderMarkdown(reply.text)}</div><div class="cards"></div></div>`);
  const cards = node.querySelector('.cards');
  for (const card of reply.cards || []) cards.appendChild(renderCard(card));
  log.appendChild(node);
  hydrateBotAvatars(node);
  scrollDown();
  return node;
}

function addError(message) {
  return addReply({ intent: 'error', text: message, cards: [] });
}

function decisionButtons(entry) {
  const decision = entry.decision || {};
  if (decision.resolved) {
    const chosen = (decision.options || []).find(o => o.id === decision.resolved.choice);
    return `<div class="decision-done">${esc(chosen ? chosen.label : (decision.resolved.note || 'Answered'))}</div>`;
  }
  // owner, 22 Nov 2026: besides the buttons, a question, a clarification or another option
  return `<div class="decision-actions">${(decision.options || []).map((o, i) =>
    `<button ${snapshot?'disabled title="Recorded decision"':''} class="${i === 0 ? 'primary' : 'ghost'}" data-decision="${entry.id}" data-choice="${esc(o.id)}">${esc(o.label)}</button>`).join('')}</div>
    <form class="decision-reply" data-reply="${entry.id}">
      <input type="text" maxlength="4000" aria-label="Reply to this question"
             placeholder="Ask a question, ask for clarification, or give another option">
      <button type="submit" class="ghost">Send</button>
    </form>`;
}

// The branches a question is about: its options' actions, its details, or the "**branch: ..."
// heading the loop writes (so the bell and the live panel can lead to the card).
function cardBranches(entry) {
  const found = new Set((entry.decision?.options || []).map(o => o.action?.branch).filter(Boolean));
  if (entry.details?.branch) found.add(entry.details.branch);
  const heading = /^\*\*([\w./-]+):/.exec(entry.text || '');
  if (heading) found.add(heading[1]);
  return [...found];
}

function openCards() {
  return [...log.querySelectorAll('.msg-decision')].filter(n => n.querySelector('.decision-actions [data-decision]'));
}

// Shown while a question waiting for the owner is scrolled out of view; it leads to the oldest one.
const jump = document.getElementById('questionJump');
function updateJump() {
  if (!jump || pane.closest('[hidden]')) return;
  const view = scroller.getBoundingClientRect();
  const hidden = openCards().filter(n => {
    const box = n.getBoundingClientRect();
    return box.bottom < view.top || box.top > view.bottom;
  });
  jump.hidden = !hidden.length;
  const head = document.querySelector('#chatPane .conversation-top');
  if (head) jump.style.top = `${head.offsetHeight + 8}px`;   // under the header, never over the Chief's name
  jump.textContent = hidden.length === 1 ? '1 question is waiting for you' : `${hidden.length} questions are waiting for you`;
  jump.onclick = () => {
    const card = hidden[0];
    card.scrollIntoView({ block: 'center', behavior: reducedMotion.matches ? 'auto' : 'smooth' });
    card.classList.add('flash');
    setTimeout(() => card.classList.remove('flash'), 1600);
  };
}
window.addEventListener('workspace:page',updateJump);
scroller.addEventListener('scroll', () => requestAnimationFrame(updateJump), { passive: true });

function renderEntry(entry) {
  if(entry.kind==='snapshot') return el(`<div class="msg msg-bot" data-entry="${entry.id}">
    <strong>Snapshot lookup</strong><div class="text lookup-result">${esc(entry.text)}</div></div>`);
  if (entry.kind === 'owner') {
    const about = entry.details?.reply_to ? `<div class="reply-about">Reply to: ${esc(entry.details.card || 'a question')}</div>` : '';
    return el(`<div class="msg msg-user" data-entry="${entry.id}"><div class="bubble">${about}${esc(entry.text)}</div></div>`);
  }
  if (entry.kind === 'event') {
    return el(`<div class="event-chip" data-entry="${entry.id}"><span class="event-dot" aria-hidden="true"></span>
      <span class="event-text">${renderMarkdown(entry.text).replace(/^<p>|<\/p>$/g, '')}</span>
      <span class="event-time" title="${esc(shortTime(entry.utc))}">${esc(clock(entry.utc))}</span></div>`);
  }
  const node = el(`<div class="msg msg-bot ${entry.kind === 'decision' ? 'msg-decision' : ''}" data-entry="${entry.id}">${byline()}
    <div class="text md">${renderMarkdown(entry.text)}</div><div class="cards"></div>
    ${entry.kind === 'decision' ? decisionButtons(entry) : ''}</div>`);
  if (entry.kind === 'decision') node.dataset.branches = cardBranches(entry).join(' ');
  const cards = node.querySelector('.cards');
  for (const card of entry.cards || []) cards.appendChild(renderCard(card));
  hydrateBotAvatars(node);
  return node;
}

// Time of day for an event line; the full date and time stay in the tooltip.
function clock(utc) {
  const when = new Date(utc);
  return Number.isNaN(when.getTime()) ? '' : when.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function showThinking(on) {
  if (on && !thinking) {
    thinking = el(`<div class="msg msg-bot msg-thinking">${byline()}<div class="text"><span class="typing"><i></i><i></i><i></i></span> Thinking…</div></div>`);
    log.appendChild(thinking);
    hydrateBotAvatars(thinking);   // the Chief's own picture, not the fallback symbol
    scrollDown();
  } else if (!on && thinking) {
    thinking.remove();
    thinking = null;
  }
}

const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
function scrollDown() {
  scroller.scrollTo({ top: scroller.scrollHeight, behavior: reducedMotion.matches ? 'auto' : 'smooth' });
}

async function poll() {
  if (document.hidden) return;   // a hidden tab asks nothing; it catches up when shown
  const project = currentProject() || '';
  const generation = conversationGeneration;
  // decision cards still waiting here: the server says which were answered elsewhere
  const open = [...log.querySelectorAll('.decision-actions [data-decision]')].map(b => b.dataset.decision);
  try {
    const data = await api(`/api/conversation?project=${encodeURIComponent(project)}&after=${lastId}`
      + `&open=${[...new Set(open)].join(',')}`);
    if (generation !== conversationGeneration || (currentProject() || '') !== project) return;   // the project changed meanwhile
    // the archive point, a missing one read as 0 (a server without archiving sends none)
    const upto = data.archived_upto ?? 0;
    if (archivedUpto !== null && upto !== archivedUpto) { showConversation(); return; }
    archivedUpto = upto;
    for (const entry of data.answered || []) {
      const shownEntry = log.querySelector(`[data-entry="${entry.id}"]`);
      if (shownEntry) shownEntry.replaceWith(renderEntry(entry));
    }
    const fresh = data.entries.filter(e => e.id > lastId);
    if (fresh.length) {
      started();
      showThinking(false);
      for (const entry of fresh) {
        const existing = log.querySelector(`[data-entry="${entry.id}"]`);
        if (existing) existing.replaceWith(renderEntry(entry)); else log.appendChild(renderEntry(entry));
        lastId = Math.max(lastId, entry.id);
      }
      scrollDown();
      window.dispatchEvent(new CustomEvent('ops:refresh'));
    }
    showThinking(Boolean(data.pending));
    // The inbox links to the original unanswered entries.
    const waiting = openCards().map(n => ({
      id: n.dataset.entry,
      branches: (n.dataset.branches || '').split(' ').filter(Boolean),
      text: (n.querySelector('.text')?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 110),
    }));
    window.dispatchEvent(new CustomEvent('attention:decisions', { detail: { cards: waiting } }));
    updateJump();
  } catch (err) {
    if (err.status === 401) showThinking(false);
  }
}

function showConversation() {
  conversationGeneration++;
  window.dispatchEvent(new CustomEvent('attention:decisions', {detail: {cards: []}}));
  jump.hidden = true;
  timers.forEach(t => clearInterval(t));
  timers.clear();
  log.innerHTML = '';
  thinking = null;
  delete scroller.dataset.visited;
  lastId = 0;
  archivedUpto = null;
  welcome.hidden = false;
  pane.classList.add('empty');
  if (polling) clearInterval(polling);
  poll();
  polling = setInterval(poll, POLL_MS);
}

async function send(text) {
  const message = text.trim();
  const project=currentProject();
  if (!message) return;
  sent.push(message);
  recall = -1;
  input.value = '';
  autoGrow();
  try {
    await api('/api/conversation', { method: 'POST', body: { message, project: currentProject() || null } });
    await poll();
  } catch (err) {
    if(project!==currentProject()){if(!drafts.get(project))drafts.set(project,message);return;}
    if(!input.value){input.value=message;autoGrow();}
    addError(err.status === 401 ? 'The server needs the access token: open Settings (the gear, top right) and enter it.' : err.message);
  }
}

log.addEventListener('click', async (e) => {
  const button = e.target.closest('[data-decision]');
  if (!button) return;
  const buttons = [...button.closest('.decision-actions').querySelectorAll('button')];
  buttons.forEach(b => { b.disabled = true; });
  try {
    await api(`/api/conversation/decisions/${button.dataset.decision}`, { method: 'POST', body: { choice: button.dataset.choice } });
  } catch (err) {
    addError(err.message);
    buttons.forEach(b => { b.disabled = false; });   // still answerable, unless poll shows it was answered
  }
  await poll();   // the answered card comes back in "answered" and is drawn again
});

log.addEventListener('submit', async (e) => {
  const form = e.target.closest('[data-reply]');
  if (!form) return;
  e.preventDefault();
  const input = form.querySelector('input');
  const message = input.value.trim();
  if (!message) return;
  const controls = [...form.elements];
  controls.forEach(c => { c.disabled = true; });
  try {
    await api(`/api/conversation/decisions/${form.dataset.reply}/reply`, { method: 'POST', body: { message } });
    input.value = '';
  } catch (err) {
    addError(err.message);
  } finally {
    controls.forEach(c => { c.disabled = false; });
  }
  await poll();
});

function planError(node,message) {
  const dialog=node.closest('.job-detail');
  if(dialog) dialog.querySelector('[role=status]').textContent=message;
  else if(node.isConnected) addError(message);
}

async function act(body, button) {
  const dialog=button?.closest('.job-detail');
  if (button) button.disabled = true;
  try {
    const reply=await api('/api/chat/action', { method: 'POST', body });
    if(!dialog) addReply(reply);
    else if(dialog.open){
      dialog.querySelector('[role=status]').textContent=reply.text||'';
      const updated=reply.cards?.find(c=>c.plan?.id===body.plan_id);
      if(updated){
        disconnectLogs(dialog);
        dialog.querySelector('[data-plan-body]').replaceChildren(renderPlan(updated));
        hydrateBotAvatars(dialog);
      }
    }
    window.dispatchEvent(new CustomEvent('ops:refresh'));
  } catch (err) {
    if(dialog) planError(dialog,err.message);else addError(err.message);
  } finally {
    if (button) button.disabled = false;
  }
}

// ---------------------------------------------------------------- cards
function card(title, sub, body, actions = '') {
  return el(`<div class="card"><div class="card-head"><div><div class="card-title">${title}</div>
    ${sub ? `<div class="card-sub">${sub}</div>` : ''}</div><div class="actions">${actions}</div></div>${body}</div>`);
}

function renderCard(data) {
  const render = CARDS[data.type];
  if (!render) return el(`<pre class="block">${esc(JSON.stringify(data, null, 2))}</pre>`);
  return render(data);
}

function planActions(plan) {
  const parts = [];
  if (plan.state === 'RUNNING') parts.push(`<button class="btn btn-danger" data-act="stop">Stop</button>`);
  if (['STOPPED', 'FAILED', 'BLOCKED'].includes(plan.state)) parts.push(`<button class="btn" data-act="resume">Resume</button>`);
  parts.push(`<button class="btn" data-act="amend">Amend</button>`);
  parts.push(`<button class="btn" data-act="log">Show log</button>`);
  return parts.join('');
}


function jobRow(planId, job) {
  const where = `${job.operator ? '<strong>' + esc(job.operator_name || job.operator) + '</strong> · ' : ''}${esc(job.agent)} on <strong>${esc(job.machine)}</strong> · ${esc(job.mode)}${job.purpose ? ' · ' + esc(job.purpose) : ''}`
    + (job.branch ? ` · ${esc(job.branch)}` : (job.branch_rule === 'dynamic' ? ' · new branch' : ''))
    + (job.repository ? ` · ${esc(job.repository)}` : '');
  const waiting = job.approval === 'required' && job.state === 'QUEUED';
  const node = el(`<div class="job" style="padding-left:${Math.min(job.level || 0, 6) * 18}px">
    <div class="job-line">${job.operator ? `<span class="chat-bot-portrait">${botAvatarMarkup(job.operator, 'compass', job.operator_name || job.operator)}</span>` : ''}${waiting ? badge('waiting') : badge(job.state)}
      <span class="job-where">${where}</span>
      ${(job.depends_on || []).length ? `<span class="card-sub">after ${esc(job.depends_on.join(', '))}</span>` : ''}</div>
    ${job.error ? `<div class="job-error">${esc(job.error)}</div>` : ''}
    ${job.summary ? `<details><summary>Report</summary><pre class="block">${esc(job.summary)}</pre></details>` : ''}
    <div class="actions" style="margin-top:4px">
      ${waiting ? '<button class="btn btn-primary" data-job-act="approve">Approve</button>' : ''}
      ${['QUEUED', 'RUNNING'].includes(job.state) ? '<button class="btn btn-danger" data-job-act="stop">Stop job</button>' : ''}
    </div></div>`);
  node.querySelectorAll('[data-job-act]').forEach(b => b.addEventListener('click', () => {
    const what = b.dataset.jobAct;
    if (what === 'approve') act({ action: 'approve', plan_id: planId, job_id: job.short_id }, b);
    if (what === 'stop') act({ action: 'stop', plan_id: planId, job_id: job.short_id }, b);
  }));
  return node;
}


function renderPlan(data) {
  const plan = data.plan;
  const sub = esc(plan.update || 'Current work details');
  const node = card(`${esc(plan.title || 'Work details')} ${badge(plan.state)}`, sub, `
    ${plan.interpretation_error ? `<div class="job-error">${esc(plan.interpretation_error)}</div>` : ''}
    <div data-jobs></div>
    <details><summary>Plan text${(plan.amendments || []).length ? ` and ${plan.amendments.length} amendment(s)` : ''}</summary>
      <pre class="block">${esc(plan.raw_plan_text || (snapshot?'Workplan file unavailable in this snapshot.':''))}</pre>
      ${(plan.amendments || []).map(a => `<div class="card-sub">${esc(a.name)}</div><pre class="block">${esc(a.text)}</pre>`).join('')}
    </details><div data-amend></div><div data-log></div>`, planActions(plan));
  const jobs = node.querySelector('[data-jobs]');
  if (!(plan.jobs || []).length) jobs.innerHTML = '<div class="card-sub">No jobs.</div>';
  for (const job of plan.jobs || []) jobs.appendChild(jobRow(plan.id, job));
  node.querySelectorAll('[data-act]').forEach(b => b.addEventListener('click', () => {
    const what = b.dataset.act;
    if (what === 'stop') act({ action: 'stop', plan_id: plan.id }, b);
    if (what === 'resume') act({ action: 'resume', plan_id: plan.id }, b);
    if (what === 'log') {
      const box = node.querySelector('[data-log]');
      if (box.childElementCount) { disconnectLogs(box); box.replaceChildren(); return; }
      api(`/api/plans/${encodeURIComponent(plan.id)}/logs`)
        .then(res => box.isConnected && box.replaceChildren(renderLogs({ plan_id: plan.id, job: null, state: plan.state,
          jobs: (plan.jobs || []).map(j => j.short_id), logs: res.logs })))
        .catch(err => planError(node,err.message));
    }
    if (what === 'amend') {
      const box = node.querySelector('[data-amend]');
      if (box.innerHTML) { box.innerHTML = ''; return; }
      box.innerHTML = `<div class="field"><label>Amendment</label><textarea class="input" rows="3"></textarea></div>
        <button class="btn btn-primary">Add amendment</button>`;
      box.querySelector('button').addEventListener('click', () => {
        const text = box.querySelector('textarea').value.trim();
        if (!text) return;
        api(`/api/plans/${encodeURIComponent(plan.id)}/amend`, { method: 'POST', body: { amendment_text: text } })
          .then(() => { box.innerHTML = '<div class="card-sub">Amendment added. The team will take it into account.</div>'; })
          .catch(err => planError(node,err.message));
      });
    }
  }));
  if (plan.state === 'RUNNING') {
    // a running plan keeps its card current
    const timer = setInterval(async () => {
      if (!document.body.contains(node)) { clearInterval(timer); timers.delete(timer); return; }
      try {
        const fresh = await api(`/api/chat/plan/${encodeURIComponent(plan.id)}`);
        if(!node.isConnected) return;
        const replacement = renderPlan(fresh);
        // keep what the owner opened: the log (with its live stream), an amendment being
        // written and the expanded plan text survive the refresh
        for (const part of ['[data-log]', '[data-amend]']) {
          const open = node.querySelector(part);
          if (open && open.childElementCount) replacement.querySelector(part).replaceWith(open);
        }
        const text = node.querySelector('details');
        if (text && text.open) replacement.querySelector('details').open = true;
        node.replaceWith(replacement);
        hydrateBotAvatars(replacement);
        clearInterval(timer);
        timers.delete(timer);
      } catch (e) { /* keep the last view */ }
    }, 5000);
    timers.add(timer);
  }
  return node;
}

function disconnectLogs(container){
  for(const live of container.querySelectorAll('[data-live]')){
    live.checked=false;
    live.dispatchEvent(new Event('change'));
  }
}

function renderLogs(data) {
  const options = ['<option value="">All jobs</option>', ...data.jobs.map(j => `<option ${data.job === j ? 'selected' : ''}>${esc(j)}</option>`)].join('');
  const node = card('Work log', '', `
    <div class="terminal-bar">
      <input type="search" placeholder="Search in the log" aria-label="Search in the log">
      <select aria-label="Job">${options}</select>
      <label class="check"><input type="checkbox" data-live ${data.state === 'RUNNING' ? 'checked' : ''}> Live</label>
      <label class="check"><input type="checkbox" data-scroll checked> Follow</label>
      <span data-lines></span>
    </div>
    <pre class="terminal mono" role="log" aria-live="polite" aria-label="Execution log output"></pre>`,
    '<button class="btn" data-copy>Copy</button>');
  const term = node.querySelector('.terminal');
  const search = node.querySelector('input[type="search"]');
  const jobSelect = node.querySelector('select');
  const live = node.querySelector('[data-live]');
  let raw = data.logs || '';
  let source = null;
  const paint = () => {
    const needle = search.value.trim();
    let lines = raw.split('\n');
    if (needle) lines = lines.filter(l => l.toLowerCase().includes(needle.toLowerCase()));
    let html = decodeAnsi(lines.join('\n'));
    if (needle) html = html.replace(new RegExp(needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'), m => `<mark>${m}</mark>`);
    term.innerHTML = html || '<span class="card-sub">No output captured yet.</span>';
    node.querySelector('[data-lines]').textContent = `${lines.length} lines`;
    if (node.querySelector('[data-scroll]').checked) term.scrollTop = term.scrollHeight;
  };
  const connect = () => {
    if (source) { source.close(); source = null; }
    if (!live.checked) return;
    source = openLogStream(data.plan_id, jobSelect.value || null, (event) => {
      if (event.logs !== undefined) { raw = event.logs; paint(); }
      if (event.finished) live.checked = false;
    });
  };
  search.addEventListener('input', paint);
  live.addEventListener('change', connect);
  jobSelect.addEventListener('change', async () => {
    const job = jobSelect.value;
    const res = await api(`/api/plans/${encodeURIComponent(data.plan_id)}/logs${job ? `?job=${encodeURIComponent(job)}` : ''}`);
    if(!node.isConnected) return;
    raw = res.logs;
    paint();
    connect();
  });
  node.querySelector('[data-copy]').addEventListener('click', () => navigator.clipboard && navigator.clipboard.writeText(raw));
  paint();
  connect();
  return node;
}

// The default plan card: title, progress and one or two job rows in plain words.
// Everything else (reports, policy, logs, amend) is behind one "Show details".
const FINISHED = ['DONE', 'FAILED', 'BLOCKED', 'STOPPED'];
function readableState(state) {
  return ({RUNNING:'In progress', QUEUED:'Queued', DONE:'Completed',
    BLOCKED:'Blocked', FAILED:'Needs attention', STOPPED:'Stopped', PLANNING:'Preparing'})[state] || state || 'Unknown';
}
function jobSentence(job) {
  const person = job.operator_name || job.operator || job.agent || 'A worker';
  const branch = job.branch ? ' on ' + job.branch : '';
  const purpose = job.purpose || '';
  const verbs = {review:'reviewing', fix:'fixing', test:'testing',
    implement:'implementing', inspect:'inspecting', deploy:'deploying', merge:'merging'};
  const doing = verbs[purpose] || 'working';
  const target = branch || ' on the assigned task';
  if (job.approval === 'required' && job.state === 'QUEUED') return 'Your approval is needed before ' + person + ' can continue.';
  if (job.state === 'RUNNING') return person + ' is ' + doing + target + '.';
  if (job.state === 'DONE') return person + ' completed the task' + branch + '.';
  if (job.state === 'QUEUED') return 'Waiting for ' + person + ' to start' + (branch ? ' work' + branch : '') + '.';
  if (job.state === 'FAILED' || job.state === 'BLOCKED') return person + ' could not complete the task' + branch + '.';
  if (job.state === 'STOPPED') return 'Work was stopped' + branch + '.';
  return 'Status: ' + readableState(job.state) + '.';
}

function renderPlanCompact(data) {
  const plan = data.plan;
  const jobs = plan.jobs || [];
  const finished = jobs.filter(j => FINISHED.includes(j.state)).length;
  const shown = [...jobs].sort((a, b) => (FINISHED.includes(a.state) ? 1 : 0) - (FINISHED.includes(b.state) ? 1 : 0)).slice(0, 2);
  const node = el(`<div class="card plan-compact"><div class="card-head"><div><div class="card-title">${esc(plan.title || 'Current work')} ${badge(plan.state)}</div>
      <div class="card-sub">${esc(plan.update || '')}</div>${jobs.length > 1 ? `<div class="work-progress">${finished} of ${jobs.length} tasks completed</div>` : ''}</div>
      <div class="actions"><button class="btn" type="button" data-details>Show details</button></div></div>
    <div class="progress"><span style="width:${jobs.length ? Math.round(100 * finished / jobs.length) : 0}%"></span></div>
    ${shown.map(j => `<div class="job-line plain">${j.operator ? `<span class="chat-bot-portrait">${botAvatarMarkup(j.operator, 'compass', j.operator_name || j.operator)}</span>` : ''}${badge(j.approval === 'required' && j.state === 'QUEUED' ? 'waiting' : j.state)} <span>${esc(jobSentence(j))}</span>
      ${j.approval === 'required' && j.state === 'QUEUED' ? `<button class="btn btn-primary" type="button" data-approve="${esc(j.short_id)}">Approve</button>` : ''}</div>`).join('')}
    ${jobs.length > 2 ? `<div class="card-sub">and ${jobs.length - 2} more</div>` : ''}
    ${plan.interpretation_error ? `<div class="job-error">${esc(plan.interpretation_error)}</div>` : ''}</div>`);
  node.querySelector('[data-details]').addEventListener('click', () => { node.replaceWith(renderPlan(data)); hydrateBotAvatars(log); });
  node.querySelectorAll('[data-approve]').forEach(b => b.addEventListener('click', () => act({ action: 'approve', plan_id: plan.id, job_id: b.dataset.approve }, b)));
  if (plan.state === 'RUNNING') {
    const timer = setInterval(async () => {
      if (!document.body.contains(node)) { clearInterval(timer); timers.delete(timer); return; }
      try {
        const fresh = await api(`/api/chat/plan/${encodeURIComponent(plan.id)}`);
        if (fresh.plan.state !== plan.state || JSON.stringify(fresh.plan.jobs.map(j => j.state)) !== JSON.stringify(jobs.map(j => j.state))) {
          clearInterval(timer); timers.delete(timer);
          node.replaceWith(renderPlanCompact(fresh));
          hydrateBotAvatars(log);
        }
      } catch (e) { /* keep the last view */ }
    }, 5000);
    timers.add(timer);
  }
  return node;
}










const CARDS = {
  plan: renderPlanCompact,
  // a routine the Chief of Staff proposes: the same drawing as the Automation page
  routine: (d) => {
    const def = d.definition || {};
    const n = card('Routine: ' + esc(String(d.name || '').replace(/_/g, ' ')),
      esc(def.description || ''), '<div class="routine-card-flow"></div>'
      + '<div class="card-sub">' + esc((def.projects || []).join(', ')) + (def.integration_branch ? ' · merges into ' + esc(def.integration_branch) : '') + '</div>');
    n.querySelector('.routine-card-flow').appendChild(renderFlow(def, { tools: d.tools || [] }));
    return n;
  },
  preview: (d) => {
    const p = d.preview;
    const steps = p.jobs.map((j, i) => {
      const firstLine = (j.instructions || '').split('\n').find(s => s.trim()) || 'Perform the assigned task';
      const target = j.branch || (j.branch_rule === 'dynamic' ? 'a new branch' : '');
      const worker = j.operator_name || j.operator || j.agent || 'Assigned tool';
      const route = 'Assigned to ' + worker +
        (j.agent && j.operator ? ' using ' + j.agent : '') +
        (j.machine && j.machine !== 'any' ? ' on ' + j.machine : '') +
        (target ? ' · ' + target : '');
      return '<div class="proposal-step">'+
        '<div class="proposal-step-head"><span class="proposal-step-number">'+(i+1)+'</span>'+
        '<strong>'+esc(firstLine)+'</strong></div>'+
        '<div class="proposal-route">'+esc(route)+'</div>'+
        (j.depends_on && j.depends_on.length ? '<div class="proposal-note">Runs after its prerequisite work.</div>' : '')+
        (j.conflict ? '<div class="job-error">Differs from your request: '+esc(j.conflict)+'</div>' : '')+
        (j.needs_approval ? '<div class="proposal-note">I will ask for your approval before this step.</div>' : '')+
        (j.outside_project ? '<div class="job-error">This step uses project '+esc(j.repository)+
          ', not the selected project '+esc(p.project)+'.</div>' : '')+
        (j.problems || []).map(x=>'<div class="job-error">'+esc(x)+'</div>').join('')+
      '</div>';
    }).join('');
    const outside = p.jobs.some(j => j.outside_project);
    const n = card('Proposed approach', 'Nothing has started. Review the steps and choose when to proceed.',
      (p.interpretation_error ? '<div class="job-error">'+esc(p.interpretation_error)+'</div>' : '')+
      (steps || '<p class="card-sub">No actionable steps were proposed.</p>'),
      '<button class="btn btn-primary" data-go '+(p.jobs.length?'':'disabled')+'>'+
        (outside ? 'Start in another project' : 'Start work')+
      '</button><button class="btn" data-edit>Adjust</button><button class="btn" data-drop>Dismiss</button>');
    n.querySelector('[data-go]').addEventListener('click', async (e) => {
      e.target.disabled = true;
      try {
        addReply(await api('/api/chat/dispatch', {
          method:'POST',
          body:{plan_text:d.plan_text,preview_id:p.preview_id,project:p.project||null}
        }));
        window.dispatchEvent(new CustomEvent('ops:refresh'));
        n.querySelector('.actions').innerHTML='<span class="card-sub">Work started.</span>';
      } catch(err) {
        addError(err.message);
        e.target.disabled = false;
      }
    });
    n.querySelector('[data-edit]').addEventListener('click',()=>{
      input.value=d.plan_text;autoGrow();input.focus();
    });
    n.querySelector('[data-drop]').addEventListener('click',()=>{
      n.querySelector('.actions').innerHTML='<span class="card-sub">Proposal dismissed.</span>';
    });
    return n;
  },
};



// ---------------------------------------------------------------- composer
function autoGrow() {
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 240) + 'px';
  sendButton.disabled = !input.value.trim();
}

input.addEventListener('input', autoGrow);
input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(input.value); return; }
  if (e.key === 'ArrowUp' && !input.value && sent.length) {
    e.preventDefault();
    recall = recall < 0 ? sent.length - 1 : Math.max(0, recall - 1);
    input.value = sent[recall];
    autoGrow();
  }
  if (e.key === 'Escape') input.blur();
});
sendButton.addEventListener('click', () => send(input.value));
window.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); navigate('chat'); input.focus(); }
});
// requests from the operations panel (show a job, logs, probe a machine)
window.addEventListener('chat:send', (e) => send(e.detail.text));
// Monitoring owns its drill-down. Reuse the same plan controls without
// navigating away, adding chat messages or moving the dashboard timeline.
function showJob(id,reason='') {
  if(!id) return;
  const dialog=el(`<dialog class="history-dialog job-detail" aria-label="Job details">
    <div class="net-dialog-head"><strong>Job details</strong>
      <button type="button" class="btn" data-close>Close</button></div>
    <div role="status"></div><div data-plan-body>Loading job…</div></dialog>`);
  document.body.append(dialog);
  const {signal,close}=projectDialog(dialog);
  const body=dialog.querySelector('[data-plan-body]');
  window.addEventListener('workspace:page',close,{signal});
  signal.addEventListener('abort',()=>disconnectLogs(dialog));
  dialog.showModal();
  api('/api/chat/plan/'+encodeURIComponent(id),{signal}).then(detail=>{
    if(signal.aborted) return;
    body.replaceChildren(renderPlan(detail));
    if(reason) body.prepend(el(`<div class="job-error">${esc(reason)}</div>`));
    hydrateBotAvatars(body);
  }).catch(error=>{if(!signal.aborted)body.textContent=error.message;});
}
window.addEventListener('work:open-plan',event=>showJob(event.detail?.planId,event.detail?.reason));

// Ready-made questions under the box: questions are sent at once; the others are
// put in the box to complete first.
async function loadPromptChips() {
  const box = document.getElementById('promptChips');
  try {
    const data = await api('/api/conversation/suggestions');
    const chip = (text, edit) => `<button class="chip" type="button" data-edit="${edit ? 1 : ''}">${esc(text)}</button>`;
    box.innerHTML = data.ask.map(x => chip(x, false)).join('') + data.edit.map(x => chip(x, true)).join('');
    box.querySelectorAll('.chip').forEach(c => c.addEventListener('click', () => {
      if (!c.dataset.edit) { send(c.textContent); return; }
      input.value = c.textContent; autoGrow(); input.focus();
      const gap = input.value.indexOf('  ');
      if (gap >= 0) input.setSelectionRange(gap + 1, gap + 1);
    }));
  } catch (e) { box.innerHTML = ''; }
}

// ---------------------------------------------------------------- status line
async function refreshStatus() {
  const line = document.getElementById('statusText');
  const dot = document.getElementById('statusDot');
  if(snapshot){
    dot.hidden=true;
    line.textContent='Local lookup only. Messages stay on this device. No work is dispatched.';
    return;
  }
  try {
    const sys = await api('/api/system');
    dot.classList.remove('offline');
    const count = Object.keys(sys.machines).length;
    line.textContent = `Coordinator connected · ${count} machine${count===1 ? "" : "s"} configured`;
    line.title = `Host: ${sys.hostname} · Last checked: ${shortTime(sys.utc)}`;
  } catch (err) {
    dot.classList.add('offline');
    line.textContent = err.status === 401 ? 'Access token required: open Settings' : 'Coordinator unreachable';
  }
}

// ---------------------------------------------------------------- start
// the theme switch is in this page's header; the token is set in Setup
initTheme(document.getElementById('themeSwitch'));
const drafts=new Map();
let draftProject;
window.addEventListener('projectchange',()=>{
  if(draftProject!==undefined) drafts.set(draftProject,input.value);
  draftProject=currentProject();
  input.value=drafts.get(draftProject)||'';
  sent.length=0;
  recall=-1;
  autoGrow();
  showConversation();
});
window.addEventListener('chat:reload', showConversation);   // archived or restored (chat-archive.js)
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
const projectLoaded=initProjectSelector(document.getElementById('projectSelect'));
if(!snapshot) loadPromptChips();
loadChief();
refreshStatus();
setInterval(refreshStatus, 30000);
autoGrow();
// deep link: /?plan=<id> or #plan=<id> opens that plan
const linked = new URLSearchParams(location.search).get('plan') || new URLSearchParams(location.hash.slice(1)).get('plan');
if (linked) projectLoaded.then(()=>showJob(linked));
if (!pane.closest('[hidden]') && !linked) input.focus();
