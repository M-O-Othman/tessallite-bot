// Tessallite live Bot network. Bots are the independent identities; machines and
// coding harnesses belong to each Bot. Live movements come only from real jobs.
import { api, esc } from './common.js';
import { botAvatarMarkup, hydrateBotAvatars } from './avatars.js';
import { currentProject } from './project-selector.js';

const root = document.getElementById('network');
const canvas = document.getElementById('netCanvas');
const stats = document.getElementById('netStats');
const footer = document.getElementById('netStatus');
const badge = document.getElementById('netBadge');
const preview = document.getElementById('btnPreview');
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const SVG = 'http://www.w3.org/2000/svg';
let data = null;
let demo = false;
let selected = null;
let pictureKey = '';
let timer = null;
let demoTimer = null;
let lastError = '';

const sample = {
  bots: [
    {id:'atlas', name:'Atlas', avatar:'compass', status:'Working', configured:true,
      machine:'machine-a', harness:'Codex', harnesses:['Codex','Pi'],
      branch:'issue-group-10-FIELDLIST', task:'Fixing field-list regressions',
      counters:{fixes:3,reviews:2,tests_passed:18,tests_failed:0}},
    {id:'mira', name:'Mira', avatar:'prism', status:'Working', configured:true,
      machine:'machine-b', harness:'Claude Code', harnesses:['Claude Code','OpenCode'],
      branch:'issue-group-17-PERIOD', task:'Reviewing period calculations',
      counters:{fixes:2,reviews:4,tests_passed:12,tests_failed:0}}
  ],
  counts:{running:2,waiting:0,blocked:0,unreachable:0},
  latest:'Demonstration only — no work has been started.',
  demonstration:true
};

function node(tag, className, html) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (html !== undefined) element.innerHTML = html;
  return element;
}

function readable(status) {
  return ({Working:'Working',Waiting:'Waiting for approval',Completed:'Completed',
    Blocked:'Blocked',Queued:'Queued',Unknown:'Connection uncertain',Idle:'Available'})[status] || status;
}

function liveModel() {
  if (!data) return null;
  const bots = (data.bots || data.operators || []).map((b) => {
    const cur = b.current;
    const branch = cur ? (cur.branch || '') : '';
    const actual = cur ? data.branches.find((x) => x.branch === branch && x.repository === cur.repository) : null;
    return {
      id:b.id, name:b.name, avatar:b.avatar, status:b.status, configured:b.configured,
      personality:b.personality || '', role:b.description || '',
      machine:b.machine, harness:b.active_harness || b.preferred_harness || '',
      harnesses:b.harnesses || [], branch:branch,
      task:cur ? (cur.task || cur.id) : '',
      job:cur, counters:actual ? actual.counters : b.counters
    };
  });
  bots.sort((a,b) => ({Working:0,Waiting:1,Blocked:2,Unknown:3,Queued:4,Completed:5,Idle:6}[a.status] ?? 9)
    - ({Working:0,Waiting:1,Blocked:2,Unknown:3,Queued:4,Completed:5,Idle:6}[b.status] ?? 9)
    || a.name.localeCompare(b.name));
  const event = data.events && data.events[0];
  const who = event && bots.find((b) => b.id === event.operator);
  const toolName = event && event.kind === 'tool_executed' && event.detail && event.detail.tool;
  const loopText = event && event.kind === 'loop_activity' && event.detail && event.detail.text;
  const latest = loopText ? loopText + (event.branch ? ' · ' + event.branch : '') : event
    ? (toolName || (who ? who.name : (event.machine || 'Team'))) + ' · ' +
      (event.kind || 'activity').replace(/_/g,' ') +
      (event.branch ? ' · ' + event.branch : '')
    : 'Your Bots are ready. Assign work in the conversation.';
  return {bots,counts:data.counts,latest,tools:toolActivity(),demonstration:false};
}

function counters(c) {
  if (!c) return 'Ready for a task';
  return String(c.fixes || 0) + ' fixes · ' + String(c.reviews || 0) + ' reviews';
}

function renderStatus(m) {
  if (lastError && !demo) {
    footer.textContent = lastError;
    footer.classList.add('error');
    return;
  }
  footer.classList.remove('error');
  const bot = selected && m.bots.find((b) => b.id === selected);
  if (!bot) {
    footer.textContent = m.latest;
    return;
  }
  footer.replaceChildren();
  const line = node('span','', '');
  line.textContent = bot.name + ' · ' + readable(bot.status) + ' · ' + bot.machine + ' / ' + bot.harness +
    (bot.branch ? ' · ' + bot.branch : '') + ' · ' + counters(bot.counters);
  footer.appendChild(line);
  if (bot.job && !m.demonstration) {
    const logs = node('button','net-detail-link', 'View task');
    logs.type = 'button';
    logs.addEventListener('click', () => window.dispatchEvent(new CustomEvent('chat:send',{detail:{text:'show job ' + bot.job.id}})));
    footer.appendChild(logs);
  }
  if (bot.configured && !m.demonstration) {
    const edit = node('a','net-detail-link', 'Edit Bot');
    edit.href = '/settings#operators/' + encodeURIComponent(bot.id);
    footer.appendChild(edit);
  }
}

