import {botAvatarMarkup,hydrateBotAvatars} from './avatars.js';
// The definition owns routing. Canvas coordinates are browser preferences only.
import { esc } from './common.js';
import { words } from './flow.js';

export function createCanvas({host, select, connect, add}) {
  const viewport = host.querySelector('.loop-viewport');
  const plane = host.querySelector('.loop-plane');
  const world = host.querySelector('.loop-world');
  const links = host.querySelector('svg');
  const prompt = host.querySelector('[data-instruction]');
  const dock = host.querySelector('[data-targets]');
  const positions = new Map();
  const nodes = new Map();
  let definition, pending, gesture, key, active;
  let zoom=1;
  const css = name=>parseFloat(getComputedStyle(host).getPropertyValue(name));
  const margin=css('--loop-gap');
  const nodeWidth=css('--loop-width');
  const clamp = n=>Math.max(margin,n);
  const position = event=>positions.get(event);
  const source = ()=>nodes.get(pending?.event)?.querySelectorAll('[data-output]')[pending?.index];
  function remember(id) {
    if(id) key='routine-layout/'+id;
    if(!key) return;
    try { localStorage.setItem(key,JSON.stringify([...positions])); } catch {}
  }
  function reset(id) {
    key=id ? 'routine-layout/'+id : null;
    positions.clear();
    zoom=1;
    pending=null;
    if(key) try {
      for(const [event,p] of JSON.parse(localStorage.getItem(key)||'[]')) {
        if(Number.isFinite(p.x) && Number.isFinite(p.y)) positions.set(event,p);
      }
    } catch { positions.clear(); }
  }
  function arrange() {
    positions.clear();
    const byName=new Map(definition.steps.map(s=>[s.event,s]));
    let top=margin;
    const stride=nodeWidth+margin*2;
    for(const root of [definition.start_event,definition.policy?.integration_start_event,...byName.keys()]) {
      if(!byName.has(root) || positions.has(root)) continue;
      const queue=[[root,0]];
      const bottom=[];
      for(const [event,depth] of queue) {
        if(positions.has(event)) continue;
        const y=bottom[depth] || top;
        positions.set(event,{x:margin+stride*depth,y});
        bottom[depth]=y+nodes.get(event).offsetHeight+margin*2;
        for(const target of Object.values(byName.get(event).outcomes)) {
          if(byName.has(target) && !positions.has(target)) queue.push([target,depth+1]);
        }
      }
      top=Math.max(...bottom.filter(Boolean));
    }
  }
  function size() {
    let w=0,h=0;
    for(const [event,node] of nodes) {
      const p=position(event);
      node.style.transform=`translate(${p.x}px,${p.y}px)`;
      w=Math.max(w,p.x+nodeWidth+margin*2);
      h=Math.max(h,p.y+node.offsetHeight+margin*2);
    }
    world.style.width=w+'px'; world.style.height=h+'px';
    world.style.transform=`scale(${zoom})`;
    plane.style.width=w*zoom+'px'; plane.style.height=h*zoom+'px';
    host.querySelector('[data-zoom]').textContent=Math.round(zoom*100)+'%';
    return {w,h};
  }
  function fit(readable=false) {
    const {w,h}=size();
    if(!viewport.clientWidth) return;
    zoom=Math.max(css(readable?'--loop-readable':'--loop-min'),Math.min(1,viewport.clientWidth/w,viewport.clientHeight/h));
    size();
    viewport.scrollTo(0,0);
  }
  function point(button,right) {
    const b=button.getBoundingClientRect(),origin=world.getBoundingClientRect();
    return {x:((right?b.right:b.left)-origin.left)/zoom,y:(b.top+b.height/2-origin.top)/zoom};
  }
  function path(a,b,from,to) {
    if(b.x>a.x+margin) {
      const mid=(a.x+b.x)/2;
      return `M${a.x} ${a.y} C${mid} ${a.y} ${mid} ${b.y} ${b.x} ${b.y}`;
    }
    const y=Math.min(position(from).y,position(to).y)-margin*.65;
    const r=a.x+margin*.6,l=b.x-margin*.6;
    return `M${a.x} ${a.y} Q${r} ${a.y} ${r} ${a.y-10} V${y+10} Q${r} ${y} ${r-10} ${y} H${l+10} Q${l} ${y} ${l} ${y+10} V${b.y-10} Q${l} ${b.y} ${b.x} ${b.y}`;
  }
  function wires(cursor) {
    const paths=[];
    for(const [event,node] of nodes) {
      for(const output of node.querySelectorAll('[data-output]')) {
        const target=output.dataset.to;
        if(!nodes.has(target)) continue;
        const a=point(output.closest('.route-edit'),true),b=point(nodes.get(target).querySelector('[data-input]'),false);
        const cls=active===event || active===target ? 'focus-wire' : '';
        paths.push(`<path class="${cls}" d="${path(a,b,event,target)}" marker-end="url(#loopArrow)"/>`);
      }
    }
    if(cursor && source()) {
      const a=point(source().closest('.route-edit'),true);
      paths.push(`<path class="preview-wire" d="M${a.x} ${a.y} L${cursor.x} ${cursor.y}"/>`);
    }
    links.querySelector('g').innerHTML=paths.join('');
  }
  function choose(button) {
    const event=button.closest('[data-node]').dataset.node;
    pending={event,index:Number(button.dataset.output),name:button.dataset.name};
    update();
  }
  function update() {
    world.querySelectorAll('.connecting').forEach(n=>n.classList.remove('connecting'));
    source()?.classList.add('connecting');
    dock.hidden=!pending;
    prompt.textContent=pending ? words(pending.name)+' → choose a step or ending' : host.dataset.hint;
    wires();
  }
  function finish(target) {
    const link=pending;
    pending=null;
    if(link && target!==undefined) connect(link.event,link.name,target);
    else update();
  }
  function render(draft,tools,selected) {
    definition=draft;
    active=selected;
    pending=null;
    const first=!nodes.size || !positions.size;
    nodes.forEach(n=>n.remove()); nodes.clear();
    for(const step of draft.steps) {
      const node=document.createElement('article');
      node.className='loop-node';
      node.classList.toggle('selected',step.event===selected);
      node.dataset.node=step.event;
      const tool=tools.tools.find(t=>t.id===step.tool);
      const decision=tool?.adapter==='chief_of_staff';
      node.classList.toggle('decision',decision);
      const start=step.event===draft.start_event?'Start':step.event===draft.policy?.integration_start_event?'Integration start':'';
      const outputs=Object.entries(step.outcomes).map(([name,to],index)=>{
        const destination=tools.terminals[to] || words(to) || 'Connect';
        return `<div class="route-edit"><button type="button" data-output="${index}" data-name="${esc(name)}" data-to="${esc(to)}"
          class="${!to?'unlinked':tools.terminals[to]?'terminal':''}" title="${esc(words(name)+' → '+destination)}">
          <span>${esc(words(name))}</span><small>${esc(destination)}</small></button>
          <button type="button" data-insert="${esc(name)}" title="Insert a step or condition" aria-label="Insert after ${esc(words(name))}">+</button></div>`;
      }).join('');
      node.innerHTML=`<button type="button" data-input aria-pressed="${step.event===selected}" title="Select or drag ${esc(step.event)}">
        <small>${tool?botAvatarMarkup(tool.id,null,tool.label,'tools'):''}${esc([start,decision?'Decision':tool?.label || step.tool || 'Choose a tool'].filter(Boolean).join(' · '))}</small>
        <strong>${esc(words(step.event))}</strong></button>
        ${outputs || (step.tool || draft.steps.length>1?'<button type="button" data-configure>Configure outcomes</button>':'<button type="button" data-configure>+ Choose an action</button>')}`;
      nodes.set(step.event,node);
      world.append(node);
    }
    hydrateBotAvatars(world);
    for(const event of positions.keys()) if(!nodes.has(event)) positions.delete(event);
    if(!positions.size) arrange();
    for(const [event] of nodes) if(!positions.has(event)) {
      const x=Math.max(...[...positions.values()].map(p=>p.x),0)+nodeWidth+2*margin;
      positions.set(event,{x,y:margin});
    }
    if(first) fit(true); else size();
    update();
  }
  function reveal(event) {
    const list=host.querySelector('#stepList');
    if(!list.hidden){
      [...list.children].find(row=>row.dataset.event===event)?.scrollIntoView({block:'nearest'});
      return;
    }
    nodes.get(event)?.scrollIntoView({block:'nearest',inline:'nearest'});
  }
  function move(event,x,y) {
    positions.set(event,{x:clamp(x),y:clamp(y)});
    size(); wires();
  }
  let pan;
  viewport.addEventListener('pointerdown',e=>{
    if(e.button!==0 || e.target.closest('[data-node]')) return;
    pan={id:e.pointerId,x:e.clientX+viewport.scrollLeft,y:e.clientY+viewport.scrollTop};
    viewport.setPointerCapture(e.pointerId);
    viewport.classList.add('panning');
  });
  viewport.addEventListener('pointermove',e=>{
    if(pan?.id!==e.pointerId) return;
    viewport.scrollTo(pan.x-e.clientX,pan.y-e.clientY);
  });
  viewport.addEventListener('lostpointercapture',e=>{
    if(pan?.id!==e.pointerId) return;
    pan=null;
    viewport.classList.remove('panning');
  });
  world.addEventListener('pointerdown',e=>{
    const button=e.target.closest('[data-input],[data-output]');
    if(!button || e.button!==0) return;
    const event=button.closest('[data-node]').dataset.node;
    gesture={event,button,id:e.pointerId,x:e.clientX,y:e.clientY,base:position(event),link:button.hasAttribute('data-output')};
    button.setPointerCapture(e.pointerId);
  });
  world.addEventListener('pointermove',e=>{
    if(gesture?.id!==e.pointerId) return;
    const g=gesture,dx=e.clientX-g.x,dy=e.clientY-g.y;
    if(!g.drag && Math.hypot(dx,dy)<css('--loop-slop')) return;
    if(!g.drag && g.link) choose(g.button);
    g.drag=true;
    if(g.link) {
      const rect=world.getBoundingClientRect();
      wires({x:(e.clientX-rect.left)/zoom,y:(e.clientY-rect.top)/zoom});
    } else move(g.event,g.base.x+dx/zoom,g.base.y+dy/zoom);
  });
  world.addEventListener('pointercancel',()=>{gesture=null;finish();});
  world.addEventListener('pointerup',e=>{
    const g=gesture;
    gesture=null;
    if(!g?.drag) return;
    const suppress=event=>event.stopPropagation();
    g.button.addEventListener('click',suppress,{once:true});
    setTimeout(()=>g.button.removeEventListener('click',suppress),0);
    if(!g.link) {remember();return;}
    const target=document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-node]');
    if(target) finish(target.dataset.node);
    else update();
  });
  world.addEventListener('click',e=>{
    const node=e.target.closest('[data-node]');
    if(!node) {finish();return;}
    if(e.target.closest('[data-configure]') && !pending && definition.steps.length===1 && !definition.steps[0].tool){add();return;}
    const insert=e.target.closest('[data-insert]');
    if(insert){finish();add({event:node.dataset.node,name:insert.dataset.insert});return;}
    const output=e.target.closest('[data-output]');
    if(output) {choose(output);return;}
    if(pending) finish(node.dataset.node);
    else select(node.dataset.node);
  });
  host.addEventListener('keydown',e=>{
    if(e.key==='Escape') finish();
    if(!e.target.matches('[data-input]') || !e.altKey || !e.key.startsWith('Arrow')) return;
    e.preventDefault();
    const event=e.target.closest('[data-node]').dataset.node;
    const p=position(event);
    move(event,p.x+margin*((e.key==='ArrowRight')-(e.key==='ArrowLeft')),
      p.y+margin*((e.key==='ArrowDown')-(e.key==='ArrowUp')));
    remember(); reveal(event);
  });
  host.querySelector('[data-arrange]').onclick=()=>{arrange();fit();update();remember();};
  host.querySelector('[data-zoom]').onclick=()=>{fit();wires();};
  for(const button of host.querySelectorAll('[data-scale]')) button.onclick=()=>{
    zoom=Math.min(css('--loop-max'),Math.max(css('--loop-min'),zoom+Number(button.dataset.scale)));
    size();wires();
  };
  dock.onclick=e=>{
    const button=e.target.closest('button');
    if(!button) return;
    if(button.hasAttribute('data-add')) {const link=pending;pending=null;add(link);}
    else finish(button.dataset.end);
  };
  new ResizeObserver(()=>{if(definition && viewport.clientWidth){size();wires();}}).observe(viewport);
  return {render,reset,reveal,remember,arrange(){arrange();fit(true);update();remember();},highlight(event){
    for(const [name,node] of nodes) node.classList.toggle('tracing',name===event);
    if(event) reveal(event);
  },rename(from,to){
    if(positions.has(from)){positions.set(to,position(from));positions.delete(from);}
  }};
}
