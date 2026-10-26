// tessallite-bot — the Project selector.
// The selected project is this browser's view: it lives in the address (?project=) and,
// as a fallback, in this browser.  It is sent with every chat and preview request and
// never changes anything on the server.  "" means all projects (a read-only overview).

import { api, esc } from './common.js';

const KEY = 'tessallite_bot_project';
const MANAGE = '__manage__';
let current = null;

function stored() {
  try { return localStorage.getItem(KEY); } catch (e) { return null; }
}

export function currentProject() {
  return current || '';
}

function announce() {
  window.dispatchEvent(new CustomEvent('projectchange', { detail: { project: currentProject() } }));
}

function setProject(project) {
  current = project;
  const url = new URL(window.location.href);
  if (project) url.searchParams.set('project', project); else url.searchParams.set('project', 'all');
  window.history.replaceState(null, '', url);
  try { localStorage.setItem(KEY, project || 'all'); } catch (e) { /* storage unavailable */ }
  announce();
}

export async function initProjectSelector(select) {
  let projects = [];
  try {
    projects = (await api('/api/operations?events=1')).projects || [];
  } catch (e) {
    projects = [];
  }
  const fromUrl = new URLSearchParams(window.location.search).get('project');
  const wanted = fromUrl || stored();
  const known = new Set(projects.map((p) => p.id));
  const fallback = (projects.find((p) => p.default) || projects[0] || {}).id || '';
  current = wanted === 'all' ? '' : (known.has(wanted) ? wanted : fallback);
  select.innerHTML = projects.map((p) =>
    `<option value="${esc(p.id)}" title="${esc(p.remote || '')}">${esc(p.label)}</option>`).join('')
    + '<option value="">All projects (overview)</option>'
    + `<option value="${MANAGE}">Add or manage projects</option>`;
  select.value = current;
  select.addEventListener('change', () => {
    if (select.value === MANAGE) {
      select.value = current;
      window.location.href = '/settings#setup/project';
      return;
    }
    setProject(select.value);
  });
  announce();
  return projects;
}
