// tessallite-bot — form fields for configuration tables, shared by the configuration pages
// and the workspace's Bot and Chief of Staff editor.  The field list of every table comes
// from data/settings_pages.toml through /api/settings; the server validates every save.

import { esc, headers } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars, invalidatePicture, pictureUrl } from './avatars.js';

function optionsFor(spec, options) {
  if (spec.options) return spec.options;
  return options[spec.options_from] || [];
}

function control(spec, value, values, options) {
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
    case 'checks': {   // several of a fixed list, for example a Bot's roles
      const chosen = Array.isArray(v) ? v : [];
      return `<div class="check-list">${optionsFor(spec, options).map(o => `<label class="check"><input type="checkbox"
        name="${name}" value="${esc(o)}" ${chosen.includes(o) ? 'checked' : ''}> ${esc(o.replace(/_/g, ' '))}</label>`).join('')}</div>`;
    }
    case 'harness_models': {   // a model and an effort for each harness, side by side
      const chosen = v && typeof v === 'object' ? v : {};
      return `<div class="harness-models">${optionsFor(spec, options).map(h => `<div class="harness-model-row" data-harness="${esc(h)}">
        <span class="harness-name">${esc(h)}</span>
        <input type="text" name="${name}--model" data-for="${esc(h)}" placeholder="its default model" value="${esc((chosen[h] || {}).model || '')}" aria-label="${esc(h)} model">
        <input type="text" name="${name}--effort" data-for="${esc(h)}" placeholder="its default effort" value="${esc((chosen[h] || {}).effort || '')}" aria-label="${esc(h)} effort">
        </div>`).join('')}</div>`;
    }
    case 'select': {
      const opts = optionsFor(spec, options);
      const all = v && !opts.includes(v) ? [v, ...opts] : opts;
      return `<select name="${name}"><option value=""></option>${all.map(o => `<option ${o === v ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
    }
    default:
      return `<input type="text" name="${name}" value="${esc(v)}">`;
  }
}

export function formHtml(section, values, options) {
  return section.fields.map(spec => `<div class="field">
    ${spec.type === 'bool' ? '' : `<label>${esc(spec.label)}</label>`}${control(spec, values[spec.key], values, options)}
    ${spec.help ? `<div class="help">${esc(spec.help)}</div>` : ''}</div>`).join('');
}

export function collect(form, section) {
  const out = {};
  for (const spec of section.fields) {
    if (spec.type === 'harness_models') {
      const picked = {};
      for (const input of form.querySelectorAll(`[name="f-${spec.key}--model"], [name="f-${spec.key}--effort"]`)) {
        const kind = input.name.endsWith('--model') ? 'model' : 'effort';
        (picked[input.dataset.for] ||= {})[kind] = input.value.trim();
      }
      out[spec.key] = picked;
      continue;
    }
    if (spec.type === 'checks') {
      out[spec.key] = [...form.querySelectorAll(`[name="f-${spec.key}"]:checked`)].map(n => n.value);
      continue;
    }
    const node = form.querySelector(`[name="f-${spec.key}"]`);
    if (!node) continue;
    out[spec.key] = spec.type === 'bool' ? node.checked : node.value;
  }
  return out;
}

export function notice(box, ok, message) {
  box.className = `notice ${ok ? 'notice-ok' : 'notice-error'}`;
  box.hidden = false;
  box.textContent = message;
}

export function avatarControls(actions, scope, id, kind = 'bots') {
  const label=document.createElement('button');
  label.type='button';
  label.className='bot-avatar-upload';
  label.textContent='Upload picture';
  label.title='PNG or JPG up to 2 MB and 2048 pixels per side';
  const input=document.createElement('input');
  input.type='file'; input.accept='image/png,image/jpeg'; input.setAttribute('aria-label','Upload a picture for '+id);
  input.hidden=true;
  input.disabled=false;
  actions.append(input);
  label.onclick=()=>input.click();
  actions.prepend(label);
  const remove=document.createElement('button');
  remove.type='button'; remove.className='btn'; remove.textContent='Remove picture';
  actions.insertBefore(remove,label.nextSibling);
  const msg=scope.querySelector('[data-msg]');
  remove.hidden=true;
  const showRemove=()=>pictureUrl(kind,id).then(url=>{remove.hidden=!url;});
  showRemove();
  const refresh=()=>{
    invalidatePicture(kind, id);
    for(const node of document.querySelectorAll('[data-bot-avatar-id]')){
      if(node.dataset.botAvatarId===id && node.dataset.pictureKind===kind) node.querySelector('.bot-avatar-image')?.remove();
    }
    hydrateBotAvatars(document);
    showRemove();
  };
  input.addEventListener('change', async()=>{
    const file=input.files && input.files[0];
    if(!file)return;
    if(!['image/png','image/jpeg'].includes(file.type)||file.size>2*1024*1024){notice(msg,false,'Choose a PNG or JPG file no larger than 2 MB.');input.value='';return;}
    label.style.opacity='.6';
    try{
      const response=await fetch('/api/'+kind+'/'+encodeURIComponent(id)+'/avatar',{
        method:'PUT',headers:headers({'Content-Type':file.type}),body:file
      });
      if(!response.ok){const payload=await response.json().catch(()=>({}));throw Error(payload.detail||'Upload failed');}
      refresh(); notice(msg,true,'Picture updated.');
    }catch(err){notice(msg,false,err.message);}
    finally{label.style.opacity='';input.value='';}
  });
  remove.addEventListener('click',async()=>{
    try {
      const response=await fetch('/api/'+kind+'/'+encodeURIComponent(id)+'/avatar',{method:'DELETE',headers:headers()});
      if(!response.ok)throw Error('Could not remove avatar');
      refresh();notice(msg,true,'Picture removed. Fallback symbol restored.');
    }catch(err){notice(msg,false,err.message);}
  });
}

export function pictureEditor(kind,id,title){
  const dialog=document.createElement('dialog');
  dialog.className='bot-editor picture-editor';
  dialog.setAttribute('aria-label','Edit avatar for '+title);
  dialog.innerHTML=`<div class="bot-editor-head">${botAvatarMarkup(id,null,title,kind)}<h2>${esc(title)}</h2>
    <button type="button" class="btn" data-close>Close</button></div>
    <p>PNG or JPG up to 2 MB and 2048 pixels per side. Changes save immediately.</p>
    <div class="actions" data-picture></div><div data-msg hidden></div>`;
  document.body.append(dialog);
  dialog.onclose=()=>dialog.remove();
  dialog.querySelector('[data-close]').onclick=()=>dialog.close();
  avatarControls(dialog.querySelector('[data-picture]'),dialog,id,kind);
  hydrateBotAvatars(dialog);
  dialog.showModal();
}
