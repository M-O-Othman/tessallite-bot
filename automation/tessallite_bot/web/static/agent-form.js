import {esc} from './common.js';
import {avatar,botAvatarMarkup} from './avatars.js';
import {formHtml} from './settings-form.js';

export function agentForm(section,settings,values,id,localOnly){
  const name=values.display_name||id||'New agent';
  const labels={allowed_harnesses:'Allowed tools',preferred_harness:'Preferred tool',harness_models:'Model and effort overrides',instructions:'Instructions',personality:'Communication style'};
  const fields=(...keys)=>formHtml({fields:keys.map(key=>{
    const spec=section.fields.find(f=>f.key===key);
    return {...spec,label:labels[key]||spec.label,help:''};
  })},values,settings.options);
  return `<header class="agent-head">
    <span data-portrait>${id?botAvatarMarkup(id,values.avatar,name):avatar(values.avatar,name)}</span>
    <div><small>${id?'Edit agent':'Add agent'}</small><h2>${esc(name)}</h2></div>
    <button class="icon-button" type="button" data-cancel aria-label="Close editor">×</button>
  </header>
  <div class="agent-sections" role="group" aria-label="Agent settings">
    <button type="button" data-section="profile" aria-pressed="true">Profile</button>
    <button type="button" data-section="tools" aria-pressed="false">Tools &amp; models</button>
    <button type="button" data-section="instructions" aria-pressed="false">Instructions</button>
  </div>
  <div class="agent-fields">
    <section data-panel="profile">
      ${!id?'<div class="field"><label for="newAgentId">Agent ID</label><input id="newAgentId" type="text" required name="entry-name" pattern="[A-Za-z0-9][A-Za-z0-9_\\x2D]{0,63}" placeholder="Letters, numbers, hyphens or underscores"></div>':''}
      <div class="agent-pair">${fields('display_name','machine')}</div>
      ${fields('roles')}
      <fieldset class="avatar-choice"><legend>Avatar</legend>
        ${settings.options.avatars.map(symbol=>`<label title="${esc(symbol)}"><input type="radio" name="symbol" aria-label="${esc(symbol)}" value="${esc(symbol)}" ${symbol===values.avatar?'checked':''}>${avatar(symbol,name)}</label>`).join('')}
        <input type="hidden" name="f-avatar" value="${esc(values.avatar)}">
      </fieldset>
      ${id?'<div class="actions" data-picture></div><p class="picture-note">Picture changes save immediately. The symbol is used when no picture is uploaded.</p>':'<p class="picture-note">Create the agent to upload a picture.</p>'}
      ${fields('description')}
      ${id?`<details><summary>Earlier names</summary>${fields('previous_names')}</details>`:''}
    </section>
    <section data-panel="tools" hidden>
      <p data-installed></p>
      ${fields('allowed_harnesses','preferred_harness','harness_models')}
    </section>
    <section data-panel="instructions" hidden>
      ${fields('instructions','personality')}
    </section>
  </div>
  <div class="notice" data-msg hidden></div>
  <footer class="agent-actions">
    ${!localOnly&&id?'<button class="btn btn-danger" type="button" data-delete>Delete agent</button>':''}
    ${localOnly?'<small>Local database</small>':''}
    <button class="btn" type="button" data-cancel>Cancel</button>
    <button class="btn btn-primary" type="submit" data-save>${id?'Save changes':'Create agent'}</button>
  </footer>`;
}

