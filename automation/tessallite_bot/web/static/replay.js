// Outcome animation is independent of the process chart. Both use the same
// bounded event feed, with one position per run, in recorded order.
import { api, projectDialog } from './common.js';
import { currentProject, projectReady } from './project-selector.js';
import { openHistory } from './loop-history.js';
import { iconButton } from './controls.js';
import { label } from './process-graph.js';

const template=document.getElementById('replayTemplate');
const timestamp=row=>new Date(row.utc).toLocaleString();

function player(dialog,signal,groups,rows){
  const get=s=>dialog.querySelector(s);
  const chart=get('.replay-chart'),range=get('input'),play=get('[data-play]');
  const latest=new Map(),dots=new Map(),groupOf=new Map();
  const still=document.getElementById('dashboard').classList.contains('still');
  dialog.classList.toggle('still',still);
  chart.style.setProperty('--groups',groups.length);
  const columns=groups.map((group,index)=>{
    group.outcomes.forEach(name=>groupOf.set(name,index));
    const section=document.createElement('section');
    const heading=document.createElement('span');
    heading.textContent=group.name;
    section.append(heading,document.createElement('strong'));
    chart.append(section);
    return section;
  });
  let index=0,timer;
  function stop(){
    clearTimeout(timer);timer=null;
    iconButton(play,'play','Play activity');
  }
  function show(i){
    index=i;
    latest.clear();
    for(const row of rows.slice(0,i+1)) latest.set(row.run_id,row);
    const row=rows[i];
    range.value=i+1;
    get('[data-position]').textContent=(i+1)+' / '+rows.length;
    get('time').textContent=timestamp(row);
    get('time').dateTime=row.utc;
    get('[data-branch]').textContent=row.branch;
    get('[data-change]').textContent=[row.event,row.outcome,row.next_event].map(label).join(' → ');
    range.setAttribute('aria-valuetext',timestamp(row)+' · '+row.branch+' · '+label(row.outcome));
    const counts=columns.map(()=>0);
    const bucket=r=>groupOf.get(r.outcome)??groups.length-1;
    for(const r of latest.values()) counts[bucket(r)]++;
    columns.forEach((section,j)=>{
      section.lastElementChild.textContent=counts[j];
      section.classList.toggle('current',bucket(row)===j);
    });
    for(const [id,dot] of dots) dot.hidden=!latest.has(id);
    const width=chart.clientWidth/groups.length;
    const top=Math.max(...columns.map(c=>c.offsetHeight))+8;
    const height=Math.max(1,chart.clientHeight-top-10);
    const across=Math.max(1,Math.ceil(Math.sqrt(Math.max(...counts)*width/height)));
    const spacing=Math.min(26,width/across,height/Math.ceil(Math.max(...counts)/across));
    const size=spacing*.64;
    const slots=columns.map(()=>0);
    for(const [id,r] of latest){
      if(!dots.has(id)){
        const dot=document.createElement('i');
        chart.append(dot);dots.set(id,dot);
      }
      const dot=dots.get(id);
      const j=bucket(r),slot=slots[j]++;
      const total=Math.min(across,counts[j]-Math.floor(slot/across)*across);
      const x=width*(j+.5)+(slot%across-(total-1)/2)*spacing-size/2;
      const y=top+Math.floor(slot/across)*spacing;
      dot.hidden=false;
      dot.title=r.branch+' · '+label(r.outcome);
      dot.classList.toggle('current',id===row.run_id);
      dot.style.width=size+'px';
      dot.style.transform=`translate(${x}px,${y}px)`;
    }
  }
  function advance(){
    if(index===rows.length-1){stop();return;}
    iconButton(play,'pause','Pause activity');
    timer=setTimeout(()=>{show(index+1);advance();},Number(get('[data-pace]').value));
  }
  get('[data-status]').textContent=`${rows.length} outcomes · ${new Set(rows.map(r=>r.run_id)).size} runs. Each dot shows one run’s latest recorded outcome in this window.`;
  get('[data-player]').hidden=false;
  get('[data-start]').textContent=timestamp(rows[0]);
  get('[data-end]').textContent=timestamp(rows.at(-1));
  range.max=rows.length;
  range.oninput=()=>{stop();show(Number(range.value)-1);};
  play.onclick=()=>{if(timer){stop();return;}if(index===rows.length-1)show(0);advance();};
  get('[data-next]').onclick=()=>{stop();show(Math.min(index+1,rows.length-1));};
  get('[data-back]').onclick=()=>{stop();show(Math.max(0,index-1));};
  get('[data-history]').onclick=()=>{stop();openHistory(rows[index]);};
  iconButton(get('[data-next]'),'next');
  iconButton(get('[data-back]'),'prev');
  const observer=new ResizeObserver(()=>show(index));
  observer.observe(chart);
  signal.addEventListener('abort',()=>{stop();observer.disconnect();});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();},{signal});
  show(0);
  if(still)stop();else advance();
}

document.getElementById('replayOpen').onclick=async()=>{
  if(!projectReady())return;
  const dialog=template.content.querySelector('dialog').cloneNode(true);
  document.body.append(dialog);
  const {signal}=projectDialog(dialog);
  const process=document.querySelector('#flowHome [data-process]');
  process?.dispatchEvent(new Event('suspend'));
  signal.addEventListener('abort',()=>process?.dispatchEvent(new Event('unsuspend')));
  dialog.showModal();
  const query=new URLSearchParams({events:dialog.dataset.limit});
  if(currentProject())query.set('project',currentProject());
  const status=dialog.querySelector('[data-status]');
  try{
    const [rows,groups]=await Promise.all([api('/api/operations/replay?'+query,{signal}),api('/static/replay-outcomes.json',{signal})]);
    if(signal.aborted)return;
    if(!rows.length){status.textContent='No recorded activity for this selection.';return;}
    player(dialog,signal,groups,rows);
  }catch(error){if(!signal.aborted)status.textContent='Cannot load recorded activity. '+error.message;}
};
