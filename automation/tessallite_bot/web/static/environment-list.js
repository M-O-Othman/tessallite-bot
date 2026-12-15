import {esc} from './common.js';
import {icon} from './controls.js';
import {botAvatarMarkup,hydrateBotAvatars} from './avatars.js';

const words=value=>value.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase());
const tags=values=>values.map(value=>`<span class="env-tag">${esc(words(value))}</span>`).join(' ');

export function agentGroup(settings){
  const {operators={},machines={}}=settings.values;
  return {
    id:'operators',title:'Agents',kind:'agent',symbol:'team',
    columns:['Agent','Roles','Machine','Preferred tool'],
    filter:'machine',rows:Object.entries(operators).map(([id,bot])=>{
      const name=bot.display_name||id;
      const tools=bot.allowed_harnesses?.length?bot.allowed_harnesses:machines[bot.machine]?.agents||[];
      const preferred=bot.preferred_harness;
      return {id,name,filter:bot.machine,keywords:tools.join(' '),cells:[
        `<span class="env-identity">${botAvatarMarkup(id,bot.avatar,name)}<span>${esc(name)}${name.toLowerCase()!==id.toLowerCase()?`<small>${esc(id)}</small>`:''}</span></span>`,
        tags(bot.roles||[])||'Default role',
        bot.machine?icon('machine')+esc(bot.machine):'Unassigned',
        `<span title="${esc(tools.join(', '))}">${esc(preferred||'Automatic')}${tools.length>1?`<small>${tools.length} available</small>`:''}</span>`
      ]};
    })
  };
}

export function renderList(host,group,open,filters={}){
  const {rows,title,kind,columns}=group;
  const choices=[...new Set(rows.map(row=>row.filter).filter(Boolean))].sort();
  host.classList.add('env-list');
  host.innerHTML=`<div class="env-toolbar">
    <label class="env-search">${icon('search')}<input type="search" placeholder="Search ${title.toLowerCase()}" aria-label="Search ${title.toLowerCase()}"></label>
    ${group.filter?`<select aria-label="Filter by ${group.filter}"><option value="">All ${group.filter}s</option>${choices.map(c=>`<option value="${esc(c)}">${esc(c)}</option>`).join('')}</select>`:''}
    <span data-total></span>
    ${kind&&!group.editOnly?`<button type="button" class="btn btn-primary" data-edit="">${icon('add')}Add ${kind}</button>`:''}
    </div>
    <div class="env-grid"><table aria-label="${title}"><thead><tr>${columns.map(c=>`<th scope="col">${c}</th>`).join('')}${kind?'<th scope="col" aria-label="Edit"></th>':''}</tr></thead>
    <tbody>${rows.map(({id,name,cells})=>`<tr>${cells.map((c,i)=>`<td data-label="${columns[i]}">${c}</td>`).join('')}
      ${kind?`<td><button type="button" class="env-edit" data-edit="${esc(id)}" aria-label="Edit ${kind} ${esc(name||id)}">${icon('edit')}Edit</button></td>`:''}</tr>`).join('')}</tbody></table>
      <p data-empty hidden></p></div>`;
  hydrateBotAvatars(host);
  const input=host.querySelector('input'),select=host.querySelector('select');
  input.value=filters.query||'';
  if(select && choices.includes(filters.choice)) select.value=filters.choice;
  const entries=[...host.querySelectorAll('tbody tr')];
  const search=entries.map((tr,i)=>[tr.textContent,rows[i].id,rows[i].keywords].join(' ').toLowerCase());
  function filter(){
    filters.query=input.value;
    filters.choice=select?.value;
    let count=0;
    entries.forEach((tr,i)=>{
      tr.hidden=Boolean((filters.choice && filters.choice!==rows[i].filter)||!search[i].includes(filters.query.trim().toLowerCase()));
      if(!tr.hidden) count++;
    });
    host.querySelector('[data-total]').textContent=count===rows.length?'':count+' of '+rows.length;
    const empty=host.querySelector('[data-empty]');
    empty.hidden=!!count;
    empty.textContent=rows.length?'No matches. Try another search or filter.':'No '+title.toLowerCase()+' configured.';
  }
  input.oninput=filter;
  if(select) select.onchange=filter;
  filter();
  host.onclick=event=>{
    if(!kind || event.target.closest('a')) return;
    if(!event.target.closest('button') && window.getSelection()?.toString()) return;
    const button=event.target.closest('[data-edit]')||event.target.closest('tr')?.querySelector('[data-edit]');
    if(button) {button.focus({preventScroll:true});open(button.dataset.edit||null);}
  };
}