export function wireAgent(form,settings,id){
  const field=name=>form.elements.namedItem('f-'+name);
  const select=field('machine'),preferred=field('preferred_harness');
  const panels=form.querySelectorAll('[data-panel]');
  const sections=form.querySelectorAll('[data-section]');
  function show(name){
    for(const panel of panels) panel.hidden=panel.dataset.panel!==name;
    for(const button of sections) button.setAttribute('aria-pressed',String(button.dataset.section===name));
    form.querySelector('.agent-fields').scrollTop=0;
  }
  for(const button of sections) button.onclick=()=>show(button.dataset.section);
  form.addEventListener('invalid',event=>show(event.target.closest('[data-panel]').dataset.panel),true);
  for(const label of form.querySelectorAll('.field > label:not(.check)')){
    const input=label.parentElement.querySelector('input[type=text],select,textarea');
    if(input && !input.closest('.harness-model-row')) {
      input.id='edit-'+input.name;
      label.htmlFor=input.id;
    }
  }
  select.required=true;
  select.options[0].textContent='Choose a machine';
  preferred.options[0].textContent='Automatic';
  field('display_name').oninput=event=>{
    form.querySelector('h2').textContent=event.target.value.trim()||'Agent';
  };
  for(const option of form.querySelectorAll('[name=symbol]')) option.onchange=()=>{
    field('avatar').value=option.value;
    const portrait=form.querySelector('[data-portrait]');
    (portrait.querySelector('.bot-avatar')||portrait).querySelector('.avatar').outerHTML=avatar(option.value,'');
  };
  const ticks=[...form.querySelectorAll('[name=f-allowed_harnesses]')];
  const rows=[...form.querySelectorAll('.harness-model-row')];
  const models=form.querySelector('.harness-models');
  models.insertAdjacentHTML('afterbegin','<div class="model-labels"><span>Tool</span><span>Model</span><span>Effort</span></div>');
  for(const input of models.querySelectorAll('input')) input.placeholder='Default';
  let choice=preferred.value;
  preferred.onchange=()=>{choice=preferred.value;};
  function update(){
    const machine=settings.values.machines?.[select.value];
    const installed=new Set(machine?.agents||[]);
    const enabled=new Set(ticks.filter(t=>t.checked&&installed.has(t.value)).map(t=>t.value));
    const usable=enabled.size?enabled:installed;
    for(const tick of ticks) tick.closest('label').hidden=!installed.has(tick.value);
    for(const option of preferred.options) option.hidden=!!option.value&&!usable.has(option.value);
    preferred.value=usable.has(choice)?choice:'';
    for(const row of rows) row.hidden=!usable.has(row.dataset.harness);
    for(const group of form.querySelectorAll('[data-panel=tools] .field')) group.hidden=!installed.size;
    form.querySelector('[data-installed]').textContent=!machine?'Choose a machine in Profile first.':
      !installed.size?'No tools installed on '+select.value+'.':
      'Tools on '+select.value+'. Leave all unchecked to allow every installed tool.';
  }
  // The configuration loader reserves a matching machine ID for its namesake agent.
  const idInput=form.elements.namedItem('entry-name');
  const note=document.createElement('div');
  note.className='help';
  note.id='machineRule';
  select.after(note);
  select.setAttribute('aria-describedby',note.id);
  function matchMachine(){
    const key=id||idInput?.value.trim();
    const fixed=!!key && Object.hasOwn(settings.values.machines,key);
    if(fixed) select.value=key;
    select.disabled=fixed;
    note.hidden=!fixed;
    note.textContent=fixed?'Fixed because the agent ID matches this machine.':'';
    update();
  }
  idInput?.addEventListener('change',matchMachine);
  select.onchange=update;
  ticks.forEach(t=>t.onchange=update);
  matchMachine();
  return fields=>{
    fields.allowed_harnesses=ticks.filter(t=>t.checked&&!t.closest('label').hidden).map(t=>t.value);

    const excluded=rows.filter(row=>row.hidden).map(row=>row.dataset.harness);
    const lost=excluded.filter(h=>Object.values(fields.harness_models[h]||{}).some(Boolean));
    if(lost.length && !confirm('Remove model settings for unavailable tools ('+lost.join(', ')+')?')) {
      show('tools');
      return false;
    }
    for(const h of excluded) delete fields.harness_models[h];
    return true;
  };
}
