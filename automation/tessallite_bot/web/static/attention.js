// Inbox count and navigation to the original decision or plan.
import { navigate } from './navigation.js';

const banner = document.getElementById('tokenBanner');

export function openJob(planId, reason='') {
  window.dispatchEvent(new CustomEvent('work:open-plan', {detail: {planId,reason}}));
}

// Scroll the conversation to a card and mark it; false when it is not on the page.
export function goToCard(id) {
  const target = document.querySelector(`[data-entry="${id}"]`);
  if (!target) return false;
  navigate('chat');
  target.scrollIntoView({ block: 'center' });
  target.classList.add('flash');
  setTimeout(() => target.classList.remove('flash'), 1600);
  target.querySelector('.decision-reply input')?.focus({ preventScroll: true });
  return true;
}

window.addEventListener('auth:failed', (e) => {
  const message = e.detail.hasToken ? 'The access token in this browser is not accepted' : 'This browser has no access token';
  banner.querySelector('[data-token-text]').textContent = message + '. Nothing can be shown or sent until it is set.';
  banner.hidden = false;
});
window.addEventListener('auth:ok', () => {
  banner.hidden = true;
});
