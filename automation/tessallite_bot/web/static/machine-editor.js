import {botAvatarMarkup,hydrateBotAvatars} from './avatars.js';
import {api,esc} from './common.js';
import {avatarControls,collect,formHtml,notice} from './settings-form.js';

export function openMachine({settings,id,onSaved,localOnly}) {
  const section=settings.pages.find(p=>p.id==='machines').sections.find(s=>s.table==='machines');
  const step=settings.pages.find(p=>p.custom==='wizard').steps.find(s=>s.id==='machines');
  const values=id?settings.values.machines[id]:step.new;
  const primary=new Set([...step.primary,'ssh','ssh_user']);
  const inputs={...section,fields:section.fields.map(f=>f.key==='agents'?
    {...f,type:'checks',label:'Installed harnesses',options:[...new Set([...settings.options.agents,...(values.agents||[])])],help:''}:f)};
  const fields=basic=>formHtml({...inputs,fields:inputs.fields.filter(f=>primary.has(f.key)===basic)},values,settings.options);
  const dialog=document.createElement('dialog');
  dialog.className='bot-editor';
  dialog.setAttribute('aria-labelledby','machineEditorTitle');
  dialog.innerHTML=`<form class="bot-editor-form">
    <div class="bot-editor-head">${id?botAvatarMarkup(id,null,id,'machines'):''}<h2 id="machineEditorTitle">${id?'Edit machine · '+esc(id):'Add machine'}</h2><div class="actions" data-picture></div></div>
    <small>${id?'Picture changes save immediately.':'Create the machine to upload a picture.'}</small>
    ${localOnly?'<p class="page-intro">Changes save to the local database. No machine will be contacted.</p>':''}
    ${id?'':'<div class="field"><label for="machineId">Machine name</label><input id="machineId" name="entry-name" type="text" required pattern="[A-Za-z0-9][A-Za-z0-9_\\x2D]{0,63}"></div>'}
    ${fields(true)}
    <details><summary>Advanced settings</summary>${fields(false)}</details>
    <div class="notice" data-msg hidden></div>
    <div class="actions bot-editor-actions">
      <button class="btn btn-primary" type="submit">${id?'Save changes':'Create machine'}</button>
      <button class="btn" type="button" data-cancel>Cancel</button>
    </div></form>`;
  document.body.append(dialog);
  if(id){
    avatarControls(dialog.querySelector('[data-picture]'),dialog,id,'machines');
    hydrateBotAvatars(dialog);
  }
  const form=dialog.querySelector('form');
  const local=form.elements['f-local'];
  function connectionFields(){
    for(const key of ['ssh','ssh_user','ssh_options']){
      form.elements['f-'+key].closest('.field').hidden=local.checked;
    }
  }
  local.onchange=connectionFields;
  connectionFields();
  const submit=form.querySelector('[type=submit]');
  const msg=form.querySelector('[data-msg]');
  dialog.onclose=()=>dialog.remove();
  form.querySelector('[data-cancel]').onclick=()=>dialog.close();
  form.onsubmit=async event=>{
    event.preventDefault();
    const name=id||form.elements['entry-name'].value.trim();
    submit.disabled=true;
    try {
      if(!id && Object.hasOwn(settings.values.machines,name)) throw Error('That machine already exists. Choose another name.');
      const values=collect(form,inputs);
      await api('/api/settings/machines/'+encodeURIComponent(name),{method:'PUT',body:localOnly?{values,create:!id}:{values}});
      dialog.close();
      onSaved();
    } catch(error) {
      notice(msg,false,error.message);
      msg.scrollIntoView({block:'nearest'});
    } finally {submit.disabled=false;}
  };
  dialog.showModal();
}
