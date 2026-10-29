// The live network (spec 3.3, workday point 9): the Chief of Staff, its tools, the Bots
// and the branches in the loop.  It moves only on recorded work: a connection carries a
// moving dot while that step is running, and a node pulses once when its recorded state
// changes.  What is being worked on now is drawn bright; everything else is dimmed.
// Nothing here is simulated; with nothing running the picture stands still.
//
// The same drawing serves the side panel (small) and the enlarged view (large): every
// position is computed from the width, and branches wrap into as many rows as they need.

import { botAvatarUrl } from './avatars.js';

const SVG = 'http://www.w3.org/2000/svg';
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const SIZES = {
  small: { w: 320, tile: 66, label: 11, gap: 6, row: 30, pad: 12 },
  large: { w: 960, tile: 200, label: 28, gap: 12, row: 40, pad: 28 },
};
// what each container last drew, so an unchanged picture is left alone
const drawn = new WeakMap();
// running first, then what needs attention, then waiting; a finished (merged) branch has left
// the loop and is not drawn
const ORDER = { active: 0, attention: 1, waiting: 2 };

function make(tag, attrs = {}, parent = null) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}

function short(text, n) {
  const value = String(text || '');
  return value.length > n ? value.slice(0, n - 1) + '…' : value;
}

// branch names often share a long start ("issue-group-…"): show their distinctive end
function tail(text, n) {
  const value = String(text || '');
  return value.length > n ? '…' + value.slice(value.length - n + 1) : value;
}

function spread(count, y, left, right) {
  if (count <= 1) return [{ x: (left + right) / 2, y }];
  const step = (right - left) / (count - 1);
  return Array.from({ length: count }, (_, i) => ({ x: left + i * step, y }));
}

// A person (Chief of Staff or Bot): a round portrait with its name underneath.
function person(svg, id, name, at, cls, size) {
  const g = make('g', { class: 'net-node net-person ' + cls, 'data-node': id }, svg);
  make('title', {}, g).textContent = name;
  const clip = 'clip-' + size + '-' + id.replace(/[^\w-]/g, '');
  make('circle', { r: 15, cx: at.x, cy: at.y }, make('clipPath', { id: clip }, g));
  make('circle', { r: 16, cx: at.x, cy: at.y, class: 'net-ring' }, g);
  make('text', { x: at.x, y: at.y + 4, class: 'net-initials', 'text-anchor': 'middle' }, g)
    .textContent = String(name || '?').split(/\s+/).map(w => w[0] || '').join('').slice(0, 2).toUpperCase();
  make('text', { x: at.x, y: at.y + 29, class: 'net-label', 'text-anchor': 'middle' }, g).textContent = short(name, 14);
  botAvatarUrl(id).then(url => {
    if (!url || !g.isConnected) return;
    make('image', { href: url, x: at.x - 15, y: at.y - 15, width: 30, height: 30,
      'clip-path': `url(#${clip})`, preserveAspectRatio: 'xMidYMid slice' }, g);
  });
  return g;
}

// A tool (review, merge) or a branch: a small labelled tile.
function tile(svg, id, label, at, cls, width, chars, cut = short) {
  const g = make('g', { class: 'net-node net-tile ' + cls, 'data-node': id }, svg);
  make('title', {}, g).textContent = label;
  make('rect', { x: at.x - width / 2, y: at.y - 11, width, height: 22, rx: 7, class: 'net-ring' }, g);
  make('text', { x: at.x, y: at.y + 4, class: 'net-tile-text', 'text-anchor': 'middle' }, g).textContent = cut(label, chars);
  return g;
}

function edge(svg, a, b, active) {
  const path = `M${a.x},${a.y} C${a.x},${(a.y + b.y) / 2} ${b.x},${(a.y + b.y) / 2} ${b.x},${b.y}`;
  make('path', { d: path, class: 'net-edge' + (active ? ' is-active' : ' is-dim') }, svg);
  if (active && !reduceMotion) {
    const dot = make('circle', { r: 3, class: 'net-dot' }, svg);
    make('animateMotion', { dur: '2.4s', repeatCount: 'indefinite', path }, dot);
  }
}

