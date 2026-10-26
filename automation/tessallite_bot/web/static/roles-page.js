// tessallite-bot — Settings, Roles: what each role allows and who holds it, and the role's
// instruction document (an AGENTS.md / CLAUDE.md style Markdown file).  The document is
// included in every prompt of a member holding the role, so every turn sees it; uploading or
// editing it here takes effect from the next turn.

import { api, el, esc } from './common.js';
import { notice } from './settings-form.js';

function roleCard(role, limit) {
  const card = el(`<div class="section role-card"><div class="entry-head">
      <div><h2>${esc(role.label)}</h2><div class="entry-facts">${esc(role.holders.length ? 'Held by ' + role.holders.join(', ') : 'No member holds it yet')}${role.pinned ? ' · the Chief of Staff only' : ''}</div></div></div>
    <p class="page-intro">${esc(role.description)}</p>
    <details><summary>Allows ${role.actions.length} action${role.actions.length === 1 ? '' : 's'}${role.modes.length ? ' · modes ' + esc(role.modes.join(', ')) : ''}${role.tools.length ? ' · tools ' + esc(role.tools.join(', ')) : ''}</summary>
      <ul class="role-actions">${role.actions.map(a => `<li>${esc(a)}</li>`).join('')}</ul>
      ${role.instructions ? `<p class="help">Standing instructions: ${esc(role.instructions)}</p>` : ''}</details>
    <div class="field"><label>Instruction document</label>
      <textarea class="input mono" rows="10" data-doc placeholder="No document yet. Write or upload Markdown (AGENTS.md / CLAUDE.md style): what members holding this role must always do in their work."></textarea>
      <div class="help">Included in every prompt of a member holding this role, so every turn sees it. Markdown, at most ${Math.round(limit / 1024)} KB.</div></div>
    <div class="actions">
      <button class="btn btn-primary" type="button" data-save>Save document</button>
      <label class="btn"><input type="file" accept=".md,text/markdown,text/plain" hidden data-file>Upload .md file</label>
      <button class="btn btn-danger" type="button" data-remove>Remove document</button></div>
    <div class="notice" data-msg hidden></div></div>`);
  const text = card.querySelector('[data-doc]');
  const msg = card.querySelector('[data-msg]');
  text.value = role.document || '';
  const save = async (value, done) => {
    try {
      const r = await api(`/api/roles/${encodeURIComponent(role.id)}/document`, { method: 'PUT', body: { text: value } });
      text.value = r.document;
      notice(msg, true, done);
    } catch (err) { notice(msg, false, err.message); }
  };
  card.querySelector('[data-save]').addEventListener('click', () => save(text.value, 'Saved. Members holding this role see it from their next turn.'));
  card.querySelector('[data-remove]').addEventListener('click', () => save('', 'Removed.'));
  card.querySelector('[data-file]').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > limit) { notice(msg, false, `${file.name} is larger than ${Math.round(limit / 1024)} KB.`); return; }
    text.value = await file.text();
    await save(text.value, `${file.name} saved as this role's document.`);
  });
  return card;
}

export async function showRoles(main) {
  main.replaceChildren(el('<div class="entry-head"><h1 style="font-size:22px;margin:0 0 6px">Roles</h1></div>'),
    el(`<p class="page-intro">What each role allows, who holds it, and the instruction document every member
      holding it receives in every turn. Roles are ticked per Bot in its editor (the pencil on its card).</p>`));
  try {
    const data = await api('/api/roles');
    for (const role of data.roles) main.append(roleCard(role, data.limit));
  } catch (err) {
    main.append(el(`<div class="notice notice-error">${esc(err.message)}</div>`));
  }
}
