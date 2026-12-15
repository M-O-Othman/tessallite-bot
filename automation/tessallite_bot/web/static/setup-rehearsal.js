import { api, esc } from './common.js';

const option = name => `<option value="${esc(name)}">${esc(name)}</option>`;

export function offerRehearsal(container, projects, draft, base) {
  if (!Object.keys(projects).length) return;
  container.innerHTML = `<h2>Read-only rehearsal</h2>
    <p>Inspect a local Git snapshot and available Bots. No network requests to workers or providers, changes to files, or routine activation.</p>
    <div class="actions">
      <label>Project <select id="trialProject">${Object.keys(projects).map(option).join('')}</select></label>
      <label>Routine <select id="trialRoutine"></select></label>
      <button class="btn" type="button">Run rehearsal</button>
    </div>
    <div class="notice" role="status" hidden></div>`;
  const project = container.querySelector('#trialProject');
  const routine = container.querySelector('#trialRoutine');
  const button = container.querySelector('button');
  const result = container.querySelector('[role=status]');
  function choose() {
    routine.innerHTML = projects[project.value].map(option).join('') +
      '<option value="">Local repository review</option>';
    result.hidden = true;
  }
  project.onchange = choose;
  routine.onchange = () => { result.hidden = true; };
  choose();
  button.onclick = async () => {
    project.disabled = routine.disabled = button.disabled = true;
    result.hidden = false;
    result.className = 'notice';
    result.textContent = 'Reading the local checkout…';
    try {
      const r = await api('/api/setup/check', { method: 'POST',
        body: { draft, base, project: project.value, routine: routine.value } });
      if (!r.ok) throw new Error(r.error);
      const trial = r.rehearsal;
      result.className = trial.ok ? 'notice notice-ok' : 'notice notice-error';
      const lines = [...trial.issues];
      for (const check of trial.checks || []) {
        if (check.sha) lines.push(`${check.machine} · ${trial.branch} · ${check.sha.slice(0,12)} · ${check.entries} top-level entries`);
        for (const bot of check.workers) lines.push(`${bot.name} on ${check.machine} · ${bot.harness}`);
        for (const issue of check.issues) lines.push(`${check.machine} · ${issue}`);
      }
      for (const step of trial.steps || []) {
        const paths = Object.entries(step.outcomes).map(([key,value]) => `${key} → ${value}`).join(', ');
        lines.push(`${step.event} · ${step.task} (${step.tool}) · ${paths}`);
      }
      result.innerHTML = `<strong>${trial.ok ? 'Local checks passed' : 'Local setup needs attention'}</strong>
        <ul>${lines.map(line => `<li>${esc(line)}</li>`).join('')}</ul>
        Remote access and provider sign-in remain untested. Saving does not activate a routine.`;
    } catch (e) {
      result.className = 'notice notice-error';
      result.textContent = e.message;
    } finally {
      project.disabled = routine.disabled = button.disabled = false;
    }
  };
}