// renderNetwork(container, data, chief, {size: 'small' | 'large'})
export function renderNetwork(container, data, chief, options = {}) {
  if (!container) return;
  const size = options.size === 'large' ? 'large' : 'small';
  const s = SIZES[size];
  const bots = (data.bots || data.operators || []).filter(b => b.configured);
  const loop = (data.loop || []).filter(e => e.tone !== 'done').sort((a, b) => (ORDER[a.tone] ?? 4) - (ORDER[b.tone] ?? 4));
  const key = JSON.stringify([size, chief?.name, bots.map(b => [b.id, b.status]),
    loop.map(e => [e.branch, e.state, e.adapter, e.bot, e.tone, e.waiting])]);
  const before = drawn.get(container);
  if (before && before.key === key) return;   // nothing recorded has changed

  // geometry: Chief, tools, Bots, then the branches in wrapped rows
  const W = s.w;
  const columns = Math.max(1, Math.floor((W - 2 * s.pad + s.gap) / (s.tile + s.gap)));
  const rows = Math.max(1, Math.ceil(loop.length / columns));
  const top = { chief: 26, tools: 82, bots: 140, branches: 206 };
  const H = top.branches + rows * s.row + s.pad;
  const svg = make('svg', { viewBox: `0 0 ${W} ${H}`, class: 'net-svg net-' + size, role: 'img' });
  make('title', {}, svg).textContent = 'Live network of the team at work';
  const at = {
    chief: { x: W / 2, y: top.chief },
    review: { x: W * 0.22, y: top.tools },
    merge: { x: W * 0.78, y: top.tools },
  };
  spread(bots.length, top.bots, s.pad + 30, W - s.pad - 30).forEach((p, i) => { at['bot:' + bots[i].id] = p; });
  const used = Math.min(columns, loop.length);
  const left = (W - (used * s.tile + (used - 1) * s.gap)) / 2 + s.tile / 2;
  loop.forEach((e, i) => {
    at['branch:' + e.branch] = { x: left + (i % columns) * (s.tile + s.gap), y: top.branches + Math.floor(i / columns) * s.row };
  });
  const integration = loop.find(e => e.integration);

  // what is being worked on now
  const lit = new Set(['chief']);
  const working = e => e.state === 'RUNNING' && !e.waiting;   // claimed but not yet started is waiting
  for (const e of loop) {
    if (!working(e)) continue;
    lit.add('branch:' + e.branch);
    if (e.adapter === 'gpt_bridge') lit.add('review');
    if (e.adapter === 'chief_merge') { lit.add('merge'); if (integration) lit.add('branch:' + integration.branch); }
    if (e.adapter === 'fixer_bot' && e.bot) lit.add('bot:' + e.bot);
  }
  for (const b of bots) if (b.status === 'Working') lit.add('bot:' + b.id);

  // connections: the structure is faint; a running step is lit with a moving dot
  edge(svg, at.chief, at.review, lit.has('review'));
  edge(svg, at.chief, at.merge, lit.has('merge'));
  for (const b of bots) edge(svg, at.chief, at['bot:' + b.id], lit.has('bot:' + b.id));
  for (const e of loop) {
    if (!working(e)) continue;
    const branch = at['branch:' + e.branch];
    if (e.adapter === 'gpt_bridge') edge(svg, at.review, branch, true);
    else if (e.adapter === 'chief_of_staff') edge(svg, at.chief, branch, true);
    else if (e.adapter === 'fixer_bot' && at['bot:' + e.bot]) edge(svg, at['bot:' + e.bot], branch, true);
    else if (e.adapter === 'chief_merge') {
      edge(svg, at.merge, branch, true);
      if (integration && integration.branch !== e.branch) edge(svg, branch, at['branch:' + integration.branch], true);
    }
  }

  const dim = id => (lit.has(id) ? 'is-active' : 'is-dim');
  person(svg, 'chief', chief?.name || 'Chief of Staff', at.chief, 'is-chief', size);
  tile(svg, 'review', 'GPT review', at.review, dim('review'), size === 'large' ? 120 : 74, 16);
  tile(svg, 'merge', 'Merge', at.merge, dim('merge'), size === 'large' ? 120 : 74, 16);
  for (const b of bots) person(svg, b.id, b.name, at['bot:' + b.id], dim('bot:' + b.id), size);
  for (const e of loop) {
    const id = 'branch:' + e.branch;
    tile(svg, id, e.branch, at[id], `is-${e.tone} ${dim(id)}${e.integration ? ' is-integration' : ''}`, s.tile, s.label, tail)
      .querySelector('title').textContent = e.branch + ': ' + e.line;
  }
  if (!loop.length) {
    make('text', { x: W / 2, y: top.branches + 4, class: 'net-empty', 'text-anchor': 'middle' }, svg)
      .textContent = (data.loop || []).length ? 'No branch in the loop now' : 'No branches in a routine yet';
  }

  // a node whose recorded state changed since this container's last picture pulses once
  const states = new Map(loop.map(e => ['branch:' + e.branch, e.state + e.adapter])
    .concat(bots.map(b => [b.id, b.status])));   // a Bot's portrait is tagged with its id
  if (before) {
    for (const [id, state] of states) {
      if (before.states.get(id) !== state) svg.querySelector(`[data-node="${CSS.escape(id)}"]`)?.classList.add('pulse');
    }
  }
  drawn.set(container, { key, states });
  container.replaceChildren(svg);
}
