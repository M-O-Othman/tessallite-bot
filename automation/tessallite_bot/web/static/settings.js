import { openMachine } from './machine-editor.js';
import { icon } from './controls.js';
import { openEditor } from './bot-editor.js';
// tessallite-bot — the Setup page.
// Its pages are grouped into areas (Start, Solution, Loop, Review browser, Team and machines,
// System; data/settings_pages.toml).  Each page edits tables of the configuration file; the
// server validates every save with the real loader, keeps a backup and changes nothing when a
// save is rejected.  The Setup page's own pages (limits, pause and resume, tracks, routines,
// content) are in setup-pages.js.

import { api, badge, el, esc, getToken, initTheme, setToken, shortTime } from './common.js';
import { renderHelper } from './helper.js';
import { showRoles } from './roles-page.js';
import { avatarControls, collect, formHtml as fieldsHtml, notice } from './settings-form.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { renderContent, renderLimits, renderLimitsShown, renderService, renderTracks } from './setup-pages.js';

const nav = document.getElementById('settingsNav');
const main = document.getElementById('settingsMain');
let state = null;
// the guided setup's step that edits what a page shows
const SETUP_STEP = { repositories: 'project', machines: 'machines', operators: 'operators', chief: 'chief' };
const shownPages = () => (state ? state.pages : []);

async function load() {
  try {
    state = await api('/api/settings');
    [state.saved, state.schedules] = await Promise.all([api('/api/saved-plans'), api('/api/schedules')]);
  } catch (err) {
    state = null;
    // without the token only the Access tab can work: it is where the token is entered
    if (err.status === 401) { window.location.hash = 'access'; showAccess(); return false; }
    main.replaceChildren(el(`<div class="notice notice-error">${esc(err.message)}</div>`));
    return false;
  }
  return true;
}

