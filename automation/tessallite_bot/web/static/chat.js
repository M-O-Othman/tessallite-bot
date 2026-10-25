// tessallite-bot — the chat page.
// One conversation column.  Questions are answered from the coordinator's records;
// instructions go to the planner.  Replies carry compact cards; Stop, Resume and
// Approve are buttons on those cards.

import { api, badge, decodeAnsi, el, esc, initTheme, openLogStream, shortTime } from './common.js';
import { renderHelper } from './helper.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { currentProject, initProjectSelector } from './project-selector.js';
import { renderMarkdown } from './markdown.js';

const log = document.getElementById('chatLog');
const input = document.getElementById('chatInput');
const sendButton = document.getElementById('btnSend');
const welcome = document.getElementById('welcome');
const pane = document.getElementById('chatPane');
const scroller = document.getElementById('chatScroll');
const sent = [];
let recall = -1;
const timers = new Set();
const POLL_MS = 2500;
let lastId = 0;
let polling = null;
let thinking = null;

// ---------------------------------------------------------------- conversation
// The conversation lives on the server (one per project): the owner's messages,
// the Chief of Staff's replies, event lines from recorded work, and decisions.
function started() {
  welcome.hidden = true;
  pane.classList.remove('empty');
}

const BYLINE = `<div class="message-byline"><img src="/static/brand/tessallite-logo-submark.svg" alt="" width="26" height="26"><span>Chief of Staff</span></div>`;

function detailsBlock(details) {
  const keys = Object.keys(details || {});
  if (!keys.length) return '';
  const rows = keys.map(k => `<div><span class="k">${esc(k.replace(/_/g, ' '))}</span> <span class="v">${esc(String(details[k]))}</span></div>`).join('');
  return `<details class="entry-details"><summary>Details</summary><div class="entry-details-body">${rows}</div></details>`;
}

function addUser(text) {
  started();
  log.appendChild(el(`<div class="msg msg-user"><div class="bubble">${esc(text)}</div></div>`));
  scrollDown();
}

