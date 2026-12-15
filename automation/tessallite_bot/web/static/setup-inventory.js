// Configuration is local to the viewer. Captured job history stays read-only.
import {api, esc, initTheme} from './common.js';
import {icon} from './controls.js';
import {botAvatarMarkup, hydrateBotAvatars} from './avatars.js';
import {openEditor} from './bot-editor.js';
import {openMachine} from './machine-editor.js';

initTheme(document.getElementById('themeSwitch'));
const nav=document.getElementById('settingsNav');
const inventory=document.getElementById('inventory');
const list=values=>values?.join(', ') || '—';

async function loadInventory(message){
  const [settings,fleet,projects,{routines}]=await Promise.all([
    api('/api/settings'),api('/api/operations?live=true'),api('/api/projects'),api('/api/routines')
  ]);
  const machines=new Map(fleet.machines.map(m=>[m.name,m]));
  function show(){
    const groups=[
      {id:'operators',title:'Agents',symbol:'team',kind:'agent',edit:openEditor,columns:['Agent','Machine','Harnesses'],
        rows:Object.entries(settings.values.operators).map(([id,b])=>({id,cells:[
          botAvatarMarkup(id,b.avatar,b.display_name||id)+esc(b.display_name||id),esc(b.machine||'Unassigned'),esc(list(b.allowed_harnesses))]}))},
      {id:'machines',title:'Machines',symbol:'machine',kind:'machine',edit:openMachine,columns:['Machine','Type','Slots','Status'],
        rows:Object.entries(settings.values.machines).map(([id,m])=>({id,cells:[
          icon('machine')+esc(id),machines.get(id)?.test_slot?'Test slot':'Worker',esc(machines.get(id)?.capacity??'—'),m.enabled?'Enabled':'Disabled']}))},
      {id:'repositories',title:'Projects',symbol:'stack',columns:['Project','Identifier'],
        rows:projects.map(p=>({cells:[icon('stack')+esc(p.label),esc(p.id)]}))},
      {id:'routines',title:'Routines',symbol:'flow',columns:['Routine','State'],
        rows:routines.map(r=>({cells:[`<a href="/automation?routine=${encodeURIComponent(r.id)}">${icon('flow')}${esc(r.title)}</a>`,esc(r.state)]}))}
    ];
    const current=groups.find(g=>g.id===location.hash.slice(1))||groups[0];
    nav.innerHTML=groups.map(g=>`<a href="#${g.id}" ${current===g?'aria-current="page"':''}>${icon(g.symbol)}${g.title}<small>${g.rows.length}</small></a>`).join('');
    inventory.innerHTML=`${current.edit?`<div class="inventory-actions">
      <span>${esc(message||'Changes save to the local database. VM1 stays unchanged.')}</span>
      <button class="btn btn-primary" data-edit>Add ${current.kind}</button></div>`:''}
      <table aria-label="${current.title}"><thead><tr>${current.columns.map(c=>`<th scope="col">${c}</th>`).join('')}${current.edit?'<th scope="col">Actions</th>':''}</tr></thead>
      <tbody>${current.rows.map(({id,cells})=>`<tr>${cells.map(c=>`<td>${c}</td>`).join('')}
        ${current.edit?`<td><button class="btn" data-edit="${esc(id)}">Edit ${current.kind}</button>
</td>`:''}</tr>`).join('')}</tbody></table>`;
    hydrateBotAvatars(inventory);
    inventory.onclick=event=>{
      const button=event.target.closest('button');
      if(!button || !current.edit) return;
      const onSaved=()=>loadInventory('Saved to the local database.').catch(showError);
      current.edit({settings,id:button.dataset.edit||null,onSaved,localOnly:true});
    };
  }
  window.onhashchange=()=>{message='';show();};
  show();
}
function showError(error){inventory.textContent=error.message;}
loadInventory().catch(showError);
