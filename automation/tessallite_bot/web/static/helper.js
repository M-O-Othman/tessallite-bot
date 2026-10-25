// tessallite-bot — the plan-authoring helper.
// Used inline in the chat ("help me write a plan") and on the Plans configuration page.
// Starter templates and field guidance come from the server (data/plan_templates.toml);
// the plan is checked as it is written, and Save stays disabled until nothing is missing.

import { api, esc } from './common.js';

const STOP_STATES = ['FAILED', 'BLOCKED', 'STOPPED'];

function list(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value.filter(Boolean).map(String);
  return String(value).split(',').map(s => s.trim()).filter(Boolean);
}

function checks(name, options, selected) {
  return `<div class="check-list" data-group="${esc(name)}">` + options.map(o =>
    `<label class="check"><input type="checkbox" value="${esc(o)}" ${selected.includes(o) ? 'checked' : ''}> ${esc(o)}</label>`
  ).join('') + '</div>';
}

function field(key, label, control, guidance) {
  return `<div class="field" data-field="${esc(key)}"><label>${esc(label)}</label>${control}`
    + (guidance[key] ? `<div class="help">${esc(guidance[key])}</div>` : '')
    + '<div class="issue" hidden></div><div class="warn" hidden></div></div>';
}

export async function renderHelper(container, { initial = null, onSaved = null, onCancel = null } = {}) {
  const [{ templates, guidance }, settings] = await Promise.all([
    api('/api/saved-plans/templates'),
    api('/api/settings'),
  ]);
  const options = settings.options;
  const plan = initial || {};
  const editing = Boolean(initial && initial.name);
  const schedule = editing ? (settings.values.schedules || {})[plan.name] || {} : {};

  container.innerHTML = `
    <div class="helper">
      <div class="grid-2">
        ${field('name', 'Name', `<input type="text" name="name" value="${esc(plan.name || '')}" ${editing ? 'disabled' : ''}>`, guidance)}
        ${field('template', 'Start from a template', `<select name="template"><option value="">Empty plan</option>${
          templates.map(t => `<option value="${esc(t.id)}" ${plan.template === t.id ? 'selected' : ''}>${esc(t.label)}</option>`).join('')}</select>`, {})}
      </div>
      ${field('description', 'Description', `<input type="text" name="description" value="${esc(plan.description || '')}">`, guidance)}
      ${field('text', 'What should happen', `<textarea class="input" name="text" rows="9">${esc(plan.text || '')}</textarea>`, guidance)}
      <div class="grid-2">
        ${field('repository', 'Repository', `<select name="repository"><option value=""></option>${
          options.repositories.map(r => `<option ${plan.repository === r ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select>`, guidance)}
        ${field('branch_rule', 'Branch rule', `<select name="branch_rule"><option value=""></option>${
          ['fixed', 'dynamic', 'none'].map(r => `<option ${plan.branch_rule === r ? 'selected' : ''}>${r}</option>`).join('')}</select>`, guidance)}
        ${field('branch', 'Fixed branch', `<input type="text" name="branch" value="${esc(plan.branch || '')}">`, guidance)}
        ${field('branch_pattern', 'Dynamic branch pattern', `<input type="text" name="branch_pattern" value="${esc(plan.branch_pattern || '')}">`, guidance)}
      </div>
      ${field('machines', 'Machines', checks('machines', ['any', ...options.machines], list(plan.machines)), guidance)}
      <div class="field" data-field="stop_conditions"><label>Stop conditions</label><div class="issue" hidden></div><div class="warn" hidden></div></div>
      <div class="grid-2">
        ${field('max_runs', 'Run limit', `<input type="number" min="0" name="max_runs" value="${esc(plan.max_runs || '')}">`, guidance)}
        ${field('until', 'End date', `<input type="text" name="until" placeholder="YYYY-MM-DD" value="${esc(plan.until || '')}">`, guidance)}
        ${field('stop_on', 'Stop when a run ends', checks('stop_on', STOP_STATES, list(plan.stop_on)), guidance)}
        ${field('stop_when_output_contains', 'Stop word in the report', `<input type="text" name="stop_when_output_contains" value="${esc(plan.stop_when_output_contains || '')}">`, guidance)}
      </div>
      ${field('notify', 'Notifications', checks('notify', ['none', ...options.notifications], list(plan.notify)), guidance)}
      ${field('approve_before', 'Approval points', `<input type="text" name="approve_before" placeholder="merge, push, main-write or none" value="${esc(list(plan.approve_before).join(', '))}">`, guidance)}
      <div class="grid-2">
        ${field('schedule_every', 'Run every', `<input type="text" name="schedule_every" placeholder="30m, 6h, 1d" value="${esc(schedule.every || '')}">`, { schedule_every: guidance.schedule })}
        ${field('schedule_daily_at', 'Or daily at (UTC)', `<input type="text" name="schedule_daily_at" placeholder="HH:MM" value="${esc(schedule.daily_at || '')}">`, {})}
      </div>
      <div class="issues" data-summary hidden></div>
      <div class="notice" data-result hidden></div>
      <div class="actions">
        <button class="btn btn-primary" data-save disabled>Save plan</button>
        ${onCancel ? '<button class="btn" data-cancel>Cancel</button>' : ''}
      </div>
    </div>`;

  const form = container.querySelector('.helper');
  const value = (name) => { const node = form.querySelector(`[name="${name}"]`); return node ? node.value.trim() : ''; };
  const checked = (group) => Array.from(form.querySelectorAll(`[data-group="${group}"] input:checked`)).map(i => i.value);

  const collect = () => ({
    name: editing ? plan.name : value('name'),
    description: value('description'),
    text: value('text'),
    repository: value('repository'),
    branch_rule: value('branch_rule'),
    branch: value('branch'),
    branch_pattern: value('branch_pattern'),
    machines: checked('machines'),
    max_runs: value('max_runs') ? Number(value('max_runs')) : null,
    until: value('until'),
    stop_on: checked('stop_on'),
    stop_when_output_contains: value('stop_when_output_contains'),
    notify: checked('notify'),
    approve_before: list(value('approve_before')),
    template: value('template'),
  });

  const showBranchFields = () => {
    const rule = value('branch_rule');
    form.querySelector('[data-field="branch"]').hidden = rule !== 'fixed';
    form.querySelector('[data-field="branch_pattern"]').hidden = rule !== 'dynamic';
  };

  const showIssues = (issues) => {
    form.querySelectorAll('.field .issue, .field .warn').forEach(n => { n.hidden = true; n.textContent = ''; });
    const summary = form.querySelector('[data-summary]');
    const blocking = issues.filter(i => i.level !== 'warning');
    for (const issue of issues) {
      const box = form.querySelector(`[data-field="${issue.field}"]`) || form.querySelector('[data-field="text"]');
      const target = box.querySelector(issue.level === 'warning' ? '.warn' : '.issue');
      target.hidden = false;
      target.textContent = target.textContent ? `${target.textContent} ${issue.message}` : issue.message;
    }
    summary.hidden = issues.length === 0;
    summary.innerHTML = blocking.length
      ? `<strong>Before this plan can be saved:</strong><ul>${blocking.map(i => `<li>${esc(i.message)}</li>`).join('')}</ul>`
      : (issues.length ? '<strong>Ready to save.</strong> Notes:<ul>' + issues.map(i => `<li>${esc(i.message)}</li>`).join('') + '</ul>' : '');
    form.querySelector('[data-save]').disabled = blocking.length > 0;
  };

  let timer = null;
  const validate = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        const result = await api('/api/saved-plans/validate', { method: 'POST', body: { fields: collect() } });
        showIssues(result.issues);
      } catch (err) {
        showIssues([{ field: 'text', level: 'invalid', message: err.message }]);
      }
    }, 350);
  };

  const applyTemplate = (id) => {
    const t = templates.find(x => x.id === id);
    if (!t) return;
    const set = (name, v) => { const node = form.querySelector(`[name="${name}"]`); if (node) node.value = v === undefined || v === null ? '' : v; };
    set('description', t.description);
    set('text', t.text);
    set('repository', t.repository);
    set('branch_rule', t.branch_rule);
    set('branch', t.branch);
    set('branch_pattern', t.branch_pattern);
    set('max_runs', t.max_runs || '');
    set('until', t.until);
    set('stop_when_output_contains', t.stop_when_output_contains);
    set('approve_before', list(t.approve_before).join(', '));
    set('schedule_every', t.schedule_every);
    set('schedule_daily_at', t.schedule_daily_at);
    for (const [group, values] of [['machines', list(t.machines)], ['stop_on', list(t.stop_on)], ['notify', list(t.notify)]]) {
      form.querySelectorAll(`[data-group="${group}"] input`).forEach(i => { i.checked = values.includes(i.value); });
    }
    showBranchFields();
  };

  form.querySelector('[name="template"]').addEventListener('change', (e) => { applyTemplate(e.target.value); validate(); });
  form.addEventListener('input', () => { showBranchFields(); validate(); });
  form.addEventListener('change', () => { showBranchFields(); validate(); });
  if (onCancel) form.querySelector('[data-cancel]').addEventListener('click', onCancel);

  form.querySelector('[data-save]').addEventListener('click', async () => {
    const fields = collect();
    const result = form.querySelector('[data-result]');
    result.hidden = false;
    result.className = 'notice';
    result.textContent = 'Saving...';
    const { name, ...values } = fields;
    try {
      await api(`/api/settings/plans/${encodeURIComponent(name)}`, { method: 'PUT', body: { values } });
      const every = value('schedule_every');
      const daily = value('schedule_daily_at');
      if (every || daily) {
        await api(`/api/settings/schedules/${encodeURIComponent(name)}`, {
          method: 'PUT',
          body: { values: { plan: name, every: every || null, daily_at: every ? null : daily, enabled: true } },
        });
      }
      result.className = 'notice notice-ok';
      result.textContent = `Saved plan ${name}` + (every || daily ? ' and its schedule.' : '. It runs only when you ask.');
      if (onSaved) onSaved(name);
    } catch (err) {
      result.className = 'notice notice-error';
      if (err.detail && err.detail.issues) {
        result.textContent = err.detail.message;
        showIssues(err.detail.issues);
      } else {
        result.textContent = err.message;
      }
    }
  });

  showBranchFields();
  validate();
}
