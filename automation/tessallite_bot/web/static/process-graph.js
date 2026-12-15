import { esc } from './common.js';
import { words, ENDS } from './flow.js';
export const label=id=>Object.hasOwn(ENDS,id)?ENDS[id]:words(id);
export const key=row=>JSON.stringify([row.event,row.next_event]);
const centre=(x,y)=>`translate(${x} ${y})`;

export function graph(events,active,start) {
  const nodes=new Map();
  const links=new Map();
  function node(id) {
    if(!nodes.has(id)) nodes.set(id,{id,out:[],visits:0});
    return nodes.get(id);
  }
  for(const row of events) {
    const a=node(row.event),b=node(row.next_event);
    a.visits++;
    if(!links.has(key(row))) {
      const edge={a,b,rows:[],index:links.size};
      links.set(key(row),edge);
      a.out.push(edge);
    }
    links.get(key(row)).rows.push(row);
  }
  for(const row of active) node(row.step);
  const columns=[];
  for(const root of [nodes.get(start),...nodes.values()]) {
    if(!root || root.level!==undefined) continue;
    root.level=0;
    const queue=[root];
    for(const a of queue) {
      (columns[a.level]??=[]).push(a);
      for(const {b} of a.out) if(b.level===undefined) {
        b.level=a.level+1;
        queue.push(b);
      }
    }
  }
  const returns=[...links.values()].filter(({a,b})=>b.level<=a.level || b.level>a.level+1);
  const top=50+returns.length*32;
  const depth=Math.max(1,...columns.map(c=>c.length));
  // Keep return paths above the forward flow where they can be followed.
  for(const col of columns) {
    col.sort((a,b)=>Number(returns.some(l=>l.a===b))-Number(returns.some(l=>l.a===a)));
    col.forEach((n,i)=>{
      n.x=128+n.level*300;
      n.y=top+(i+(depth-col.length)/2)*94;
    });
  }
  for(const edge of links.values()) {
    const {a,b}=edge;
    const back=returns.indexOf(edge);
    if(back>=0) {
      const y=22+back*32;
      const x1=a.x+54,x2=b.x-54;
      edge.d=`M${x1} ${a.y-32} V${y+16} Q${x1} ${y} ${x1-16} ${y} H${x2+16} Q${x2} ${y} ${x2} ${y+16} V${b.y-38}`;
      edge.mid=centre((x1+x2)/2,y);
    } else {
      const mid=(a.x+b.x)/2;
      edge.d=`M${a.x+103} ${a.y} C${mid} ${a.y} ${mid} ${b.y} ${b.x-109} ${b.y}`;
      edge.mid=centre(mid,(a.y+b.y)/2);
    }
  }
  return {nodes,links,width:Math.max(256,columns.length*300-44),height:top+(depth-1)*94+58};
}

export function paint(host,model,active) {
  const {width,height,links,nodes}=model;
  if(!nodes.size){host.textContent='No transitions or current branches for this routine.';return;}
  const peak=Math.max(1,...Array.from(links.values(),l=>l.rows.length));
  const edges=Array.from(links.values(),({a,b,d,mid,rows,index})=>{
    const outcomes=[...new Set(rows.map(r=>words(r.outcome)))].join(', ');
    return `<g data-edge="${index}" tabindex="0" role="button">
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
      <title>${esc(name)} · ${info}</title><rect x="-103" y="-32" width="206" height="64" rx="10"/>
      <text y="-4">${esc(name.length>25?name.slice(0,24)+'…':name)}</text><text y="16">${info}</text></g>`;
  }).join('');
  host.innerHTML=`<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-label="Recorded transitions">
    <defs><marker id="direction" markerUnits="userSpaceOnUse" viewBox="0 0 12 12" refX="6" refY="6" markerWidth="12" markerHeight="12" orient="auto"><path d="M0 0L12 6L0 12Z"/></marker></defs>
    ${edges}${steps}<circle r="7" visibility="hidden"/></svg>`;
}