// A reply shown only in this browser (card buttons, plan details); not stored.
function addReply(reply) {
  started();
  const node = el(`<div class="msg msg-bot ${reply.intent === 'error' ? 'msg-error' : ''}">${BYLINE}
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
    return `<div class="decision-done">${esc(chosen ? chosen.label : 'Answered')}</div>`;
  }
  return `<div class="decision-actions">${(decision.options || []).map((o, i) =>
    `<button class="${i === 0 ? 'primary' : 'ghost'}" data-decision="${entry.id}" data-choice="${esc(o.id)}">${esc(o.label)}</button>`).join('')}</div>`;
}

function renderEntry(entry) {
  if (entry.kind === 'owner') return el(`<div class="msg msg-user" data-entry="${entry.id}"><div class="bubble">${esc(entry.text)}</div></div>`);
  if (entry.kind === 'event') {
    return el(`<div class="event-chip" data-entry="${entry.id}"><span class="event-dot" aria-hidden="true"></span>
      <span class="event-text">${renderMarkdown(entry.text).replace(/^<p>|<\/p>$/g, '')}</span>
      <span class="event-time">${esc(shortTime(entry.utc))}</span>${detailsBlock(entry.details)}</div>`);
  }
  const node = el(`<div class="msg msg-bot ${entry.kind === 'decision' ? 'msg-decision' : ''}" data-entry="${entry.id}">${BYLINE}
    <div class="text md">${renderMarkdown(entry.text)}</div><div class="cards"></div>
    ${entry.kind === 'decision' ? decisionButtons(entry) : ''}${detailsBlock(entry.details)}</div>`);
  const cards = node.querySelector('.cards');
  for (const card of entry.cards || []) cards.appendChild(renderCard(card));
  hydrateBotAvatars(node);
  return node;
}

function showThinking(on) {
  if (on && !thinking) {
    thinking = el(`<div class="msg msg-bot msg-thinking">${BYLINE}<div class="text"><span class="typing"><i></i><i></i><i></i></span> Thinking…</div></div>`);
    log.appendChild(thinking);
    scrollDown();
  } else if (!on && thinking) {
    thinking.remove();
    thinking = null;
  }
}

function scrollDown() {
  scroller.scrollTo({ top: scroller.scrollHeight, behavior: 'smooth' });
}

async function poll() {
  const project = currentProject() || '';
  try {
    const data = await api(`/api/conversation?project=${encodeURIComponent(project)}&after=${lastId}`);
    if ((currentProject() || '') !== project) return;   // the project changed meanwhile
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
  } catch (err) {
    if (err.status === 401) showThinking(false);
  }
}

function showConversation() {
  timers.forEach(t => clearInterval(t));
  timers.clear();
  log.innerHTML = '';
  thinking = null;
  lastId = 0;
  welcome.hidden = false;
  pane.classList.add('empty');
  if (polling) clearInterval(polling);
  poll();
  polling = setInterval(poll, POLL_MS);
}

async function send(text) {
  const message = text.trim();
  if (!message) return;
  sent.push(message);
  recall = -1;
  input.value = '';
  autoGrow();
  try {
    await api('/api/conversation', { method: 'POST', body: { message, project: currentProject() || null } });
    await poll();
  } catch (err) {
    addError(err.status === 401 ? 'The server needs the access token: open Settings (the gear, top right) and enter it.' : err.message);
  }
}

log.addEventListener('click', async (e) => {
  const button = e.target.closest('[data-decision]');
  if (!button) return;
  button.closest('.decision-actions').querySelectorAll('button').forEach(b => { b.disabled = true; });
  try {
    await api(`/api/conversation/decisions/${button.dataset.decision}`, { method: 'POST', body: { choice: button.dataset.choice } });
    const entry = button.closest('[data-entry]');
    if (entry) lastId = Math.min(lastId, Number(entry.dataset.entry) - 1);   // re-render the answered card
    await poll();
  } catch (err) {
    addError(err.message);
  }
});

async function act(body, button) {
  if (button) button.disabled = true;
  try {
    addReply(await api('/api/chat/action', { method: 'POST', body }));
    window.dispatchEvent(new CustomEvent('ops:refresh'));
  } catch (err) {
    addError(err.message);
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
  parts.push(`<button class="btn" data-act="logs">Logs</button>`);
  parts.push(`<button class="btn" data-act="amend">Amend</button>`);
  return parts.join('');
}

function renderPolicy(job) {
  const pre = job.preflight || {};
  const pol = job.policy || {};
  const foreign = (pre.foreign_agents || []).map(f => `pid ${f.pid}${f.same_checkout ? ' (same checkout)' : ''}`).join(', ');
  const row = (k, v) => `<dt>${esc(k)}</dt><dd>${v === undefined || v === null || v === '' ? '<span class="card-sub">none</span>' : esc(v)}</dd>`;
  return `<dl class="kv">
    ${row('Agent installed', pre.agent_available === undefined ? '' : (pre.agent_available ? 'yes' : 'no'))}
    ${row('Agents already running', foreign)}
    ${row('Protected branches', (pol.protected_branches || []).join(', '))}
    ${row('Branches created', (pol.created_branches || []).join(', '))}
    ${row('Branches moved', (pol.moved_branches || []).join(', '))}
    ${row('Branches deleted', (pol.deleted_branches || []).join(', '))}
    ${row('Protected changed', (pol.protected_changed || []).join(', '))}
    ${row('Pushed', (pol.pushed_refs || []).join(', '))}
    ${row('Violations', (pol.violations || []).join('; '))}
  </dl>`;
}

function jobRow(planId, job) {
  const where = `${job.operator ? '<strong>' + esc(job.operator_name || job.operator) + '</strong> · ' : ''}${esc(job.agent)} on <strong>${esc(job.machine)}</strong> · ${esc(job.mode)}${job.purpose ? ' · ' + esc(job.purpose) : ''}`
    + (job.branch ? ` · ${esc(job.branch)}` : (job.branch_rule === 'dynamic' ? ' · new branch' : ''))
    + (job.repository ? ` · ${esc(job.repository)}` : '');
  const waiting = job.approval === 'required' && job.state === 'QUEUED';
  const node = el(`<div class="job" style="padding-left:${Math.min(job.level || 0, 6) * 18}px">
    <div class="job-line">${job.operator ? `<span class="chat-bot-portrait">${botAvatarMarkup(job.operator, 'compass', job.operator_name || job.operator)}</span>` : ''}<span class="job-id">${esc(job.short_id)}</span>${waiting ? badge('waiting') : badge(job.state)}
      <span class="job-where">${where}</span>
      ${(job.depends_on || []).length ? `<span class="card-sub">after ${esc(job.depends_on.join(', '))}</span>` : ''}</div>
    ${job.error ? `<div class="job-error">${esc(job.error)}</div>` : ''}
    ${job.summary ? `<details><summary>Report</summary><pre class="block">${esc(job.summary)}</pre></details>` : ''}
    <div class="actions" style="margin-top:4px">
      ${waiting ? '<button class="btn btn-primary" data-job-act="approve">Approve</button>' : ''}
      ${['QUEUED', 'RUNNING'].includes(job.state) ? '<button class="btn btn-danger" data-job-act="stop">Stop job</button>' : ''}
      <button class="btn" data-job-act="details">Details</button>
      <button class="btn" data-job-act="logs">Logs</button>
    </div><div data-job-detail></div></div>`);
  node.querySelectorAll('[data-job-act]').forEach(b => b.addEventListener('click', () => {
    const what = b.dataset.jobAct;
    if (what === 'approve') act({ action: 'approve', plan_id: planId, job_id: job.short_id }, b);
    if (what === 'stop') act({ action: 'stop', plan_id: planId, job_id: job.short_id }, b);
    if (what === 'logs') send(`logs ${planId} ${job.short_id}`);
    if (what === 'details') {
      const box = node.querySelector('[data-job-detail]');
      box.innerHTML = box.innerHTML ? '' : renderJobDetail(job);
    }
  }));
  return node;
}

function renderJobDetail(job) {
  const kv = (k, v) => v ? `<dt>${esc(k)}</dt><dd class="mono">${esc(v)}</dd>` : '';
  return `<dl class="kv" style="margin-top:6px">${kv('Job', job.id)}${kv('Machine', job.machine)}${kv('Start commit', job.start_sha)}
    ${kv('End commit', job.end_sha)}${kv('Worktree', job.worktree)}${kv('Requires', (job.requires || []).join(', '))}</dl>
    <div class="card-sub" style="margin-top:6px">Pre-flight and branch policy</div>${renderPolicy(job)}`;
}

function renderPlan(data) {
  const plan = data.plan;
  const sub = esc(plan.update || 'Current work details');
  const node = card(`${esc(plan.title || 'Work details')} ${badge(plan.state)}`, sub, `
    ${plan.interpretation_error ? `<div class="job-error">${esc(plan.interpretation_error)}</div>` : ''}
    <div data-jobs></div>
    <details class="technical-details"><summary>Technical references</summary>
      <div class="card-sub">${esc(plan.id)} · revision ${plan.revision} · created ${shortTime(plan.created_utc)}${plan.saved_plan ? ` · saved plan ${esc(plan.saved_plan)}` : ''}</div>
    </details>
    <details><summary>Plan text${(plan.amendments || []).length ? ` and ${plan.amendments.length} amendment(s)` : ''}</summary>
      <pre class="block">${esc(plan.raw_plan_text || '')}</pre>
      ${(plan.amendments || []).map(a => `<div class="card-sub">${esc(a.name)}</div><pre class="block">${esc(a.text)}</pre>`).join('')}
    </details><div data-amend></div>`, planActions(plan));
  const jobs = node.querySelector('[data-jobs]');
  if (!(plan.jobs || []).length) jobs.innerHTML = '<div class="card-sub">No jobs.</div>';
  for (const job of plan.jobs || []) jobs.appendChild(jobRow(plan.id, job));
  node.querySelectorAll('[data-act]').forEach(b => b.addEventListener('click', () => {
    const what = b.dataset.act;
    if (what === 'stop') act({ action: 'stop', plan_id: plan.id }, b);
    if (what === 'resume') act({ action: 'resume', plan_id: plan.id }, b);
    if (what === 'logs') send(`logs ${plan.id}`);
    if (what === 'amend') {
      const box = node.querySelector('[data-amend]');
      if (box.innerHTML) { box.innerHTML = ''; return; }
      box.innerHTML = `<div class="field"><label>Amendment</label><textarea class="input" rows="3"></textarea></div>
        <button class="btn btn-primary">Add amendment</button>`;
      box.querySelector('button').addEventListener('click', () => {
        const text = box.querySelector('textarea').value.trim();
        if (text) send(`amend ${plan.id}: ${text}`);
      });
    }
  }));
  if (plan.state === 'RUNNING') {
    // a running plan keeps its card current
    const timer = setInterval(async () => {
      if (!document.body.contains(node)) { clearInterval(timer); timers.delete(timer); return; }
      try {
        const fresh = await api(`/api/chat/plan/${encodeURIComponent(plan.id)}`);
        const replacement = renderPlan(fresh);
        node.replaceWith(replacement);
        clearInterval(timer);
        timers.delete(timer);
      } catch (e) { /* keep the last view */ }
    }, 5000);
    timers.add(timer);
  }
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

function renderPlans(data) {
  const plans = data.plans || [];
  const node = el('<div class="card work-feed"><div class="work-feed-top">'+
    '<strong>'+esc(data.filter ? 'Matching work' : 'Work in progress and recent activity')+'</strong>'+
    (plans.length>3?'<button type="button" class="work-show-more">Show all</button>':'')+
    '</div><div class="work-feed-items"></div>'+
    '<details class="work-feed-search"><summary>Find specific work</summary>'+
    '<input type="search" placeholder="Filter by id, state or machine" aria-label="Filter work"></details></div>');
  const list = node.querySelector('.work-feed-items');
  const ordered = [...plans].sort((a,b) => {
    const priority = {RUNNING:0, PLANNING:1, BLOCKED:2, FAILED:3, QUEUED:4, DONE:5, STOPPED:6};
    return (priority[a.state] ?? 8) - (priority[b.state] ?? 8);
  });
  if (!plans.length) list.textContent = data.filter ? 'Nothing matches that request.' : 'Nothing recorded yet.';
  ordered.forEach((plan, i) => {
    const label = readableState(plan.state);
    const entry = el('<article class="work-entry" data-plan="'+esc(plan.id)+'">'+
      '<div class="work-entry-head"><strong>'+esc(plan.title || 'Untitled work')+'</strong>'+
      '<span class="work-state" data-state="'+esc(plan.state)+'">'+esc(label)+'</span></div>'+
      '<p class="work-entry-update">'+esc(plan.update || 'No progress reported yet.')+'</p>'+
      '<div class="work-entry-controls"><button type="button" class="work-open">See work</button>'+
      (plan.state==='RUNNING'?'<button type="button" data-work-stop>Stop</button>':'')+
      (['FAILED','BLOCKED','STOPPED'].includes(plan.state)?'<button type="button" data-work-resume>Resume</button>':'')+
      '</div><div class="work-expanded"></div></article>');
    if (i >= 3 && !data.filter) entry.hidden = true;
    const open = entry.querySelector('.work-open');
    open.addEventListener('click', async () => {
      const slot = entry.querySelector('.work-expanded');
      if (slot.childElementCount) {
        slot.replaceChildren(); open.textContent = 'See work'; return;
      }
      open.disabled = true;
      try {
        const details = await api('/api/chat/plan/' + encodeURIComponent(plan.id));
        slot.replaceChildren(renderPlan(details));
        hydrateBotAvatars(slot);
        open.textContent = 'Hide details';
      } catch(err) {
        addError(err.message);
      } finally {open.disabled = false;}
    });
    const stop = entry.querySelector('[data-work-stop]');
    if (stop) stop.addEventListener('click',()=>act({action:'stop',plan_id:plan.id},stop));
    const resume = entry.querySelector('[data-work-resume]');
    if (resume) resume.addEventListener('click',()=>act({action:'resume',plan_id:plan.id},resume));
    list.appendChild(entry);
  });
  const showMore = node.querySelector('.work-show-more');
  if(showMore) showMore.addEventListener('click',()=>{
    const more = showMore.textContent==='Show all';
    list.querySelectorAll('.work-entry').forEach((entry,i)=>{entry.hidden = !data.filter && !more && i>=3;});
    showMore.textContent = more ? 'Show less' : 'Show all';
  });
  const filter = node.querySelector('input[type="search"]');
  filter.addEventListener('input', () => {
    const needle = filter.value.trim().toLowerCase();
    list.querySelectorAll('.work-entry').forEach(entry => {
      const id = entry.dataset.plan.toLowerCase();
      entry.hidden = Boolean(needle) && !(entry.textContent.toLowerCase().includes(needle)||id.includes(needle));
    });
    if(showMore) showMore.hidden = Boolean(needle);
  });
  return node;
}

function renderLogs(data) {
  const options = ['<option value="">All jobs</option>', ...data.jobs.map(j => `<option ${data.job === j ? 'selected' : ''}>${esc(j)}</option>`)].join('');
  const node = card(`Logs of ${esc(data.plan_id)}`, '', `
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
    raw = res.logs;
    paint();
    connect();
  });
  node.querySelector('[data-copy]').addEventListener('click', () => navigator.clipboard && navigator.clipboard.writeText(raw));
  paint();
  connect();
  return node;
}

