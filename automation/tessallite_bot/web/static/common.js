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

// Theme: follows the system until the owner picks light or dark; remembered.
export function initTheme(button) {
  const apply = (theme) => {
    if (theme === 'light' || theme === 'dark') {
      document.documentElement.setAttribute('data-theme', theme);
    } else {
      document.documentElement.removeAttribute('data-theme');
    }
    if (button) {
      const dark = currentIsDark();
      button.textContent = dark ? 'Light' : 'Dark';
      button.setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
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
  if (button) {
    button.addEventListener('click', () => {
      const next = currentIsDark() ? 'light' : 'dark';
      try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* storage unavailable */ }
      apply(next);
    });
  }
}

// The token field in the top bar (the API needs it when the server sets one).
export function initToken(button, pop, input, onChange) {
  input.value = getToken();
  button.addEventListener('click', () => {
    pop.classList.toggle('open');
    if (pop.classList.contains('open')) input.focus();
  });
  input.addEventListener('change', () => {
    setToken(input.value);
    pop.classList.remove('open');
    if (onChange) onChange();
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') input.dispatchEvent(new Event('change'));
    if (e.key === 'Escape') pop.classList.remove('open');
  });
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

// The top bar's Menu button on narrow screens.
export function initMenu() {
  const button = document.getElementById('btnMenu');
  const menu = document.getElementById('navMore');
  if (!button || !menu) return;
  button.addEventListener('click', () => {
    const open = !menu.classList.contains('open');
    menu.classList.toggle('open', open);
    button.setAttribute('aria-expanded', String(open));
  });
  document.addEventListener('click', (e) => {
    if (!menu.contains(e.target) && e.target !== button) {
      menu.classList.remove('open');
      button.setAttribute('aria-expanded', 'false');
    }
  });
}
