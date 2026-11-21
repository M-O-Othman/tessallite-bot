// A routine drawn as a flow: one box per step, labelled outcome arrows between them.
// Used read-only by the routine card in the conversation and editable on the Automation
// page, so both show the same picture of the same definition.
import { esc } from './common.js';

const BOX_W = 210, BOX_H = 128, GAP_X = 46, GAP_Y = 64, PAD = 18, LOOP_LANE = 26;
// $owner: the loop flowchart's route to the owner (loop-flow.js); routines never declare it
const ENDS = { $done: 'Done', $blocked: 'Stopped', $pause: 'Paused', $owner: 'You' };
const SVG = 'http://www.w3.org/2000/svg';

export const words = (id) => String(id || '').replace(/[_-]+/g, ' ').replace(/^./, c => c.toUpperCase());

// Rows by distance from where the routine starts (and where the integration branch
// starts); anything still unplaced starts a new group below.
function layout(definition) {
  const steps = definition.steps || [];
  const byEvent = new Map(steps.map(s => [s.event, s]));
  const depth = new Map();
  const seeds = [definition.start_event, definition.policy?.integration_start_event, ...steps.map(s => s.event)];
  for (const seed of seeds) {
    if (!byEvent.has(seed) || depth.has(seed)) continue;
    depth.set(seed, depth.size ? Math.max(...depth.values()) + 1 : 0);
    const queue = [seed];
    while (queue.length) {
      const event = queue.shift();
      for (const next of Object.values(byEvent.get(event).outcomes || {})) {
        if (byEvent.has(next) && !depth.has(next)) { depth.set(next, depth.get(event) + 1); queue.push(next); }
      }
    }
  }
  const rows = [];
  for (const s of steps) (rows[depth.get(s.event)] ||= []).push(s.event);
  const width = Math.max(1, ...rows.map(r => (r || []).length));
  const place = new Map();
  rows.forEach((row, y) => (row || []).forEach((event, i) => {
    const offset = (width - row.length) * (BOX_W + GAP_X) / 2;
    place.set(event, { x: PAD + offset + i * (BOX_W + GAP_X), y: PAD + y * (BOX_H + GAP_Y), row: y });
  }));
  return { place, rows: rows.length, width };
}

function toolName(tools, id) {
  const tool = (tools || []).find(t => t.id === id);
  // the step names who does it: the Chief of Staff, the fixer Bots, the reviewer and its machine
  if (!tool) return id ? id + ' (not installed)' : 'No tool chosen';
  return tool.performed_by && tool.performed_by !== tool.label ? tool.label + ' · ' + tool.performed_by : tool.label;
}

function path(svg, d, cls) {
  const p = document.createElementNS(SVG, 'path');
  p.setAttribute('d', d); p.setAttribute('class', cls);
  p.setAttribute('marker-end', 'url(#flowArrow)');
  svg.appendChild(p);
}

function label(svg, x, y, text) {
  const t = document.createElementNS(SVG, 'text');
  t.setAttribute('x', x); t.setAttribute('y', y); t.setAttribute('class', 'flow-edge-label');
  t.setAttribute('text-anchor', 'middle');
  t.textContent = text;
  svg.appendChild(t);
}

