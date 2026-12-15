// The replay window stays fixed while current assignments refresh independently.
import { api, esc } from './common.js';
import { words } from './flow.js';
import { openHistory } from './loop-history.js';

import { icon, iconButton } from './controls.js';
import { runs, replayFrame } from './flow-timeline.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { graph, paint, key } from './process-graph.js';

const timestamp=row=>new Date(row.utc).toLocaleString();
const identity=r=>JSON.stringify([r.project,r.branch]);
const dashboard=document.getElementById('dashboard');
export async function startProcess(host,project,signal,current,{expand,reload}) {
  const limit=document.getElementById('replayTemplate').content.querySelector('dialog').dataset.limit;
  const query=new URLSearchParams({events:limit});
  if(project) query.set('project',project);
  let error='';
  const [history,config,groups]=await Promise.all([
    api('/api/operations/replay?'+query,{signal}).catch(err=>{error=err.message;return [];}),
    api('/api/scenarios'+(project?'?project='+encodeURIComponent(project):''),{signal}).catch(()=>({definitions:[]})),
    api('/static/replay-outcomes.json',{signal}).catch(()=>[])
  ]);
  if(signal.aborted) return;
  host.innerHTML=`<div class="process-bar process-head">
    <select data-routine aria-label="Routine"></select>
    <strong data-count></strong><button data-backlog></button>
    <button data-current hidden>Current assignments</button>
    <span data-transition hidden></span>
    <button data-expand aria-haspopup="dialog" aria-label="Explore loop flowchart" title="Explore loop flowchart">${icon('expand')}<span>Explore loop flowchart</span></button>
    <button data-refresh>Refresh history</button></div>
    <div class="process-work"><div class="process-chart"></div>
      <aside><div class="process-bar"><strong>Inspect activity</strong><button data-reset>Clear selection</button></div>
      <input type="search" placeholder="Find a branch" aria-label="Find a branch">
      <div data-detail></div></aside></div>
    <div class="process-bar process-foot">
      <select data-run aria-label="Choose a recorded run"></select>
      <button data-prev>Previous transition</button><button data-play>Play recorded flow</button><button data-next>Next transition</button>
      <input type="range" min="0" value="0" aria-label="Recorded transition">
      <span data-index></span><select data-speed aria-label="Playback speed">
        <option value="0.5">0.5×</option><option selected value="1">1×</option><option value="2">2×</option>
      </select><button data-caption></button>
    </div><p data-summary></p><p data-window></p>`;
  const get=s=>host.querySelector(s);
  const select=get('[data-routine]'),play=get('[data-play]'),range=get('[type=range]');
  const chart=get('.process-chart'),detail=get('[data-detail]'),search=get('[type=search]');
  const backlog=get('[data-backlog]');
  const label=id=>model.label(id);
  let rows=[],active=[],model,index=0,frame,progress=0,signature,focus=null,filtered=[];
  const run=get('[data-run]'),back=get('[data-current]'),transition=get('[data-transition]');
  const summary=get('[data-summary]');
  let automatic=false,replaying=false,suspended=false;
  for(const [attr,name] of Object.entries({refresh:'refresh',prev:'prev',next:'next',play:'play'}))
    iconButton(get('[data-'+attr+']'),name);
  back.textContent=document.body.classList.contains('snapshot')?'Back to snapshot':'Back to current';
  function stop(){
    cancelAnimationFrame(frame);
    frame=null;
    iconButton(play,'play','Play recorded flow');
  }
  function pause(){automatic=false;stop();}
  function visible(){return !suspended && !document.hidden && !!host.getClientRects().length;}
  function move(){
    const path=get('.passing path'),dot=get('.process-chart circle');
    if(!path || !dot) return;
    const point=path.getPointAtLength(path.getTotalLength()*progress);
    dot.setAttribute('visibility','visible');
    dot.setAttribute('cx',point.x);
    dot.setAttribute('cy',point.y);
  }
  function present(){
    const row=filtered[index];
    range.max=filtered.length;
    range.value=replaying?index+1:0;
    get('[data-index]').textContent=(replaying?index+1:0)+' / '+filtered.length;
    for(const button of host.querySelectorAll('.process-foot button,input[type=range],[data-speed]')) button.disabled=!row;
    host.classList.toggle('replaying',replaying);
    get('[data-count]').hidden=replaying;
    back.hidden=transition.hidden=!replaying;
    summary.hidden=!replaying;
    const caption=get('[data-caption]');
    caption.disabled=!row;
    if(!replaying || !row){
      caption.textContent=error?'History unavailable':row?'Play recorded flow':'No recorded steps';
      caption.title=error;
      range.setAttribute('aria-valuetext','Before playback');
      return;
    }
    const text=replayFrame(chart,model,filtered,index,summary,groups);
    transition.textContent=text;
    transition.title=text;
    const time=timestamp(row);
    caption.textContent=time+' · '+row.branch;
    caption.title='Open history · '+row.branch+' · '+time;
    range.setAttribute('aria-valuetext',time+' · '+row.branch+' · '+text);
    detail.querySelectorAll('[data-turn]').forEach(button=>{
      const selected=Number(button.dataset.turn)===index;
      button.setAttribute('aria-current',String(selected));
      if(selected && detail.clientHeight && (button.offsetTop-detail.scrollTop<0 ||
          button.offsetTop+button.offsetHeight>detail.scrollTop+detail.clientHeight))
        detail.scrollTop=button.offsetTop-detail.clientHeight/2;
    });
    move();
  }
  function showRecording(filter=null){
    replaying=true;
    focus=null;
    highlight();
    search.value='';
    detail.replaceChildren();
    const heading=document.createElement('h3');
    heading.textContent=filter?.step?label(filter.step):filter?.path?JSON.parse(filter.path).map(label).join(' → '):'Recorded transitions';
    if(filter){
      const all=document.createElement('button');
      all.textContent='All transitions';
      all.onclick=()=>{showRecording();present();};
      detail.append(all);
    }
    detail.append(heading);
    filtered.forEach((row,i)=>{
      if(filter?.step && row.event!==filter.step && row.next_event!==filter.step) return;
      if(filter?.path && key(row)!==filter.path) return;
      const button=document.createElement('button');
      button.dataset.turn=i;
      button.title=timestamp(row)+' · '+words(row.outcome);
      button.textContent=(i+1)+' · '+row.branch+' · '+label(row.event)+' → '+label(row.next_event);
      button.onclick=()=>seek(i);
      detail.append(button);
    });
  }
  function restore(){
    pause();replaying=false;index=0;progress=0;
    filtered=rows;run.value='';focus=null;search.value='';
    paint(chart,model,active);present();inspect();
  }
  back.onclick=restore;
  run.onchange=()=>{
    if(!run.value){restore();return;}
    replaying=false;
    filtered=rows.filter(r=>run.value==='branch'?identity(r)===run.selectedOptions[0].dataset.identity:String(r.run_id)===run.value);
    seek(0);progress=0;move();
  };
  function resume(){
    if(frame || !visible() || !filtered.length || !automatic) return;
    iconButton(play,'pause','Pause playback');
    let last=performance.now();
    function tick(time){
      progress+=(time-last)*Number(get('[data-speed]').value)/Number(host.dataset.duration);
      last=time;
      if(progress>=1){
        if(index===filtered.length-1){progress=1;move();pause();return;}
        progress=0;index++;present();
      } else move();
      frame=requestAnimationFrame(tick);
    }
    frame=requestAnimationFrame(tick);
  }
  host.addEventListener('suspend',()=>{suspended=true;stop();},{signal});
  host.addEventListener('unsuspend',()=>{suspended=false;resume();},{signal});
  function visibility(){if(!visible()) stop();else resume();}
  for(const [target,type] of [[document,'visibilitychange'],[window,'workspace:page'],[host,'visibility']])
    target.addEventListener(type,visibility,{signal});
  signal.addEventListener('abort',stop);
  dashboard.addEventListener('motionchange',()=>{if(dashboard.classList.contains('still')) pause();},{signal});
  play.onclick=()=>{
    if(frame){pause();return;}
    if(!replaying || !detail.querySelector('[data-turn]')) showRecording();
    if(progress>=1){index=(index+1)%filtered.length;progress=0;}
    present();
    automatic=true;resume();
  };
  function seek(i){
    pause();
    if(!replaying) showRecording();
    index=i;progress=1;present();
  }
  range.oninput=()=>Number(range.value)?seek(Number(range.value)-1):restore();
  get('[data-next]').onclick=()=>seek(replaying?(index+1)%filtered.length:0);
  get('[data-prev]').onclick=()=>seek((index+filtered.length-1)%filtered.length);
  get('[data-expand]').onclick=expand;
  get('[data-refresh]').onclick=reload;
  get('[data-caption]').onclick=()=>{
    if(!replaying){play.click();return;}
    pause();openHistory(filtered[index]);
  };
  function inspect(){
    const node=focus?.step;
    const edge=model.links.get(focus?.path);
    const here=active.filter(r=>(!node || node===r.step) && !edge);
    const past=(edge?.rows||rows).filter(r=>!node || node===r.event || node===r.next_event);
    const counts=new Map();
    for(const r of past) counts.set(r.outcome,(counts.get(r.outcome)||0)+1);
    const title=node?label(node):edge?label(edge.a.id)+' → '+label(edge.b.id):'All branches';
    detail.innerHTML=`<h3>${esc(title)}</h3>
      <p>${edge?'':here.length+' here · '}${past.length} transitions · ${new Set(past.map(r=>r.run_id)).size} runs</p>
      <p>${[...counts].map(([name,n])=>esc(words(name))+' '+n).join(' · ')}</p>`;
    const selectedNode=model.nodes.get(node);
    if(selectedNode?.step){
      const {step,tool}=selectedNode;
      const routes=Object.entries(step.outcomes).map(([result,to])=>esc(words(result))+' → '+esc(label(to)));
      detail.insertAdjacentHTML('beforeend',`<strong>${esc(tool?.label||words(step.tool))}</strong>
        <p>${routes.join('<br>')}</p><details><summary>Task instructions</summary>${esc(step.task)}</details>`);
    }
    if(edge) detail.insertAdjacentHTML('beforeend',`<p>${edge.outcomes.size?
      'Configured outcomes · '+[...edge.outcomes].map(o=>esc(words(o))).join(', '):'Recorded path only'}</p>`);
    const entries=new Map();
    for(const r of [...here,...past.slice().reverse()]){
      if(!entries.has(identity(r))) entries.set(identity(r),r);
    }
    const term=search.value.trim().toLowerCase();
    for(const [id,r] of entries){
      if(!r.branch.toLowerCase().includes(term))continue;
      const item=document.createElement('div');
      item.className='process-record';
      const description=r.step?[r.bot,r.line,r.next_check && 'Next check '+new Date(r.next_check).toLocaleString()].filter(Boolean).join(' · '):words(r.outcome)+' · '+timestamp(r);
      const bot=r.bot && current()?.bots?.find(b=>b.id===r.bot);
      item.innerHTML=`${bot?botAvatarMarkup(bot.id,bot.avatar,bot.name):''}<strong>${esc(project?r.branch:r.project+' / '+r.branch)}</strong><p>${esc(description)}</p>
        <button data-trace>Follow branch</button><button data-history>History</button>`;
      item.querySelector('[data-history]').onclick=()=>{pause();openHistory(r);};
      const trace=item.querySelector('[data-trace]');
      trace.hidden=!rows.some(event=>identity(event)===id);
      trace.onclick=()=>choose({branch:id});
      detail.append(item);
    }
    hydrateBotAvatars(detail);
    if(!detail.querySelector('.process-record')) detail.insertAdjacentHTML('beforeend','<p>No matching branches.</p>');
  }
  function highlight(){
    for(const [name,l] of model.links){
      const group=get(`[data-edge="${l.index}"]`);
      const match=name===focus?.path || l.a.id===focus?.step || l.b.id===focus?.step;
      group.classList.toggle('dimmed',!!focus && !match);
      group.classList.toggle('selected',match);
    }
    [...model.nodes.keys()].forEach((name,i)=>get(`[data-node="${i}"]`).classList.toggle('selected',name===focus?.step));
  }
  function choose(next){
    if(replaying && next){
      pause();showRecording(next);present();expand();
      if(!detail.querySelector('[data-turn]')) detail.append('No matching transitions in this recording.');
      return;
    }
    if(replaying) restore();
    if(next?.branch){
      filtered=rows.filter(r=>identity(r)===next.branch);
      const ids=new Set(filtered.map(r=>r.run_id));
      if(ids.size===1) run.value=String(filtered[0].run_id);
      else {
        run.querySelector('[value="branch"]')?.remove();
        run.add(new Option(filtered[0].branch,'branch'));
        run.value='branch';
        run.selectedOptions[0].dataset.identity=next.branch;
      }
      seek(0);progress=0;move();expand();return;
    }
    focus=next;search.value='';
    highlight();inspect();
    if(next) expand();
    detail.scrollTop=0;
  }
  get('[data-reset]').onclick=()=>choose(null);
  search.oninput=inspect;
  function pick(event){
    const group=event.target.closest('[data-node],[data-edge]');
    if(!group)return;
    if(group.hasAttribute('data-node')) choose({step:[...model.nodes.keys()][group.dataset.node]});
    else choose({path:[...model.links.keys()][group.dataset.edge]});
  }
  chart.onclick=pick;
  chart.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();pick(e);}};
  function update(data,reset=false){
    const live=(data?.loop||[]).filter(r=>r.step && r.tone!=='done');
    const ids=new Set([...live.map(r=>r.routine),...history.map(r=>r.routine),...config.definitions.map(d=>d.id)]);
    for(const id of ids) if(![...select.options].some(o=>o.value===id)) select.add(new Option(words(id),id));
    const id=select.value;
    select.hidden=!id;
    const next=live.filter(r=>r.routine===id);
    const value=JSON.stringify([id,next]);
    if(signature===value && !reset)return;
    signature=value;
    if(reset){pause();replaying=false;index=0;progress=0;focus=null;search.value='';}
    active=next;
    rows=history.filter(r=>r.routine===id);
    if(reset){filtered=rows;runs(run,rows,project);}
    const definition=config.definitions.find(d=>d.id===id);
    model=graph(rows,active,definition,config.tools);
    paint(chart,model,active);
    const waiting=active.filter(r=>r.tone==='waiting');
    const queues=new Map();
    for(const r of waiting) queues.set(r.step,(queues.get(r.step)||0)+1);
    const largest=[...queues].sort((a,b)=>b[1]-a[1])[0];
    backlog.hidden=!largest;
    if(largest){
      backlog.textContent=largest[1]+' waiting · '+label(largest[0]);
      backlog.onclick=()=>choose({step:largest[0]});
    }
    const repeats=rows.length-new Set(rows.map(r=>JSON.stringify([r.run_id,r.event]))).size;
    const runCount=new Set(rows.map(r=>r.run_id)).size;
    get('[data-count]').textContent=(definition?'':'Recorded paths only · ')+`${runCount} run${runCount===1?'':'s'} · ${repeats} repeat step${repeats===1?'':'s'}`;
    const windowText=rows.length?`Recorded playback · ${timestamp(rows[0])} – ${timestamp(rows.at(-1))} · Line counts include repeat visits. Dashed paths have no recorded activity. Select a step to see all exits.`:'No recorded transitions in this window.';
    get('[data-window]').textContent=error?'History unavailable. '+error:windowText;
    present();if(!replaying){highlight();inspect();}
  }
  select.onchange=()=>update(current(),true);
  update(current(),true);
  return update;
}
