import {pictureEditor} from './settings-form.js';
import {botAvatarMarkup,hydrateBotAvatars} from './avatars.js';
// The tool library on the Automation page: tools are created once and used by any routine.
import { api, esc } from './common.js';

const get = id => document.getElementById(id);
const html = text => { const t = document.createElement('template'); t.innerHTML = text.trim(); return t.content.firstElementChild; };
let tools = [];
let examples = {};
let editingTool = null;
let changed = () => {};
let notice = () => {};

export function renderToolList(list) {
  tools = list || [];
  const host = get('toolCatalogList'); host.replaceChildren();
  get('toolCatalogPanel').querySelector('summary .tool-muted').textContent =
    tools.length + ' registered · create once, reuse anywhere';
  if (!tools.length) { host.textContent = 'No tools registered yet. Start with GPT review or ZIP.'; return; }
  for (const tool of tools) {
    const row = html('<div class="tool-library-row">' +
      '<div><strong>' + botAvatarMarkup(tool.id,null,tool.label,'tools') + esc(tool.label) + '</strong><p>' + esc(tool.description) + '</p>' +
      '<small>' + esc(Object.keys(tool.parameters || {}).join(' · ') || 'No inputs') + '</small></div>' +
      '<div class="tool-library-row-actions"><span>' + esc(tool.enabled ? (tool.adapter_connected ? 'Adapter installed' : 'Needs adapter') : 'Disabled') + '</span>' +
      '<button type="button" class="btn">Edit</button><button type="button" class="btn" data-avatar>Avatar</button></div></div>');
    row.querySelector('button').addEventListener('click', () => showTool(tool));
    row.querySelector('[data-avatar]').onclick=()=>pictureEditor('tools',tool.id,tool.label);
    host.appendChild(row);
    hydrateBotAvatars(row);
  }
}

function showTool(tool = null) {
  editingTool = tool?.id || null;
  const form = get('toolEditor');
  form.hidden = false;
  get('toolCatalogPanel').open = true;
  get('toolEditorTitle').textContent = tool ? 'Edit ' + tool.label : 'New Tool';
  get('toolId').value = tool?.id || '';
  get('toolId').readOnly = Boolean(tool);
  get('toolLabel').value = tool?.label || '';
  get('toolDescription').value = tool?.description || '';
  get('toolAdapter').value = tool?.adapter || 'manual';
  get('toolProjects').value = (tool?.projects || []).join(', ');
  get('toolParameters').value = JSON.stringify(tool?.parameters || {}, null, 2);
  get('toolEnabled').checked = Boolean(tool?.enabled);
  get('toolDelete').hidden = !tool;
  get('toolId').focus();
}
function hideTool() {
  get('toolEditor').hidden = true; editingTool = null;
  delete get('toolDelete').dataset.armed; get('toolDelete').textContent = 'Delete';
}

function example(name) {
  const prototype = examples[name];
  if (!prototype) { notice('Tool example unavailable. Try refreshing.', true); return; }
  showTool({ id: name, ...prototype });
  // An example cannot accidentally enable an executor on first save.
  editingTool = null; get('toolId').readOnly = false; get('toolEnabled').checked = false;
}

export async function initToolLibrary(options) {
  changed = options.onChange; notice = options.notice;
  get('toolCancel').addEventListener('click', hideTool);
  get('toolNew').addEventListener('click', () => showTool());
  get('toolExampleGpt').addEventListener('click', () => example('gpt_review'));
  get('toolExampleZip').addEventListener('click', () => example('zip'));
  get('toolEditor').addEventListener('submit', async event => {
    event.preventDefault();
    try {
      const id = get('toolId').value.trim();
      const parameters = JSON.parse(get('toolParameters').value.trim() || '{}');
      if (!parameters || typeof parameters !== 'object' || Array.isArray(parameters))
        throw Error('Input schema must be a JSON object.');
      const payload = { label: get('toolLabel').value.trim(), description: get('toolDescription').value.trim(),
        adapter: get('toolAdapter').value.trim(), enabled: get('toolEnabled').checked,
        projects: get('toolProjects').value.split(',').map(v => v.trim()).filter(Boolean), parameters };
      await api('/api/tools/' + encodeURIComponent(id), { method: 'PUT', body: payload });
      notice('Tool saved. Routines can use it now; no work has started.');
      hideTool();
      await changed();
    } catch (err) { notice(err.message, true); }
  });
  get('toolDelete').addEventListener('click', async () => {
    const button = get('toolDelete');
    if (!editingTool) return;
    if (!button.dataset.armed) {   // a second click confirms
      button.dataset.armed = '1'; button.textContent = 'Confirm delete';
      setTimeout(() => { delete button.dataset.armed; button.textContent = 'Delete'; }, 4000);
      return;
    }
    try {
      await api('/api/tools/' + encodeURIComponent(editingTool), { method: 'DELETE' });
      notice('Tool deleted.'); hideTool(); await changed();
    } catch (err) { notice(err.message, true); }
  });
  try { examples = (await api('/api/tools')).examples || {}; } catch (err) { /* optional examples */ }
}