function route() {
  const [page, name] = decodeURIComponent(window.location.hash.replace(/^#/, '')).split('/');
  return { page: page || '', name: name || null };
}

// the pages under their area headings, in the order of [areas]
function renderNav(current) {
  if (!state) {
    nav.innerHTML = `<a href="#access" aria-current="page">Access</a>`;
    return;
  }
  const areas = state.areas || { order: [] };
  nav.innerHTML = areas.order.map(area => {
    const pages = shownPages().filter(p => p.area === area && !['wizard','routines'].includes(p.custom));
    const links = pages.map(p =>
      `<a href="#${esc(p.id)}" data-page-id="${esc(p.id)}" ${p.id === current ? 'aria-current="page"' : ''}>${esc(p.title)}</a>`).join('');
    if (!links) return '';
    const selected = !current || pages.some(p => p.id === current);
    return `<details class="nav-group" ${selected ? 'open' : ''}>
      <summary>${esc(areas[area] || area)}</summary><div class="nav-area">${links}</div></details>`;
  }).join('');
  filterSettings();
}

const find = document.getElementById('settingsFind');
function filterSettings() {
  const term=find.value.trim().toLowerCase();
  for(const link of nav.querySelectorAll('[data-page-id]')) {
    const page=shownPages().find(p=>p.id===link.dataset.pageId);
    const labels=(page.sections||[]).flatMap(s=>[s.title,...(s.fields||[]).map(f=>f.label)]);
    link.hidden=![page.title,page.intro,page.id,...labels].join(' ').toLowerCase().includes(term);
  }
  for(const group of nav.querySelectorAll('details')) {
    group.hidden=!group.querySelector('a:not([hidden])');
    if(term && !group.hidden) group.open=true;
  }
  document.getElementById('noSettings').hidden=!!nav.querySelector('a:not([hidden])');
}
find.addEventListener('input',filterSettings);
find.addEventListener('keydown',event=>{
  if(event.key==='Enter') nav.querySelector('a:not([hidden])')?.click();
  if(event.key==='Escape'){find.value='';filterSettings();}
});

function showAccess() {
  renderNav('access');
  main.replaceChildren(el(`<div class="entry-head"><h1 style="font-size:22px;margin:0 0 6px">Access</h1></div>`),
    browserSettings(),
    el(`<p class="page-intro">${state ? 'This browser has an access token the server accepts.'
      : 'The server needs an access token before anything can be shown or changed. Enter it above.'}</p>`));
}

function showDirectory() {
  renderNav('');
  main.innerHTML = `<div class="environment-heading"><h1>Environment setup</h1>
      <a class="btn btn-primary" href="/setup">Set up a project</a></div>
    <div class="environment-links">
      ${[['repositories','stack','Projects'],['machines','machine','Machines'],['operators','team','Agents'],['service','settings','Pause or resume']]
        .map(([id,symbol,label])=>`<a href="#${id}">${icon(symbol)}${label}</a>`).join('')}
    </div>
    <section class="section"><h2>Agents and machines</h2><div class="setup-actions">
      <button class="btn" data-chief>Edit Chief of Staff</button><button class="btn btn-primary" data-new>Add agent</button><button class="btn btn-primary" data-machine>Add machine</button>
    </div></section>
    <section class="section"><h2>Routine activation</h2>
      <p>Switches apply across projects. Pausing lets running steps finish and holds queued branches.</p>
      <div data-switches>Loading routines…</div></section>${ignoredNotice()}`;
  const actions=main.querySelector('.setup-actions');
  const onSaved=async()=>{if(await load()) show();};
  actions.querySelector('[data-machine]').onclick=()=>openMachine({settings:state,onSaved});
  actions.querySelector('[data-chief]').onclick=()=>openEditor({chief:true,onSaved});
  actions.querySelector('[data-new]').onclick=()=>openEditor({onSaved});
  for(const [id,bot] of Object.entries(state.values.operators||{})) {
    const button=el('<button class="btn"></button>');
    button.textContent='Edit '+(bot.display_name||id);
    button.onclick=()=>openEditor({id,onSaved});
    actions.append(button);
  }
  const switches=main.querySelector('[data-switches]');
  function render({routines}) {
    switches.textContent=routines.length?'':'Create a routine in the loop builder to enable it here.';
    for(const r of routines) {
      const row=el(`<div class="setup-actions"><a href="/automation?routine=${encodeURIComponent(r.id)}">${esc(r.title)}</a>
        <span>${esc(r.state)}</span><button class="btn" ${!r.available&&!r.on?'disabled':''}>${r.on?'Pause':'Enable'}</button><output></output></div>`);
      const button=row.querySelector('button');
      button.onclick=async()=>{
        button.disabled=true;
        try {render(await api('/api/routines/'+encodeURIComponent(r.id),{method:'PUT',body:{on:!r.on}}));}
        catch(error){row.querySelector('output').textContent=error.message;button.disabled=false;}
      };
      switches.append(row);
    }
  }
  api('/api/routines').then(render).catch(error=>{switches.textContent=error.message;});
}

// This browser's own setting: the access token the pages send (the theme switch is in the main
// page header).
function browserSettings() {
  const box = el(`<div class="section"><h2>This browser</h2><div class="browser-settings">
    <div class="field"><label for="tokenInput">Access token</label>
      <input type="password" id="tokenInput" aria-label="API bearer token" autocomplete="off" placeholder="Needed when the server sets one"></div>
    <button class="btn btn-primary" type="button" data-save-token>Save token</button></div>
    <div class="help">The token is kept in this browser only. The server's token lives in ~/.config/tessallite-bot/.env.</div></div>`);
  const input = box.querySelector('#tokenInput');
  input.value = getToken();
  const saveToken = () => { setToken(input.value); load().then(ok => { if (ok) showAccess(); }); };
  box.querySelector('[data-save-token]').addEventListener('click', saveToken);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') saveToken(); });
  return box;
}

// ---------------------------------------------------------------- fields
const formHtml = (section, values) => fieldsHtml(section, values, state.options);

async function saveAndReload(url, method, body, box, done) {
  try {
    const res = await api(url, { method, body });
    await load();
    notice(box, true, res && res.backup ? `Saved. The previous file was backed up to ${res.backup}.` : 'Saved.');
    if (done) done();
  } catch (err) {
    notice(box, false, err.message);
  }
}

// ---------------------------------------------------------------- sections
function facts(section, values) {
  return section.fields.filter(f => ['text', 'select', 'list', 'int'].includes(f.type) && values[f.key] !== undefined && values[f.key] !== '')
    .slice(0, 4).map(f => `${f.label}: ${Array.isArray(values[f.key]) ? values[f.key].join(', ') : values[f.key]}`).join(' · ');
}

function extras(table, name) {
  if (table === 'machines') return '<button class="btn" data-probe>Probe</button>';
  if (table === 'plans') {
    const row = state.saved.find(r => r.name === name);
    const status = row ? (row.complete ? (row.converged ? badge('done') : '') : '<span class="badge badge-blocked">INCOMPLETE</span>') : '';
    return `${status}<button class="btn" data-run>Run now</button>${row && row.series.stopped_reason ? '<button class="btn" data-reset>Let it run again</button>' : ''}`;
  }
  if (table === 'schedules') {
    const row = state.schedules.find(r => r.name === name);
    return row ? `<span class="card-sub">${row.series.stopped_reason ? esc('stopped: ' + row.series.stopped_reason) : 'next run ' + esc(shortTime(row.next_run_utc))}</span>` : '';
  }
  return '';
}


// A harness's command line as it will run: fixed words as they are, {placeholders} marked
// as the values each job fills in, with a legend (data/settings_pages.toml placeholders).
function commandPreview(section, values) {
  const words = [values.command || '(no command)', ...(values.args || [])];
  const model = [...(values.model_args || []), ...(values.effort_args || [])];
  if (model.length) words.splice(1 + Number(values.model_position || 0), 0, ...model);
  const used = new Set();
  const shown = words.map(w => esc(w).replace(/\{([a-z_]+)\}/g, (all, key) => {
    used.add(key);
    return `<span class="ph" title="${esc((section.placeholders || {})[key] || 'filled in per job')}">{${esc(key)}}</span>`;
  })).join(' ');
  const via = { stdin: 'the prompt is sent on standard input', arg: 'the prompt is added as the last argument',
                file: 'the prompt is passed as {prompt_file}' }[values.prompt_via || 'stdin'] || '';
  const legend = [...used].map(k => `<li><span class="ph">{${esc(k)}}</span> ${esc((section.placeholders || {})[k] || 'filled in per job')}</li>`).join('');
  return `<div class="command-preview"><div class="help">Runs as (fixed text as written; marked parts are filled in for each job${via ? '; ' + esc(via) : ''}):</div>
    <code class="command-line">${shown}</code>${legend ? `<ul class="ph-legend">${legend}</ul>` : ''}</div>`;
}

function renderCollection(section, container, openName) {
  // a section limited to a named set of entries (`entries`): for example the review harnesses
  const only = section.entries ? new Set(state.options[section.entries] || []) : null;
  const entries = Object.fromEntries(Object.entries(state.values[section.table] || {})
    .filter(([name]) => !only || only.has(name)));
  const fixed = Boolean(section.fixed_entries);
  const node = el(`<div class="section"><div class="entry-head"><h2>${esc(section.title)}</h2>
    ${fixed ? '' : '<button class="btn" data-add>Add</button>'}</div>${section.help ? `<p class="page-intro">${esc(section.help)}</p>` : ''}
    <div data-new></div><div data-list></div></div>`);
  const list = node.querySelector('[data-list]');
  const kind={machines:'machine',operators:'agent'}[section.table];
  const openEntity=id=>{
    const options={settings:state,id,onSaved:async()=>{if(await load()) show();}};
    if(section.table==='machines') openMachine(options);
    else openEditor(options);
  };
  if(kind && !fixed) {
    const add=node.querySelector('[data-add]');
    add.classList.add('btn-primary');
    add.textContent='Add '+kind;
  }
  if (!Object.keys(entries).length) list.innerHTML = '<div class="card-sub">None configured.</div>';
  for (const [name, values] of Object.entries(entries)) {
    const entry = el(`<div class="entry" id="entry-${esc(section.table)}-${esc(name)}"><div class="entry-head">
      <div><span class="entry-name">${esc(name)}</span><div class="entry-facts">${esc(facts(section, values))}</div></div>
      <div class="actions">${extras(section.table, name)}<button class="btn" data-edit>Edit</button>${fixed ? '' : '<button class="btn btn-danger" data-delete>Delete</button>'}</div>
      </div>${section.preview === 'command' ? commandPreview(section, values) : ''}<div data-form></div><div class="notice" data-msg hidden></div></div>`);
    const formBox = entry.querySelector('[data-form]');
    const msg = entry.querySelector('[data-msg]');
    if (section.table === 'agents') {   // a harness's picture: shown for it where no Bot stands, as the GPT reviewer
      const head = entry.querySelector('.entry-head > div');
      head.insertAdjacentHTML('afterbegin', `<span class="entry-picture">${botAvatarMarkup(name, null, name, 'harnesses')}</span>`);
      avatarControls(entry.querySelector('.entry-head > .actions'), entry, name, 'harnesses');
      hydrateBotAvatars(entry);
    }
    if(kind) entry.querySelector('[data-edit]').textContent='Edit '+kind;
    if(section.table==='operators') {
      entry.querySelector('.entry-name').textContent=values.display_name||name;
      entry.querySelector('.entry-facts').textContent=[name,values.machine,values.preferred_harness].filter(Boolean).join(' · ');
    }
    const openForm = () => {
      if(kind) return openEntity(name);
      if (formBox.innerHTML) { formBox.innerHTML = ''; return; }
      if (section.helper) {
        renderHelper(formBox, { initial: { name, ...values }, onSaved: () => { load().then(show); }, onCancel: () => { formBox.innerHTML = ''; } });
        return;
      }
      formBox.innerHTML = `<form>${formHtml(section, values)}<div class="actions"><button class="btn btn-primary" type="submit">Save</button>
        <button class="btn" type="button" data-cancel>Cancel</button></div></form>`;
      const form = formBox.querySelector('form');
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        saveAndReload(`/api/settings/${section.table}/${encodeURIComponent(name)}`, 'PUT', { values: collect(form, section) }, msg, show);
      });
      form.querySelector('[data-cancel]').addEventListener('click', () => { formBox.innerHTML = ''; });
    };
    entry.querySelector('[data-edit]').addEventListener('click', openForm);
    entry.querySelector('[data-delete]')?.addEventListener('click', (e) => {
      const bar = e.target.parentElement;
      bar.innerHTML = `<span class="card-sub">Delete ${esc(name)}?</span><button class="btn btn-danger" data-yes>Delete</button><button class="btn" data-no>Keep</button>`;
      bar.querySelector('[data-yes]').addEventListener('click', () =>
        saveAndReload(`/api/settings/${section.table}/${encodeURIComponent(name)}`, 'DELETE', undefined, msg, show));
      bar.querySelector('[data-no]').addEventListener('click', show);
    });
    const probe = entry.querySelector('[data-probe]');
    if (probe) probe.addEventListener('click', async () => {
      notice(msg, true, 'Probing...');
      try {
        const r = await api(`/api/machines/${encodeURIComponent(name)}/test`, { method: 'POST' });
        msg.className = 'notice';
        msg.innerHTML = `${r.success ? badge('ok') : badge('failed')} <pre class="block">${esc([r.stdout, r.stderr, r.message].filter(Boolean).join('\n'))}</pre>`;
      } catch (err) { notice(msg, false, err.message); }
    });
    const run = entry.querySelector('[data-run]');
    if (run) run.addEventListener('click', async () => {
      try {
        const r = await api(`/api/saved-plans/${encodeURIComponent(name)}/run`, { method: 'POST' });
        msg.className = 'notice notice-ok';
        msg.hidden = false;
        msg.innerHTML = `Started plan <a href="/?plan=${encodeURIComponent(r.plan_id)}">${esc(r.plan_id)}</a>.`;
      } catch (err) { notice(msg, false, err.message); }
    });
    const reset = entry.querySelector('[data-reset]');
    if (reset) reset.addEventListener('click', async () => {
      try { await api(`/api/saved-plans/${encodeURIComponent(name)}/reset`, { method: 'POST' }); await load(); show(); }
      catch (err) { notice(msg, false, err.message); }
    });
    list.appendChild(entry);
    if (openName === name) { openForm(); entry.scrollIntoView(); }
  }
  node.querySelector('[data-add]')?.addEventListener('click', () => {
    if(kind) return openEntity();
    const box = node.querySelector('[data-new]');
    if (box.innerHTML) { box.innerHTML = ''; return; }
    if (section.helper) {
      renderHelper(box, { onSaved: () => { load().then(show); }, onCancel: () => { box.innerHTML = ''; } });
      return;
    }
    box.innerHTML = `<div class="entry"><form><div class="field"><label>Name</label><input type="text" name="entry-name"></div>
      ${formHtml(section, {})}<div class="actions"><button class="btn btn-primary" type="submit">Add</button>
      <button class="btn" type="button" data-cancel>Cancel</button></div></form><div class="notice" data-msg hidden></div></div>`;
    const form = box.querySelector('form');
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      const name = form.querySelector('[name="entry-name"]').value.trim();
      saveAndReload(`/api/settings/${section.table}/${encodeURIComponent(name)}`, 'PUT', { values: collect(form, section) },
        box.querySelector('[data-msg]'), show);
    });
    form.querySelector('[data-cancel]').addEventListener('click', () => { box.innerHTML = ''; });
  });
  container.appendChild(node);
}

