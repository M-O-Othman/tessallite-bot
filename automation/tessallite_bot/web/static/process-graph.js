import { pictureUrl } from './avatars.js';
import { esc } from './common.js';
import { words, ENDS } from './flow.js';
export const label=id=>Object.hasOwn(ENDS,id)?ENDS[id]:words(id);
export const key=row=>JSON.stringify([row.event,row.next_event]);
const centre=(x,y)=>`translate(${x} ${y})`;

export function graph(events,active,definition,tools=[]) {
  const nodes=new Map(),links=new Map();
  const start=definition?.start_event,integration=definition?.policy?.integration_start_event;
  function node(id) {
    if(!nodes.has(id)) nodes.set(id,{id,out:[],visits:0,name:label(id)});
    return nodes.get(id);
  }
  function connect(row) {
    const a=node(row.event),b=node(row.next_event);
    if(!links.has(key(row))) {
      const edge={a,b,rows:[],outcomes:new Set(),index:links.size};
      links.set(key(row),edge);
      a.out.push(edge);
    }
    return links.get(key(row));
  }
  // The definition owns the topology. A recording may also contain retired routes.
  for(const step of definition?.steps||[]) {
    const n=node(step.event);
    n.step=step;
    n.tool=tools.find(t=>t.id===step.tool);
    if(n.tool?.adapter==='chief_of_staff' && n.id.startsWith('chief_assesses_'))
      n.name=words(n.id.slice('chief_assesses_'.length))+' assessment';
    if(n.tool?.adapter==='gpt_bridge' && /review/i.test(n.tool.label)){
      n.name=n.id===integration?'Integration review':n.id===start && integration?'Branch review':n.tool.label;
    }
    for(const [outcome,next_event] of Object.entries(step.outcomes))
      connect({event:n.id,next_event}).outcomes.add(outcome);
  }
  for(const row of events) {
    const edge=connect(row);
    edge.a.visits++;
    edge.rows.push(row);
  }
  for(const row of active) node(row.step);
  const bands=[];
  const ends=[...nodes.values()].filter(n=>n.id.startsWith('$'));
  for(const root of [nodes.get(start),nodes.get(integration),...nodes.values()]) {
    if(!root || root.band || ends.includes(root)) continue;
    const band={cols:[]};
    bands.push(band);
    root.band=band;
    root.level=0;
    const queue=[root];
    for(const a of queue) {
      (band.cols[a.level]??=[]).push(a);
      for(const {b} of a.out) if(!b.band && !ends.includes(b)) {
        b.level=a.level+1;
        b.band=band;
        queue.push(b);
      }
    }
  }
  let top=0;
  const columns=Math.max(0,...bands.map(b=>b.cols.length));
  for(const band of bands) {
    const depth=Math.max(...band.cols.map(c=>c.length));
    band.lane=top+16;
    for(const col of band.cols) col.forEach((n,i)=>{
      n.x=125+n.level*310;
      n.y=top+72+(i+(depth-col.length)/2)*100;
    });
    top+=depth*100+24;
  }
  const height=Math.max(top,ends.length*96);
  // Keep the busiest exits aligned with their source steps.
  const exitY=n=>[...links.values()].filter(l=>l.b===n && l.rows.length)
    .sort((a,b)=>b.rows.length-a.rows.length)[0]?.a.y??height;
  ends.sort((a,b)=>exitY(a)-exitY(b));
  ends.forEach((n,i)=>{
    n.level=columns;
    n.x=125+columns*310;
    n.y=height/2+(i-(ends.length-1)/2)*96;
    const incoming=[...links.values()].filter(edge=>edge.b===n);
    if(incoming.length && !incoming.some(edge=>edge.rows.length)){
      const distance=({a})=>Math.hypot(a.x-n.x,a.y-n.y);
      incoming.sort((a,b)=>distance(a)-distance(b))[0].showExit=true;
    }
  });
  for(const edge of links.values()) {
    const {a,b}=edge;
    if(b.level===a.level && a!==b){
      const dir=Math.sign(b.y-a.y);
      edge.d=`M${a.x} ${a.y+dir*32} V${b.y-dir*39}`;
      edge.mid=centre(a.x,(a.y+b.y)/2);
    } else if(b.level<=a.level){
      const y=a.band.lane,x1=a.x+54,x2=b.x-54;
      edge.d=`M${x1} ${a.y-32} V${y+16} Q${x1} ${y} ${x1-16} ${y} H${x2+16} Q${x2} ${y} ${x2} ${y+16} V${b.y-38}`;
      edge.mid=centre((x1+x2)/2,y);
    } else if(b.level>a.level+1){
      const y=a.band.lane+18;
      const x1=a.x+124,x2=b.x-128;
      edge.d=`M${a.x+103} ${a.y} H${x1} V${y} H${x2} V${b.y} H${b.x-109}`;
      edge.mid=centre(x2,(y+b.y)/2);
    } else {
      const mid=(a.x+b.x)/2;
      edge.d=`M${a.x+103} ${a.y} C${mid} ${a.y} ${mid} ${b.y} ${b.x-109} ${b.y}`;
      edge.mid=centre(mid,(a.y+b.y)/2);
    }
  }
  return {nodes,links,width:250+310*Math.max(0,columns-(ends.length?0:1)),height,
    label:id=>nodes.get(id)?.name||label(id)};
}

