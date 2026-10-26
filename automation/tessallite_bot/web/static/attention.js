// tessallite-bot — what needs the owner, in one place on the main page: the bell in the top
// bar (its count and list) and the banner shown when the server does not accept this
// browser's access token.  It listens to the rest of the page: the live panel's "Needs you"
// items (attention:items), the conversation's open decision cards (attention:decisions) and
// the API's answers (auth:failed / auth:ok, sent by common.api).

import { esc } from './common.js';

const bell = document.getElementById('attentionBell');
const count = document.getElementById('attentionCount');
const list = document.getElementById('attentionList');
const banner = document.getElementById('tokenBanner');
const parts = { items: [], decisions: [], token: null };

function render() {
  const all = [
    ...(parts.token ? [{ text: parts.token, href: '/settings#access' }] : []),
    ...parts.decisions.map((id) => ({ text: 'A decision is waiting for you in the conversation', entry: id })),
    ...parts.items,
  ];
  count.textContent = all.length ? String(all.length) : '';
  count.hidden = !all.length;
  bell.classList.toggle('has-items', Boolean(all.length));
  bell.setAttribute('aria-label', all.length ? `${all.length} thing${all.length === 1 ? '' : 's'} need you` : 'Nothing needs you');
  list.innerHTML = all.length
    ? all.map((item, i) => `<button type="button" class="attention-row" data-i="${i}">${esc(item.text)}</button>`).join('')
    : '<p class="attention-empty">Nothing needs you right now.</p>';
  list.querySelectorAll('[data-i]').forEach((row) => row.addEventListener('click', () => {
    const item = all[Number(row.dataset.i)];
    list.hidden = true;
    bell.setAttribute('aria-expanded', 'false');
    if (item.href) { window.location.href = item.href; return; }
    const target = item.entry ? document.querySelector(`[data-entry="${item.entry}"]`) : document.getElementById(item.target);
    if (target) { target.scrollIntoView({ block: 'center' }); target.classList.add('flash'); setTimeout(() => target.classList.remove('flash'), 1600); }
  }));
}

bell.addEventListener('click', () => {
  list.hidden = !list.hidden;
  bell.setAttribute('aria-expanded', String(!list.hidden));
});
document.addEventListener('click', (e) => {
  if (!list.hidden && !e.target.closest('.attention')) { list.hidden = true; bell.setAttribute('aria-expanded', 'false'); }
});
window.addEventListener('attention:items', (e) => { parts.items = e.detail.items || []; render(); });
window.addEventListener('attention:decisions', (e) => { parts.decisions = e.detail.ids || []; render(); });
window.addEventListener('auth:failed', (e) => {
  parts.token = e.detail.hasToken ? 'The access token in this browser is not accepted' : 'This browser has no access token';
  banner.querySelector('[data-token-text]').textContent = parts.token + '. Nothing can be shown or sent until it is set.';
  banner.hidden = false;
  render();
});
window.addEventListener('auth:ok', () => {
  if (!parts.token) return;
  parts.token = null;
  banner.hidden = true;
  render();
});
render();
