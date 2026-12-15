// tessallite-bot — helpers shared by the chat page and the configuration pages.

const TOKEN_KEY = 'tessallite_bot_token';
const THEME_KEY = 'tessallite_bot_theme';

export function getToken() {
  try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
}

export function setToken(value) {
  try { localStorage.setItem(TOKEN_KEY, value.trim()); } catch (e) { /* storage unavailable */ }
}

export function headers(extra = {}) {
  const h = { 'Content-Type': 'application/json', ...extra };
  const token = getToken();
  if (token) h.Authorization = `Bearer ${token}`;
  return h;
}

// One way to call the API: JSON in, JSON out, errors carry the server's detail.
export async function api(url, options = {}) {
  const init = { ...options, headers: headers(options.headers || {}) };
  if (init.body && typeof init.body !== 'string') init.body = JSON.stringify(init.body);
  const resp = await fetch(url, init);
  // the page says whether the server accepts this browser's access token (banner, bell)
  if (resp.status === 401) window.dispatchEvent(new CustomEvent('auth:failed', { detail: { hasToken: Boolean(getToken()) } }));
  else if (resp.ok) window.dispatchEvent(new CustomEvent('auth:ok'));
  let data = null;
  try { data = await resp.json(); } catch (e) { data = null; }
  if (!resp.ok) {
    const detail = data && data.detail !== undefined ? data.detail : `HTTP ${resp.status}`;
    const error = new Error(typeof detail === 'string' ? detail : (detail.message || JSON.stringify(detail)));
    error.status = resp.status;
    error.detail = detail;
    throw error;
  }
  return data;
}

export function esc(value) {
  if (value === null || value === undefined) return '';
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

export function badge(state) {
  const s = String(state || 'unknown').toLowerCase();
  return `<span class="badge badge-${esc(s)}">${esc(String(state || 'UNKNOWN').toUpperCase())}</span>`;
}

export function el(html) {
  const t = document.createElement('template');
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}

export function shortTime(iso) {
  if (!iso) return '';
  return String(iso).replace('T', ' ').substring(0, 19) + ' UTC';
}

// ANSI escape sequences in agent logs, rendered as styled spans.
const ANSI = { 1: 'ansi-bold', 31: 'ansi-red', 32: 'ansi-green', 33: 'ansi-yellow', 34: 'ansi-blue',
  35: 'ansi-magenta', 36: 'ansi-cyan', 90: 'ansi-gray', 91: 'ansi-red', 92: 'ansi-green',
  93: 'ansi-yellow', 94: 'ansi-blue' };

export function decodeAnsi(text) {
  if (!text) return '';
  const re = /\x1b\[([0-9;]*)m/g;
  let html = '';
  let last = 0;
  let open = 0;
  let match;
  while ((match = re.exec(text)) !== null) {
    html += esc(text.slice(last, match.index));
    last = re.lastIndex;
    const codes = match[1].split(';').filter(Boolean).map(Number);
    if (codes.length === 0 || codes.includes(0)) {
      html += '</span>'.repeat(open);
      open = 0;
      continue;
    }
    const classes = codes.map(c => ANSI[c]).filter(Boolean);
    if (classes.length) {
      html += `<span class="${classes.join(' ')}">`;
      open += 1;
    }
  }
  html += esc(text.slice(last));
  html += '</span>'.repeat(open);
  return html;
}

// Theme: follows the system until the owner picks light or dark; remembered.  The switch sits
// in the main page header (owner, 20 Nov 2026); its icon shows the mode it switches to.
export function initTheme(button) {
  const apply = (theme) => {
    if (theme === 'light' || theme === 'dark') {
      document.documentElement.setAttribute('data-theme', theme);
    } else {
      document.documentElement.removeAttribute('data-theme');
    }
    if (button) {
      const label = currentIsDark() ? 'Switch to light mode' : 'Switch to dark mode';
      button.dataset.dark = String(currentIsDark());
      button.setAttribute('aria-label', label);
      button.title = label;
    }
  };
  const currentIsDark = () => {
    const set = document.documentElement.getAttribute('data-theme');
    if (set) return set === 'dark';
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  };
  let stored = '';
  try { stored = localStorage.getItem(THEME_KEY) || ''; } catch (e) { stored = ''; }
  apply(stored);
  // with no choice made, the page follows a change of the system theme
  window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener?.('change', () => {
    if (!document.documentElement.getAttribute('data-theme')) apply('');
  });
  if (button) {
    button.addEventListener('click', () => {
      const next = currentIsDark() ? 'light' : 'dark';
      try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* storage unavailable */ }
      apply(next);
    });
  }
}

// Log stream (Server-Sent Events).  The token travels as a query parameter
// because EventSource cannot send headers.
export function openLogStream(planId, jobId, onData) {
  const params = new URLSearchParams();
  if (jobId) params.set('job', jobId);
  const token = getToken();
  if (token) params.set('token', token);
  const source = new EventSource(`/api/plans/${encodeURIComponent(planId)}/logs/stream?${params}`);
  source.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      onData(data);
      if (data.finished) source.close();
    } catch (e) { /* ignore a malformed event */ }
  };
  source.onerror = () => source.close();
  return source;
}

// A project change invalidates both the open details and any response still in flight.
export function projectDialog(dialog) {
  const controller = new AbortController();
  const {signal} = controller;
  const close = () => {
    controller.abort();
    dialog.close();
    dialog.remove();
  };
  window.addEventListener('projectchange', close, {signal});
  dialog.querySelector('[data-close]').addEventListener('click', close);
  dialog.addEventListener('cancel', close);
  dialog.addEventListener('click', e => { if (e.target === dialog) close(); });
  return {signal, close};
}
