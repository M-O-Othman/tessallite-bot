// tessallite-bot — Operator avatars: abstract tile glyphs in the Tessallite style.
// No faces, robots or uploads.  Each glyph is a few geometric shapes; the gold accent is
// used for one small element only.

const GLYPHS = {
  compass: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M12 5.5l2.2 6.5L12 18.5 9.8 12z" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="var(--accent)"/>',
  prism: '<path d="M12 3.5l8 14H4z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M12 3.5v14" stroke="currentColor" stroke-width="1.2"/><path d="M12 10.5l4 7h-4z" fill="var(--accent)"/>',
  orbit: '<ellipse cx="12" cy="12" rx="9" ry="4.2" fill="none" stroke="currentColor" stroke-width="1.5" transform="rotate(-25 12 12)"/><circle cx="12" cy="12" r="3.2" fill="currentColor"/><circle cx="19.2" cy="8.6" r="1.5" fill="var(--accent)"/>',
  spark: '<path d="M12 3v6M12 15v6M3 12h6M15 12h6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><rect x="9.6" y="9.6" width="4.8" height="4.8" rx="1" fill="var(--accent)" transform="rotate(45 12 12)"/>',
  wave: '<path d="M3 9c3-3 6 3 9 0s6-3 9 0M3 15c3-3 6 3 9 0s6-3 9 0" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><circle cx="12" cy="12" r="1.5" fill="var(--accent)"/>',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1.2" fill="currentColor"/><rect x="13" y="4" width="7" height="7" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.2" fill="var(--accent)"/>',
  keystone: '<path d="M6 20l2.5-15h7L18 20z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M10 9h4l-.6 4h-2.8z" fill="var(--accent)"/>',
  delta: '<path d="M4 18L12 5l8 13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M8.5 18L12 12.2 15.5 18z" fill="currentColor"/><circle cx="12" cy="20" r="1.3" fill="var(--accent)"/>',
};

function initials(name) {
  // letters only: the result is placed into markup
  return String(name || '?').split(/[\s·/_-]+/).filter(Boolean).slice(0, 2)
    .map((w) => w[0].toUpperCase()).join('').replace(/[^A-Z0-9]/g, '') || '?';
}

export function avatar(id, name) {
  const glyph = GLYPHS[id];
  if (!glyph) return `<span class="avatar monogram" aria-hidden="true">${initials(name)}</span>`;
  return `<span class="avatar" aria-hidden="true"><svg viewBox="0 0 24 24">${glyph}</svg></span>`;
}

// The same glyph for use inside an SVG (24 x 24 units, drawn in the current colour).
export function glyph(id, name) {
  if (GLYPHS[id]) return `<rect width="24" height="24" rx="7" class="glyph-bg"/><g transform="translate(2 2) scale(0.833)">${GLYPHS[id]}</g>`;
  return `<rect width="24" height="24" rx="7" class="glyph-bg"/><text x="12" y="16" text-anchor="middle" class="glyph-text">${initials(name)}</text>`;
}


// Custom PNG images are fetched through the authenticated API and cached in memory.
// The glyph is a fallback only; never put access tokens in image URLs.
import { headers, esc } from './common.js';
const botImages = new Map();

// kind 'bots' (a Bot or the Chief of Staff) or 'harnesses' (for example the GPT review harness)
export function pictureUrl(kind, id) {
  if (!id) return Promise.resolve(null);
  const key = kind + '/' + id;
  if (!botImages.has(key)) {
    botImages.set(key, fetch('/api/' + kind + '/' + encodeURIComponent(id) + '/avatar', {headers: headers()})
      .then(async (response) => response.ok && /^image\/(png|jpeg)\b/.test(response.headers.get('content-type') || '')
        ? URL.createObjectURL(await response.blob()) : null)
      .catch(() => null));
  }
  return botImages.get(key);
}

export function invalidatePicture(kind, id) {
  const key = kind + '/' + id;
  const previous = botImages.get(key);
  botImages.delete(key);
  if (previous) previous.then((url) => { if (url) URL.revokeObjectURL(url); });
}


// Where a Chief of Staff or Bot runs, with which tool and model: "build-host · codex · model-x (high)".
export function runtimeLine(who) {
  const harness = who.active_harness || who.harness || who.preferred_harness;
  const model = who.model ? who.model + (who.effort ? ' (' + who.effort + ')' : '') : (harness ? 'harness default model' : '');
  return [who.machine || 'No machine', harness || 'No harness', model].filter(Boolean).join(' · ');
}

export function botAvatarMarkup(id, symbol, name, kind = 'bots') {
  return '<span class="bot-avatar" data-bot-avatar-id="' + esc(id) + '" data-picture-kind="' + esc(kind) + '">' + avatar(symbol, name) + '</span>';
}

export function hydrateBotAvatars(container) {
  for (const node of container.querySelectorAll('[data-bot-avatar-id]')) {
    const id = node.getAttribute('data-bot-avatar-id');
    pictureUrl(node.getAttribute('data-picture-kind') || 'bots', id).then((url) => {
      if (!url || !node.isConnected || node.querySelector('img')) return;
      const img = document.createElement('img');
      img.src = url;
      img.alt = '';
      img.className = 'bot-avatar-image';
      node.appendChild(img);
    });
  }
}