// renderFlow(definition, {tools, selected, onSelect, markers}) -> element.  Without onSelect
// the drawing is read-only.  markers: {event: [{label, title, tone}]}, the branches now at a
// step (the loop flowchart); such a step is drawn lit.
export function renderFlow(definition, options = {}) {
  const { tools = [], selected = null, onSelect = null, markers = {} } = options;
  const { place, rows, width } = layout(definition);
  const totalW = PAD * 2 + width * BOX_W + (width - 1) * GAP_X + LOOP_LANE * 3;
  const totalH = PAD * 2 + rows * BOX_H + rows * GAP_Y;   // the last gap carries back arrows
  const host = document.createElement('div');
  host.className = 'flow-scroll';
  const canvas = document.createElement('div');
  canvas.className = 'flow-canvas';
  canvas.style.width = totalW + 'px';
  canvas.style.height = totalH + 'px';
  canvas.setAttribute('role', 'group');
  canvas.setAttribute('aria-label', 'Routine flow');
  host.appendChild(canvas);

  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('class', 'flow-edges');
  svg.setAttribute('width', totalW); svg.setAttribute('height', totalH);
  svg.innerHTML = '<defs><marker id="flowArrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"/></marker></defs>';
  canvas.appendChild(svg);

  let lane = 0;
  for (const step of definition.steps || []) {
    const from = place.get(step.event);
    for (const [outcome, next] of Object.entries(step.outcomes || {})) {
      const to = place.get(next);
      if (!to) continue;   // an end: shown inside the box
      if (to.row > from.row) {
        const x1 = from.x + BOX_W / 2, y1 = from.y + BOX_H, x2 = to.x + BOX_W / 2, y2 = to.y;
        const mid = (y1 + y2) / 2;
        path(svg, `M${x1},${y1} C${x1},${mid} ${x2},${mid} ${x2},${y2 - 2}`, 'flow-edge');
        label(svg, (x1 + x2) / 2, mid - 4, words(outcome));
      } else {
        // back to an earlier (or the same) row: down into the gap under the row, along
        // it to a lane right of every box, up, and into the target's right side
        lane += 1;
        const right = PAD + width * (BOX_W + GAP_X) - GAP_X + laneOffset(lane);
        const x1 = from.x + BOX_W * 0.75, y1 = from.y + BOX_H;
        const below = from.y + BOX_H + GAP_Y / 2 - 6 + (lane % 3) * 6;
        const x2 = to.x + BOX_W, y2 = to.y + BOX_H / 2;
        path(svg, `M${x1},${y1} L${x1},${below} L${right},${below} L${right},${y2} L${x2 + 2},${y2}`, 'flow-edge flow-edge-back');
        label(svg, right, (below + y2) / 2, words(outcome));
      }
    }
  }

  for (const step of definition.steps || []) {
    const at = place.get(step.event);
    const ends = Object.entries(step.outcomes || {}).filter(([, next]) => ENDS[next]);
    const box = document.createElement(onSelect ? 'button' : 'div');
    if (onSelect) { box.type = 'button'; box.addEventListener('click', () => onSelect(step.event)); }
    const here = markers[step.event] || [];
    box.className = 'flow-box' + (step.event === selected ? ' is-selected' : '')
      + (step.event === definition.start_event ? ' is-start' : '') + (here.length ? ' is-here' : '');
    box.style.left = at.x + 'px'; box.style.top = at.y + 'px';
    box.style.width = BOX_W + 'px'; box.style.height = BOX_H + 'px';
    box.dataset.event = step.event;
    const badge = step.event === definition.start_event ? 'Start'
      : step.event === definition.policy?.integration_start_event ? 'Integration start' : '';
    box.innerHTML = `<span class="flow-box-head">${badge ? `<span class="flow-start">${badge}</span>` : ''}`
      + `<strong>${esc(words(step.event))}</strong></span>`
      + (here.length ? `<span class="flow-here">${here.slice(0, 4).map(m =>
        `<span class="flow-here-chip is-${esc(m.tone || 'waiting')}" title="${esc(m.title || m.label)}">${esc(m.label)}</span>`).join('')}`
        + (here.length > 4 ? `<span class="flow-here-chip" title="${esc(here.slice(4).map(m => m.label).join(', '))}">+${here.length - 4}</span>` : '')
        + '</span>' : '')
      + `<span class="flow-tool">${esc(toolName(tools, step.tool))}</span>`
      + `<span class="flow-task">${esc(step.task || 'No task written yet')}</span>`
      + (ends.length ? `<span class="flow-ends">${ends.slice(0, 2).map(([o, n]) =>
        `<span class="flow-end flow-end-${n.slice(1)}">${esc(words(o))} → ${ENDS[n]}</span>`).join('')}`
        + (ends.length > 2 ? `<span class="flow-end">+${ends.length - 2} more</span>` : '') + '</span>' : '');
    box.setAttribute('aria-label', `${words(step.event)}: ${toolName(tools, step.tool)}. ${step.task || ''}`);
    canvas.appendChild(box);
  }
  return host;
}

function laneOffset(lane) { return LOOP_LANE * Math.min(lane, 3); }

export { ENDS };
