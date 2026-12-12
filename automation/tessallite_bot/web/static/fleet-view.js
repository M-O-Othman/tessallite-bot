// The fleet at work (owner, 20 Nov 2026: "from first look to see what is happening on the fleet,
// who is doing what, what is running and what is planning ... attractive and eye catching";
// "be creative about the visualisation").  Drawn as a transit map:
//   * the stages are stations on one line (Queue, Making, In review, Fixing, Merging, Merged), each
//     lane a token at its station.  A lane at work or waiting for an event is always shown; the
//     queued and merged lanes show the first [web] visible_cards tokens and open the rest from
//     the station's "+N more" button (owner, 12 Dec 2026: "give all lanes the +N, but make sure
//     the lanes being attended now or waiting for event are always visible");
//   * a waiting lane carries the member it waits for with a waiting mark (owner, 12 Dec 2026);
//   * each member at work sits on the top edge of the lane token it works on (owner, 20 Nov
//     2026), its ring in the colour of its work, with a tooltip of who, what and how long;
//   * the crew (Chief of Staff, Bots, GPT reviewer) stands below the line;
//   * a status strip on top counts each stage; a second strip shows VM 1's test infrastructure.
// Everything comes from the recorded operations data (/api/operations); nothing is simulated.
// The side panel shows the line's counts and who is at work, coloured by what each does;
// the enlarged view, or a wide side panel, shows the whole map.

import { pictureUrl, runtimeLine } from './avatars.js';
import { esc } from './common.js';
import { clock, duration, findings, nameParts, since } from './task-board.js';

const STAGES = [
  ['queued', 'Queue'], ['making', 'Making'], ['review', 'In review'],
  ['fixing', 'Fixing'], ['merging', 'Merging'], ['merged', 'Merged'],
];
const LIVE = new Set(['making', 'review', 'fixing', 'merging']);
const STOPPED = new Set(['BLOCKED', 'FAILED', 'STOPPED', 'PAUSED']);
const VERB = { implement: 'Making', fix: 'Fixing', review: 'Reviewing', merge: 'Merging', test: 'Testing' };
const TONE = { implement: 'making', fix: 'fixing', review: 'review', merge: 'merging', test: 'making' };
const drawn = new WeakMap();
const opened = new Set();   // stations the owner opened: every token shown, across redraws
// the waiting mark: a monochrome hourglass
const WAIT_MARK = '<span class="fleet-wait-mark" aria-hidden="true"><svg viewBox="0 0 12 12">'
  + '<path d="M3 1.5h6M3 10.5h6M3.6 1.5C3.6 4 6 4.4 6 6S3.6 8 3.6 10.5M8.4 1.5C8.4 4 6 4.4 6 6s2.4 2 2.4 4.5"/></svg></span>';
const CHIEF_STEPS = { chief_merge: 'Merging', chief_of_staff: 'Assessing' };

// one chip per elapsed time: "elapsed: HH:MM", ticking in place (see the interval at the end)
const elapsed = (utc) => `elapsed: ${duration(since(utc))}`;
const timer = (utc) => `<span class="fleet-timer" data-since="${esc(utc)}">${elapsed(utc)}</span>`;

// every lane once, in its stage: the change queue first, then the routine's branches
// The task list (board) knows the queue, the change being made and the merged lanes (a merged
// lane leaves the routine's live list); the routine's live list (loop) knows the step of each
// lane in it.  A step's adapter decides the stage: gpt_bridge and chief_of_staff (the Chief
// reading a review) are In review, fixer_bot is Fixing, and only chief_merge is Merging.
export function lanes(data) {
  const out = new Map();
  for (const t of data.board?.tasks || []) {
    const make = t.stages?.make || {};
    const merge = t.stages?.merge || {};
    const last = (t.stages?.review?.history || []).at(-1);
    if (t.state === 'planned') out.set(t.branch, { branch: t.branch, stage: 'queued', track: t.track, order: t.order ?? 0 });
    else if (['running', 'waiting'].includes(make.state)) {
      out.set(t.branch, { branch: t.branch, stage: 'making', since: make.since, waiting: make.state === 'waiting', bot: make.bot_id || null });
    } else if (t.state === 'done' && merge.state === 'done') {
      out.set(t.branch, { branch: t.branch, stage: 'merged', since: merge.utc, findings: last?.counts || null });
    }
  }
  for (const e of data.loop || []) {
    if (out.get(e.branch)?.stage === 'making') continue;
    const lane = { branch: e.branch, since: e.updated, line: e.line, integration: e.integration,
      findings: (e.series || []).at(-1) || null, waiting: e.waiting || e.state === 'QUEUED', adapter: e.adapter,
      bot: e.bot || null, testing: !!e.testing };
    if (e.merged || e.tone === 'done') lane.stage = 'merged';
    else if (e.tone === 'attention' || STOPPED.has(e.state)) lane.stage = 'attention';
    else if (e.adapter === 'fixer_bot') lane.stage = 'fixing';
    else if (e.adapter === 'chief_merge') lane.stage = 'merging';
    else lane.stage = 'review';
    out.set(e.branch, lane);
  }
  return [...out.values()];
}