function renderMachineRows(machines) {
  return `<div class="table-wrap"><table class="rows"><thead><tr><th>Machine</th><th>Status</th><th>Reached by</th><th>Agents</th>
    <th>Capabilities</th><th>Running</th><th>Repositories</th><th></th></tr></thead><tbody>${machines.map(m => `
    <tr data-machine="${esc(m.name)}"><td class="mono">${esc(m.name)}</td><td>${m.enabled ? badge('ok') : badge('off')}</td>
    <td>${m.local ? 'this host' : esc(m.ssh || '')}</td><td>${esc((m.agents || []).join(', '))}</td>
    <td>${esc((m.capabilities || []).join(', '))}</td><td>${(m.running || []).length} of ${m.max_jobs}</td>
    <td>${esc((m.repositories || []).join(', '))}</td><td><button class="btn" data-probe>Probe</button></td></tr>`).join('')}</tbody></table></div>`;
}

function wireProbes(node) {
  node.querySelectorAll('[data-machine]').forEach(tr => {
    const b = tr.querySelector('[data-probe]');
    if (b) b.addEventListener('click', () => send(`probe ${tr.dataset.machine}`));
  });
  return node;
}

function renderMachines(data) {
  return wireProbes(card('Machines', 'Where work can run', renderMachineRows(data.machines),
    '<button class="btn" data-all>Probe all</button>'));
}

