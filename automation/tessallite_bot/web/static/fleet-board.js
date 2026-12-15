// Counts, workload plot and drill-down all use the same project/branch records.
import { esc } from './common.js';
import { findings, nameParts, openTaskBoard } from './task-board.js';
import { openHistory } from './loop-history.js';
import { goToCard } from './attention.js';

export const stages = {making:'Making', testing:'Testing', review:'Review', fixing:'Fixing', merging:'Merging'};
const groups = {attention:'Needs attention', running:'Working', waiting:'Waiting', queued:'Planned', merged:'Finished'};
const key = item => JSON.stringify([item.project, item.branch]);
const byTime = item => Date.parse(item.since) || 0;

function describe(lane, crew) {
  if (lane.decision_id) return 'Your decision';
  if (lane.stage==='attention') return 'Stopped';
  if (lane.held) return 'Provider limit';
  if (lane.testing) return lane.waiting ? 'Test slot' : 'Test runner';
  const member = (lane.bot && crew.find(m => m.id === lane.bot))
    || crew.find(m => m.now?.working && m.now.branch && key(m.now) === key(lane));
  if (member) return member.label || member.name;
  if (lane.adapter === 'gpt_bridge') return 'GPT reviewer';
  if (['chief_of_staff','chief_merge'].includes(lane.adapter)) return crew[0].name;
  if (lane.adapter === 'fixer_bot') return lane.waiting ? 'Fix step' : 'Fixer';
  return lane.waiting ? 'Assignment' : 'Unassigned';
}

export function workload(all, crew) {
  return all.map(lane => {
    const group = groups[lane.stage] ? lane.stage : lane.waiting ? 'waiting' : 'running';
    const stage = lane.testing && stages[lane.stage] ? 'testing' : lane.stage;
    const owner = ['merged','queued'].includes(group) ? '' : describe(lane,crew);
    const label = stages[stage] || groups[group];
    const line = lane.line || lane.title || lane.track || lane.branch;
    const search = [lane.project,lane.branch,lane.title,owner,label,line].join(' ').replace(/[-_/]/g,' ').toLowerCase();
    return {...lane, group, stage, owner, label, search, line};
  });
}

function plot(rows, filter) {
  const counts = Object.entries(stages).map(([stage,name]) => {
    const here = rows.filter(r => r.stage === stage);
    const wait = here.filter(r => r.group === 'waiting').length;
    return {stage,name,wait,active:here.length-wait};
  });
  const peak = Math.max(1,...counts.map(c => c.wait+c.active));
  return `<div class="fb-plot">
    <div class="fb-axis"><span>Stage</span><span>Branch load</span><span>Working</span><span>Waiting</span></div>
    ${counts.map(({stage,name,active,wait}) => `<button type="button" data-stage="${stage}"
      aria-pressed="${filter===stage}" aria-label="${name}, ${active} working, ${wait} waiting">
      <span>${name}</span><span class="fb-track"><i style="width:${100*active/peak}%"></i><i style="width:${100*wait/peak}%"></i></span>
      <b>${active}</b><b>${wait}</b></button>`).join('')}</div>`;
}

function headline(rows) {
  const waits = new Map();
  for (const row of rows) if (row.group==='waiting') waits.set(row.owner,(waits.get(row.owner)||0)+1);
  const top = [...waits].sort((a,b)=>b[1]-a[1])[0];
  const decisions = new Set(rows.filter(r=>r.decision_id).map(r=>r.decision_id)).size;
  const working = rows.filter(r=>r.group==='running').length;
  const blocked = rows.filter(r=>r.group==='attention').length;
  const summary = top ? (top[0]==='Fix step' ? `${top[1]} waiting for fixes` : `${top[0]} · ${top[1]} waiting`) : working ? `${working} in progress` : blocked ? 'Work needs attention' : 'No active branches';
  return `<div class="fb-headline"><strong>${esc(summary)}</strong>${blocked ?
    `<span>${blocked} need attention${decisions ? ' · '+decisions+' awaiting your decision':''}</span>` : ''}</div>`;
}

const updated = new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
function rowMarkup(row, index) {
  const [id, title] = nameParts(row.branch);

  const action = row.decision_id && document.querySelector(`[data-entry="${Number(row.decision_id)}"]`) ? 'View decision' : row.routine ? 'Open history' : 'Open task list';
  return `<button type="button" class="fb-row" data-index="${index}" data-branch-key="${esc(key(row))}" title="${esc(row.branch)} · ${action}">
    <span class="fb-branch"><strong>${esc(id)}</strong> ${esc(title)}
      ${row.showProject ? `<small>${esc(row.project)}</small>` : ''}</span>
    <span class="fb-role">${esc(row.owner || row.label)}<small>${row.owner ? esc(row.label):''}</small></span>
    <span class="fb-detail">${esc(row.line)} ${row.findings ? findings(row.findings):''}</span>
    <span class="fb-time">${row.since ? `<time datetime="${esc(row.since)}" title="${esc(new Date(row.since).toLocaleString())}">${esc(updated.format(new Date(row.since)))}</time>` : '—'}
      <small>${action}</small></span></button>`;
}

