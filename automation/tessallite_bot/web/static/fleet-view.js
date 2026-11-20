// The fleet at work (owner, 20 Nov 2026: "from first look to see what is happening on the fleet,
// who is doing what, what is running and what is planning ... attractive and eye catching";
// "be creative about the visualisation").  Drawn as a transit map:
//   * the stages are stations on one line (Queue, Making, In review, Fixing, Merging, Merged), each
//     lane a token at its station;
//   * the crew (Chief of Staff, Bots, GPT reviewer) stands below; a flowing line joins each
//     member at work to the lane token it works on, coloured by what it does;
//   * a status strip on top counts each stage.
// Everything comes from the recorded operations data (/api/operations); nothing is simulated.
// The side panel shows the line's counts and who is at work, coloured by what each does;
// the enlarged view shows the whole map with its lines.

import { pictureUrl, runtimeLine } from './avatars.js';
import { esc } from './common.js';

const SVG = 'http://www.w3.org/2000/svg';
const STAGES = [
  ['queued', 'Queue'], ['making', 'Making'], ['review', 'In review'],
  ['fixing', 'Fixing'], ['merging', 'Merging'], ['merged', 'Merged'],
];
const LIVE = new Set(['making', 'review', 'fixing', 'merging']);
const STOPPED = new Set(['BLOCKED', 'FAILED', 'STOPPED', 'PAUSED']);
const VERB = { implement: 'Making', fix: 'Fixing', review: 'Reviewing', merge: 'Merging', test: 'Testing' };
const TONE = { implement: 'making', fix: 'fixing', review: 'review', merge: 'merging', test: 'making' };
const SHOWN = { queued: 4, merged: 4 };   // the next lanes and the latest merges; the rest is counted
const drawn = new WeakMap();

// "lane/L07-privileged-role-resolution" -> {id: "L07", title: "privileged role resolution"}
export function laneName(branch) {
  const tail = String(branch || '').split('/').pop();
  const m = tail.match(/^([A-Za-z]+-?\d+)-(.+)$/);
  return m ? { id: m[1].toUpperCase(), title: m[2].replace(/-/g, ' ') } : { id: tail, title: '' };
}

function since(utc) {
  if (!utc) return '';
  const minutes = Math.max(0, Math.floor((Date.now() - Date.parse(utc)) / 60000));
  return minutes < 60 ? `${minutes}m` : `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m`;
}

// every lane once, in its stage: the change queue first, then the routine's branches
export function lanes(data) {
  const out = new Map();
  for (const t of data.board?.tasks || []) {
    const make = t.stages?.make || {};
    if (t.state === 'planned') out.set(t.branch, { branch: t.branch, stage: 'queued', track: t.track, order: t.order ?? 0 });
    else if (['running', 'waiting'].includes(make.state)) {
      out.set(t.branch, { branch: t.branch, stage: 'making', since: make.since, waiting: make.state === 'waiting' });
    }
  }
  for (const e of data.loop || []) {
    if (out.has(e.branch) && out.get(e.branch).stage !== 'queued') continue;
    const lane = { branch: e.branch, since: e.updated, line: e.line, integration: e.integration,
      findings: (e.series || []).at(-1) || null, waiting: e.waiting || e.state === 'QUEUED' };
    if (e.merged || e.tone === 'done') lane.stage = 'merged';
    else if (e.tone === 'attention' || STOPPED.has(e.state)) lane.stage = 'attention';
    else if (e.adapter === 'fixer_bot') lane.stage = 'fixing';
    else if (e.adapter === 'chief_merge' || e.adapter === 'chief_of_staff') lane.stage = 'merging';
    else lane.stage = 'review';
    out.set(e.branch, lane);
  }
  return [...out.values()];
}

// what one crew member does now, and the branch it works on
function activity(member, all) {
  if (member.chief) {
    const merging = all.find(l => l.stage === 'merging' && !l.waiting);
    const busy = all.filter(l => LIVE.has(l.stage)).length;
    return { working: true, tone: 'chief', verb: merging ? 'Merging' : busy ? `Coordinating ${busy}` : 'Watching',
      branch: merging?.branch || null };
  }
  const job = member.current;
  if (!job || job.state !== 'RUNNING') {
    return { working: false, verb: member.machine_reachable === false ? 'Not answering' : 'Idle' };
  }
  let branch = job.branch;
  if (!branch && job.purpose === 'review') branch = all.find(l => l.stage === 'review' && !l.waiting)?.branch || null;
  return { working: true, tone: TONE[job.purpose] || 'making', verb: VERB[job.purpose] || 'Working', branch, since: job.started_utc };
}

