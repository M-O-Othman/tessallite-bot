// tessallite-bot — the Setup page's own pages (owner, 20 Nov 2026, questions_setup-pages.md):
// Limits and pacing (Q3, Q9), Pause and resume (Q8), the change queue's tracks, the routines
// (the Automation page, embedded) and content sections such as the ChatGPT sign-in steps (Q7).
// Every value is read from and saved through the server; nothing here holds a setting.

import { api, el, esc } from './common.js';
import { renderMarkdown } from './markdown.js';
import { notice } from './settings-form.js';

// ---------------------------------------------------------------- limits and pacing
const shown = (v) => (v === undefined || v === null ? '' : String(v));

function limitRow(row, i) {
  const label = row.name ? `${row.label} ${row.name}` : row.label;
  if (row.fixed !== undefined) {
    const [value, ...why] = row.fixed.split(':');
    return `<tr class="limit-fixed"><th scope="row">${esc(label)}</th><td><span class="limit-value">${esc(value)}</span>
      <span class="badge">fixed</span></td><td class="help">${esc(why.join(':').trim())}</td></tr>`;
  }
  const placeholder = row.default !== undefined && row.default !== null ? `default ${row.default}` : 'default';
  return `<tr><th scope="row"><label for="limit-${i}">${esc(label)}</label></th>
    <td><input id="limit-${i}" data-i="${i}" type="number" step="${row.type === 'int' ? '1' : 'any'}" min="0"
      value="${esc(shown(row.value))}" placeholder="${esc(placeholder)}"></td>
    <td class="help">${esc(row.help || '')}</td></tr>`;
}

export async function renderLimits(container) {
  const node = el('<div class="section"><div data-body>Loading the limits...</div><div class="notice" data-msg hidden></div></div>');
  container.appendChild(node);
  const body = node.querySelector('[data-body]');
  const msg = node.querySelector('[data-msg]');
  let rows = [];
  const draw = async () => {
    rows = (await api('/api/settings/limits')).rows;
    const groups = [...new Set(rows.map(r => r.group))];
    body.innerHTML = groups.map(g => `<h2>${esc(g)}</h2><table class="limits-table"><tbody>
      ${rows.map((r, i) => (r.group === g ? limitRow(r, i) : '')).join('')}</tbody></table>`).join('')
      + '<div class="actions"><button class="btn btn-primary" type="button" data-save>Save changes</button></div>';
    body.querySelector('[data-save]').addEventListener('click', save);
  };
  const save = async () => {
    const changes = [...body.querySelectorAll('input[data-i]')]
      .map(input => [rows[Number(input.dataset.i)], input.value.trim()])
      .filter(([row, value]) => value !== shown(row.value))
      .map(([row, value]) => ({ table: row.table, name: row.name || null, key: row.key, value }));
    if (!changes.length) { notice(msg, true, 'Nothing changed.'); return; }
    try {
      const res = await api('/api/settings/limits', { method: 'PUT', body: { changes } });
      await draw();
      notice(msg, true, `Saved ${changes.length} change${changes.length === 1 ? '' : 's'}.`
        + (res.backup ? ` The previous file was backed up to ${res.backup}.` : ''));
    } catch (err) { notice(msg, false, err.message); }
  };
  try { await draw(); } catch (err) { body.textContent = 'Could not read the limits: ' + err.message; }
}

// ---------------------------------------------------------------- pause and resume
const STATE = { restart: 'Restart waiting: decisions and merges under way finish; reviews, fixes and other jobs go on; then the bot restarts.',
  pause: 'Paused: nothing new starts until you resume work.' };