function renderSingle(section, container) {
  const values = state.values[section.table] || {};
  const node = el(`<div class="section"><h2>${esc(section.title)}</h2>${section.help ? `<p class="page-intro">${esc(section.help)}</p>` : ''}
    <form>${section.kind === 'map'
      ? `<div class="field"><textarea class="input mono" name="map" rows="5">${esc(Object.entries(values).map(([k, v]) => `${k} = ${v}`).join('\n'))}</textarea><div class="help">One "name = machine" per line.</div></div>`
      : formHtml(section, values)}
    <div class="actions"><button class="btn btn-primary" type="submit">Save</button></div></form><div class="notice" data-msg hidden></div></div>`);
  const form = node.querySelector('form');
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const body = section.kind === 'map' ? { values: Object.fromEntries(form.querySelector('[name="map"]').value.split('\n')
      .filter(l => l.includes('=')).map(l => [l.split('=')[0].trim(), l.split('=').slice(1).join('=').trim()])) } : { values: collect(form, section) };
    saveAndReload(`/api/settings/${section.table}`, 'PUT', body, node.querySelector('[data-msg]'), show);
  });
  if (section.table === 'chief') {   // its picture, as on the team panel's editor
    const head = el(`<div class="entry-head chief-picture"><div><span class="entry-picture">${botAvatarMarkup('chief', values.avatar, values.display_name || 'Chief of Staff')}</span>
      <span class="entry-name">Picture</span><div class="entry-facts">PNG or JPG, at most 2 MB</div></div><div class="actions"></div></div>`);
    node.querySelector('h2').after(head);
    avatarControls(head.querySelector('.actions'), node, 'chief');
    hydrateBotAvatars(node);
  }
  container.appendChild(node);
}

