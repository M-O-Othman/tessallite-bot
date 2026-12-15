// Replay only positions observed in the selected event window. A run enters
// the map on its first recorded transition. Counts never imply queue sizes.
import { key } from './process-graph.js';
import { words } from './flow.js';

export function runs(select,rows,project){
  const groups=new Map();
  for(const row of rows){
    if(!groups.has(row.run_id)) groups.set(row.run_id,[]);
    groups.get(row.run_id).push(row);
  }
  select.replaceChildren(new Option('All runs',''));
  for(const [id,group] of [...groups].sort((a,b)=>b[1].length-a[1].length)){
    const {branch,project:repo}=group[0];
    select.add(new Option((project?'':repo+' / ')+branch+' · #'+id+' · '+group.length+' steps',id));
  }
  select.disabled=!groups.size;
}

export function replayFrame(chart,model,events,index,summary,groups){
  const {label}=model;
  const positions=new Map(),traversals=new Map();
  const row=events[index];
  for(const event of events.slice(0,index+1)){
    positions.set(event.run_id,event);
    traversals.set(key(event),(traversals.get(key(event))||0)+1);
  }
  const totals=new Map(),buckets=new Map();
  for(const run of positions.values()){
    totals.set(run.next_event,(totals.get(run.next_event)||0)+1);
    const bucket=groups.find(g=>g.outcomes.includes(run.outcome))?.name||groups.at(-1)?.name;
    if(bucket) buckets.set(bucket,(buckets.get(bucket)||0)+1);
  }
  summary.textContent=[...buckets].map(([name,n])=>name+' '+n).join(' · ');
  const peak=Math.max(1,...traversals.values());
  for(const [id,edge] of model.links){
    const group=chart.querySelector(`[data-edge="${edge.index}"]`);
    const n=traversals.get(id)||0;
    group.classList.toggle('unseen',!n);
    group.classList.toggle('passing',id===key(row));
    group.querySelector('text').textContent=n;
    group.querySelector('path').setAttribute('stroke-width',2+6*Math.sqrt(n/peak));
    group.querySelector('title').textContent=label(edge.a.id)+' → '+label(edge.b.id)+' · '+n+' transitions so far';
  }
  [...model.nodes.keys()].forEach((name,i)=>{
    const group=chart.querySelector(`[data-node="${i}"]`);
    const n=totals.get(name)||0;
    const text=n?(n===1?'1 run':n+' runs')+' last seen here':'—';
    group.classList.remove('backlog','occupied','selected');
    group.classList.toggle('departing',row.event===name);
    group.classList.toggle('arrived',row.next_event===name);
    group.classList.toggle('seen',!!n);
    group.querySelector('text:last-child').textContent=text;
    group.querySelector('title').textContent=label(name)+' · '+text;
  });
  return [label(row.event),words(row.outcome),label(row.next_event)].join(' → ');
}
