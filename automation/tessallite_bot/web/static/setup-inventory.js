import {botAvatarMarkup} from './avatars.js';
import {pictureEditor} from './settings-form.js';
// The inventory reflects local configuration. Captured jobs remain historical.
import {api,esc,initTheme} from './common.js';
import {icon} from './controls.js';
import {openEditor} from './bot-editor.js';
import {openMachine} from './machine-editor.js';
import {agentGroup,renderList} from './environment-list.js';

initTheme(document.getElementById('themeSwitch'));
const nav=document.getElementById('settingsNav');
const inventory=document.getElementById('inventory');
const heading=document.querySelector('.environment-heading');
const filters=new Map();

async function loadInventory(message=''){
  const [settings,fleet,projects,{routines},{tools}]=await Promise.all([
    api('/api/settings'),api('/api/operations?live=true'),api('/api/projects'),api('/api/routines'),api('/api/scenarios')
  ]);
  const machines=new Map(fleet.machines.map(m=>[m.name,m]));
  const agents=Object.values(settings.values.operators);
  const groups=[
    {...agentGroup(settings),edit:openEditor},
    {id:'machines',title:'Machines',symbol:'machine',kind:'machine',edit:openMachine,filter:'type',
      columns:['Machine','Assigned agents','Slots','Status'],
      rows:Object.entries(settings.values.machines).map(([id,m])=>{
        const type=machines.get(id)?.test_slot?'Test slot':'Worker';
        const assigned=agents.filter(a=>a.machine===id).map(a=>a.display_name);
        return {id,filter:type,keywords:m.agents?.join(' '),cells:[
          `<span class="env-identity"> ${botAvatarMarkup(id,null,id,'machines')}<span>${esc(id)}<small>${type}</small></span></span>`,
          esc(assigned.join(', ')||'—'),esc(machines.get(id)?.capacity??'—'),
          `<span class="env-tag">${m.enabled?'Enabled':'Disabled'}</span>`]};
      })},
    {id:'tools',title:'Tools',symbol:'settings',kind:'avatar',editOnly:true,filter:'type',
      columns:['Tool','Type'],rows:[
        ...settings.options.agents.map(id=>({id,label:id,type:'Harness',kind:'harnesses'})),
        ...tools.map(t=>({...t,type:'Loop tool',kind:'tools'}))
      ].map(t=>({id:t.kind+'/'+t.id,name:t.label,filter:t.type,cells:[
        `<span class="env-identity">${botAvatarMarkup(t.id,null,t.label,t.kind)}${esc(t.label)}</span>`,t.type]}))},
    {id:'repositories',title:'Projects',symbol:'stack',columns:['Project','Identifier'],
      rows:projects.map(p=>({cells:[icon('stack')+esc(p.label),esc(p.id)]}))},
    {id:'routines',title:'Routines',symbol:'flow',columns:['Routine','State'],
      rows:routines.map(r=>({cells:[`<a href="/automation?routine=${encodeURIComponent(r.id)}">${icon('flow')}${esc(r.title)}</a>`,esc(r.state)]}))}
  ];
  function show(){
    const current=groups.find(g=>g.id===location.hash.slice(1))||groups[0];
    nav.innerHTML=groups.map(g=>`<a href="#${g.id}" ${current===g?'aria-current="page"':''}>${icon(g.symbol)}${g.title}<small>${g.rows.length}</small></a>`).join('');
    heading.innerHTML=`<h1>${current.title}</h1><span role="status">${esc(message||(current.kind?'Local database':'Recorded configuration'))}</span>`;
    if(!filters.has(current.id)) filters.set(current.id,{});
    renderList(inventory,current,id=>{
      if(current.editOnly){
        const [kind,key]=id.split('/');
        return pictureEditor(kind,key,current.rows.find(row=>row.id===id).name);
      }
      const onSaved=()=>{
        filters.delete(current.id);
        loadInventory('Saved locally').catch(showError);
      };
      current.edit({settings,id,onSaved,localOnly:true});
    },filters.get(current.id));
    if(current.id==='operators'){
      const chief=document.createElement('button');
      chief.className='btn';
      chief.textContent='Chief of Staff avatar';
      chief.onclick=()=>pictureEditor('bots','chief','Chief of Staff');
      inventory.querySelector('.env-toolbar [data-edit]').before(chief);
    }
  }
  window.onhashchange=()=>{message='';show();};
  show();
}
function showError(error){inventory.textContent=error.message;}
loadInventory().catch(showError);
