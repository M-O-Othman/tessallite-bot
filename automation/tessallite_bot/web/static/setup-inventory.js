// The offline viewer exposes fleet inventory but never the editable settings API.
import {api, esc, initTheme} from './common.js';
import {icon} from './controls.js';
import {botAvatarMarkup, hydrateBotAvatars} from './avatars.js';

initTheme(document.getElementById('themeSwitch'));
const nav=document.getElementById('settingsNav');
const inventory=document.getElementById('inventory');
const list=values=>values?.join(', ') || '—';

async function loadInventory(){
  const [fleet,projects,{routines}]=await Promise.all([
    api('/api/operations?live=true'),api('/api/projects'),api('/api/routines')
  ]);
  const groups=[
    {id:'operators',title:'Agents',symbol:'team',columns:['Agent','Machine','Harnesses'],
      rows:fleet.bots.filter(b=>b.configured).map(b=>[
        botAvatarMarkup(b.id,b.avatar,b.name)+esc(b.name),esc(b.machine||'Unassigned'),esc(list(b.harnesses))])},
    {id:'machines',title:'Machines',symbol:'machine',columns:['Machine','Type','Slots','Status'],
      rows:fleet.machines.map(m=>[icon('machine')+esc(m.name),m.test_slot?'Test slot':'Worker',esc(m.capacity),m.enabled?'Enabled':'Disabled'])},
    {id:'repositories',title:'Projects',symbol:'stack',columns:['Project','Identifier'],
      rows:projects.map(p=>[icon('stack')+esc(p.label),esc(p.id)])},
    {id:'routines',title:'Routines',symbol:'flow',columns:['Routine','State'],
      rows:routines.map(r=>[`<a href="/automation?routine=${encodeURIComponent(r.id)}">${icon('flow')}${esc(r.title)}</a>`,esc(r.state)])}
  ];
  function show(){
    const current=groups.find(g=>g.id===location.hash.slice(1))||groups[0];
    nav.innerHTML=groups.map(g=>`<a href="#${g.id}" ${current===g?'aria-current="page"':''}>${icon(g.symbol)}${g.title}<small>${g.rows.length}</small></a>`).join('');
    inventory.innerHTML=`<table aria-label="${current.title}"><thead><tr>${current.columns.map(c=>`<th scope="col">${c}</th>`).join('')}</tr></thead>
      <tbody>${current.rows.map(row=>`<tr>${row.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    hydrateBotAvatars(inventory);
  }
  window.addEventListener('hashchange',show);
  show();
}
loadInventory().catch(error=>{inventory.textContent=error.message;});
