import { api } from './common.js';
import { words } from './flow.js';

let library;
export async function stepTemplates(){
  if(!library) library=api('/static/step-templates.json').catch(error=>{
    library=null;
    throw error;
  });
  return library;
}

export function supportsProjects(tool,projects){
  return !tool.projects?.length || projects.every(project=>tool.projects.includes(project));
}

// Copy the step contract, never another loop's links to local step names.
export function templateOptions(select,presets,definitions,installed,terminals,personal){
  const options=new Map();
  select.replaceChildren(new Option('Start from scratch',''));
  function group(title,items){
    const group=document.createElement('optgroup');
    group.label=title;
    for(const item of items){
      const tool=installed.find(t=>item.tool?t.id===item.tool && (!item.adapter || item.adapter===t.adapter):t.adapter===item.adapter);
      const option=new Option(item.label||words(item.event),String(options.size));
      if(!tool){
        option.disabled=true;
        option.textContent+=' · Requires '+words(item.tool||item.adapter);
      }
      const outcomes=Object.fromEntries(Object.entries(item.outcomes).map(([key,target])=>
        [key,Object.hasOwn(terminals,target)?target:null]));
      options.set(option.value,{...item,tool:tool?.id,adapter:tool?.adapter,outcomes});
      group.append(option);
    }
    if(group.children.length) select.append(group);
  }
  group('My templates',personal);
  group('Predefined steps',presets);
  for(const definition of definitions) group('Reuse from '+words(definition.id),definition.steps);
  return options;
}

export function availableName(event,steps){
  const existing=new Set(steps.map(s=>s.event));
  let name=event;
  for(let n=2;existing.has(name);n++){
    const suffix='_'+n;
    name=event.slice(0,64-suffix.length)+suffix;
  }
  return name;
}