async function renderAdvanced(container) {
  const node = el(`<div class="section"><h2>Configuration file</h2><p class="card-sub mono" data-source></p>
    <div class="actions" style="margin-bottom:8px"><button class="btn" data-reload>Reload</button><button class="btn btn-primary" data-save>Validate and save</button>
    <select data-backups aria-label="Backups" style="width:auto"><option value="">Backups</option></select><button class="btn" data-restore>Restore</button></div>
    <textarea class="input code mono" spellcheck="false" aria-label="Configuration file"></textarea><div class="notice" data-msg hidden></div></div>`);
  const editor = node.querySelector('textarea');
  const msg = node.querySelector('[data-msg]');
  const fill = async () => {
    const cfg = await api('/api/config');
    node.querySelector('[data-source]').textContent = cfg.source;
    editor.value = cfg.raw_toml;
    const backups = await api('/api/config/backups');
    node.querySelector('[data-backups]').innerHTML = '<option value="">Backups</option>' + backups.map(b =>
      `<option value="${esc(b.path)}">${esc(b.filename)}</option>`).join('');
  };
  node.querySelector('[data-reload]').addEventListener('click', () => fill().catch(err => notice(msg, false, err.message)));
  node.querySelector('[data-save]').addEventListener('click', () =>
    saveAndReload('/api/config', 'PUT', { config_toml: editor.value }, msg, () => fill()));
  node.querySelector('[data-restore]').addEventListener('click', () => {
    const path = node.querySelector('[data-backups]').value;
    if (!path) { notice(msg, false, 'Choose a backup first.'); return; }
    saveAndReload('/api/config/backups/restore', 'POST', { backup_file: path }, msg, () => fill());
  });
  container.appendChild(node);
  await fill();
}

