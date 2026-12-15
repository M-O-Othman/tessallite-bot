// tessallite-bot — the editor dialog for a Bot or the Chief of Staff, opened from the Setup team
// panel.  Fields come from data/settings_pages.toml (tables "operators", and "chief" with
// "planner" for the Chief of Staff: the same fields as its Setup page) through /api/settings;
// every save is validated by the server, which keeps a backup.
// The Chief of Staff has no delete: there is always exactly one.  Its role, machine (the one
// this service is deployed on) and always-on state are fixed, so the dialog states them read-only.

import { api, esc } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { avatarControls, collect, formHtml, notice } from './settings-form.js';

function sectionFor(settings, table) {
  for (const page of settings.pages) for (const s of page.sections || []) if (s.table === table) return s;
  throw new Error(`the configuration pages define no table ${table}`);
}

// A Bot works on one machine: only that machine's harnesses are offered (ticks, preferred,
// model rows), and a harness's model row is dimmed while the harness is not ticked.
function fitHarnesses(form, settings) {
  const machineSelect = form.querySelector('[name="f-machine"]');
  const update = () => {
    const machine = (settings.values.machines || {})[machineSelect?.value] || {};
    const installed = new Set(machine.agents || []);
    const ticks = [...form.querySelectorAll('[name="f-allowed_harnesses"]')];
    for (const box of ticks) box.closest('label').hidden = installed.size > 0 && !installed.has(box.value);
    const ticked = new Set(ticks.filter(b => b.checked && !b.closest('label').hidden).map(b => b.value));
    for (const row of form.querySelectorAll('.harness-model-row')) {
      const h = row.dataset.harness;
      row.hidden = installed.size > 0 && !installed.has(h);
      row.classList.toggle('is-off', ticked.size > 0 && !ticked.has(h));
    }
    for (const option of form.querySelectorAll('[name="f-preferred_harness"] option')) {
      option.hidden = Boolean(option.value) && installed.size > 0 && !installed.has(option.value);
    }
  };
  machineSelect?.addEventListener('change', update);
  form.querySelectorAll('[name="f-allowed_harnesses"]').forEach(b => b.addEventListener('change', update));
  update();
}

// openEditor({chief: true}) | openEditor({id}) | openEditor({}) for a new Bot
export async function openEditor({ id = null, chief = false, onSaved = () => {}, settings, localOnly } = {}) {
  settings ??= await api('/api/settings');
  const table = chief ? 'chief' : 'operators';
  const section = sectionFor(settings, table);
  const planning = chief ? sectionFor(settings, 'planner') : null;   // its harness and planning
  const values = chief ? (settings.values.chief || {}) : (id ? (settings.values.operators || {})[id] || {} : {});
  const title = chief ? 'Chief of Staff' : (id ? values.display_name || id : 'New Bot');
  const pictureId = chief ? 'chief' : id;
  const fixed = chief ? await api('/api/chief') : null;

  const dialog = document.createElement('dialog');
  dialog.className = 'bot-editor';
  dialog.setAttribute('aria-label', 'Edit ' + title);
  dialog.innerHTML = `<form method="dialog" class="bot-editor-form">
    <div class="bot-editor-head">
      ${pictureId ? `<span>${botAvatarMarkup(pictureId, values.avatar, title)}</span>` : ''}
      <h2>${esc(title)}</h2><div class="actions" data-picture></div></div>
    ${localOnly?'<p class="page-intro">Changes save to the local database. VM1 stays unchanged.</p>':''}
    ${!chief && !id ? `<div class="field"><label>Bot ID</label><input type="text" name="entry-name" required
      pattern="[A-Za-z0-9][A-Za-z0-9_\\x2D]{0,63}"><div class="help">Letters, digits, - and _. ${localOnly?'':'Upload its picture after the first save.'}</div></div>` : ''}
    ${fixed ? `<div class="help">Role: ${esc(fixed.role)}. Always on, on ${esc(fixed.machine)}, the machine
      this service is deployed on. These cannot be changed.</div>` : ''}
    ${formHtml(section, values, settings.options)}
    ${planning ? `<h3 class="bot-editor-sub">${esc(planning.title)}</h3>${planning.help ? `<div class="help">${esc(planning.help)}</div>` : ''}
      ${formHtml(planning, settings.values.planner || {}, settings.options)}` : ''}
    <div class="notice" data-msg hidden></div>
    <div class="actions bot-editor-actions">
      <button class="btn btn-primary" type="submit" data-save>${id||chief?'Save changes':'Create agent'}</button>
      <button class="btn" type="button" data-cancel>Cancel</button>
      ${!localOnly && !chief && id ? '<button class="btn btn-danger" type="button" data-delete>Delete Bot</button>' : ''}
    </div></form>`;
  document.body.appendChild(dialog);
  const form = dialog.querySelector('form');
  const msg = dialog.querySelector('[data-msg]');
  if (pictureId) {
    if(!localOnly) avatarControls(dialog.querySelector('[data-picture]'), dialog, pictureId);
    hydrateBotAvatars(dialog);
  }
  if (!chief) fitHarnesses(form, settings);
  const close = () => { dialog.close(); dialog.remove(); };
  dialog.addEventListener('cancel', () => dialog.remove());
  dialog.querySelector('[data-cancel]').addEventListener('click', close);

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = chief ? null : (id || form.querySelector('[name="entry-name"]').value.trim());
    const url = chief ? '/api/settings/chief' : '/api/settings/operators/' + encodeURIComponent(name);
    try {
      if(!chief && !id && Object.hasOwn(settings.values.operators||{},name)) throw Error('That agent ID already exists.');
      // the harness first: the Chief's models are offered for the harnesses it uses
      if (planning) await api('/api/settings/planner', { method: 'PUT', body: { values: collect(form, planning) } });
      const fields=collect(form,section);
      await api(url, { method: 'PUT', body: localOnly?{values:fields,create:!id}:{values:fields} });
      close();
      onSaved();
    } catch (err) { notice(msg, false, err.message); msg.scrollIntoView({block:'nearest'}); }
  });

  const remove = dialog.querySelector('[data-delete]');
  if (remove) remove.addEventListener('click', () => {
    const bar = remove.parentElement;
    bar.innerHTML = `<span class="card-sub">Delete ${esc(title)}? Its waiting work moves to a similar Bot; work it has started finishes first. Its picture is deleted too.</span>
      <button class="btn btn-danger" type="button" data-yes>Delete</button><button class="btn" type="button" data-no>Keep</button>`;
    bar.querySelector('[data-no]').addEventListener('click', close);
    bar.querySelector('[data-yes]').addEventListener('click', async () => {
      try {
        await api('/api/settings/operators/' + encodeURIComponent(id), { method: 'DELETE' });
        close();
        onSaved();
      } catch (err) { notice(msg, false, err.message); msg.scrollIntoView({block:'nearest'}); }
    });
  });
  dialog.showModal();
}
