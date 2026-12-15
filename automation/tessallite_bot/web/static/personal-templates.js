import { words } from './flow.js';

// The origin isolates the snapshot viewer from the editable service.
const storageKey='tessallite.bot.step-templates.v1';

export function personalTemplates(){
  const items=JSON.parse(localStorage.getItem(storageKey)??'[]');
  if(!Array.isArray(items) || items.some(item=>!item?.label || typeof item.label!=='string' ||
      typeof item.event!=='string' || typeof item.task!=='string' || typeof item.tool!=='string' ||
      !item.outcomes || typeof item.outcomes!=='object')){
    throw Error('The saved template library is unreadable. No entries were changed.');
  }
  return items;
}

function persist(items){
  localStorage.setItem(storageKey,JSON.stringify(items));
}

export function editTemplates({step,tool,terminals,afterClose}={}){
  const dialog=document.getElementById('personalTemplates');
  const get=selector=>dialog.querySelector(selector);
  const form=get('form');
  const name=get('input');
  const message=get('output');
  const list=get('[data-personal-list]');
  let editing=null;
  function prepare(item){
    editing=item;
    form.hidden=!item && !step;
    name.value=item?.label??(step?words(step.event):'');
    get('[type=submit]').textContent=item?'Rename':'Save template';
    if(!form.hidden){name.focus();name.select();}
  }
  function render(){
    list.replaceChildren();
    const items=personalTemplates();
    list.hidden=!!step;
    if(step) return;
    if(!items.length) list.textContent='To save a template, select a step heading and choose Save as template.';
    for(const item of items){
      const row=document.createElement('section');
      const title=document.createElement('strong');
      title.textContent=item.label;
      const description=document.createElement('p');
      description.textContent=[words(item.tool),item.task].join(' · ');
      const rename=document.createElement('button');
      rename.className='btn';
      rename.textContent='Rename';
      rename.onclick=()=>{message.textContent='';prepare(item);};
      const remove=document.createElement('button');
      remove.className='btn btn-danger';
      remove.textContent='Delete';
      remove.onclick=()=>{
        if(!confirm('Delete “'+item.label+'” from this browser? Steps already inserted will stay in their loops.')) return;
        try {
          const items=personalTemplates();
          persist(items.filter(t=>t.id!==item.id));
          if(editing?.id===item.id) prepare(null);
          render();
          message.textContent='Template removed.';
        } catch(error){message.textContent=error.message;}
      };
      row.append(title,description,rename,remove);
      list.append(row);
    }
  }
  get('h2').textContent=step?'Save as template':'My templates';
  get('[data-close]').onclick=()=>dialog.close();
  dialog.onclose=()=>afterClose?.(dialog.returnValue);
  message.textContent='';
  form.onsubmit=event=>{
    event.preventDefault();
    const label=name.value.trim();
    try{
      if(!label) throw Error('Enter a template name.');
      const items=personalTemplates();
      if(items.some(t=>t.id!==editing?.id && t.label.toLowerCase()===label.toLowerCase()))
        throw Error('That name is already in use. Choose a different name.');
      if(editing){
        const item=items.find(t=>t.id===editing.id);
        if(!item) throw Error('This template was removed in another tab.');
        item.label=label;
        persist(items);
        prepare(null);
        render();
        message.textContent='Template renamed.';
        return;
      }
      if(!tool || !step.task.trim() || !Object.keys(step.outcomes).length ||
          tool.outcomes.some(key=>!Object.hasOwn(step.outcomes,key)))
        throw Error('Choose a tool, describe the task and add the required outcomes first.');
      const outcomes=Object.fromEntries(Object.entries(step.outcomes).map(([outcome,target])=>
        [outcome,Object.hasOwn(terminals,target)?target:null]));
      items.push({id:crypto.randomUUID(),label,event:step.event,task:step.task,tool:tool.id,
        adapter:tool.adapter,outcomes,required_evidence:step.required_evidence||{}});
      persist(items);
      dialog.close('saved');
    }catch(error){message.textContent=error.message;}
  };
  dialog.returnValue='';
  dialog.showModal();
  prepare(null);
  try{render();}catch(error){message.textContent=error.message;}
}