function pageActions(page, container) {
  if (page.id !== 'machines' && page.id !== 'agents') return;
  const node = el(`<div class="actions" style="margin-bottom:8px"><button class="btn">${page.id === 'agents' ? 'Verify binaries on every machine' : 'Probe all machines'}</button></div>`);
  const out = el('<div></div>');
  node.querySelector('button').addEventListener('click', async () => {
    out.innerHTML = '<div class="notice">Probing...</div>';
    try {
      const r = await api('/api/machines/test-all', { method: 'POST' });
      out.innerHTML = Object.entries(r.results).map(([n, x]) => `<div class="entry"><div class="entry-head"><span class="entry-name">${esc(n)}</span>
        ${x.success ? badge('ok') : badge(x.enabled === false ? 'off' : 'failed')}</div>${x.stdout || x.stderr ? `<pre class="block">${esc([x.stdout, x.stderr].filter(Boolean).join('\n'))}</pre>` : ''}</div>`).join('');
    } catch (err) { out.innerHTML = `<div class="notice notice-error">${esc(err.message)}</div>`; }
  });
  container.appendChild(node);
  container.appendChild(out);
}

// sections in the file the program does not read: they look like settings but change nothing
function ignoredNotice() {
  const names = state.ignored_sections || [];
  if (!names.length) return '';
  return `<div class="notice">The settings file has ${names.length === 1 ? 'a section' : 'sections'} the
    program does not read, so ${names.length === 1 ? 'it has' : 'they have'} no effect:
    ${names.map(n => `<span class="mono">[${esc(n)}]</span>`).join(', ')}. Remove ${names.length === 1 ? 'it' : 'them'}
    under Advanced, or move the values to the section that now holds them.</div>`;
}