export function drawBoard(container, all, crew, status) {
  const rows = workload(all,crew);
  const previous = container.querySelector('.fb-board');
  const expanded = new Map(Array.from(container.querySelectorAll('details[data-section]'), section=>[section.dataset.section,section.open]));
  const query = previous?.querySelector('input');
  const focus = container.contains(document.activeElement) ? document.activeElement : null;
  const selection = query && [query.selectionStart,query.selectionEnd];
  const scroll = container.scrollTop;
  const state = {stage:previous?.dataset.stage ?? '', group:previous?.dataset.group || ''};
  const ordered = Object.keys(groups);
  rows.sort((a,b)=>ordered.indexOf(a.group)-ordered.indexOf(b.group) ||
    (a.group==='queued' ? a.order-b.order : a.group==='merged' ? byTime(b)-byTime(a) : byTime(a)-byTime(b)));
  container.innerHTML = `<div class="fb-board fleet fleet-large">
    <div class="fb-top"><div>${headline(rows)}${status}</div>${plot(rows,state.stage)}</div>
    <div class="fb-toolbar"><div class="fb-filters"></div>
      <input type="search" placeholder="Find branch, worker or reason" aria-label="Find branch, worker or reason"></div>
    <div class="fb-list"></div></div>`;
  const board=container.firstElementChild;
  const input=board.querySelector('input');
  const list=board.querySelector('.fb-list');
  input.value=query?.value || '';
  function paint() {
    Object.assign(board.dataset,state);
    const term=input.value.trim().toLowerCase().replace(/[-_/]/g,' ');
    const matched=rows.filter(r=>(!state.stage || state.stage===r.stage) && r.search.includes(term));
    board.querySelectorAll('button[data-stage]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.stage===state.stage)));
    const buttons=[['',state.stage ? stages[state.stage]+' · Reset' : 'All'],...Object.entries(groups)];
    board.querySelector('.fb-filters').innerHTML=buttons.map(([group,label])=>
      `<button type="button" data-group="${group}" aria-pressed="${state.group===group && (group!=='' || !state.stage)}">${label} <b>${group ? matched.filter(r=>r.group===group).length : matched.length}</b></button>`).join('');
    const sections=[];
    for(const group of ordered) {
      if(state.group && state.group!==group) continue;
      const items=matched.filter(r=>r.group===group);
      if(!items.length) continue;
      const archived=['merged','queued'].includes(group);
      const expand=state.group || term || state.stage || (expanded.get(group) ?? !archived);
      sections.push(`<details data-section="${group}" ${expand?'open':''}><summary>${groups[group]} · ${items.length}</summary>
        <div class="fb-columns"><span>Branch</span><span>${group==='waiting'?'Waiting for':'Assignment'}</span><span>Recorded activity</span><span>Updated</span></div>
        ${expand ? items.map(r=>rowMarkup(r,r.index)).join('') : ''}</details>`);
    }
    list.innerHTML=sections.join('') || '<p role="status">No matching branches. Clear your search or select another stage.</p>';
  }
  rows.forEach((r,index)=>{r.index=index;});
  list.addEventListener('toggle',e=>{
    const section=e.target;
    if(!section.matches('details[data-section]') || !section.isConnected) return;
    const group=section.dataset.section;
    if(!state.group && !state.stage && !input.value) expanded.set(group,section.open);
    if(section.open && !section.querySelector('.fb-row')) {
      section.insertAdjacentHTML('beforeend',rows.filter(r=>r.group===group).map(r=>rowMarkup(r,r.index)).join(''));
    }
  },true);
  board.addEventListener('branch-filter',({detail})=>{
    state.stage=detail.stage || '';
    state.group=detail.group || '';
    input.value=detail.branch || '';
    paint();
    container.scrollTop=0;
  });
  input.oninput=()=>{paint();container.scrollTop=0;};
  board.onclick=e=>{
    const button=e.target.closest('button');
    if(!button) return;
    const {stage,group,index}=button.dataset;
    if(index!==undefined) {
      const row=rows[index];
      if(row.decision_id && document.querySelector(`[data-entry="${Number(row.decision_id)}"]`)) {
        goToCard(row.decision_id);
      } else if(row.routine) openHistory(row);
      else openTaskBoard();
      return;
    }
    if(stage!==undefined) {
      state.stage=state.stage===stage?'':stage;
      state.group='';
    } else if(group!==undefined) {
      state.group=group;
      if(!group) {state.stage='';input.value='';}
    }
    paint();
    if(group!==undefined) board.querySelector(`[data-group="${group}"]`).focus({preventScroll:true});
    container.scrollTop=0;
  };
  paint();
  if(focus===query && query) {input.focus({preventScroll:true});input.setSelectionRange(...selection);}
  else if(focus?.dataset.index) {
    const target=rows.find(r=>key(r)===focus.dataset.branchKey);
    if(target) list.querySelector(`[data-index="${target.index}"]`)?.focus({preventScroll:true});
  }
  else if(focus) {
    const field=focus.hasAttribute('data-stage')?'stage':focus.hasAttribute('data-group')?'group':null;
    if(field) board.querySelector(`button[data-${field}="${focus.dataset[field]}"]`)?.focus({preventScroll:true});
    if(focus.matches('summary')) list.querySelector(`[data-section="${focus.parentElement.dataset.section}"] summary`)?.focus({preventScroll:true});
  }
  container.scrollTop=scroll;
}
