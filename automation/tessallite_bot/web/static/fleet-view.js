// One row per project and branch, combining task state with the current routine.
import { drawDashboard } from './dashboard.js';
import { drawBoard, workload } from './fleet-board.js';
import { esc } from './common.js';
import { clock, duration, since } from './task-board.js';

const drawn = new WeakMap();
const STOPPED = new Set(['BLOCKED', 'FAILED', 'STOPPED', 'PAUSED']);
// every lane once, in its stage: the change queue first, then the routine's branches
// The task list (board) knows the queue, the change being made and the merged lanes (a merged
// lane leaves the routine's live list); the routine's live list (loop) knows the step of each
// lane in it.  A step's adapter decides the stage: gpt_bridge and chief_of_staff (the Chief
// reading a review) are In review, fixer_bot is Fixing, and only chief_merge is Merging.
const laneKey = lane => JSON.stringify([lane.project, lane.branch]);

export function lanes(data) {
  const out = new Map();
  const tasks = new Map();
  for (const t of data.board?.tasks || []) {
    tasks.set(laneKey(t),t);
    const make = t.stages?.make || {};
    const merge = t.stages?.merge || {};
    const last = (t.stages?.review?.history || []).at(-1);
    if (t.state === 'planned') out.set(laneKey(t), { project: t.project, branch: t.branch, stage: 'queued', track: t.track, order: t.order ?? 0 });
    else if (['running', 'waiting'].includes(make.state)) {
      out.set(laneKey(t), { project: t.project, branch: t.branch, stage: 'making', since: make.since, waiting: make.state === 'waiting', bot: make.bot_id || null });
    } else if (t.state === 'attention') {
      out.set(laneKey(t), {project:t.project,branch:t.branch,stage:'attention',since:t.updated,line:t.status});
    } else if (t.state === 'done' && merge.state === 'done') {
      out.set(laneKey(t), { project: t.project, branch: t.branch, stage: 'merged', since: merge.utc, findings: last?.counts || null });
    }
  }
  for (const e of data.loop || []) {
    if (out.get(laneKey(e))?.stage === 'making') continue;
    const lane = { plan_id:e.plan_id, routine:e.routine, decision_id:e.decision_id, held:e.held, project: e.project, branch: e.branch, since: e.updated, line: e.line, integration: e.integration,
      series:e.series, findings: (e.series || []).at(-1) || null, waiting: e.waiting || e.state === 'QUEUED', adapter: e.adapter,
      bot: e.bot || null, testing: !!e.testing };
    if (e.merged || e.tone === 'done') lane.stage = 'merged';
    else if (e.tone === 'attention' || STOPPED.has(e.state)) lane.stage = 'attention';
    else if (e.adapter === 'fixer_bot') lane.stage = 'fixing';
    else if (e.adapter === 'chief_merge') lane.stage = 'merging';
    else lane.stage = 'review';
    out.set(laneKey(e), lane);
  }
  return [...out.values()].map(lane => {
    const task=tasks.get(laneKey(lane));
    return {title:task?.title, routine:task?.in_routine ? task.routine : null, line:task?.status,
      ...lane, showProject: !data.project && lane.project};
  });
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

function strip(crew, service, queue) {
  const working = crew.filter(m => !m.chief && m.now.working).length;
  const mode = service ? (service.mode === 'pause' ? 'Paused' : 'Draining') : 'Running';
  return `<div class="fleet-strip">
    <div class="fleet-stat is-mode is-${mode.toLowerCase()}"><span class="fleet-mode-dot"></span><b>${mode}</b></div>
    <div class="fleet-stat"><b>${working}<small>/${crew.length - 1}</small></b><span>at work</span></div>
    ${testMachine(queue)}
  </div>`;
}

export function renderFleet(container, data, chief) {
  const all=lanes(data);
  const crew=[{chief:true,name:chief?.name || 'Chief of Staff'},...(data.bots || [])
    .filter(bot=>bot.configured || bot.harnesses?.includes('gpt'))
    .map(bot=>({id:bot.id, name:bot.name, label:bot.configured ? bot.label : 'GPT reviewer',
      now:{working:bot.current?.state==='RUNNING',branch:bot.current?.branch,project:bot.current?.repository}}))];
  const status=strip(crew,data.service,data.test_queue)+infraStrip(data.test_infra);
  drawDashboard(data,workload(all,crew),chief||crew[0]);
  const key=JSON.stringify([all,crew,status]);
  if(container.firstElementChild && drawn.get(container)===key) return;
  drawBoard(container,all,crew,status);
  drawn.set(container,key);
}
