// The live network (spec 3.3, workday point 9): the Chief of Staff, its tools, the Bots
// and the branches in the loop.  It moves only on recorded work: a connection carries a
// moving dot while that step is running, and a node pulses once when its recorded state
// changes.  Nothing here is simulated; with nothing running the picture stands still.

import { botAvatarUrl } from './avatars.js';

const SVG = 'http://www.w3.org/2000/svg';
const W = 320, H = 232;
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
let lastKey = '';
let lastStates = null;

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

function spread(count, y, left = 34, right = W - 34) {
  if (count <= 1) return [{ x: W / 2, y }];
  const step = (right - left) / (count - 1);
  return Array.from({ length: count }, (_, i) => ({ x: left + i * step, y }));
}

// A person (Chief of Staff or Bot): a round portrait with its name underneath.
function person(svg, id, name, at, cls) {
  const g = make('g', { class: 'net-node net-person ' + cls, 'data-node': id }, svg);
  make('title', {}, g).textContent = name;
  const clip = 'clip-' + id.replace(/[^\w-]/g, '');
  make('circle', { r: 15, cx: at.x, cy: at.y, id: clip + '-c' }, make('clipPath', { id: clip }, g));
  make('circle', { r: 16, cx: at.x, cy: at.y, class: 'net-ring' }, g);
  make('text', { x: at.x, y: at.y + 4, class: 'net-initials', 'text-anchor': 'middle' }, g)
    .textContent = String(name || '?').split(/\s+/).map(w => w[0] || '').join('').slice(0, 2).toUpperCase();
  make('text', { x: at.x, y: at.y + 29, class: 'net-label', 'text-anchor': 'middle' }, g).textContent = short(name, 12);
  botAvatarUrl(id).then(url => {
    if (!url || !g.isConnected) return;
    make('image', { href: url, x: at.x - 15, y: at.y - 15, width: 30, height: 30,
      'clip-path': `url(#${clip})`, preserveAspectRatio: 'xMidYMid slice' }, g);
  });
  return g;
}

// A tool (review, merge) or a branch: a small labelled tile.
function tile(svg, id, label, at, cls, width = 74) {
  const g = make('g', { class: 'net-node net-tile ' + cls, 'data-node': id }, svg);
  make('title', {}, g).textContent = label;
  make('rect', { x: at.x - width / 2, y: at.y - 11, width, height: 22, rx: 7, class: 'net-ring' }, g);
  make('text', { x: at.x, y: at.y + 4, class: 'net-tile-text', 'text-anchor': 'middle' }, g).textContent = short(label, 13);
  return g;
}

function edge(svg, a, b, active) {
  const path = `M${a.x},${a.y} C${a.x},${(a.y + b.y) / 2} ${b.x},${(a.y + b.y) / 2} ${b.x},${b.y}`;
  const line = make('path', { d: path, class: 'net-edge' + (active ? ' is-active' : '') }, svg);
  if (active && !reduceMotion) {
    const dot = make('circle', { r: 3, class: 'net-dot' }, svg);
    make('animateMotion', { dur: '2.4s', repeatCount: 'indefinite', path }, dot);
  }
  return line;
}

export function renderNetwork(container, data, chief) {
  if (!container) return;
  const bots = (data.bots || data.operators || []).filter(b => b.configured).slice(0, 6);
  const loop = (data.loop || []).slice(0, 6);
  const key = JSON.stringify([chief?.name, bots.map(b => [b.id, b.status]), loop.map(e => [e.branch, e.state, e.adapter, e.bot])]);
  if (key === lastKey) return;          // nothing recorded has changed: keep the picture as it is
  lastKey = key;

  const svg = make('svg', { viewBox: `0 0 ${W} ${H}`, class: 'net-svg', role: 'img' });
  make('title', {}, svg).textContent = 'Live network of the team at work';
  const at = {
    chief: { x: W / 2, y: 26 },
    review: { x: 70, y: 86 },
    merge: { x: W - 70, y: 86 },
  };
  spread(bots.length, 146).forEach((p, i) => { at['bot:' + bots[i].id] = p; });
  spread(loop.length, 208, 40, W - 40).forEach((p, i) => { at['branch:' + loop[i].branch] = p; });
  const integration = loop.find(e => e.integration);

  // connections: faint while idle; lit with a moving dot while the step is running
  const lit = new Set();
  for (const e of loop) {
    if (e.state !== 'RUNNING') continue;
    const branch = at['branch:' + e.branch];
    if (e.adapter === 'gpt_bridge') { edge(svg, at.review, branch, true); lit.add('review'); }
    else if (e.adapter === 'chief_of_staff') edge(svg, at.chief, branch, true);
    else if (e.adapter === 'fixer_bot' && at['bot:' + e.bot]) edge(svg, at['bot:' + e.bot], branch, true);
    else if (e.adapter === 'git_merge') {
      edge(svg, at.merge, branch, true); lit.add('merge');
      if (integration && integration.branch !== e.branch) edge(svg, branch, at['branch:' + integration.branch], true);
    }
  }
  edge(svg, at.chief, at.review, lit.has('review'));
  edge(svg, at.chief, at.merge, lit.has('merge'));
  for (const b of bots) edge(svg, at.chief, at['bot:' + b.id], b.status === 'Working');

  person(svg, 'chief', chief?.name || 'Chief of Staff', at.chief, 'is-chief');
  tile(svg, 'review', 'GPT review', at.review, lit.has('review') ? 'is-active' : '');
  tile(svg, 'merge', 'Merge', at.merge, lit.has('merge') ? 'is-active' : '');
  for (const b of bots) person(svg, b.id, b.name, at['bot:' + b.id], b.status === 'Working' ? 'is-active' : '');
  for (const e of loop) {
    tile(svg, 'branch:' + e.branch, e.branch, at['branch:' + e.branch],
      'is-' + e.tone + (e.integration ? ' is-integration' : ''), loop.length > 4 ? 56 : 70)
      .querySelector('title').textContent = e.branch + ': ' + e.line;
  }
  if (!loop.length) {
    make('text', { x: W / 2, y: 212, class: 'net-empty', 'text-anchor': 'middle' }, svg)
      .textContent = 'No branches in a routine yet';
  }

  // a node whose recorded state changed since the last picture pulses once
  const states = new Map(loop.map(e => ['branch:' + e.branch, e.state + e.adapter])
    .concat(bots.map(b => [b.id, b.status])));
  if (lastStates) {
    for (const [id, state] of states) {
      if (lastStates.get(id) !== state) svg.querySelector(`[data-node="${CSS.escape(id)}"]`)?.classList.add('pulse');
    }
  }
  lastStates = states;
  container.replaceChildren(svg);
}