// whom a waiting lane waits for: its Bot when one is chosen, the GPT reviewer, the Chief of Staff,
// or a free fixer Bot (a fix lane gets its Bot when one takes it)
function awaited(lane, crew) {
  if (!lane.waiting || !LIVE.has(lane.stage) || lane.testing) return null;   // a test slot is not a member
  const bot = lane.bot && crew.find(m => m.id === lane.bot);
  if (bot) return bot;
  if (lane.adapter === 'gpt_bridge') return crew.find(m => m.reviewer) || null;
  if (CHIEF_STEPS[lane.adapter]) return crew.find(m => m.chief) || null;
  if (lane.adapter === 'fixer_bot') return { id: 'free-fixer', name: 'Fixer Bot', label: 'a free fixer Bot' };
  return null;
}

// what one crew member does now, and the branch it works on
function activity(member, all) {
  if (member.chief) {   // on the lane it merges, else on the review it reads
    const merging = all.find(l => l.stage === 'merging' && !l.waiting);
    const reading = all.find(l => l.adapter === 'chief_of_staff' && !l.waiting);
    const busy = all.filter(l => LIVE.has(l.stage)).length;
    const verb = merging ? 'Merging' : reading ? 'Assessing' : busy ? `Coordinating ${busy}` : 'Watching';
    return { working: true, tone: 'chief', verb, branch: (merging || reading)?.branch || null };
  }
  const job = member.current;
  if (!job || job.state !== 'RUNNING') {
    return { working: false, verb: member.machine_reachable === false ? 'Not answering' : 'Idle' };
  }
  let branch = job.branch;
  // a review job names no branch: it is the lane at the review step that is not running its tests
  if (!branch && job.purpose === 'review') branch = all.find(l => l.adapter === 'gpt_bridge' && !l.waiting && !l.testing)?.branch || null;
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

// who is on a lane: name, what it does and for how long, and where it runs
function tip(member) {
  const runtime = member.reviewer ? 'web GPT · Extra High' : runtimeLine(member);
  const lane = member.now.branch ? ' ' + nameParts(member.now.branch)[0] : '';
  return `${member.label || member.name}: ${member.now.verb}${lane}`
    + (member.now.since ? ` · ${elapsed(member.now.since)}` : '') + ` · ${runtime}`;
}

// the members working on a lane, sitting on the top edge of its token
function riders(workers) {
  if (!workers?.length) return '';
  return `<div class="fleet-riders">${workers.map(m =>
    `<span class="fleet-rider tone-${m.now.tone}" tabindex="0" role="img" title="" aria-label="${esc(tip(m))}" data-tip="${esc(tip(m))}">${portrait(m)}</span>`).join('')}</div>`;
}

// the member a waiting lane waits for, on the lane's top edge with the waiting mark
function waiter(member, lane) {
  const text = `Waiting for ${member.label || member.name}${lane.line ? ': ' + lane.line : ''}`
    + (lane.since ? ` · ${elapsed(lane.since)}` : '');
  return `<div class="fleet-riders"><span class="fleet-rider is-waiting" tabindex="0" role="img" title="" aria-label="${esc(text)}" data-tip="${esc(text)}">${portrait(member)}${WAIT_MARK}</span></div>`;
}

function crewMember(member, now) {
  const lane = now.branch ? nameParts(now.branch)[0] : null;
  const runtime = member.reviewer ? 'web GPT · Extra High' : runtimeLine(member);
  const cls = now.working ? `is-working tone-${now.tone}` : member.machine_reachable === false ? 'is-down' : 'is-idle';
  return `<div class="fleet-crew-member ${cls}${member.chief ? ' is-chief' : ''}" data-member="${esc(member.id)}"
      title="${esc((member.label || member.name) + ' · ' + runtime)}">
    ${portrait(member)}
    <strong>${esc(member.label || member.name)}</strong>
    <span class="fleet-doing" title="${esc(now.verb + (lane ? ' ' + lane : ''))}">${esc(now.verb)}${lane ? ` <b>${esc(lane)}</b>` : ''}</span>
    ${now.since ? timer(now.since) : ''}
  </div>`;
}

function token(lane, workers, waitsFor) {
  const [id, title] = nameParts(lane.branch);
  const live = LIVE.has(lane.stage) && !lane.waiting;
  const tone = workers?.length ? ` tone-${workers[0].now.tone}` : '';
  const seated = workers?.length || waitsFor;
  return `<div class="fleet-token${live ? ' is-live' : ''}${lane.waiting ? ' is-waiting' : ''}${lane.integration ? ' is-integration' : ''}${seated ? ' has-riders' : ''}${tone}"
      data-lane="${esc(lane.branch)}" title="${esc(lane.branch + (lane.line ? ': ' + lane.line : lane.waiting ? ': waiting for its turn' : ''))}">
    ${workers?.length ? riders(workers) : waitsFor ? waiter(waitsFor, lane) : ''}
    <div class="fleet-token-head"><b>${esc(lane.integration ? 'INT' : id)}</b></div>
    <div class="fleet-token-title">${esc(lane.integration ? lane.branch : title || lane.branch)}</div>
    <div class="fleet-token-foot">${lane.stage === 'merged' ? (lane.since ? `<span class="fleet-timer">merged ${esc(clock(lane.since))}</span>` : '')
        : lane.since && lane.stage !== 'queued' ? timer(lane.since) : ''}
      ${lane.findings ? `<span class="fleet-findings">${findings(lane.findings)}</span>` : lane.waiting ? '<span class="fleet-token-note">waiting</span>' : ''}</div>
  </div>`;
}

function stations(all, crew, visible) {
  const on = new Map();   // branch -> the members working on it
  for (const m of crew) if (m.now.working && m.now.branch) on.set(m.now.branch, [...(on.get(m.now.branch) || []), m]);
  // the Chief of Staff works on every lane of its running step (a merge stage takes several lanes)
  const chief = crew.find(m => m.chief);
  for (const l of all) {
    if (!chief || l.waiting || !LIVE.has(l.stage) || !CHIEF_STEPS[l.adapter]) continue;
    const here = on.get(l.branch) || [];
    if (!here.some(m => m.chief)) on.set(l.branch, [...here, { ...chief, now: { ...chief.now, verb: CHIEF_STEPS[l.adapter], branch: l.branch, since: l.since } }]);
  }
  const pinned = l => LIVE.has(l.stage) || l.stage === 'attention';   // at work or waiting for an event
  const list = STAGES.concat(all.some(l => l.stage === 'attention') ? [['attention', 'Needs attention']] : []);
  return `<div class="fleet-line" style="--stations:${list.length}">${list.map(([stage, title]) => {
    const here = all.filter(l => l.stage === stage);
    if (stage === 'queued') here.sort((a, b) => a.order - b.order);
    else if (stage === 'merged') here.sort((a, b) => Date.parse(b.since || 0) - Date.parse(a.since || 0));
    else here.sort((a, b) => (on.has(b.branch) - on.has(a.branch)) || (!!a.waiting - !!b.waiting));   // lanes at work first
    const extra = visible ? Math.max(here.filter(l => !pinned(l)).length - visible, 0) : 0;   // behind +N
    const open = opened.has(stage);
    let kept = 0;
    const shown = here.filter(l => pinned(l) || open || !extra || kept++ < visible);
    const more = extra
      ? `<button type="button" class="link-button fleet-more" data-station="${stage}" aria-expanded="${open}">${open ? 'Show fewer' : `+${extra} more`}</button>` : '';
    const live = here.some(l => LIVE.has(l.stage) && !l.waiting);
    return `<section class="fleet-station is-${stage}${live ? ' is-live' : ''}">
      <div class="fleet-stop"><span class="fleet-stop-dot"><b>${here.length}</b></span><span class="fleet-stop-name">${esc(title)}</span></div>
      <div class="fleet-tokens">${shown.map(l => token(l, on.get(l.branch), on.has(l.branch) ? null : awaited(l, crew))).join('')}${more}</div>
    </section>`;
  }).join('')}</div>`;
}

// the Deploy machine's test queue (owner, 21 Nov 2026, Q8 A): who holds it, who waits
function testMachine(queue) {
  if (!queue) return '';
  const line = r => `${r.who}: ${r.label || 'tests'} (${r.kind === 'full' ? 'whole machine' : 'slot ' + r.slots}${r.where ? ', on ' + r.where : ''})`;
  const tip = [...queue.holding.map(r => 'Running ' + line(r)), ...queue.waiting.map(r => 'Waiting ' + line(r))].join('\n')
    || 'No test or stack deploy is running (on the test machine, or the Deploy machine when it is off).';
  const full = queue.holding.some(r => r.kind === 'full');
  const value = queue.holding.length ? (full ? 'full' : queue.holding.length) : 'free';
  return `<div class="fleet-stat is-tests${full ? ' is-full' : ''}" title="${esc(tip)}"><b>${esc(String(value))}`
    + `${queue.waiting.length ? `<small> +${queue.waiting.length} waiting</small>` : ''}</b><span>test machine</span></div>`;
}

// VM 1's test infrastructure (owner, 21 Nov 2026: "add the deployment, stack testing and windows
// testing to the fleet board"): one tile each, the detail in its tooltip (test_infra.py)
function infraTile(kind, value, note, label, tone, tip) {
  return `<div class="fleet-stat is-infra is-${kind}${tone ? ' tone-' + tone : ''}" title="${esc(tip)}">`
    + `<b>${esc(value)}${note ? `<small> ${esc(note)}</small>` : ''}</b><span>${esc(label)}</span></div>`;
}
const at = (utc) => (utc ? `${clock(utc)} (${duration(since(utc))} ago)` : '');

function deployTile(d) {
  const running = d.containers;
  const tip = [d.disk_used_pct !== undefined ? `VM 1 disk (Deploy's images): ${d.disk_used_pct}% used, ${d.disk_free_gb} GB free` : '',
    !d.answered ? 'The Deploy machine did not answer.' : d.building ? 'Building images now.' : 'No image build running.',
    ...running.map(c => `${c.name}: ${c.status}`)].filter(Boolean).join('\n');
  // what the machine is doing comes first; the disk figure is small print (owner, 21 Nov 2026: a
  // large "77%" read as a deployment that never finished)
  const value = !d.answered ? 'no answer' : d.building ? 'building' : 'idle';
  const tone = !d.answered ? 'bad' : d.building ? 'busy' : '';
  const disk = d.disk_used_pct !== undefined ? `disk ${d.disk_used_pct}% full` : '';
  return infraTile('deploy', value, disk, 'deploy machine', tone, tip);
}

function stackTile(s) {
  const state = s.state || 'none';
  const value = { up: 'up', building: 'building', failed: 'failed', removing: 'removing', gone: 'gone', down: 'down', none: 'none' }[state] || state;
  const tone = state === 'failed' || s.check === 'failed' || s.containers_unhealthy > 0 ? 'bad'
    : state === 'up' ? 'good' : ['building', 'removing'].includes(state) ? 'busy' : '';
  const tip = state === 'none' ? 'No test stack has been deployed with test-stack up.' : [
    s.branch ? `From ${s.branch} ${s.commit || ''}, by ${s.who || '?'}, started ${at(s.started)}` : '',
    s.where ? `Runs on ${s.where === 'deploy' ? 'the Deploy machine' : s.where + ' (Deploy relays its ports)'}` : '',
    s.step ? `${state === 'failed' ? 'Failed at' : 'Now'}: ${s.step}` : '',
    s.check ? `Smoke check: ${s.check}` : '',
    state === 'gone' ? 'Recorded as up, but its containers are gone.' : '',
    `Containers running: ${s.containers_up}${s.containers_unhealthy ? `, ${s.containers_unhealthy} unhealthy` : ''}`,
    s.updated ? `Updated ${at(s.updated)}` : ''].filter(Boolean).join('\n');
  const note = state === 'building' ? s.step : state === 'down' && s.commit ? `last ${s.commit}` : s.commit || '';
  return infraTile('stack', value, note, 'test stack', tone, tip);
}

function windowsTile(w) {
  const offline = w.link === 'no answer' || (w.tunnel && w.tunnel !== 'Running');
  const signedOut = w.desktop && w.desktop !== 'signed in';
  const value = !w.checked ? 'unknown' : w.run_state === 'running' ? 'running' : offline ? 'offline' : signedOut ? 'sign in' : 'ready';
  const tone = { running: 'busy', offline: 'bad', 'sign in': 'bad', ready: 'good' }[value] || '';
  const tip = !w.checked ? 'The Windows test machine has not been asked yet (excel-harness status).' : [
    `The Windows test machine ${w.link === 'answered' ? 'answered' : 'did not answer'} at ${at(w.checked)}`,
    w.tunnel ? `Tunnel: ${w.tunnel}; codex desktop session: ${w.desktop}; Excel running: ${w.excel}` : '',
    w.harness ? `Harness: ${w.harness}` : '',
    w.install_state ? `Last install: ${w.install_state} (${w.install_from || '?'} for ${w.install_for || '?'}, by ${w.install_by || '?'}, ${at(w.install_at)})` : '',
    w.run_scenario ? `Last run: ${w.run_scenario} ${w.run_state === 'running' ? 'running' : w.run_result || ''} (by ${w.run_by || '?'}, ${at(w.run_at)})` : '',
  ].filter(Boolean).join('\n');
  const note = w.run_state === 'running' ? (w.run_scenario || '').replace(/^scenarios\//, '').replace(/\.yaml$/, '')
    : w.run_result ? `last ${w.run_result}` : '';
  return infraTile('windows', value, note, 'windows excel', tone, tip);
}

function infraStrip(infra) {
  if (!infra) return '';
  return `<div class="fleet-strip fleet-infra">${deployTile(infra.deploy)}${stackTile(infra.stack)}${windowsTile(infra.windows)}</div>`;
}

function strip(all, crew, service, size, queue) {
  const n = stage => all.filter(l => l.stage === stage).length;
  const working = crew.filter(m => !m.chief && m.now.working).length;
  const mode = service ? (service.mode === 'pause' ? 'Paused' : 'Draining') : 'Running';
  return `<div class="fleet-strip">
    <div class="fleet-stat is-mode is-${mode.toLowerCase()}"><span class="fleet-mode-dot"></span><b>${mode}</b></div>
    <div class="fleet-stat"><b>${working}<small>/${crew.length - 1}</small></b><span>at work</span></div>
    ${testMachine(queue)}
    ${size === 'small' ? '' : [['making', 'making'], ['review', 'in review'], ['fixing', 'fixing'], ['queued', 'queued'], ['merged', 'merged']]
      .map(([s, label]) => `<div class="fleet-stat is-${s}"><b>${n(s)}</b><span>${label}</span></div>`).join('')}
  </div>`;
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
  const key = JSON.stringify([size, all.map(l => [l.branch, l.stage, l.waiting, l.since, l.findings, l.adapter, l.bot, l.line]),
    crew.map(m => [m.id, m.now.verb, m.now.branch, m.now.since, m.machine_reachable]), data.service?.mode,
    data.test_queue, data.test_infra, data.visible_cards, [...opened]]);
  if (drawn.get(container)?.key === key) return;

  // members at work in the order of their stations; the resting ones last
  const stageOf = m => STAGES.findIndex(([s]) => s === all.find(l => l.branch === m.now.branch)?.stage);
  const atWork = crew.filter(m => m.now.working && !m.chief).sort((a, b) => stageOf(a) - stageOf(b));
  const resting = crew.filter(m => !m.now.working);
  const shown = size === 'large' ? [crew[0], ...atWork, ...resting] : [crew[0], ...atWork];
  container.innerHTML = `<div class="fleet fleet-${size}">${strip(all, crew, data.service, size, data.test_queue)}
    ${infraStrip(data.test_infra)}
    <div class="fleet-map">${stations(all, crew, Math.max(Number(data.visible_cards) || 0, 0))}
      <div class="fleet-crew">${shown.map(m => crewMember(m, m.now)).join('')}</div>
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
  for (const button of container.querySelectorAll('.fleet-more')) {
    button.addEventListener('click', () => {
      const stage = button.dataset.station;
      if (opened.has(stage)) opened.delete(stage); else opened.add(stage);
      renderFleet(container, data, chief, options);
    });
  }
  drawn.set(container, { key });
}

// elapsed times move every half minute without redrawing anything
setInterval(() => {
  for (const node of document.querySelectorAll('.fleet [data-since]')) node.textContent = elapsed(node.dataset.since);
}, 30000);