// A Bot is a team member: its card leads with how it works, in its own first sentence.
function attitude(text) {
  const first = String(text).split(/(?<=[.!?])\s/)[0];
  return first.length > 90 ? first.slice(0, 87) + '…' : first;
}

// The Chief of Staff and review tools are tools, not Bots: they appear on the hub.
function toolActivity() {
  const runs = (!demo && data && data.scenario_runs) || [];
  return runs.filter((r) => r.state === 'RUNNING' && r.adapter !== 'fixer_bot')
    .map((r) => (r.tool_label || r.tool) + ' · ' + r.subject);
}

function createBotCard(bot) {
  const card = node('button', 'bot-card', '');
  card.type='button';
  card.dataset.botId = bot.id;
  card.dataset.status = bot.status;
  card.setAttribute('aria-pressed', String(selected === bot.id));
  const picture = botAvatarMarkup(bot.configured ? bot.id : '', bot.avatar, bot.name);
  const tools = bot.harnesses.length ? bot.harnesses.join(' · ') : bot.harness;
  card.innerHTML = '<span class="bot-portrait">' + picture + '</span>' +
    '<span class="bot-identity"><span class="bot-headline"><strong>' + esc(bot.name) + '</strong>' +
    '<span class="bot-state"><span class="bot-state-dot"></span>' + esc(readable(bot.status)) + '</span></span>' +
    '<span class="bot-runtime"><span class="bot-machine">' + esc(bot.machine) + '</span>' +
    '<span class="bot-separator">/</span><span class="bot-harness">' + esc(bot.harness) + '</span></span>' +
    '<span class="bot-tools">' + esc(bot.role || tools) + '</span>' +
    (bot.personality ? '<span class="bot-attitude">' + esc(attitude(bot.personality)) + '</span>' : '') + '</span>';
  return card;
}

function createBranchCard(bot) {
  const branch = node('div','branch-card', '');
  branch.innerHTML = '<span class="branch-label">' + (bot.branch ? 'CURRENT BRANCH' : 'NEXT ASSIGNMENT') + '</span>' +
    '<strong class="branch-title">' + esc(bot.branch || 'Ready for work') + '</strong>' +
    '<span class="branch-summary">' + esc(bot.task || 'No active task') + '</span>' +
    '<span class="branch-counters">' + esc(bot.branch ? counters(bot.counters) : 'Waiting for instructions') + '</span>';
  return branch;
}

function renderPicture(m) {
  canvas.replaceChildren();
  canvas.classList.toggle('demo',m.demonstration);
  const svg = document.createElementNS(SVG,'svg');
  svg.classList.add('net-connections');
  svg.setAttribute('aria-hidden','true');
  const field = node('div','flow-content','');
  const hub = node('a','automation-hub','<span class="automation-icon"><img src="/static/brand/tessallite-logo-submark.svg" alt=""></span>' +
    '<span class="automation-overline">TEAM LEAD</span>' +
    '<strong>Automation</strong>' +
    (m.tools && m.tools.length
      ? m.tools.map((t) => '<span class="automation-sub automation-activity">' + esc(t) + '</span>').join('')
      : '<span class="automation-sub">Assign · coordinate · review</span>') +
    '<span class="automation-link">Configure team <span aria-hidden="true">↗</span></span>');
  hub.href = '/automation';
  hub.title = 'Open Automation and project scenarios';
  field.appendChild(hub);
  const lanes = node('div','bot-lanes','');
  if (!m.bots.length) {
    const empty = node('div','net-no-bots','<strong>Your team starts here.</strong><p>Give your first Bot a name, machine, harness and PNG avatar.</p><a href="/setup#operators">Create a Bot</a>');
    lanes.appendChild(empty);
  }
  for (const bot of m.bots) {
    const lane = node('div','bot-lane','');
    lane.dataset.botId = bot.id;
    const card = createBotCard(bot);
    card.addEventListener('click', () => {
      selected = selected === bot.id ? null : bot.id;
      canvas.querySelectorAll('.bot-card').forEach((c) => c.setAttribute('aria-pressed', String(c.dataset.botId === selected)));
      renderStatus(m);
    });
    lane.append(card, createBranchCard(bot));
    lanes.appendChild(lane);
  }
  field.appendChild(lanes);
  canvas.append(svg,field);
  hydrateBotAvatars(canvas);
  requestAnimationFrame(() => renderEdges(m));
}