function renderMachine(data) {
  const jobs = data.jobs.length ? data.jobs.map(j => `<div class="job-line"><span class="job-id link" data-job="${esc(j.id)}">${esc(j.id)}</span>
    ${badge(j.state)}<span class="job-where">${esc(j.agent)} · ${esc(j.mode)}${j.branch ? ' · ' + esc(j.branch) : ''}</span></div>`).join('')
    : '<div class="card-sub">No running or queued jobs.</div>';
  const node = wireProbes(card(`Machine ${esc(data.machine.name)}`, '', renderMachineRows([data.machine]) + jobs));
  node.querySelectorAll('[data-job]').forEach(s => s.addEventListener('click', () => send(`show job ${s.dataset.job}`)));
  return node;
}

function renderProbe(data) {
  return card('Diagnostics probe', 'Connection, Python and agent binaries on each machine', Object.entries(data.results).map(([name, r]) => `
    <div class="job"><div class="job-line"><span class="job-id">${esc(name)}</span>${r.success ? badge('ok') : badge(r.enabled === false ? 'off' : 'failed')}
    <span class="card-sub">${r.exit_code !== undefined ? `exit code ${r.exit_code}` : esc(r.message || '')}</span></div>
    ${r.stdout || r.stderr ? `<pre class="block">${esc([r.stdout, r.stderr].filter(Boolean).join('\n'))}</pre>` : ''}</div>`).join(''));
}