// pages of the Setup page itself (`custom` in data/settings_pages.toml)
const CUSTOM = {
  tracks: (box) => renderTracks(box),
  service: (box) => renderService(box),
  roles: (box) => showRoles(box),
};
async function show() {
  const { page: pageId, name } = route();
  find.value='';
  if (pageId === 'access' || !state) { showAccess(); return; }
  if (!pageId) { showDirectory(); return; }
  const page = shownPages().find(p => p.id === pageId) || shownPages().find(p => !p.custom) || shownPages()[0];
  if (page.custom === 'wizard') { location.replace('/setup'+(name?'#'+encodeURIComponent(name):'')); return; }
  if (page.custom === 'routines') { location.replace('/automation'+(name?'?routine='+encodeURIComponent(name):'')); return; }
  if (page.custom === 'access') { showAccess(); return; }
  renderNav(page.id);
  const step = SETUP_STEP[page.id];
  main.innerHTML = `<div class="entry-head"><h1 style="font-size:22px;margin:0 0 6px">${esc(page.title)}</h1>
    ${step ? `<a class="btn" href="/setup#${step}">Open in the guided setup</a>` : ''}</div>
    <p class="page-intro">${esc(page.intro)}</p>
    ${page.custom ? '' : `<p class="card-sub mono">${esc(state.source)}</p>${ignoredNotice()}`}`;
  if (page.custom) { await CUSTOM[page.custom](main, name); return; }
  pageActions(page, main);
  if (page.raw) { await renderAdvanced(main); return; }
  if (page.limits_shown) await renderLimitsShown(page.limits_shown, main);
  for (const section of page.sections || []) {
    if (section.kind === 'collection') renderCollection(section, main, name);
    else if (section.kind === 'limits') await renderLimits(main);
    else if (section.kind === 'content') renderContent(section, main);
    else renderSingle(section, main);
  }
}

initTheme(document.getElementById('themeSwitch'));
window.addEventListener('hashchange', show);
load().then(ok => { if (ok) show(); });
