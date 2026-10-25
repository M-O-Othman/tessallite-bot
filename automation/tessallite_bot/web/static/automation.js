// Four-part scenario editor: one event, task, tool and outcome per link.
import { api, esc, initTheme } from './common.js';

const get = id => document.getElementById(id);
const html = text => { const t = document.createElement('template'); t.innerHTML = text.trim(); return t.content.firstElementChild; };
let state = {definitions:[],projects:[],runs:[]};
let links = [];
let editing = null;

function notice(message, error=false) {
  const box=get('scenarioNotice'); box.textContent=message;
  box.className=error?'notice notice-error':'notice';
}
function defaultLink(index) {
  return {event:index?'next_event':'start', task:'', tool:'manual',
    outcomes:{completed:index?'$done':'$done',failed:'$blocked'}};
}
function sampleScenario() {
  return [
    {event:'branch_queued',task:'Review exact branch SHA and save severity-classified findings',tool:'gpt_review',
      outcomes:{report_saved:'chief_assesses',failed:'$blocked'}},
    {event:'chief_assesses',task:'Chief of Staff assesses CRITICAL/HIGH/MEDIUM/LOW findings and decides the next action',tool:'chief_of_staff',
      outcomes:{needs_fix:'bot_fixes',ready_to_merge:'integration_gate',unclear:'$pause'}},
    {event:'bot_fixes',task:'Assign an available fixer Bot to fix, self-review, commit and push; verify the new remote SHA',tool:'fixer_bot',
      outcomes:{pushed:'branch_queued',failed:'$blocked'}},
    {event:'integration_gate',task:'Merge the reviewed exact SHA only if the integration branch is trusted',tool:'git_merge',
      outcomes:{merged:'$done',untrusted:'$pause',failed:'$blocked'}},
  ];
}
function readOutcome(text) {
  const results={};
  for (const part of text.split(',')) {
    const entry=part.trim();
    if (!entry) continue;
    const ix=entry.includes('=')?entry.indexOf('='):entry.indexOf('→');
    if (ix<1) throw Error('Every outcome must use result=next_event.');
    const key=entry.slice(0,ix).trim();
    const next=entry.slice(ix+1).trim();
    if(!key || !next || results[key])throw Error('Each outcome needs a unique result and a destination.');
    results[key]=next;
  }
  return results;
}
function renderLinks() {
  const host=get('scenarioLinks');
  host.replaceChildren();
  links.forEach((link,i)=>{
    const row=html('<div class="scenario-link" data-index="'+i+'">'+
      '<label>Event<input data-field="event" value="'+esc(link.event)+'" placeholder="event_name"></label>'+
      '<label>Task<textarea data-field="task" rows="2" placeholder="What must happen?">'+esc(link.task)+'</textarea></label>'+
      '<label>Tool<input data-field="tool" list="scenarioTools" value="'+esc(link.tool)+'" placeholder="tool_id"></label>'+
      '<label>Outcome<input data-field="outcomes" value="'+esc(Object.entries(link.outcomes).map(([a,b])=>a+'='+b).join(', '))+'" placeholder="success=next_event"></label>'+
      '<button type="button" class="scenario-remove" title="Remove link" aria-label="Remove link">×</button></div>');
    row.querySelector('.scenario-remove').addEventListener('click',()=>{collect();links.splice(i,1);renderLinks();});
    host.appendChild(row);
  });
  fillStarts();
}
function fillStarts() {
  const target=get('scenarioStart'), value=target.value;
  target.replaceChildren();
  for(const link of links) {
    if(!link.event.trim()) continue;
    const option=document.createElement('option');option.value=link.event;option.textContent=link.event;
    target.appendChild(option);
  }
  target.value=[...target.options].some(o=>o.value===value)?value:(links[0]?.event||'');
}
function collect() {
  const start=get('scenarioStart').value;
  for(const row of document.querySelectorAll('.scenario-link')){
    const item=links[Number(row.dataset.index)];
    for(const input of row.querySelectorAll('[data-field]')){
      item[input.dataset.field]=input.dataset.field==='outcomes'?readOutcome(input.value):input.value.trim();
    }
  }
  fillStarts();
  if([...get('scenarioStart').options].some(o=>o.value===start)) get('scenarioStart').value=start;
}
function display(definition=null){
  editing=definition?.id||null;
  get('scenarioName').value=definition?.id||'';
  get('scenarioName').disabled=!!editing;
  get('scenarioEnabled').checked=Boolean(definition?.enabled);
  get('scenarioIntegration').value=definition?.integration_branch||'';
  links=structuredClone(definition?.steps||[defaultLink(0)]);
  renderLinks();
  if(definition){
    get('scenarioStart').value=definition.start_event;
    get('scenarioProject').value=definition.projects[0]||'';
  }else{
    get('scenarioStart').value=links[0]?.event||'';
  }
}
function renderSelectors(){
  const select=get('scenarioSelect');
  const value=editing||select.value;
  select.replaceChildren();
  let option=document.createElement('option');option.value='';option.textContent='Select a scenario';select.appendChild(option);
  for(const d of state.definitions){
    option=document.createElement('option');option.value=d.id;option.textContent=d.id+(d.enabled?' · on':' · off');
    select.appendChild(option);
  }
  select.value=value||'';
  const project=get('scenarioProject'),selected=project.value;
  project.replaceChildren();
  for(const p of state.projects){
    option=document.createElement('option');option.value=p.id;option.textContent=p.label;project.appendChild(option);
  }
  if([...project.options].some(o=>o.value===selected))project.value=selected;
}
function showRuns(){
  const host=get('scenarioRuns');
  const project=get('scenarioProject').value;
  const relevant=state.runs.filter(r=>(!editing||r.scenario===editing)&&(!project||r.project===project));
  host.replaceChildren();
  if(!relevant.length){host.textContent='No branches queued for this scenario and project.';return;}
  for(const run of relevant){
    const row=html('<div class="scenario-run"><strong>'+esc(run.subject)+'</strong>'+
      '<span>'+esc(run.scenario)+' · '+esc(run.event)+'</span>'+
      '<span class="scenario-state">'+esc(run.state)+'</span></div>');
    host.appendChild(row);
  }
}
async function refresh(){
  try{
    state=await api('/api/scenarios');
    renderSelectors();
    showRuns();
  }catch(err){notice(err.message,true);}
}
get('scenarioSelect').addEventListener('change',()=>{
  const selected=state.definitions.find(s=>s.id===get('scenarioSelect').value);
  display(selected);
  showRuns();
});
get('scenarioNew').addEventListener('click',()=>{display();get('scenarioName').focus();});
get('scenarioExample').addEventListener('click',()=>{
  display();
  links=sampleScenario();renderLinks();
  get('scenarioStart').value=links[0].event;
  get('scenarioName').value='branch_convergence';
  get('scenarioIntegration').value='enhancement-tasks-loop-integration-work';
  get('scenarioEnabled').checked=false;
  notice('Example loaded but disabled. Adapt events, outcomes and tools before enabling.');
});
get('scenarioAdd').addEventListener('click',()=>{
  try{
    collect();
    const next=defaultLink(links.length);next.event='event_'+(links.length+1);
    const previous=links[links.length-1];
    if(previous && previous.outcomes.completed==='$done')previous.outcomes.completed=next.event;
    links.push(next);renderLinks();
  }
  catch(err){notice(err.message,true);}
});
get('scenarioSave').addEventListener('click',async()=>{
  try{
    collect();
    const name=get('scenarioName').value.trim();
    const project=get('scenarioProject').value;
    const body={enabled:get('scenarioEnabled').checked,projects:project?[project]:[],
      start_event:get('scenarioStart').value,steps:links,description:'',
      integration_branch:get('scenarioIntegration').value.trim()||null};
    const saved=await api('/api/scenarios/'+encodeURIComponent(name),{method:'PUT',body});
    editing=saved.definition.id;
    notice('Scenario saved. No tools have been started.');
    await refresh();display(saved.definition);showRuns();
  }catch(err){notice(err.message,true);}
});
get('scenarioProject').addEventListener('change',showRuns);
get('scenarioEnroll').addEventListener('submit',async e=>{
  e.preventDefault();
  try{
    if(!editing)throw Error('Save your scenario before adding a branch.');
    const run=await api('/api/scenarios/enroll',{method:'POST',body:{
      scenario:editing,project:get('scenarioProject').value,branch:get('scenarioBranch').value.trim(),
      sha:get('scenarioSha').value.trim()||null
    }});
    notice('Branch '+run.subject+' queued. No tool was automatically executed.');
    get('scenarioBranch').value='';get('scenarioSha').value='';
    await refresh();
  }catch(err){notice(err.message,true);}
});
initTheme(null);
refresh().then(()=>{if(state.definitions.length){display(state.definitions[0]);get('scenarioSelect').value=editing;}else display();});
setInterval(async()=>{
  if(document.hidden)return;
  try{const updated=await api('/api/scenarios');state.runs=updated.runs;showRuns();}catch(e){/* last confirmed state stays visible */}
},5000);
