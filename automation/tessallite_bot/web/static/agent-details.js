import { esc, projectDialog } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { renderMarkdown } from './markdown.js';
import { openJob } from './attention.js';

let panel,service;
const statuses={
  Working:'Working',Waiting:'Waiting for approval',Queued:'Queued',Completed:'Recently finished',
  Blocked:'Needs attention',Unknown:'Connection uncertain',Elsewhere:'Working on another project',Idle:'Available'
};

function render(person) {
  const key=JSON.stringify([person,service]);
  if(panel.key===key) return;
  panel.key=key;
  const job=person.current;
  const role=person.role || person.roles?.join(' · ') || person.description || 'Agent';
  const status=statuses[person.status] || person.status;
  const activity=person.activity || status;
  const runtime=job?.harness || person.active_harness || person.preferred_harness || person.harness;
  const fields=[
    ['Machine',job?.machine || person.machine || 'Unassigned'],
    ['Harness',runtime || 'Unassigned'],
    ['Model',[person.model || (runtime && 'Harness default'),person.effort].filter(Boolean).join(' · ')],
    ['Other harnesses',person.harnesses?.filter(h=>h!==runtime).join(', ')],
    ['Project',job?.repository],['Branch',job?.branch && !activity?.includes(job.branch) && job.branch],
    ['Started',job?.started_utc && new Date(job.started_utc).toLocaleString()]
  ];
  const body=panel.dialog.querySelector('[data-profile]');
  body.innerHTML=`<header>${botAvatarMarkup(person.id,person.avatar,person.name)}
    <div><h2 id="agentName">${esc(person.name)}</h2>${esc(role)}</div>
    ${status?'<strong>'+esc(status)+'</strong>':''}</header>
    ${service?.bot?'<p>'+esc(service.bot)+'</p>':''}
    ${activity && activity!==status?'<div class="agent-activity">'+renderMarkdown(activity)+'</div>':''}
    <dl>${fields.filter(([,value])=>value).map(([name,value])=>`<dt>${name}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
    ${person.tools?.length?'<h3>Tools</h3>'+person.tools.map(tool=>`<details><summary>${esc(tool.label)}</summary><p>${esc(tool.description)}</p></details>`).join(''):''}`;
  hydrateBotAvatars(body);
  const action=panel.dialog.querySelector('[data-job]');
  action.hidden=!job?.plan_id;
  action.onclick=()=>openJob(job.plan_id);
}

export function updateAgentDetails(people,currentService) {
  service=currentService;
  if(!panel) return;
  const person=people.find(p=>p.id===panel.id && p.isChief===panel.isChief);
  if(person) render(person);
  else panel.close();
}

export function openAgentDetails(person) {
  const dialog=document.createElement('dialog');
  dialog.className='machine-panel agent-profile';
  dialog.setAttribute('aria-labelledby','agentName');
  dialog.innerHTML=`<div data-profile></div><footer><button class="btn" data-close autofocus>Close</button>
    <button class="btn btn-primary" data-job>Open job</button></footer>`;
  document.body.append(dialog);
  const {signal,close}=projectDialog(dialog);
  panel={dialog,close,id:person.id,isChief:person.isChief};
  signal.addEventListener('abort',()=>{panel=null;});
  window.addEventListener('workspace:page',close,{signal});
  render(person);
  dialog.showModal();
}
