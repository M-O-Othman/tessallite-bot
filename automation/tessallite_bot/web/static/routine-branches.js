import { api, esc, projectDialog } from './common.js';
import { words } from './flow.js';
import { openHistory } from './loop-history.js';

export function openBranches(routine, project) {
  const dialog=document.createElement('dialog');
  dialog.className='history-dialog';
  dialog.innerHTML=`<div class="net-dialog-head"><strong>${esc(routine.title)} · Branches</strong>
    <button class="btn" data-close>Close</button></div>
    <form class="setup-actions">
      <label>Branch <input name="branch" required></label>
      <label>Exact commit (optional) <input name="sha" pattern="[a-fA-F0-9]{40}"></label>
      <button class="btn">Queue branch</button>
    </form><output></output><div data-runs>Loading branches…</div>`;
  document.body.append(dialog);
  const {signal}=projectDialog(dialog);
  const form=dialog.querySelector('form');
  const list=dialog.querySelector('[data-runs]');
  const notice=dialog.querySelector('output');
  form.hidden=!project || document.body.classList.contains('snapshot');
  if(!project) notice.textContent='Choose a project in Monitoring to queue a branch.';
  let expanded=false;
  let previous;
  async function read(){
    try {
      const data=await api('/api/scenarios'+(project?'?project='+encodeURIComponent(project):''),{signal});
      const runs=data.runs.filter(r=>r.scenario===routine.id);
      const signature=JSON.stringify([runs,expanded,data.visible_cards]);
      if(previous===signature) return;
      previous=signature;
      const limit=Number(data.visible_cards);
      let finished=0;
      list.textContent=runs.length?'':'No branches in this routine.';
      for(const r of runs) {
        if(['DONE','SUPERSEDED'].includes(r.state) && ++finished>limit && limit>0 && !expanded) continue;
        const row=document.createElement('div');
        row.className='routine-row';
        row.innerHTML=`<button class="link-button">${esc(r.subject)}</button>
          <span>${esc(words(r.event))}</span><span>${esc(r.state)}</span>`;
        row.querySelector('button').onclick=()=>openHistory({project:r.project,branch:r.subject,routine:r.scenario});
        list.append(row);
      }
      if(limit>0 && finished>limit) {
        const more=document.createElement('button');
        more.className='link-button';
        more.textContent=expanded?'Show fewer':`Show ${finished-limit} more completed branches`;
        more.onclick=()=>{expanded=!expanded;read();};
        list.append(more);
      }
    } catch(err) {if(!signal.aborted){list.textContent=err.message;previous=null;}}
  }
  form.onsubmit=async event=>{
    event.preventDefault();
    if(form.hidden) return;
    const button=form.querySelector('button');
    button.disabled=true;
    try {
      const run=await api('/api/scenarios/enroll',{method:'POST',body:{
        project,scenario:routine.id,branch:form.elements.branch.value.trim(),sha:form.elements.sha.value.trim()||null}});
      notice.textContent=run.subject+' queued.';
      form.reset();
      await read();
    } catch(err){notice.textContent=err.message;}
    finally{button.disabled=false;}
  };
  dialog.showModal();
  read();
  window.addEventListener('ops:branches',read,{signal});
}