function renderEdges(m) {
  const svg = canvas.querySelector('.net-connections');
  const hub = canvas.querySelector('.automation-hub');
  if (!svg || !hub) return;
  const box=canvas.getBoundingClientRect();
  if (!box.width || !box.height) return;
  svg.replaceChildren();
  svg.setAttribute('viewBox','0 0 ' + box.width + ' ' + box.height);
  const position = (element) => {
    const r=element.getBoundingClientRect();
    return {x:r.left-box.left, y:r.top-box.top, w:r.width, h:r.height};
  };
  const h=position(hub);
  for (const bot of m.bots) {
    const lane=[...canvas.querySelectorAll('.bot-lane')].find((n) => n.dataset.botId === bot.id);
    if (!lane) continue;
    const card=position(lane.querySelector('.bot-card'));
    const branch=position(lane.querySelector('.branch-card'));
    const path1=curve(h.x+h.w,h.y+h.h/2,card.x,card.y+card.h/2);
    const path2=curve(card.x+card.w,card.y+card.h/2,branch.x,branch.y+branch.h/2);
    for (const [i,d] of [path1,path2].entries()) {
      const path=document.createElementNS(SVG,'path');
      path.setAttribute('d',d);
      path.classList.add('net-connection',bot.status==='Working'?'moving':'resting');
      svg.appendChild(path);
      if (bot.status==='Working' && !reduceMotion) {
        const dot=document.createElementNS(SVG,'circle');
        dot.setAttribute('r','3.2');
        dot.classList.add('net-moving-dot');
        const motion=document.createElementNS(SVG,'animateMotion');
        motion.setAttribute('dur',(3.6+i*.7)+'s');
        motion.setAttribute('begin',(i*.5)+'s');
        motion.setAttribute('repeatCount','indefinite');
        motion.setAttribute('path',d);
        dot.appendChild(motion);
        svg.appendChild(dot);
      }
    }
  }
}

function curve(x1,y1,x2,y2) {
  const c=(x1+x2)/2;
  if (x2<=x1) {
    const mid=(y1+y2)/2;
    return 'M '+x1+' '+y1+' C '+x1+' '+mid+', '+x2+' '+mid+', '+x2+' '+y2;
  }
  return 'M '+x1+' '+y1+' C '+c+' '+y1+', '+c+' '+y2+', '+x2+' '+y2;
}

function render() {
  const m=demo?sample:liveModel();
  if (!m) {
    footer.textContent=lastError || 'Connecting to the Team Lead…';
    return;
  }
  const counts=m.counts || {};
  const queuedScenarios=(!m.demonstration && data && data.scenario_runs || []).filter(r=>r.state==='QUEUED').length;
  stats.textContent=(counts.running || 0)+' working · '+(counts.waiting || 0)+' approvals · '+
    ((counts.blocked || 0)+(counts.unreachable || 0))+' attention · '+m.bots.length+' Bots'+
    (queuedScenarios ? ' · '+queuedScenarios+' scenario branches queued' : '');
  badge.hidden=!m.demonstration;
  preview.textContent=m.demonstration?'Back to live':'Motion demo';
  const key=JSON.stringify([m.demonstration,m.bots.map((b) =>
    [b.id,b.name,b.avatar,b.status,b.machine,b.harness,b.harnesses,b.branch,b.task,b.counters,b.personality]),m.tools]);
  if (pictureKey!==key) {
    pictureKey=key;
    renderPicture(m);
  }
  renderStatus(m);
}

async function poll() {
  clearTimeout(timer);
  try {
    const project=currentProject();
    data=await api('/api/operations'+(project?'?project='+encodeURIComponent(project):''));
    lastError='';
  } catch(e) {
    lastError=e.status===401?'Set this browser’s access token under Settings.':e.message;
  }
  if (!demo) render();
  timer=setTimeout(poll,document.hidden?15000:4000);
}

function setDemo(on) {
  demo=on; selected=null; pictureKey='';
  clearTimeout(demoTimer);
  if (on) demoTimer=setTimeout(()=>setDemo(false),30000);
  render();
}
preview.addEventListener('click',()=>setDemo(!demo));
window.addEventListener('projectchange',()=>{selected=null;pictureKey='';poll();});
window.addEventListener('ops:refresh',poll);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
if (window.ResizeObserver) new ResizeObserver(()=>{if(data || demo)requestAnimationFrame(()=>renderEdges(demo?sample:liveModel()));}).observe(canvas);
poll();
