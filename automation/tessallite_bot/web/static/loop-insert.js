import { editTemplates, personalTemplates } from './personal-templates.js';
import { availableName, supportsProjects, templateOptions } from './step-templates.js';
import { words } from './flow.js';

// Build the replacement off-canvas. Cancel leaves both ends of the route intact.
export function insertDialog({draft,state,selected,link,condition,templates,presets,commit}) {
  const {catalogue}=state;
  const dialog=document.getElementById('loopInsert');
  const form=dialog.querySelector('form');
  form.reset();
  const field=name=>form.elements.namedItem(name);
  const get=s=>form.querySelector(s);
  const routes=draft.steps.flatMap(step=>Object.entries(step.outcomes).map(([name,target])=>({step,name,target})));
  const position=field('position');
  position.replaceChildren();
  routes.forEach(({step,name,target},i)=>position.add(new Option(
    words(step.event)+' / '+words(name)+' → '+(catalogue.terminals[target]||words(target)||'Unconnected'),i)));
  position.add(new Option('Before the first step','start'));
  position.add(new Option('Separate step · connect later','free'));
  const match=routes.findIndex(r=>r.step.event===(link?.event||selected) && (!link || link.name===r.name));
  if(match>=0) position.value=String(match);
  const blank=draft.steps.length===1 && !draft.steps[0].tool && !draft.steps[0].task && !routes.length;
  if(blank){
    position.replaceChildren(new Option('First step','first'));
  }
  const installed=catalogue.tools.filter(t=>t.enabled && supportsProjects(t,draft.projects));
  const chief=installed.find(t=>t.adapter==='chief_of_staff');
  const preset=field('preset');
  let template=null,options,storageError='';
  function refreshTemplates(){
    let personal=[];
    storageError='';
    try{personal=personalTemplates();}catch(error){storageError=error.message;}
    options=templateOptions(preset,presets||[],state.definitions,installed,catalogue.terminals,personal);
    if(!template) return;
    const match=[...options].find(([,t])=>template.id?t.id===template.id:
      !t.id && t.event===template.event && t.tool===template.tool && t.task===template.task);
    if(match) preset.value=match[0];
    else {
      const copy=new Option('Current copy · template removed','copy');
      copy.disabled=true;
      preset.add(copy);
      preset.value='copy';
    }
  }
  refreshTemplates();
  get('[data-manage-templates]').onclick=()=>editTemplates({afterClose:refreshTemplates});
  const picker=get('[data-picker]');
  picker.replaceChildren();
  field('tool').value=installed[0]?.id||'';
  for(const tool of installed){
    const button=document.createElement('button');
    button.type='button';
    button.dataset.toolId=tool.id;
    button.textContent=tool.label;
    button.title=tool.description;
    button.onclick=()=>{field('tool').value=tool.id;draw();};
    picker.append(button);
  }
  field('find').oninput=()=>{
    const term=field('find').value.trim().toLowerCase();
    for(const button of picker.children) button.hidden=!(button.textContent+' '+button.dataset.toolId).toLowerCase().includes(term);
    if(!picker.querySelector('button:not([hidden]):not(:disabled)')) get('[data-help]').textContent='No matching tool. Clear the search to see all actions.';
    else get('[data-help]').textContent=installed.find(t=>t.id===field('tool').value)?.description||'';
  };
  const targets=[...draft.steps.filter(()=>!blank).map(s=>[s.event,words(s.event)]),...Object.entries(catalogue.terminals)];
  let isDecision=condition;
  function draw(){
    const route=routes[position.value];
    const original=route?.target || (position.value==='start'?draft.start_event:'');
    const tool=isDecision && !template?chief:installed.find(t=>t.id===field('tool').value);
    get('[data-template-note]').textContent=storageError?'Cannot read personal templates. '+storageError:template?
      'Edit this copy freely. Check the destinations before inserting.':
      !presets?'Predefined steps could not load. Existing loop steps are still listed.':
      'Choose a preset or copy a step from a saved loop. Unavailable steps need a compatible enabled tool.';
    get('.insert-kind').hidden=!!template;
    for(const button of picker.children){
      const candidate=installed.find(t=>t.id===button.dataset.toolId);
      button.disabled=!!template && candidate.adapter!==template.adapter;
    }
    const choices=template?Object.keys(template.outcomes):isDecision?['yes','no']:
      tool?.outcomes.length?tool.outcomes:tool?['yes','no']:[];
    get('[data-tool]').hidden=isDecision;
    for(const button of picker.children) button.setAttribute('aria-pressed',String(button.dataset.toolId===tool?.id));
    get('[data-task]').textContent=isDecision?'What should the Chief of Staff decide?':'What should this step do?';
    get('h2').textContent=isDecision?'Insert condition':'Insert step';
    get('[data-help]').textContent=!tool?(isDecision?'Enable a Chief of Staff tool under Tools to use a decision.':'Add an enabled tool under Tools first.'):
      isDecision?'The Chief of Staff evaluates your question using the available evidence. Choose where each answer goes.':
      tool.description;
    get('[type=submit]').disabled=!tool;
    get('[data-routes]').replaceChildren();
    for(const [i,name] of choices.entries()) {
      const label=document.createElement('label');
      label.textContent=isDecision?dialog.dataset[name]:words(name);
      const select=document.createElement('select');
      select.required=true;
      select.dataset.outcome=name;
      select.add(new Option('Choose destination',''));
      for(const [value,text] of targets) select.add(new Option(text,value));
      if(template?.outcomes[name]) select.value=template.outcomes[name];
      else if(!i && original) select.value=original;
      label.append(select);
      get('[data-routes]').append(label);
    }
    for(const b of form.querySelectorAll('[data-kind]')) b.setAttribute('aria-pressed',String((b.dataset.kind==='condition')===isDecision));
    get('output').textContent='';
  }
  for(const button of form.querySelectorAll('[data-kind]')) button.onclick=()=>{
    isDecision=button.dataset.kind==='condition';draw();
  };
  preset.size=templates?Math.min(9,options.size+1):1;
  preset.onchange=()=>{
    preset.size=1;
    template=options.get(preset.value);
    isDecision=template?template.adapter==='chief_of_staff' && Object.keys(template.outcomes).length===2 &&
      Object.hasOwn(template.outcomes,'yes') && Object.hasOwn(template.outcomes,'no'):condition;
    field('title').value=template?availableName(template.event,draft.steps):'';
    field('task').value=template?.task||'';
    field('tool').value=template?.tool||installed[0]?.id||'';
    field('find').value='';
    for(const button of picker.children) button.hidden=false;
    draw();
  };
  position.onchange=draw;
  get('[data-cancel]').onclick=()=>dialog.close();
  form.onsubmit=e=>{
    e.preventDefault();
    const event=field('title').value.trim().replace(/\s+/g,'_');
    const task=field('task').value.trim();
    if(get('[type=submit]').disabled) return;
    const error=get('output');
    if(!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(event) || (!blank && draft.steps.some(s=>s.event===event))){
      error.textContent='Choose a unique name starting with a letter. Use up to 64 letters, numbers, spaces, underscores or hyphens.';return;
    }
    if(!task){error.textContent='Describe the work or decision.';return;}
    const outcomes=Object.fromEntries([...form.querySelectorAll('[data-outcome]')].map(s=>[s.dataset.outcome,s.value]));
    if(isDecision && new Set(Object.values(outcomes)).size<2){error.textContent='Choose different destinations for Yes and No.';return;}
    const step={event,task,tool:isDecision&&!template?chief.id:field('tool').value,outcomes};
    if(template?.required_evidence) step.required_evidence=structuredClone(template.required_evidence);
    const route=routes[position.value];
    if(blank){
      draft.steps.splice(0,1,step);
      if(draft.policy?.integration_start_event) draft.policy.integration_start_event=event;
    }
    else draft.steps.splice(route?draft.steps.indexOf(route.step)+1:position.value==='start'?0:draft.steps.length,0,step);
    if(route) route.step.outcomes[route.name]=event;
    if(blank || position.value==='start') draft.start_event=event;
    dialog.close();
    commit(event);
  };
  draw();
  dialog.showModal();
  (templates?preset:field('title')).focus();
}