export function paint(host,model,active) {
  const {width,height,links,nodes,label}=model;
  if(!nodes.size){host.textContent='No transitions or current branches for this routine.';return;}
  const peak=Math.max(1,...Array.from(links.values(),l=>l.rows.length));
  const edges=Array.from(links.values(),({a,b,d,mid,rows,index,showExit,outcomes:routes})=>{
    const outcomes=[...new Set([...routes,...rows.map(r=>r.outcome)].map(words))].join(', ');
    return `<g data-edge="${index}" class="${!routes.size?'historic':!rows.length?(b.id.startsWith('$') && !showExit?'idle exit':'idle'):''}" tabindex="0" role="button">
      <title>${esc(label(a.id))} → ${esc(label(b.id))} · ${rows.length} transitions · ${esc(outcomes)}</title>
      <path d="${d}" stroke-width="${2+6*Math.sqrt(rows.length/peak)}" marker-end="url(#direction)"/>
      <g transform="${mid}"><rect x="-16" y="-11" width="32" height="22" rx="9"/><text y="4">${rows.length}</text></g></g>`;
  }).join('');
  const steps=Array.from(nodes.values(),(n,i)=>{
    const here=active.filter(r=>r.step===n.id);
    const name=label(n.id);
    const running=here.filter(r=>r.state==='RUNNING').length;
    const waiting=here.filter(r=>r.tone==='waiting' && r.state!=='RUNNING').length;
    const other=here.length-running-waiting;
    const arrivals=[...links.values()].reduce((sum,l)=>sum+(l.b===n?l.rows.length:0),0);
    const info=n.id.startsWith('$')?arrivals+(arrivals===1?' arrival':' arrivals'):here.length?
      [running&&running+' running',waiting&&waiting+' waiting',other&&other+' other'].filter(Boolean).join(' · '):
      n.visits+' recorded outcomes';
    return `<g transform="${centre(n.x,n.y)}" data-node="${i}" tabindex="0" role="button" class="${waiting?'backlog':here.length?'occupied':''}">
      <title>${esc(name)} · ${esc(n.tool?.label||n.id)} · ${info}</title><rect x="-103" y="-32" width="206" height="64" rx="10"/>
      <text y="-4">${esc(name.length>25?name.slice(0,24)+'…':name)}</text><text y="16">${info}</text></g>`;
  }).join('');
  host.innerHTML=`<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-label="Loop steps and recorded transitions">
    <defs><marker id="direction" markerUnits="userSpaceOnUse" viewBox="0 0 12 12" refX="6" refY="6" markerWidth="12" markerHeight="12" orient="auto"><path d="M0 0L12 6L0 12Z"/></marker></defs>
    ${edges}${steps}<circle r="7" visibility="hidden"/></svg>`;
  const groups=host.querySelectorAll('[data-edge]');
  host.querySelectorAll('[data-node]').forEach((group,i)=>{
    const n=[...nodes.values()][i];
    const reveal=visible=>{
      for(const edge of links.values()) if(edge.a===n || edge.b===n)
        groups[edge.index].classList.toggle('preview',visible);
    };
    group.onmouseenter=group.onfocus=()=>reveal(true);
    group.onmouseleave=group.onblur=()=>reveal(false);
    if(n.tool) pictureUrl('tools',n.tool.id).then(url=>{
      if(!url || !group.isConnected) return;
      const image=document.createElementNS(group.namespaceURI,'image');
      image.setAttribute('href',url);
      image.setAttribute('x','-99');
      image.setAttribute('y','-29');
      image.setAttribute('width','28');
      image.setAttribute('height','28');
      group.insertBefore(image,group.querySelector('text'));
      const title=group.querySelector('text');
      title.setAttribute('x','15');
      if(title.getComputedTextLength()>165){
        title.setAttribute('textLength','165');
        title.setAttribute('lengthAdjust','spacingAndGlyphs');
      }
    });
  });
}
