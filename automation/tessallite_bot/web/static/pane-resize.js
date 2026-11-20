// Drag the dividers of the workspace to size its side panels (owner, 20 Nov 2026: "make the
// panels wide resizable").  Each divider sets one panel's width in pixels; the conversation
// keeps the rest and never drops below CHAT_MIN.  Arrow keys move a focused divider, Home
// gives the panel back its natural width, and a double click does the same.  The widths are
// a per-browser convenience kept in localStorage; the page works without it.
// Below the three-column layout (narrow windows) the dividers are hidden by the stylesheet.

const CHAT_MIN = 380;
const STEP = 24;
const LIMITS = { team: [200, 460], live: [240, 1400] };   // below 200px the team cards break
const KEY = 'tessallite_bot_panes';

function load() {
  try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { return {}; }
}

function save(widths) {
  try { localStorage.setItem(KEY, JSON.stringify(widths)); } catch (e) { /* storage unavailable */ }
}

export function initPaneResize(shell) {
  if (!shell) return;
  const widths = load();
  const pane = { team: shell.querySelector('#teamPane'), live: shell.querySelector('#livePanel') };

  // a width that leaves the conversation at least CHAT_MIN beside the other panel
  const clamp = (side, px) => {
    const other = side === 'team' ? 'live' : 'team';
    const otherPx = pane[other].getBoundingClientRect().width;
    const room = shell.getBoundingClientRect().width - otherPx - CHAT_MIN - 14;
    const [low, high] = LIMITS[side];
    return Math.round(Math.max(low, Math.min(high, room, px)));
  };
  // `widths` holds the chosen widths; what is drawn is that width fitted to the window now
  const draw = (side) => {
    if (widths[side] == null) shell.style.removeProperty(`--${side}-w`);
    else shell.style.setProperty(`--${side}-w`, clamp(side, widths[side]) + 'px');
  };
  const apply = (side, px) => {
    if (px == null) delete widths[side];
    else widths[side] = clamp(side, px);
    draw(side);
  };
  for (const side of ['team', 'live']) draw(side);

  for (const handle of shell.querySelectorAll('[data-resize]')) {
    const side = handle.dataset.resize;
    const sync = () => handle.setAttribute('aria-valuenow', String(Math.round(pane[side].getBoundingClientRect().width)));
    handle.setAttribute('aria-valuemin', String(LIMITS[side][0]));
    handle.setAttribute('aria-valuemax', String(LIMITS[side][1]));
    sync();
    handle.addEventListener('pointerdown', (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      shell.classList.add('is-resizing');
      // the width comes from the conversation only: the panel on the other side keeps its own
      const other = side === 'team' ? 'live' : 'team';
      if (widths[other] == null) shell.style.setProperty(`--${other}-w`, Math.round(pane[other].getBoundingClientRect().width) + 'px');
      const startX = event.clientX;
      const startW = pane[side].getBoundingClientRect().width;
      const move = (e) => {
        const delta = side === 'team' ? e.clientX - startX : startX - e.clientX;
        apply(side, startW + delta);
        sync();
      };
      const end = () => {
        handle.removeEventListener('pointermove', move);
        shell.classList.remove('is-resizing');
        save(widths);
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', end, { once: true });
      handle.addEventListener('pointercancel', end, { once: true });
    });
    handle.addEventListener('keydown', (event) => {
      const now = pane[side].getBoundingClientRect().width;
      const grow = side === 'team' ? 'ArrowRight' : 'ArrowLeft';
      const shrink = side === 'team' ? 'ArrowLeft' : 'ArrowRight';
      if (event.key === grow) apply(side, now + STEP);
      else if (event.key === shrink) apply(side, now - STEP);
      else if (event.key === 'Home') apply(side, null);
      else return;
      event.preventDefault();
      sync();
      save(widths);
    });
    handle.addEventListener('dblclick', () => { apply(side, null); sync(); save(widths); });
  }
  // a narrower window can leave no room for a chosen width: fit it again
  window.addEventListener('resize', () => { for (const side of ['team', 'live']) draw(side); });
}