// a Bot or the Chief of Staff shows its own picture; a harness without a Bot (the GPT reviewer)
// shows the harness's picture (Setup, its harness entry)
function portrait(member) {
  const name = member.reviewer ? 'G P T' : member.name;
  const initials = String(name || '?').split(/[\s·]+/).map(w => w[0] || '').join('').slice(0, 2).toUpperCase();
  const [kind, id] = member.configured || member.chief ? ['bots', member.id] : ['harnesses', member.preferred_harness || ''];
  return `<span class="fleet-portrait" data-portrait="${esc(id)}" data-kind="${kind}"><span class="fleet-initials">${esc(initials)}</span></span>`;
}

function crewMember(member, now, linked) {
  const lane = now.branch ? laneName(now.branch) : null;
  const runtime = member.reviewer ? 'web GPT · Extra High' : runtimeLine(member);
  const cls = now.working ? `is-working tone-${now.tone}` : member.machine_reachable === false ? 'is-down' : 'is-idle';
  return `<div class="fleet-crew-member ${cls}${member.chief ? ' is-chief' : ''}" data-member="${esc(member.id)}"
      ${linked && now.working && now.branch ? `data-target="${esc(now.branch)}"` : ''} title="${esc((member.label || member.name) + ' · ' + runtime)}">
    ${portrait(member)}
    <strong>${esc(member.label || member.name)}</strong>
    <span class="fleet-doing">${esc(now.verb)}${lane ? ` <b>${esc(lane.id)}</b>` : ''}</span>
    ${now.since ? `<span class="fleet-timer" data-since="${esc(now.since)}">${since(now.since)}</span>` : ''}
  </div>`;
}

function findings(counts) {
  if (!counts) return '';
  const parts = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'].filter(k => counts[k]).map(k =>
    `<span class="fleet-sev is-${k.toLowerCase()}" title="${counts[k]} ${k}">${counts[k]}${k[0]}</span>`);
  return parts.length ? `<span class="fleet-findings">${parts.join('')}</span>` : '<span class="fleet-findings is-clean">clean</span>';
}

function token(lane) {
  const name = laneName(lane.branch);
  const live = LIVE.has(lane.stage) && !lane.waiting;
  return `<div class="fleet-token${live ? ' is-live' : ''}${lane.waiting ? ' is-waiting' : ''}${lane.integration ? ' is-integration' : ''}"
      data-lane="${esc(lane.branch)}" title="${esc(lane.branch + (lane.line ? ': ' + lane.line : lane.waiting ? ': waiting for its turn' : ''))}">
    <div class="fleet-token-head"><b>${esc(lane.integration ? 'INT' : name.id)}</b>
      ${lane.since && lane.stage !== 'queued' ? `<span class="fleet-timer" data-since="${esc(lane.since)}">${since(lane.since)}</span>` : ''}</div>
    <div class="fleet-token-title">${esc(lane.integration ? lane.branch : name.title || lane.branch)}</div>
    ${lane.findings ? findings(lane.findings) : lane.waiting ? '<span class="fleet-token-note">waiting</span>' : ''}
  </div>`;
}

function stations(all) {
  const list = STAGES.concat(all.some(l => l.stage === 'attention') ? [['attention', 'Needs attention']] : []);
  return `<div class="fleet-line" style="--stations:${list.length}">${list.map(([stage, title]) => {
    const here = all.filter(l => l.stage === stage);
    if (stage === 'queued') here.sort((a, b) => a.order - b.order);
    if (stage === 'merged') here.sort((a, b) => Date.parse(b.since || 0) - Date.parse(a.since || 0));
    const shown = SHOWN[stage] ? here.slice(0, SHOWN[stage]) : here;
    const live = here.some(l => LIVE.has(l.stage) && !l.waiting);
    return `<section class="fleet-station is-${stage}${live ? ' is-live' : ''}">
      <div class="fleet-stop"><span class="fleet-stop-dot"><b>${here.length}</b></span><span class="fleet-stop-name">${esc(title)}</span></div>
      <div class="fleet-tokens">${shown.map(token).join('')}${here.length > shown.length ? `<div class="fleet-more">+${here.length - shown.length} more</div>` : ''}</div>
    </section>`;
  }).join('')}</div>`;
}

function strip(all, crew, service, size) {
  const n = stage => all.filter(l => l.stage === stage).length;
  const working = crew.filter(m => !m.chief && m.now.working).length;
  const mode = service ? (service.mode === 'pause' ? 'Paused' : 'Draining') : 'Running';
  return `<div class="fleet-strip">
    <div class="fleet-stat is-mode is-${mode.toLowerCase()}"><span class="fleet-mode-dot"></span><b>${mode}</b></div>
    <div class="fleet-stat"><b>${working}<small>/${crew.length - 1}</small></b><span>at work</span></div>
    ${size === 'small' ? '' : [['making', 'making'], ['review', 'in review'], ['fixing', 'fixing'], ['queued', 'queued'], ['merged', 'merged']]
      .map(([s, label]) => `<div class="fleet-stat is-${s}"><b>${n(s)}</b><span>${label}</span></div>`).join('')}
  </div>`;
}