export async function renderService(container) {
  const node = el(`<div class="section"><h2>Now</h2><p data-state>Reading...</p><p class="card-sub mono" data-code></p>
    <div class="actions"><button class="btn" type="button" data-act="pause">Pause work</button>
      <button class="btn" type="button" data-act="restart">Restart when idle</button>
      <button class="btn btn-primary" type="button" data-act="resume">Resume work</button></div>
    <div class="help">Pause work: running work finishes, nothing new starts, also across restarts.
      Restart when idle: running work finishes, then the bot restarts with the code now checked out.
      Nothing is killed.</div><div class="notice" data-msg hidden></div></div>`);
  container.appendChild(node);
  const msg = node.querySelector('[data-msg]');
  const draw = (s) => {
    const running = (s.work?.jobs || 0) + (s.work?.steps || 0);
    node.querySelector('[data-state]').textContent = (s.drain ? STATE[s.drain] : 'Working normally: new work starts as it comes.')
      + (running ? ` ${s.work.jobs} job(s) and ${s.work.steps} routine step(s) running.` : ' Nothing is running.');
    node.querySelector('[data-code]').textContent = `Running code ${(s.running_sha || 'unknown').slice(0, 12)}`
      + (s.new_code ? `; newer code checked out (${s.checkout_sha.slice(0, 12)}), used after a restart` : '');
    node.querySelector('[data-act="resume"]').disabled = !s.drain;
    node.querySelector('[data-act="pause"]').disabled = s.drain === 'pause';
  };
  node.querySelectorAll('[data-act]').forEach(button => button.addEventListener('click', async () => {
    const act = button.dataset.act;
    const body = act === 'resume' ? { action: 'resume' } : { action: 'drain', mode: act };
    try { draw(await api('/api/service', { method: 'POST', body })); notice(msg, true, 'Done.'); }
    catch (err) { notice(msg, false, err.message); }
  }));
  try { draw(await api('/api/service')); } catch (err) { notice(msg, false, err.message); }
}

// ---------------------------------------------------------------- tracks of the change queue
export async function renderTracks(container) {
  const node = el('<div class="section"><div data-body>Reading the queue...</div></div>');
  container.appendChild(node);
  const body = node.querySelector('[data-body]');
  try {
    const { tasks } = await api('/api/tasks/board');
    const tracks = new Map();
    for (const t of tasks.filter(t => t.track)) {
      const key = `${t.project} · track ${t.track}`;
      if (!tracks.has(key)) tracks.set(key, { queued: [], active: [], done: 0 });
      const entry = tracks.get(key);
      if (t.state === 'planned') entry.queued.push(t);
      else if (t.state === 'done') entry.done += 1;
      else entry.active.push(t);
    }
    if (!tracks.size) { body.innerHTML = '<p class="card-sub">No change is queued.</p>'; return; }
    body.innerHTML = `<table class="limits-table"><thead><tr><th>Track</th><th>Now</th><th>Next</th><th>Waiting</th><th>Done</th></tr></thead><tbody>
      ${[...tracks].sort().map(([key, e]) => `<tr><th scope="row">${esc(key)}</th>
        <td>${esc(e.active.map(t => t.branch).join(', ') || '-')}</td>
        <td>${esc(e.queued.sort((a, b) => (a.order ?? 0) - (b.order ?? 0))[0]?.branch || '-')}</td>
        <td>${e.queued.length}</td><td>${e.done}</td></tr>`).join('')}</tbody></table>`;
  } catch (err) { body.textContent = 'Could not read the queue: ' + err.message; }
}

// ---------------------------------------------------------------- routines (the Automation page)
export function renderRoutines(container, routine) {
  container.appendChild(el(`<iframe class="wizard-frame automation-frame" title="Routines"
    src="/automation?embedded=1${routine ? '&routine=' + encodeURIComponent(routine) : ''}"></iframe>`));
}

// ---------------------------------------------------------------- a Markdown content section
export function renderContent(section, container) {
  container.appendChild(el(`<div class="section"><h2>${esc(section.title)}</h2>
    <div class="content-section">${section.text ? renderMarkdown(section.text) : '<p class="card-sub">No text yet.</p>'}</div></div>`));
}

// ---------------------------------------------------------------- limits shown on another page
export async function renderLimitsShown(keys, container) {
  const node = el('<div class="section limits-shown"></div>');
  container.appendChild(node);
  try {
    const rows = (await api('/api/settings/limits')).rows.filter(r => keys.includes(`${r.table}.${r.key}`) && !r.name);
    node.innerHTML = `<p class="help">${rows.map(r => `${esc(r.label)}: <strong>${esc(shown(r.value) || 'default')}</strong>`).join(' · ')}.
      Set under <a href="#limits">Loop, Limits and pacing</a>.</p>`;
  } catch (err) { node.textContent = 'Could not read the limits: ' + err.message; }
}
