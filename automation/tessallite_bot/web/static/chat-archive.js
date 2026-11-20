// tessallite-bot — archiving the chat (owner, 20 Nov 2026: "clear old chats").
// Archived messages leave the chat and the Chief of Staff's memory of the conversation;
// questions still waiting for an answer stay.  Nothing is deleted: "Show archived" lists them
// here and "Restore" brings them back.  The same can be asked of the Chief ("clear chat").

import { api, esc, shortTime } from './common.js';
import { currentProject } from './project-selector.js';
import { renderMarkdown } from './markdown.js';

const dialog = document.getElementById('archiveDialog');
const opener = document.getElementById('chatHistory');
const dateInput = document.getElementById('archiveBefore');
const note = document.getElementById('archiveNote');
const list = document.getElementById('archivedList');
const WHO = { owner: 'You', chief: 'Chief of Staff', event: 'Event', decision: 'Question' };

const today = () => new Date().toISOString().slice(0, 10);
const project = () => currentProject() || null;
const reload = () => window.dispatchEvent(new CustomEvent('chat:reload'));

function say(text, failed = false) {
  note.textContent = text;
  note.classList.toggle('is-error', failed);
}

async function archive(before) {
  try {
    const done = await api('/api/conversation/archive', { method: 'POST', body: { project: project(), before } });
    say(done.archived ? `${done.archived} messages archived.` : 'Nothing to archive.');
    list.hidden = true;
    reload();
  } catch (err) {
    say(err.message, true);
  }
}

async function showArchived() {
  try {
    const data = await api(`/api/conversation?project=${encodeURIComponent(project() || '')}&archived=true`);
    list.innerHTML = data.entries.length ? '' : '<p class="archived-empty">Nothing is archived in this view.</p>';
    for (const entry of data.entries) {
      const row = document.createElement('div');
      row.className = `archived-entry archived-${entry.kind}`;
      row.innerHTML = `<span class="archived-meta">${esc(shortTime(entry.utc))} · ${esc(WHO[entry.kind] || entry.kind)}</span>`
        + `<div class="archived-text">${entry.kind === 'chief' ? renderMarkdown(entry.text) : esc(entry.text)}</div>`;
      list.appendChild(row);
    }
    list.hidden = false;
    say(`${data.entries.length} archived messages (newest last).`);
  } catch (err) {
    say(err.message, true);
  }
}

async function restore() {
  try {
    const done = await api('/api/conversation/restore', { method: 'POST', body: { project: project() } });
    say(done.restored ? `${done.restored} messages restored.` : 'Nothing was archived.');
    list.hidden = true;
    reload();
  } catch (err) {
    say(err.message, true);
  }
}

if (dialog && opener) {
  opener.addEventListener('click', () => {
    dateInput.value = today();
    dateInput.max = today();
    say('');
    list.hidden = true;
    dialog.showModal();
  });
  dialog.addEventListener('click', (e) => { if (e.target === dialog) dialog.close(); });   // the backdrop
  dialog.querySelector('[data-archive="before"]').addEventListener('click', () => {
    if (!dateInput.value) { say('Choose a date first.', true); return; }
    archive(dateInput.value);
  });
  dialog.querySelector('[data-archive="all"]').addEventListener('click', () => archive(null));
  dialog.querySelector('[data-archive="show"]').addEventListener('click', showArchived);
  dialog.querySelector('[data-archive="restore"]').addEventListener('click', restore);
  dialog.querySelector('[data-archive="close"]').addEventListener('click', () => dialog.close());
}
