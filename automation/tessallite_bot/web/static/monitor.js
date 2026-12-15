import { currentProject, projectReady } from './project-selector.js';

// Wait for the project selector before making the first potentially expensive read.
export function monitor(read, reset) {
  let handle, active, pending = false;
  async function refresh() {
    clearTimeout(handle);
    if (document.hidden || !projectReady()) return;
    if (active) { pending = true; return; }
    active = new AbortController();
    const {signal} = active;
    const project = currentProject();
    const stale = () => signal.aborted || project !== currentProject();
    const suffix = project ? '?project=' + encodeURIComponent(project) : '';
    try {
      await read({suffix, signal, stale});
    } finally {
      active = null;
      if (!document.hidden) handle = setTimeout(refresh, pending ? 0 : 5000);
      pending = false;
    }
  }
  window.addEventListener('projectchange', () => {
    active?.abort();
    reset();
    refresh();
  });
  window.addEventListener('ops:refresh', refresh);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  return refresh;
}