function renderAgents(data) {
  return card('Coding harnesses', `Team Lead: ${esc(data.planner_agent)}`, `<div class="table-wrap"><table class="rows">
    <thead><tr><th>Harness</th><th>Command</th><th>Prompt</th><th>Timeout</th><th>Machines</th></tr></thead><tbody>${data.agents.map(a => `
    <tr><td class="mono">${esc(a.name)}${a.is_planner ? ' <span class="badge badge-planner">TEAM LEAD</span>' : ''}</td><td class="mono">${esc(a.command)}</td>
    <td>${esc(a.prompt_via)} · ${esc(a.prompt_content)}</td><td>${a.timeout_seconds ? a.timeout_seconds + ' s' : ''}</td>
    <td>${esc(a.machines.map(m => m.name).join(', '))}</td></tr>`).join('')}</tbody></table></div>`,
    '<button class="btn" data-all>Verify binaries</button>');
}

function renderSavedRows(rows, title) {
  const node = card(title, '', rows.length ? `<div class="table-wrap"><table class="rows"><thead><tr><th>Plan</th><th>Converged</th>
    <th>Runs</th><th>Branches</th><th>Last run</th><th>Stopped</th><th></th></tr></thead><tbody>${rows.map(r => `
    <tr data-name="${esc(r.name)}"><td class="mono">${esc(r.name)}${r.complete ? '' : ' <span class="badge badge-blocked">INCOMPLETE</span>'}</td>
    <td>${r.converged ? badge('done') : '<span class="card-sub">no</span>'}</td><td>${r.series.runs}${r.max_runs ? ' of ' + r.max_runs : ''}</td>
    <td>${esc(r.branches.join(', '))}</td><td class="mono">${r.series.last_plan_id ? `<span class="link" data-plan="${esc(r.series.last_plan_id)}">${esc(r.series.last_plan_id)}</span>` : ''}</td>
    <td>${esc(r.series.stopped_reason || '')}</td>
    <td><button class="btn" data-run>Run now</button>${r.series.stopped_reason ? ' <button class="btn" data-reset>Let it run again</button>' : ''}
      <a class="btn" href="/settings#plans/${encodeURIComponent(r.name)}">Edit</a></td></tr>`).join('')}</tbody></table></div>`
    : '<div class="card-sub">No saved plans yet. Ask "help me write a plan".</div>');
  node.querySelectorAll('tr[data-name]').forEach(tr => {
    const name = tr.dataset.name;
    tr.querySelector('[data-run]').addEventListener('click', (e) => act({ action: 'run_saved', name }, e.target));
    const reset = tr.querySelector('[data-reset]');
    if (reset) reset.addEventListener('click', () => act({ action: 'reset_saved', name }, reset));
    const plan = tr.querySelector('[data-plan]');
    if (plan) plan.addEventListener('click', () => send(`show plan ${plan.dataset.plan}`));
  });
  return node;
}

