// tessallite-bot — the configuration pages.
// Each page edits tables of the configuration file; the server validates every save
// with the real loader, keeps a backup and changes nothing when a save is rejected.

import { api, badge, el, esc, getToken, initTheme, setToken, shortTime } from './common.js';
import { renderHelper } from './helper.js';
import { headers } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars, invalidateBotAvatar } from './avatars.js';

const nav = document.getElementById('settingsNav');
const main = document.getElementById('settingsMain');
let state = null;
// the wizard step that edits what a page shows
const SETUP_STEP = { repositories: 'project', machines: 'machines', operators: 'operators', agents: 'operators', general: 'tools' };

async function load() {
  if (!document.querySelector('#settingsMain .browser-settings')) main.replaceChildren(browserSettings());
  try {
    state = await api('/api/settings');
    [state.saved, state.schedules] = await Promise.all([api('/api/saved-plans'), api('/api/schedules')]);
  } catch (err) {
    main.append(el(`<div class="notice notice-error">${esc(err.status === 401
      ? 'The server needs the access token: enter it under This browser.' : err.message)}</div>`));
    return false;
  }
  return true;
}

function route() {
  const [page, name] = decodeURIComponent(window.location.hash.replace(/^#/, '')).split('/');
  return { page: page || 'operators', name: name || null };
}

function renderNav(current) {
  nav.innerHTML = '<a href="/setup"><strong>Setup Wizard</strong></a>' + state.pages.map(p =>
    `<a href="#${esc(p.id)}" ${p.id === current ? 'aria-current="page"' : ''}>${esc(p.title)}</a>`).join('');
}

// This browser's own settings: the access token the pages send, and the theme.
function browserSettings() {
  const box = el(`<div class="section"><h2>This browser</h2><div class="browser-settings">
    <div class="field"><label for="tokenInput">Access token</label>
      <input type="password" id="tokenInput" aria-label="API bearer token" autocomplete="off" placeholder="Needed when the server sets one"></div>
    <button class="btn btn-primary" type="button" data-save-token>Save token</button>
    <button class="btn" type="button" id="btnTheme">Dark</button></div>
    <div class="help">The token is kept in this browser only. The server's token lives in ~/.config/tessallite-bot/.env.</div></div>`);
  const input = box.querySelector('#tokenInput');
  input.value = getToken();
  const saveToken = () => { setToken(input.value); load().then(ok => ok && show()); };
  box.querySelector('[data-save-token]').addEventListener('click', saveToken);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') saveToken(); });
  initTheme(box.querySelector('#btnTheme'));
  return box;
}

// ---------------------------------------------------------------- fields
function optionsFor(spec) {
  if (spec.options) return spec.options;
  return state.options[spec.options_from] || [];
}

function control(spec, value, values) {
  const name = `f-${spec.key}`;
  const v = value === undefined || value === null ? '' : value;
  switch (spec.type) {
    case 'bool':
      return `<label class="check"><input type="checkbox" name="${name}" ${v === true ? 'checked' : ''}> ${esc(spec.label)}</label>`;
    case 'int':
    case 'float':
      return `<input type="number" name="${name}" step="${spec.type === 'int' ? '1' : 'any'}" value="${esc(v)}">`;
    case 'textarea':
      return `<textarea class="input" name="${name}" rows="8">${esc(v)}</textarea>`;
    case 'list':
      return `<textarea class="input" name="${name}" rows="3">${esc(Array.isArray(v) ? v.join('\n') : v)}</textarea>`;
    case 'map':
      return `<textarea class="input mono" name="${name}" rows="3">${esc(typeof v === 'object' ? Object.entries(v).map(([k, x]) => `${k} = ${x}`).join('\n') : v)}</textarea>`;
    case 'json':
      return `<textarea class="input mono" name="${name}" rows="3">${esc(typeof v === 'object' && v !== '' ? JSON.stringify(v) : v)}</textarea>`;
    case 'secret':
      return `<input type="password" name="${name}" autocomplete="off" placeholder="${values[`${spec.key}__set`] ? 'A value is set; leave empty to keep it' : 'Not set'}">`;
    case 'select': {
      const opts = optionsFor(spec);
      const all = v && !opts.includes(v) ? [v, ...opts] : opts;
      return `<select name="${name}"><option value=""></option>${all.map(o => `<option ${o === v ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
    }
    default:
      return `<input type="text" name="${name}" value="${esc(v)}">`;
  }
}

function formHtml(section, values) {
  return section.fields.map(spec => `<div class="field">
    ${spec.type === 'bool' ? '' : `<label>${esc(spec.label)}</label>`}${control(spec, values[spec.key], values)}
    ${spec.help ? `<div class="help">${esc(spec.help)}</div>` : ''}</div>`).join('');
}

function collect(form, section) {
  const out = {};
  for (const spec of section.fields) {
    const node = form.querySelector(`[name="f-${spec.key}"]`);
    if (!node) continue;
    out[spec.key] = spec.type === 'bool' ? node.checked : node.value;
  }
  return out;
}

function notice(box, ok, message) {
  box.className = `notice ${ok ? 'notice-ok' : 'notice-error'}`;
  box.hidden = false;
  box.textContent = message;
}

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


// Bots own visual identities. Uploads use the authenticated API, never public assets.
function decorateBotEntry(entry, id, values) {
  entry.classList.add('bot-profile');
  const head=entry.querySelector('.entry-head');
  const title=head && head.firstElementChild;
  if (title) {
    title.classList.add('bot-profile-head');
    const picture=document.createElement('span');
    picture.innerHTML=botAvatarMarkup(id, values.avatar, values.display_name || id);
    title.insertBefore(picture.firstElementChild,title.firstChild);
    const name=title.querySelector('.entry-name');
    if (name) name.textContent=values.display_name || id;
  }
  avatarControls(head.querySelector('.actions'), entry, id);
}

// Upload and remove a PNG or JPG picture through the authenticated API (Bots and the Chief of Staff).
function avatarControls(actions, scope, id) {
  const label=document.createElement('label');
  label.className='bot-avatar-upload';
  label.textContent='Upload picture';
  label.title='Upload a PNG or JPG picture (2 MB maximum)';
  const input=document.createElement('input');
  input.type='file'; input.accept='image/png,image/jpeg'; input.setAttribute('aria-label','Upload a picture for '+id);
  label.appendChild(input);
  actions.prepend(label);
  const remove=document.createElement('button');
  remove.type='button'; remove.className='btn'; remove.textContent='Remove picture';
  actions.insertBefore(remove,label.nextSibling);
  const msg=scope.querySelector('[data-msg]');
  const refresh=()=>{
    invalidateBotAvatar(id);
    scope.querySelector('.bot-avatar-image')?.remove();
    hydrateBotAvatars(scope);
  };
  input.addEventListener('change', async()=>{
    const file=input.files && input.files[0];
    if(!file)return;
    if(!['image/png','image/jpeg'].includes(file.type)||file.size>2*1024*1024){notice(msg,false,'Choose a PNG or JPG file no larger than 2 MB.');input.value='';return;}
    label.style.opacity='.6';
    try{
      const response=await fetch('/api/bots/'+encodeURIComponent(id)+'/avatar',{
        method:'PUT',headers:headers({'Content-Type':file.type}),body:file
      });
      if(!response.ok){const payload=await response.json().catch(()=>({}));throw Error(payload.detail||'Upload failed');}
      refresh(); notice(msg,true,'Picture updated.');
    }catch(err){notice(msg,false,err.message);}
    finally{label.style.opacity='';input.value='';}
  });
  remove.addEventListener('click',async()=>{
    try {
      const response=await fetch('/api/bots/'+encodeURIComponent(id)+'/avatar',{method:'DELETE',headers:headers()});
      if(!response.ok)throw Error('Could not remove avatar');
      refresh();notice(msg,true,'Picture removed. Fallback symbol restored.');
    }catch(err){notice(msg,false,err.message);}
  });
}

function renderCollection(section, container, openName) {
  const entries = state.values[section.table] || {};
  const node = el(`<div class="section"><div class="entry-head"><h2>${esc(section.title)}</h2>
    <button class="btn" data-add>Add</button></div>${section.help ? `<p class="page-intro">${esc(section.help)}</p>` : ''}
    <div data-new></div><div data-list></div></div>`);
  const list = node.querySelector('[data-list]');
  if (!Object.keys(entries).length) list.innerHTML = '<div class="card-sub">None configured.</div>';
  for (const [name, values] of Object.entries(entries)) {
    const entry = el(`<div class="entry" id="entry-${esc(section.table)}-${esc(name)}"><div class="entry-head">
      <div><span class="entry-name">${esc(name)}</span><div class="entry-facts">${esc(facts(section, values))}</div></div>
      <div class="actions">${extras(section.table, name)}<button class="btn" data-edit>Edit</button><button class="btn btn-danger" data-delete>Delete</button></div>
      </div><div data-form></div><div class="notice" data-msg hidden></div></div>`);
    if (section.table === 'operators') decorateBotEntry(entry, name, values);
    const formBox = entry.querySelector('[data-form]');
    const msg = entry.querySelector('[data-msg]');
    const openForm = () => {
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
    entry.querySelector('[data-delete]').addEventListener('click', (e) => {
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
    if (section.table === 'operators') hydrateBotAvatars(entry);
    if (openName === name) { openForm(); entry.scrollIntoView(); }
  }
  node.querySelector('[data-add]').addEventListener('click', () => {
    const box = node.querySelector('[data-new]');
    if (box.innerHTML) { box.innerHTML = ''; return; }
    if (section.helper) {
      renderHelper(box, { onSaved: () => { load().then(show); }, onCancel: () => { box.innerHTML = ''; } });
      return;
    }
    box.innerHTML = `<div class="entry"><form><div class="field"><label>${section.table === 'operators' ? 'Bot ID' : 'Name'}</label><input type="text" name="entry-name"></div>
      ${section.table === 'operators' ? '<p class="help">Save the Bot, then upload its picture (PNG or JPG) on its profile card.</p>' : ''}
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
  if (section.table === 'chief') {
    // the Chief of Staff's picture: the same controls as a Bot's
    const head = el(`<div class="entry-head bot-profile-head"><span>${botAvatarMarkup('chief', values.avatar, values.display_name || 'Chief of Staff')}</span><div class="actions"></div></div>`);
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

async function show() {
  if (!state) return;
  const { page: pageId, name } = route();
  const page = state.pages.find(p => p.id === pageId) || state.pages[0];
  renderNav(page.id);
  const browser = main.querySelector('.browser-settings') ? main.querySelector('.browser-settings').closest('.section') : browserSettings();
  main.innerHTML = `<div class="entry-head"><h1 style="font-size:22px;margin:0 0 6px">${esc(page.title)}</h1>
    <a class="btn btn-primary" href="/setup${SETUP_STEP[page.id] ? '#' + SETUP_STEP[page.id] : ''}">Run the Setup Wizard</a></div>
    <p class="page-intro">${esc(page.intro)}</p>
    <p class="card-sub mono">${esc(state.source)}</p>`;
  main.prepend(browser);
  pageActions(page, main);
  if (page.raw) { await renderAdvanced(main); return; }
  for (const section of page.sections || []) {
    if (section.kind === 'collection') renderCollection(section, main, name);
    else renderSingle(section, main);
  }
}

initTheme(null);
window.addEventListener('hashchange', show);
load().then(ok => ok && show());