// the flowing lines from each member at work to its lane token
function links(area) {
  area.querySelector(':scope > svg.fleet-links')?.remove();
  const box = area.getBoundingClientRect();
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('class', 'fleet-links');
  svg.setAttribute('width', box.width);
  svg.setAttribute('height', box.height);
  for (const member of area.querySelectorAll('[data-target]')) {
    const target = area.querySelector(`[data-lane="${CSS.escape(member.dataset.target)}"]`);
    if (!target) continue;
    const a = member.querySelector('.fleet-portrait').getBoundingClientRect();
    const b = target.getBoundingClientRect();
    const x1 = a.left + a.width / 2 - box.left, y1 = a.top - box.top;
    const x2 = b.left + b.width / 2 - box.left, y2 = b.bottom - box.top;
    const mid = (y1 + y2) / 2;
    const tone = [...member.classList].find(c => c.startsWith('tone-')) || 'tone-making';
    for (const cls of ['fleet-link-glow', 'fleet-link']) {
      const path = document.createElementNS(SVG, 'path');
      path.setAttribute('d', `M${x1},${y1} C${x1},${mid} ${x2},${mid} ${x2},${y2}`);
      path.setAttribute('class', `${cls} ${tone}`);
      svg.appendChild(path);
    }
    target.classList.add(tone);
  }
  area.prepend(svg);
}

// renderFleet(container, data, chief, {size: 'small' | 'large'})
export function renderFleet(container, data, chief, options = {}) {
  if (!container || !data) return;
  const size = options.size === 'large' ? 'large' : 'small';
  const all = lanes(data);
  const reviewer = (data.bots || []).find(b => !b.configured && (b.harnesses || []).includes('gpt'));
  const crew = [
    { id: 'chief', chief: true, name: chief?.name || 'Chief of Staff', machine: chief?.machine,
      active_harness: chief?.harness, model: chief?.model, effort: chief?.effort },
    ...(data.bots || []).filter(b => b.configured),
    ...(reviewer ? [{ ...reviewer, reviewer: true, label: 'GPT reviewer' }] : []),
  ].map(m => ({ ...m, now: activity(m, all) }));
  const key = JSON.stringify([size, all.map(l => [l.branch, l.stage, l.waiting, l.since, l.findings]),
    crew.map(m => [m.id, m.now.verb, m.now.branch, m.now.since, m.machine_reachable]), data.service?.mode]);
  if (drawn.get(container)?.key === key) return;

  // members at work stand under their stations (fewer crossing lines); the resting ones last
  const stageOf = m => STAGES.findIndex(([s]) => s === all.find(l => l.branch === m.now.branch)?.stage);
  const atWork = crew.filter(m => m.now.working && !m.chief).sort((a, b) => stageOf(a) - stageOf(b));
  const resting = crew.filter(m => !m.now.working);
  const shown = size === 'large' ? [crew[0], ...atWork, ...resting] : [crew[0], ...atWork];
  container.innerHTML = `<div class="fleet fleet-${size}">${strip(all, crew, data.service, size)}
    <div class="fleet-map">${stations(all)}
      <div class="fleet-crew">${shown.map(m => crewMember(m, m.now, size === 'large')).join('')}</div>
      ${size === 'small' && resting.length ? `<div class="fleet-bench"><span>Idle</span>${resting.map(m =>
        `<span title="${esc(m.label || m.name)}">${portrait(m)}${esc(m.label || m.name)}</span>`).join('')}</div>` : ''}
    </div></div>`;
  for (const node of container.querySelectorAll('[data-portrait]')) {
    if (!node.dataset.portrait) continue;
    pictureUrl(node.dataset.kind, node.dataset.portrait).then(url => {
      if (!url || !node.isConnected) return;
      const img = document.createElement('img');
      img.src = url;
      img.alt = '';
      node.appendChild(img);
    });
  }
  // the large map joins each member to its lane; the lines follow the layout as it resizes
  drawn.get(container)?.observer?.disconnect();
  let observer = null;
  if (size === 'large') {
    const area = container.querySelector('.fleet-map');
    observer = new ResizeObserver(() => links(area));
    observer.observe(area);
  }
  drawn.set(container, { key, observer });
}

// elapsed times move every half minute without redrawing anything
setInterval(() => {
  for (const node of document.querySelectorAll('.fleet [data-since]')) node.textContent = since(node.dataset.since);
}, 30000);