const CARDS = {
  overview: (d) => card('At a glance', '', 
    '<div class="briefing-points">'+
    '<p><strong>'+esc(d.running_jobs)+' working</strong> · '+esc(d.awaiting_approval)+' needing approval</p>'+
    (d.active_plans ? '<p>'+esc(d.active_plans)+' active workplan(s) are being tracked.</p>' : '<p>No active workplans right now.</p>')+
    '<details class="technical-details"><summary>Technical details</summary>'+
    '<dl class="kv"><dt>Coordinator</dt><dd>'+esc(d.hostname)+'</dd>'+
    '<dt>Recorded at</dt><dd>'+esc(shortTime(d.utc))+'</dd>'+
    '<dt>Chief of Staff harness</dt><dd>'+esc(d.planner_agent)+'</dd>'+
    '<dt>Machines</dt><dd>'+esc(d.enabled_machines)+' of '+esc(d.machines)+'</dd>'+
    '<dt>Database</dt><dd>'+esc(d.database)+'</dd>'+
    '<dt>Configuration</dt><dd>'+esc(d.config_source)+'</dd></dl>'+
    '<button class="btn" data-tick>Run the scheduler now</button></details></div>'),
  plans: renderPlans,
  plan: renderPlanCompact,
  job: (d) => { const n = card(`Task update ${badge(d.job.state)}`, '', ''); n.appendChild(jobRow(d.plan_id, d.job)); n.querySelector('[data-job-detail]').innerHTML = renderJobDetail(d.job); return n; },
  logs: renderLogs,
  machines: renderMachines,
  machine: renderMachine,
  probe: renderProbe,
  agents: renderAgents,
  groups: (d) => renderSavedRows(d.groups, 'Groups (saved plans and the branches they wrote)'),
  saved_plans: (d) => renderSavedRows(d.plans, 'Saved plans'),
  schedules: (d) => card('Schedules', '', d.schedules.length ? `<div class="table-wrap"><table class="rows"><thead><tr><th>Schedule</th>
    <th>Plan</th><th>When</th><th>Next run</th><th>Stopped</th><th></th></tr></thead><tbody>${d.schedules.map(s => `<tr>
    <td class="mono">${esc(s.name)}</td><td class="mono">${esc(s.plan)}</td><td>${s.every ? 'every ' + esc(s.every) : 'daily at ' + esc(s.daily_at) + ' UTC'}${s.enabled ? '' : ' (disabled)'}</td>
    <td>${shortTime(s.next_run_utc)}</td><td>${esc(s.series.stopped_reason || '')}</td>
    <td><a class="btn" href="/settings#schedules/${encodeURIComponent(s.name)}">Edit</a></td></tr>`).join('')}</tbody></table></div>`
    : '<div class="card-sub">No schedules.</div>'),
  confirm: (d) => {
    const n = card(esc(d.label.charAt(0).toUpperCase() + d.label.slice(1)) + '?', '', '',
      '<button class="btn btn-primary" data-yes>Confirm</button><button class="btn" data-no>Cancel</button>');
    n.querySelector('[data-yes]').addEventListener('click', (e) => { act({ action: d.action, plan_id: d.plan_id, job_id: d.job_id, name: d.name, branch: d.branch, project: d.project }, e.target); n.querySelector('.actions').innerHTML = ''; });
    n.querySelector('[data-no]').addEventListener('click', () => { n.querySelector('.actions').innerHTML = '<span class="card-sub">Cancelled.</span>'; });
    return n;
  },
  preview: (d) => {
    const p = d.preview;
    const steps = p.jobs.map((j, i) => {
      const firstLine = (j.instructions || '').split('\n').find(s => s.trim()) || 'Perform the assigned task';
      const target = j.branch || (j.branch_rule === 'dynamic' ? 'a new branch' : '');
      const worker = j.operator || j.agent || 'Assigned tool';
      const route = 'Assigned to ' + worker +
        (j.agent && j.operator ? ' using ' + j.agent : '') +
        (j.machine && j.machine !== 'any' ? ' on ' + j.machine : '') +
        (target ? ' · ' + target : '');
      return '<div class="proposal-step">'+
        '<div class="proposal-step-head"><span class="proposal-step-number">'+(i+1)+'</span>'+
        '<strong>'+esc(firstLine)+'</strong></div>'+
        '<div class="proposal-route">'+esc(route)+'</div>'+
        (j.depends_on && j.depends_on.length ? '<div class="proposal-note">Runs after its prerequisite work.</div>' : '')+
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
  author: () => {
    const n = card('Write a saved plan', 'Templates, guidance and checks; nothing runs until a schedule or you start it', '<div data-helper></div>');
    renderHelper(n.querySelector('[data-helper]'), { onSaved: (name) => send(`saved plans`) }).catch(err => {
      n.querySelector('[data-helper]').textContent = err.message;
    });
    return n;
  },
  links: (d) => card('Configuration pages', '', `<div class="chips" style="justify-content:flex-start">${d.links.map(l => `<a class="chip" href="${esc(l.href)}">${esc(l.label)}</a>`).join('')}</div>`),
  help: (d) => { const n = card('Examples', 'Select one to put it in the box', `<div class="chips" style="justify-content:flex-start">${d.examples.map(x => `<button class="chip">${esc(x)}</button>`).join('')}</div>`); wireChips(n); return n; },
  snippets: (d) => { const n = card('Example instructions', 'Select one to edit it before sending', `<div class="chips" style="justify-content:flex-start">${d.snippets.map(s => `<button class="chip" data-text="${esc(s.content)}">${esc(s.label)}</button>`).join('')}</div>`); wireChips(n); return n; },
};

function wireChips(node) {
  node.querySelectorAll('.chip').forEach(c => c.addEventListener('click', () => { input.value = c.dataset.text || c.textContent; autoGrow(); input.focus(); }));
}

// buttons shared by several cards
log.addEventListener('click', (e) => {
  const target = e.target;
  if (target.matches('[data-all]')) send('probe all machines');
  if (target.matches('[data-tick]')) send('run the scheduler now');
});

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
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); input.focus(); }
});
// requests from the operations panel (show a job, logs, probe a machine)
window.addEventListener('chat:send', (e) => send(e.detail.text));
// A click in the activity panel opens real work details, without echoing an
// opaque database ID as though the user had typed it in the conversation.
window.addEventListener('chat:open-plan', async (event) => {
  const id = event.detail?.planId;
  if (!id) return;
  try {
    const detail = await api('/api/chat/plan/' + encodeURIComponent(id));
    addReply({intent:'show_plan',read_only:true,
      text:(detail.plan.title || 'Work update') + ': ' + (detail.plan.update || ''),
      cards:[detail]});
  } catch (err) { addError(err.message); }
});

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
// the theme and token are set in Settings; here the stored theme is only applied
initTheme(null);
window.addEventListener('projectchange', showConversation);
initProjectSelector(document.getElementById('projectSelect'));
loadPromptChips();
showConversation();
refreshStatus();
setInterval(refreshStatus, 30000);
autoGrow();
// deep link: /?plan=<id> or #plan=<id> opens that plan
const linked = new URLSearchParams(window.location.search).get('plan') || (window.location.hash.match(/^#plan=(.+)$/) || [])[1];
if (linked) window.dispatchEvent(new CustomEvent('chat:open-plan', { detail: { planId: decodeURIComponent(linked) } }));
input.focus();
