import { supportsProjects } from './step-templates.js';
// Select routes in the draft without invoking adapters, enrollment or the scheduler.
import { words } from './flow.js';
import { esc } from './common.js';

export function walk(draft,catalogue,highlight) {
  const dialog=document.getElementById('loopWalk');
  const body=dialog.querySelector('[data-walk]');
  const trail=[];
  const byId=new Map(draft.steps.map(s=>[s.event,s]));
  function render() {
    const {event}=trail.at(-1);
    const step=byId.get(event);
    highlight(step?.event);
    const tool=catalogue.tools.find(t=>step && t.id===step.tool);
    const choices=Object.entries(step?.outcomes || {});
    const ending=catalogue.terminals[event];
    body.innerHTML=`<p class="walk-trail">${trail.map(t=>esc(words(t.event))+(t.outcome?' / '+esc(words(t.outcome)):'')).join(' → ')}</p>
      <h3>${esc(ending || words(event))}</h3>
      ${step?`<p>${esc(tool?.label || step.tool)} · ${esc(step.task || 'No task specified')}</p>
      <strong>${choices.length?'Choose the outcome':'No outcomes configured'}</strong>
      ${choices.map(([outcome,target],i)=>`<button type="button" class="btn walk-option" data-choice="${i}" ${!byId.has(target) && !catalogue.terminals[target]?'disabled':''}>
        ${esc(words(outcome))} → ${esc(catalogue.terminals[target] || words(target) || 'Unconnected')}</button>`).join('')}`
        :'<p>End of this path.</p>'}`;
    dialog.querySelector('[data-previous]').disabled=trail.length<2;
    body.querySelector('.walk-trail').scrollTop=body.querySelector('.walk-trail').scrollHeight;
    body.onclick=e=>{
      const button=e.target.closest('[data-choice]');
      if(!button) return;
      const [outcome,target]=choices[button.dataset.choice];
      trail.at(-1).outcome=outcome;
      trail.push({event:target});
      render();
    };
  }
  function start(event) {trail.splice(0,trail.length,{event});render();}
  const integration=dialog.querySelector('[data-integration-path]');
  integration.hidden=!byId.has(draft.policy?.integration_start_event);
  integration.onclick=()=>start(draft.policy.integration_start_event);
  dialog.querySelector('[data-restart]').onclick=()=>start(draft.start_event);
  dialog.querySelector('[data-previous]').onclick=()=>{trail.pop();delete trail.at(-1).outcome;render();};
  dialog.onclose=()=>highlight(null);
  dialog.showModal();
  start(draft.start_event);
}

export function problems(draft,catalogue) {
  const errors=[];
  const nodes=new Map(draft.steps.map(step=>[step.event,step]));
  const reachable=new Set([draft.start_event,draft.policy?.integration_start_event].filter(Boolean));
  for(const event of reachable) {
    for(const target of Object.values(nodes.get(event)?.outcomes || {})) if(nodes.has(target)) reachable.add(target);
  }
  if(!draft.id) errors.push('Name the routine.');
  if(draft.enabled && !draft.projects.length) errors.push('Choose a project in routine settings.');
  for(const step of nodes.values()) {
    const tool=catalogue.tools.find(t=>t.id===step.tool);
    const warn=message=>errors.push(words(step.event)+' — '+message);
    if(!reachable.has(step.event)) warn('No incoming path from either start.');
    if(!tool) warn('Choose an installed tool.');
    else if(!supportsProjects(tool,draft.projects)) warn('Choose a tool available to every selected project.');
    else if(!tool.enabled && draft.enabled) warn('Tool is disabled.');
    if(!step.task.trim()) warn('Describe the task.');
    if(!Object.keys(step.outcomes).length) warn('Add an outcome.');
    for(const name of tool?.outcomes || []) if(!Object.hasOwn(step.outcomes,name)) warn('Add '+words(name)+'.');
    for(const [name,target] of Object.entries(step.outcomes)) {
      if(!nodes.has(target) && !Object.hasOwn(catalogue.terminals,target)) warn('Connect '+words(name)+'.');
    }
  }
  return errors;
}
