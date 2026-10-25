// tessallite-bot Enterprise Operations Console — Client Core

const state = {
  activeTab: 'tab-dashboard',
  plans: [],
  selectedPlanId: null,
  selectedJobId: null,
  activeEventSource: null,
  rawLogs: '',
  system: null,
  templates: {},
};

// Fallback workflow templates.  The live list is always taken from the API
// (GET /api/system), which builds the snippets from the *configured* machines
// and agents — the console never carries site facts of its own.
const fallbackTemplates = {
  read_issues: `Use Codex in read mode to list all open issues and summarize their findings. Do not create branches or commit code.`,
  code_branch: `Check out the branch named in this plan in code mode. Implement the necessary fixes with full tests, verify the tests pass, and report the modified files. Do not push unless this plan says so.`,
  gpt_review: `Review the git diff on the branch named in this plan using GPT. Report all findings, warnings, and unhandled conditions. Do not fix or merge anything.`,
  multi_machine: `Use the configured agents in read mode on each host to inspect the issues assigned to it. Summarize the reports without writes.`,
};

// ANSI Escape Sequence Decoder
function decodeAnsi(text) {
  if (!text) return '';
  const ansiRegex = /\x1b\[([0-9;]+)m/g;
  let html = '';
  let lastIndex = 0;
  let match;
  let open = false;

  while ((match = ansiRegex.exec(text)) !== null) {
    const rawText = text.substring(lastIndex, match.index);
    html += escapeHtml(rawText);
    const codes = match[1].split(';').map(Number);
    let classes = [];

    for (const code of codes) {
      if (code === 0) classes.push('ansi-reset');
      else if (code === 1) classes.push('ansi-bold');
      else if (code === 2) classes.push('ansi-dim');
      else if (code === 31) classes.push('ansi-red');
      else if (code === 32) classes.push('ansi-green');
      else if (code === 33) classes.push('ansi-yellow');
      else if (code === 34) classes.push('ansi-blue');
      else if (code === 35) classes.push('ansi-magenta');
      else if (code === 36) classes.push('ansi-cyan');
    }

    if (classes.includes('ansi-reset')) {
      if (open) { html += '</span>'; open = false; }
    } else if (classes.length > 0) {
      if (open) html += '</span>';
      html += `<span class="${classes.join(' ')}">`;
      open = true;
    }
    lastIndex = ansiRegex.lastIndex;
  }
  html += escapeHtml(text.substring(lastIndex));
  if (open) html += '</span>';
  return html;
}

function escapeHtml(str) {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

// HTTP API Client
function getHeaders() {
  const token = localStorage.getItem('tessallite_bot_token') || '';
  const headers = { 'Content-Type': 'application/json' };
  if (token) {
    headers['X-API-Token'] = token;
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

async function apiRequest(url, options = {}) {
  const headers = getHeaders();
  options.headers = { ...headers, ...(options.headers || {}) };
  const resp = await fetch(url, options);
  if (resp.status === 401) {
    showAlert('Authentication failed: Invalid or missing token', 'danger');
    setCoordinatorStatus(false);
    throw new Error('Unauthorized');
  }
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const err = await resp.json();
      detail = err.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  setCoordinatorStatus(true);
  return resp.json();
}

// The status dot reflects reality: green while the coordinator answers,
// red once an API call fails.
function setCoordinatorStatus(online) {
  const dot = document.querySelector('.status-indicator-dot');
  const label = document.getElementById('statusBarState');
  if (dot) dot.classList.toggle('status-dot-offline', !online);
  if (label) label.textContent = online ? 'ONLINE' : 'OFFLINE';
}

function showAlert(message, type = 'info') {
  const alertEl = document.getElementById('globalAlert');
  alertEl.className = `alert alert-${type}`;
  alertEl.textContent = message;
  alertEl.style.display = 'block';
  setTimeout(() => {
    alertEl.style.display = 'none';
  }, 6000);
}

// Loading-state helper (spec §19.3): label change, disabled, aria-busy.
function setButtonBusy(btn, busyLabel, busy) {
  if (!btn) return;
  if (busy) {
    btn.dataset.idleLabel = btn.dataset.idleLabel || btn.textContent;
    btn.textContent = busyLabel;
    btn.disabled = true;
    btn.setAttribute('aria-busy', 'true');
  } else {
    if (btn.dataset.idleLabel) btn.textContent = btn.dataset.idleLabel;
    btn.disabled = false;
    btn.removeAttribute('aria-busy');
  }
}

function renderBadge(status) {
  const s = (status || '').toLowerCase();
  return `<span class="badge badge-${s}">${status || 'UNKNOWN'}</span>`;
}

// Deep links: #tab-<id> selects the tab, ?plan=<id> selects a plan.
// Operators can share a link to a specific view; the console keeps the tab in
// the address bar so a reload returns to the same place.
function setActiveTab(targetId) {
  state.activeTab = targetId;
  if (window.history && window.history.replaceState) {
    window.history.replaceState(null, '', `#${targetId}`);
  }
}

function applyDeepLink() {
  const params = new URLSearchParams(window.location.search);
  const planId = params.get('plan');
  const hash = window.location.hash.replace('#', '');
  const targetTab = hash.startsWith('tab-') ? hash : null;

  if (targetTab) {
    const button = document.querySelector(`[data-tab="${targetTab}"]`);
    if (button) button.click();
  }
  if (planId) {
    state.selectedPlanId = planId;
    openPlanDetails(planId);
  }
}

// Theme: the Tessallite brand scheme is the default; "Spec Dark" is the dark
// console exactly as described in the UI design specification.  The choice is
// remembered in localStorage.
const THEMES = [
  { id: 'brand', label: 'Brand' },
  { id: 'dark', label: 'Spec Dark' },
];

function initTheme() {
  const button = document.getElementById('btnTheme');
  const apply = (theme) => {
    if (theme === 'brand') {
      document.documentElement.removeAttribute('data-theme');
    } else {
      document.documentElement.setAttribute('data-theme', theme);
    }
    const known = THEMES.find(t => t.id === theme) || THEMES[0];
    if (button) button.textContent = `Theme: ${known.label}`;
  };
  const stored = localStorage.getItem('tessallite_bot_theme');
  apply(THEMES.some(t => t.id === stored) ? stored : 'brand');
  if (!button) return;
  button.addEventListener('click', () => {
    const current = localStorage.getItem('tessallite_bot_theme') || 'brand';
    const index = THEMES.findIndex(t => t.id === current);
    const next = THEMES[(index + 1) % THEMES.length];
    apply(next.id);
    localStorage.setItem('tessallite_bot_theme', next.id);
    showAlert(`Theme switched to ${next.label}.`, 'info');
  });
}

// Navigation & Global Controls
function initNavigation() {
  document.querySelectorAll('.nav-tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.nav-tab-btn').forEach(b => {
        b.classList.remove('active');
        b.setAttribute('aria-selected', 'false');
      });
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      btn.classList.add('active');
      btn.setAttribute('aria-selected', 'true');
      const targetId = btn.getAttribute('data-tab');
      document.getElementById(targetId).classList.add('active');
      state.activeTab = targetId;
      setActiveTab(targetId);

      if (targetId === 'tab-dashboard') loadDashboard();
      if (targetId === 'tab-plan-detail') loadExecutionTab();
      if (targetId === 'tab-config') loadConfig();
      if (targetId === 'tab-machines') loadMachines();
    });
  });

  const tokenInput = document.getElementById('authToken');
  tokenInput.value = localStorage.getItem('tessallite_bot_token') || '';
  tokenInput.addEventListener('change', () => {
    localStorage.setItem('tessallite_bot_token', tokenInput.value.trim());
    showAlert('API token updated', 'info');
  });

  document.getElementById('btnRefresh').addEventListener('click', () => {
    if (state.activeTab === 'tab-dashboard') loadDashboard();
    if (state.activeTab === 'tab-plan-detail' && state.selectedPlanId) loadPlanDetail(state.selectedPlanId);
    if (state.activeTab === 'tab-plan-detail' && !state.selectedPlanId) loadExecutionTab();
    if (state.activeTab === 'tab-config') loadConfig();
    if (state.activeTab === 'tab-machines') loadMachines();
  });

  document.getElementById('btnTick').addEventListener('click', async () => {
    try {
      const res = await apiRequest('/api/coordinator/tick', { method: 'POST' });
      showAlert(`Scheduler tick complete. Dispatched/Updated: ${res.dispatched_or_updated}`, 'info');
      loadDashboard();
      if (state.selectedPlanId) loadPlanDetail(state.selectedPlanId);
    } catch (err) {
      showAlert(`Tick error: ${err.message}`, 'danger');
    }
  });

  document.getElementById('btnOpenNewPlan').addEventListener('click', () => {
    document.querySelector('[data-tab="tab-new-plan"]').click();
  });

  // Clock
  setInterval(() => {
    const d = new Date();
    document.getElementById('statusBarClock').textContent = d.toISOString().replace('T', ' ').substring(0, 19) + ' UTC';
  }, 1000);
}

// TAB 1: Dashboard
async function loadDashboard() {
  try {
    const [system, plans] = await Promise.all([
      apiRequest('/api/system'),
      apiRequest('/api/plans'),
    ]);

    state.system = system;
    state.plans = plans;

    applyTemplates(system.templates);

    document.getElementById('statusBarDb').textContent = system.database;
    document.getElementById('statusBarHost').textContent = system.hostname;
    document.getElementById('metricTotalPlans').textContent = plans.length;
    const active = plans.filter(p => ['RUNNING', 'QUEUED'].includes(p.state)).length;
    document.getElementById('metricActivePlans').textContent = active;
    document.getElementById('metricMachines').textContent = Object.keys(system.machines).length;
    document.getElementById('metricPlannerAgent').textContent = system.planner_agent;

    renderAgentStrip(system.agents || []);
    renderPlansTable(plans);
  } catch (err) {
    showAlert(`Failed loading dashboard: ${err.message}`, 'danger');
  }
}

function renderPlansTable(plans) {
  const filter = (document.getElementById('planSearchInput').value || '').toLowerCase().trim();
  const filtered = plans.filter(p => p.id.toLowerCase().includes(filter) || p.state.toLowerCase().includes(filter));
  const tbody = document.getElementById('plansTableBody');

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted);">No matching orchestrations.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered.map(p => `
    <tr>
      <td style="font-family: var(--font-mono); font-weight: 600;">
        <a href="#" class="plan-link" data-id="${p.id}" style="color: var(--text-primary); text-decoration: none;">${p.id}</a>
      </td>
      <td style="font-family: var(--font-mono);">${p.revision}</td>
      <td>${renderBadge(p.state)}</td>
      <td style="font-family: var(--font-mono); font-size: 11px;">${p.created_utc}</td>
      <td style="font-family: var(--font-mono);">${p.job_count}</td>
      <td>
        <button class="btn btn-sm btn-inspect" data-id="${p.id}">Inspect</button>
        ${['RUNNING', 'QUEUED'].includes(p.state) ? `<button class="btn btn-danger btn-sm btn-stop" data-id="${p.id}">Stop</button>` : ''}
        ${p.state === 'STOPPED' ? `<button class="btn btn-sm btn-resume" data-id="${p.id}">Resume</button>` : ''}
      </td>
    </tr>
  `).join('');

  tbody.querySelectorAll('.plan-link, .btn-inspect').forEach(el => {
    el.addEventListener('click', (e) => {
      e.preventDefault();
      const id = el.getAttribute('data-id');
      openPlanDetails(id);
    });
  });

  tbody.querySelectorAll('.btn-stop').forEach(el => {
    el.addEventListener('click', async () => {
      const id = el.getAttribute('data-id');
      await apiRequest(`/api/plans/${id}/stop`, { method: 'POST' });
      loadDashboard();
    });
  });

  tbody.querySelectorAll('.btn-resume').forEach(el => {
    el.addEventListener('click', async () => {
      const id = el.getAttribute('data-id');
      await apiRequest(`/api/plans/${id}/resume`, { method: 'POST' });
      loadDashboard();
    });
  });
}

// Compact agent ("bot") strip on the dashboard — the Agents domain in view at
// all times, with the full panels one click away.
function renderAgentStrip(agentNames) {
  const strip = document.getElementById('agentStrip');
  if (!strip) return;
  const planner = (state.system && state.system.planner_agent) || '';
  if (!agentNames.length) {
    strip.innerHTML = '<div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);">No agents declared.</div>';
    return;
  }
  strip.innerHTML = agentNames.map(name => `
    <span class="agent-chip ${name === planner ? 'is-planner' : ''}">
      <span class="agent-chip-name">${escapeHtml(name)}</span>
      ${name === planner ? '<span class="badge badge-premium">PLANNER</span>' : ''}
    </span>`).join('');
}

function initDashboardControls() {
  document.getElementById('planSearchInput').addEventListener('input', () => {
    renderPlansTable(state.plans);
  });
  const openFleet = document.getElementById('btnOpenAgentFleet');
  if (openFleet) {
    openFleet.addEventListener('click', () => {
      document.querySelector('[data-tab="tab-machines"]').click();
    });
  }
}

// The workflow snippets come from the server, built from the configured
// machines and agents, so the console never hard-codes a host name.
function applyTemplates(templates) {
  const selector = document.getElementById('templateSelector');
  if (!selector) return;
  const list = Array.isArray(templates) && templates.length ? templates : null;
  if (!list) {
    if (!state.templates.loaded) {
      state.templates = { ...fallbackTemplates };
      state.templates.loaded = true;
    }
    return;
  }
  const previous = selector.value;
  selector.innerHTML = '<option value="">Workflow Snippets...</option>' +
    list.map(t => `<option value="${t.id}">${escapeHtml(t.label)}</option>`).join('');
  state.templates = {};
  list.forEach(t => { state.templates[t.id] = t.content; });
  state.templates.loaded = true;
  if (previous && state.templates[previous]) selector.value = previous;
}

// TAB 2: Compose & Simulate
function initNewPlan() {
  const selector = document.getElementById('templateSelector');
  const textarea = document.getElementById('planTextInput');

  selector.addEventListener('change', () => {
    const content = state.templates[selector.value] || fallbackTemplates[selector.value];
    if (selector.value && content) {
      textarea.value = content;
    }
  });

  document.getElementById('btnClearPlan').addEventListener('click', () => {
    textarea.value = '';
    selector.value = '';
    document.getElementById('planPreviewContainer').innerHTML = 'Enter a workplan on the left and click <strong>Dry Run & Simulate</strong> to inspect generated jobs.';
    document.getElementById('previewStatusBadge').innerHTML = '';
  });

  // Dry Run Preview
  document.getElementById('btnPreviewPlan').addEventListener('click', async () => {
    const text = textarea.value.trim();
    if (!text) {
      showAlert('Enter workplan instructions to simulate.', 'danger');
      return;
    }
    const btn = document.getElementById('btnPreviewPlan');
    setButtonBusy(btn, 'Simulating...', true);
    try {
      const res = await apiRequest('/api/plans/preview', {
        method: 'POST',
        body: JSON.stringify({ plan_text: text }),
      });
      renderPlanPreview(res);
    } catch (err) {
      showAlert(`Simulation error: ${err.message}`, 'danger');
    } finally {
      setButtonBusy(btn, '', false);
    }
  });

  // Dispatch
  document.getElementById('btnSubmitPlan').addEventListener('click', async () => {
    const text = textarea.value.trim();
    if (!text) {
      showAlert('Enter workplan instructions.', 'danger');
      return;
    }
    const btn = document.getElementById('btnSubmitPlan');
    setButtonBusy(btn, 'Dispatching...', true);
    try {
      const res = await apiRequest('/api/plans', {
        method: 'POST',
        body: JSON.stringify({ plan_text: text }),
      });
      showAlert(`Plan ${res.plan.id} created and queued.`, 'success');
      state.selectedPlanId = res.plan.id;
      openPlanDetails(res.plan.id);
    } catch (err) {
      showAlert(`Dispatch failed: ${err.message}`, 'danger');
    } finally {
      setButtonBusy(btn, '', false);
    }
  });
}

function renderPlanPreview(res) {
  const container = document.getElementById('planPreviewContainer');
  const badge = document.getElementById('previewStatusBadge');

  if (!res.success) {
    badge.innerHTML = '<span class="badge badge-failed">REJECTED</span>';
    container.innerHTML = `
      <div class="alert alert-danger" style="margin-top: 8px;">
        <strong>Validation Failure:</strong> ${res.interpretation_error || 'Planner produced no executable jobs.'}
      </div>
    `;
    return;
  }

  badge.innerHTML = '<span class="badge badge-done">VALIDATED</span>';
  container.innerHTML = `
    <div style="font-family: var(--font-mono); font-size: 11px;">
      <div style="margin-bottom: 8px;">Generated Jobs: <strong>${res.jobs.length}</strong></div>
      <table class="data-table" style="font-size: 11px;">
        <thead>
          <tr>
            <th>Job</th>
            <th>Machine</th>
            <th>Agent</th>
            <th>Mode</th>
            <th>Branch</th>
            <th>Dependencies</th>
          </tr>
        </thead>
        <tbody>
          ${res.jobs.map(j => `
            <tr>
              <td><strong>${j.id}</strong></td>
              <td>${j.machine}</td>
              <td>${j.agent}</td>
              <td>${j.mode}</td>
              <td>${j.branch || 'None'}</td>
              <td>${(j.depends_on || []).join(', ') || '-'}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
      ${res.problems && res.problems.length ? `<div style="color: var(--state-blocked); margin-top: 8px;">Constraint Warnings: ${res.problems.join('; ')}</div>` : ''}
    </div>
  `;
}

// TAB 3: Execution & Telemetry
function openPlanDetails(planId) {
  state.selectedPlanId = planId;
  document.querySelector('[data-tab="tab-plan-detail"]').click();
  loadPlanDetail(planId);
}

// Tab activation for Execution & Telemetry: refresh the plan list, then load
// the selected plan (or the most recent one) into the detail view.
async function loadExecutionTab() {
  try {
    const plans = await apiRequest('/api/plans');
    state.plans = plans;
    const select = document.getElementById('planSelectDropdown');
    select.innerHTML = plans.map(p => `<option value="${p.id}">${p.id} (${p.state})</option>`).join('');
    if (!plans.length) {
      state.selectedPlanId = null;
      document.getElementById('planMetadataSection').innerHTML =
        '<div class="alert alert-info">No plans have been created yet. Use Compose &amp; Simulate to dispatch one.</div>';
      document.getElementById('dagSvg').innerHTML =
        '<text x="20" y="30" fill="#64748b" font-family="monospace" font-size="11">No jobs to display.</text>';
      return;
    }
    const target = state.selectedPlanId && plans.some(p => p.id === state.selectedPlanId)
      ? state.selectedPlanId
      : plans[0].id;
    state.selectedPlanId = target;
    await loadPlanDetail(target);
  } catch (err) {
    showAlert(`Failed loading execution view: ${err.message}`, 'danger');
  }
}

async function loadPlanDetail(planId) {
  try {
    const [plans, plan] = await Promise.all([
      apiRequest('/api/plans'),
      apiRequest(`/api/plans/${planId}`),
    ]);

    const select = document.getElementById('planSelectDropdown');
    select.innerHTML = plans.map(p => `<option value="${p.id}" ${p.id === planId ? 'selected' : ''}>${p.id} (${p.state})</option>`).join('');
    select.onchange = () => loadPlanDetail(select.value);

    // Metadata
    const meta = document.getElementById('planMetadataSection');
    meta.innerHTML = `
      <div style="display: flex; gap: 16px; font-family: var(--font-mono); font-size: 11px; margin-bottom: 6px;">
        <div><strong>Revision:</strong> ${plan.revision}</div>
        <div><strong>State:</strong> ${renderBadge(plan.state)}</div>
        <div><strong>Created UTC:</strong> ${plan.created_utc}</div>
        <div><strong>Job Count:</strong> ${plan.job_count}</div>
      </div>
      ${plan.interpretation_error ? `<div class="alert alert-danger" style="margin-top: 6px;">Interpretation Error: ${plan.interpretation_error}</div>` : ''}
      <details style="margin-top: 8px;">
        <summary style="cursor: pointer; font-size: 11px; color: var(--text-secondary);">View Original Workplan Text</summary>
        <pre style="background: var(--bg-input); padding: 8px; border-radius: 3px; font-family: var(--font-mono); font-size: 11px; margin-top: 4px;">${escapeHtml(plan.raw_plan_text || 'No raw text.')}</pre>
      </details>
    `;

    // Render SVG Execution Pipeline Graph
    renderExecutionGraph(plan.jobs);

    // Job filter dropdown
    const jobFilter = document.getElementById('jobFilterDropdown');
    const prevVal = jobFilter.value;
    jobFilter.innerHTML = '<option value="">All Jobs</option>' + plan.jobs.map(j => `<option value="${j.short_id}">${j.short_id} (${j.agent}@${j.machine})</option>`).join('');
    jobFilter.value = prevVal;

    renderPolicyPanel(null, plan.jobs);
    setupLogViewer(planId, jobFilter.value);
  } catch (err) {
    showAlert(`Failed loading plan details: ${err.message}`, 'danger');
  }
}

// Policy & pre-flight panel: the safeguards the worker applied and what they
// found — agent availability, foreign agents, branch policy, review target.
function renderPolicyPanel(job, allJobs) {
  const panel = document.getElementById('policyPanel');
  const label = document.getElementById('policyJobLabel');
  if (!panel) return;

  const jobs = job ? [job] : (allJobs || []);
  if (!jobs.length) {
    if (label) label.textContent = 'no job selected';
    panel.innerHTML = '<div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);">Select a job in the graph or the filter to see its pre-flight checks and branch policy.</div>';
    return;
  }

  const blocks = jobs.map(j => {
    const r = j.result || {};
    const pre = r.preflight || {};
    const policy = r.policy || {};
    const foreign = pre.foreign_agents || [];
    const lines = [];

    lines.push(`<div class="policy-head">${escapeHtml(j.short_id)} — ${escapeHtml(j.agent)}@${escapeHtml(j.machine)} <span class="badge badge-${(j.state || '').toLowerCase()}">${escapeHtml(j.state || 'UNKNOWN')}</span></div>`);

    if (r.error) {
      lines.push(`<div class="policy-violation">${escapeHtml(r.error)}</div>`);
    }
    if (pre.agent_command) {
      const verdict = pre.agent_available === false
        ? '<span class="policy-bad">NOT AVAILABLE on this host</span>'
        : (pre.agent_available === true ? '<span class="policy-ok">available</span>' : 'not checked');
      lines.push(`<div><span class="fact-key">Agent binary</span> ${escapeHtml(pre.agent_command)} — ${verdict}</div>`);
    }
    if (foreign.length) {
      lines.push(`<div><span class="fact-key">Foreign agents</span> ${foreign.length} running on the host</div>`);
      foreign.forEach(p => {
        lines.push(`<div class="policy-note">pid ${p.pid} · ${p.same_checkout ? '<span class="policy-bad">same checkout</span>' : 'other directory'} · ${escapeHtml(p.cmd)}</div>`);
      });
    } else if (pre.agent_command) {
      lines.push('<div><span class="fact-key">Foreign agents</span> none detected</div>');
    }
    if (policy.protected_branches) {
      lines.push(`<div><span class="fact-key">Protected</span> ${escapeHtml((policy.protected_branches || []).join(', ') || 'none')}</div>`);
    }
    if ((policy.created_branches || []).length) {
      lines.push(`<div><span class="fact-key">Created</span> ${escapeHtml(policy.created_branches.join(', '))}</div>`);
    }
    if ((policy.moved_branches || []).length) {
      lines.push(`<div><span class="fact-key">Moved</span> ${escapeHtml(policy.moved_branches.join(', '))}</div>`);
    }
    if ((policy.deleted_branches || []).length) {
      lines.push(`<div><span class="fact-key">Deleted</span> ${escapeHtml(policy.deleted_branches.join(', '))}</div>`);
    }
    if ((policy.protected_changed || []).length) {
      lines.push(`<div><span class="fact-key">Protected changed</span> <span class="policy-bad">${escapeHtml(policy.protected_changed.join(', '))}</span></div>`);
    }
    if ((policy.pushed_refs || []).length) {
      lines.push(`<div><span class="fact-key">Pushed</span> ${escapeHtml(policy.pushed_refs.join(', '))}</div>`);
    }
    if ((policy.violations || []).length) {
      policy.violations.forEach(v => lines.push(`<div class="policy-violation">${escapeHtml(v)}</div>`));
    }
    if (r.review_target) {
      lines.push(`<div><span class="fact-key">Review target</span> ${escapeHtml((r.review_target.base || '?').slice(0, 12))} → ${escapeHtml((r.review_target.head || '?').slice(0, 12))}</div>`);
    }
    return lines.join('');
  });

  if (label) label.textContent = job ? job.short_id : `${jobs.length} job(s)`;
  panel.innerHTML = blocks.join('');
}

// Interactive SVG Execution Graph
function renderExecutionGraph(jobs) {
  const svg = document.getElementById('dagSvg');
  if (!jobs || !jobs.length) {
    svg.innerHTML = '<text x="20" y="30" fill="#64748b" font-family="monospace" font-size="11">No jobs to display.</text>';
    svg.setAttribute('height', '50');
    return;
  }

  // Calculate topological rank / column for each job
  const ranks = {};
  jobs.forEach(j => ranks[j.short_id] = 0);
  let changed = true;
  while (changed) {
    changed = false;
    jobs.forEach(j => {
      (j.depends_on || []).forEach(dep => {
        const depShort = dep.split(':').pop();
        if (ranks[depShort] !== undefined && ranks[j.short_id] <= ranks[depShort]) {
          ranks[j.short_id] = ranks[depShort] + 1;
          changed = true;
        }
      });
    });
  }

  const columns = {};
  jobs.forEach(j => {
    const r = ranks[j.short_id] || 0;
    if (!columns[r]) columns[r] = [];
    columns[r].push(j);
  });

  const nodeWidth = 200;
  const nodeHeight = 65;
  const colGap = 80;
  const rowGap = 20;

  const positions = {};
  let maxCol = 0;
  let maxRow = 0;

  Object.entries(columns).forEach(([colStr, colJobs]) => {
    const c = parseInt(colStr, 10);
    maxCol = Math.max(maxCol, c);
    colJobs.forEach((job, r) => {
      maxRow = Math.max(maxRow, r);
      positions[job.short_id] = {
        x: 30 + c * (nodeWidth + colGap),
        y: 20 + r * (nodeHeight + rowGap),
        job: job,
      };
    });
  });

  const totalWidth = Math.max(700, 30 + (maxCol + 1) * (nodeWidth + colGap));
  const totalHeight = 40 + (maxRow + 1) * (nodeHeight + rowGap);
  svg.setAttribute('width', totalWidth.toString());
  svg.setAttribute('height', totalHeight.toString());

  // Render SVG lines (edges)
  let svgContent = `
    <defs>
      <marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 0 L 10 5 L 0 10 z" fill="#3b4e6d" />
      </marker>
    </defs>
  `;

  jobs.forEach(j => {
    const toPos = positions[j.short_id];
    (j.depends_on || []).forEach(dep => {
      const depShort = dep.split(':').pop();
      const fromPos = positions[depShort];
      if (fromPos && toPos) {
        const startX = fromPos.x + nodeWidth;
        const startY = fromPos.y + nodeHeight / 2;
        const endX = toPos.x;
        const endY = toPos.y + nodeHeight / 2;
        const cX1 = startX + (endX - startX) / 2;
        const cY1 = startY;
        const cX2 = startX + (endX - startX) / 2;
        const cY2 = endY;
        svgContent += `<path d="M ${startX} ${startY} C ${cX1} ${cY1}, ${cX2} ${cY2}, ${endX} ${endY}" class="dag-edge" marker-end="url(#arrow)" />`;
      }
    });
  });

  // Render Node Rectangles
  Object.values(positions).forEach(pos => {
    const j = pos.job;
    const isSelected = state.selectedJobId === j.short_id;
    let strokeColor = '#2a384e';
    if (j.state === 'RUNNING') strokeColor = '#0284c7';
    if (j.state === 'DONE') strokeColor = '#10b981';
    if (j.state === 'FAILED') strokeColor = '#ef4444';
    if (j.state === 'BLOCKED') strokeColor = '#f59e0b';

    svgContent += `
      <g class="dag-node-group" data-job="${j.short_id}" style="cursor: pointer;">
        <rect x="${pos.x}" y="${pos.y}" width="${nodeWidth}" height="${nodeHeight}" rx="4" class="dag-node-rect ${isSelected ? 'selected' : ''}" stroke="${strokeColor}" />
        <text x="${pos.x + 12}" y="${pos.y + 22}" class="dag-node-text-id">${j.short_id}: ${escapeHtml(j.agent)}</text>
        <text x="${pos.x + 12}" y="${pos.y + 40}" class="dag-node-text-meta">@${escapeHtml(j.machine)} [${escapeHtml(j.mode)}]</text>
        <text x="${pos.x + 12}" y="${pos.y + 54}" class="dag-node-text-meta" fill="#94a3b8">Status: ${j.state}</text>
      </g>
    `;
  });

  svg.innerHTML = svgContent;

  // Add Click Listener to SVG Nodes
  svg.querySelectorAll('.dag-node-group').forEach(el => {
    el.addEventListener('click', () => {
      const jId = el.getAttribute('data-job');
      state.selectedJobId = jId;
      document.getElementById('jobFilterDropdown').value = jId;
      setupLogViewer(state.selectedPlanId, jId);
      renderExecutionGraph(jobs);
      const job = (jobs || []).find(x => x.short_id === jId);
      renderPolicyPanel(job || null, jobs);
    });
  });
}

// Log Terminal and SSE Streaming
function setupLogViewer(planId, jobId) {
  if (state.activeEventSource) {
    state.activeEventSource.close();
    state.activeEventSource = null;
  }

  const isStreaming = document.getElementById('chkLiveStream').checked;
  const token = localStorage.getItem('tessallite_bot_token') || '';
  const statusText = document.getElementById('terminalStatusText');

  if (isStreaming) {
    let sseUrl = `/api/plans/${planId}/logs/stream`;
    const params = [];
    if (jobId) params.push(`job=${encodeURIComponent(jobId)}`);
    if (token) params.push(`token=${encodeURIComponent(token)}`);
    if (params.length) sseUrl += `?${params.join('&')}`;

    statusText.textContent = `Streaming logs for ${jobId || 'all jobs'}...`;
    state.activeEventSource = new EventSource(sseUrl);

    state.activeEventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        state.rawLogs = data.logs || '';
        renderFilteredLogs();
        if (data.finished && state.activeEventSource) {
          statusText.textContent = `Stream closed (${data.state})`;
          state.activeEventSource.close();
          state.activeEventSource = null;
        }
      } catch (_) {}
    };

    state.activeEventSource.onerror = () => {
      statusText.textContent = 'Stream disconnected (offline or completed)';
      if (state.activeEventSource) {
        state.activeEventSource.close();
        state.activeEventSource = null;
      }
    };
  } else {
    statusText.textContent = `Static logs view (${jobId || 'all jobs'})`;
    const url = `/api/plans/${planId}/logs${jobId ? `?job=${encodeURIComponent(jobId)}` : ''}`;
    apiRequest(url).then(res => {
      state.rawLogs = res.logs || 'No logs captured.';
      renderFilteredLogs();
    }).catch(err => {
      state.rawLogs = `Error loading logs: ${err.message}`;
      renderFilteredLogs();
    });
  }
}

function renderFilteredLogs() {
  const terminal = document.getElementById('logTerminal');
  const searchFilter = (document.getElementById('logSearchFilter').value || '').toLowerCase();
  let lines = state.rawLogs.split('\n');

  if (searchFilter) {
    lines = lines.filter(l => l.toLowerCase().includes(searchFilter));
  }

  document.getElementById('terminalLineCount').textContent = `${lines.length} lines`;
  terminal.innerHTML = decodeAnsi(lines.join('\n'));

  if (document.getElementById('chkAutoScroll').checked) {
    terminal.scrollTop = terminal.scrollHeight;
  }
}

function initPlanDetailControls() {
  document.getElementById('jobFilterDropdown').addEventListener('change', () => {
    state.selectedJobId = document.getElementById('jobFilterDropdown').value;
    if (state.selectedPlanId) {
      setupLogViewer(state.selectedPlanId, state.selectedJobId);
    }
    const plan = state.plans.find(p => p.id === state.selectedPlanId);
    const job = plan ? (plan.jobs || []).find(j => j.short_id === state.selectedJobId) : null;
    renderPolicyPanel(job || null, plan ? plan.jobs : []);
  });

  document.getElementById('chkLiveStream').addEventListener('change', () => {
    if (state.selectedPlanId) {
      setupLogViewer(state.selectedPlanId, document.getElementById('jobFilterDropdown').value);
    }
  });

  document.getElementById('logSearchFilter').addEventListener('input', () => {
    renderFilteredLogs();
  });

  document.getElementById('btnCopyLogs').addEventListener('click', () => {
    navigator.clipboard.writeText(state.rawLogs).then(() => {
      showAlert('Logs copied to clipboard', 'info');
    });
  });

  document.getElementById('btnStopActivePlan').addEventListener('click', async () => {
    if (!state.selectedPlanId) return;
    try {
      await apiRequest(`/api/plans/${state.selectedPlanId}/stop`, { method: 'POST' });
      showAlert(`Plan ${state.selectedPlanId} stopped.`, 'info');
      loadPlanDetail(state.selectedPlanId);
    } catch (err) {
      showAlert(`Stop failed: ${err.message}`, 'danger');
    }
  });

  document.getElementById('btnResumeActivePlan').addEventListener('click', async () => {
    if (!state.selectedPlanId) return;
    try {
      await apiRequest(`/api/plans/${state.selectedPlanId}/resume`, { method: 'POST' });
      showAlert(`Plan ${state.selectedPlanId} resumed.`, 'info');
      loadPlanDetail(state.selectedPlanId);
    } catch (err) {
      showAlert(`Resume failed: ${err.message}`, 'danger');
    }
  });

  const amendModal = document.getElementById('amendModal');
  document.getElementById('btnAmendActivePlan').addEventListener('click', () => {
    amendModal.style.display = 'block';
  });
  document.getElementById('btnCloseAmend').addEventListener('click', () => {
    amendModal.style.display = 'none';
  });

  document.getElementById('btnSubmitAmendment').addEventListener('click', async () => {
    const text = document.getElementById('amendmentTextInput').value.trim();
    if (!text) {
      showAlert('Enter amendment instructions.', 'danger');
      return;
    }
    try {
      await apiRequest(`/api/plans/${state.selectedPlanId}/amend`, {
        method: 'POST',
        body: JSON.stringify({ amendment_text: text }),
      });
      showAlert('Amendment attached and dispatched.', 'success');
      amendModal.style.display = 'none';
      document.getElementById('amendmentTextInput').value = '';
      loadPlanDetail(state.selectedPlanId);
    } catch (err) {
      showAlert(`Amendment error: ${err.message}`, 'danger');
    }
  });
}

// TAB 4: Configuration Authority
async function loadConfig() {
  try {
    const [cfgRes, backups] = await Promise.all([
      apiRequest('/api/config'),
      apiRequest('/api/config/backups'),
    ]);

    document.getElementById('configSourcePath').textContent = cfgRes.source;
    document.getElementById('configTomlEditor').value = cfgRes.raw_toml;

    // Populate Visual Form
    const p = cfgRes.parsed;
    document.getElementById('cfgGitRepo').textContent = p.git.repository || '-';
    document.getElementById('cfgGitRemote').textContent = p.git.remote_url || '-';
    document.getElementById('cfgGitFetch').textContent = p.git.fetch_before_run;
    document.getElementById('cfgGitDirty').textContent = p.git.allow_dirty_worktree;

    document.getElementById('cfgDispatchPoll').textContent = p.dispatch.poll_interval_seconds;
    document.getElementById('cfgDispatchMaxJobs').textContent = p.dispatch.max_jobs_per_machine;
    document.getElementById('cfgDispatchSshTimeout').textContent = p.dispatch.ssh_connect_timeout;
    document.getElementById('cfgDispatchCmdTimeout').textContent = p.dispatch.remote_command_timeout;

    document.getElementById('cfgPlannerAgent').textContent = p.planner.agent;
    document.getElementById('cfgPlannerPasses').textContent = p.planner.max_passes;
    document.getElementById('cfgPlannerTimeout').textContent = p.planner.timeout_seconds;

    document.getElementById('cfgValidationModes').textContent = (p.validation.allowed_modes || []).join(', ');
    document.getElementById('cfgValidationBranch').textContent = p.validation.require_branch_in_plan;
    document.getElementById('cfgValidationMachine').textContent = p.validation.require_plan_mentions_machine;
    document.getElementById('cfgValidationMaxJobs').textContent = p.validation.max_jobs_per_plan;

    document.getElementById('cfgWorkerProtected').textContent = (p.worker.protected_branches || []).join(', ') || 'none';
    document.getElementById('cfgWorkerDetect').textContent = p.worker.detect_foreign_agents;
    document.getElementById('cfgWorkerBlock').textContent = p.worker.block_on_foreign_agent;
    document.getElementById('cfgWorkerRemote').textContent = p.worker.verify_remote_before_run;
    document.getElementById('cfgWorkerClean').textContent = p.worker.require_clean_worktree;

    // Backup dropdown
    const backupSel = document.getElementById('backupSelectDropdown');
    backupSel.innerHTML = '<option value="">Select Backup to Restore...</option>' +
      backups.map(b => `<option value="${b.path}">${b.filename} (${b.modified_utc.substring(0, 19)})</option>`).join('');
  } catch (err) {
    showAlert(`Failed loading config: ${err.message}`, 'danger');
  }
}

function initConfigControls() {
  document.getElementById('btnSubtabVisual').addEventListener('click', () => {
    document.getElementById('btnSubtabVisual').classList.add('active');
    document.getElementById('btnSubtabRaw').classList.remove('active');
    document.getElementById('configVisualView').style.display = 'block';
    document.getElementById('configRawView').style.display = 'none';
  });

  document.getElementById('btnSubtabRaw').addEventListener('click', () => {
    document.getElementById('btnSubtabRaw').classList.add('active');
    document.getElementById('btnSubtabVisual').classList.remove('active');
    document.getElementById('configRawView').style.display = 'block';
    document.getElementById('configVisualView').style.display = 'none';
  });

  document.getElementById('btnReloadConfig').addEventListener('click', loadConfig);

  document.getElementById('btnSaveConfig').addEventListener('click', async () => {
    const toml = document.getElementById('configTomlEditor').value;
    const btn = document.getElementById('btnSaveConfig');
    setButtonBusy(btn, 'Validating...', true);
    try {
      const res = await apiRequest('/api/config', {
        method: 'PUT',
        body: JSON.stringify({ config_toml: toml }),
      });
      showAlert(res.message + (res.backup ? ` (Backup: ${res.backup})` : ''), 'success');
      loadConfig();
    } catch (err) {
      showAlert(`Save failed: ${err.message}`, 'danger');
    } finally {
      setButtonBusy(btn, '', false);
    }
  });

  document.getElementById('btnRestoreBackup').addEventListener('click', async () => {
    const path = document.getElementById('backupSelectDropdown').value;
    if (!path) {
      showAlert('Select a backup file first.', 'danger');
      return;
    }
    try {
      const res = await apiRequest('/api/config/backups/restore', {
        method: 'POST',
        body: JSON.stringify({ backup_file: path }),
      });
      showAlert(res.message, 'success');
      loadConfig();
    } catch (err) {
      showAlert(`Restore error: ${err.message}`, 'danger');
    }
  });
}

// TAB 5: Machines & Diagnostics
async function loadMachines() {
  try {
    const [system, agentRegistry] = await Promise.all([
      apiRequest('/api/system'),
      apiRequest('/api/agents'),
    ]);
    const tbody = document.getElementById('machinesTableBody');
    const machines = system.machines || {};

    if (!Object.keys(machines).length) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align: center; color: var(--text-muted);">No machines declared.</td></tr>`;
      return;
    }

    tbody.innerHTML = Object.entries(machines).map(([name, m]) => `
      <tr>
        <td style="font-family: var(--font-mono); font-weight: 600;">${name}</td>
        <td>${m.enabled ? '<span class="badge badge-done">ENABLED</span>' : '<span class="badge badge-stopped">DISABLED</span>'}</td>
        <td style="font-family: var(--font-mono);">${m.ssh || '-'}</td>
        <td style="font-family: var(--font-mono);">${m.ssh_user || '-'}</td>
        <td style="font-family: var(--font-mono); font-size: 11px;">${(m.agents || []).join(', ') || 'none'}</td>
        <td style="font-family: var(--font-mono); font-size: 11px;">${m.repo || '-'}</td>
        <td>
          <button class="btn btn-sm btn-test-ssh" data-machine="${name}">Probe Host</button>
        </td>
      </tr>
    `).join('');

    renderAgentPanels(agentRegistry);

    tbody.querySelectorAll('.btn-test-ssh').forEach(btn => {
      btn.addEventListener('click', async () => {
        const machine = btn.getAttribute('data-machine');
        setButtonBusy(btn, 'Probing...', true);
        try {
          const res = await apiRequest(`/api/machines/${machine}/test`, { method: 'POST' });
          const card = document.getElementById('diagnosticOutputCard');
          card.style.display = 'block';
          document.getElementById('diagnosticOutputText').textContent =
            `Machine: ${machine}\nSuccess: ${res.success}\nExit Code: ${res.exit_code}\nOutput:\n${res.stdout}\nErrors:\n${res.stderr || 'none'}`;
        } catch (err) {
          showAlert(`Test error: ${err.message}`, 'danger');
        } finally {
          setButtonBusy(btn, '', false);
        }
      });
    });
  } catch (err) {
    showAlert(`Failed loading machines: ${err.message}`, 'danger');
  }
}

// Agent ("bot") fleet panels — one panel per configured coding agent
function renderAgentPanels(registry) {
  const grid = document.getElementById('agentGrid');
  if (!grid || !registry) return;
  const agents = registry.agents || [];

  const badge = document.getElementById('agentPlannerBadge');
  if (badge) badge.textContent = `PLANNER: ${registry.planner_agent || '-'}`;

  if (!agents.length) {
    grid.innerHTML = '<div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);">No agents declared.</div>';
    return;
  }

  grid.innerHTML = agents.map(a => `
    <div class="agent-panel ${a.is_planner ? 'is-planner' : ''}" data-agent="${escapeHtml(a.name)}">
      <div class="agent-panel-header">
        <span class="agent-name">${escapeHtml(a.name)}</span>
        ${a.is_planner ? '<span class="badge badge-premium">PLANNER</span>' : ''}
      </div>
      <div class="agent-facts">
        <div><span class="fact-key">Binary</span> ${escapeHtml(a.command)}</div>
        <div><span class="fact-key">Prompt</span> ${escapeHtml(a.prompt_via)} / ${escapeHtml(a.prompt_content)}</div>
        <div><span class="fact-key">Timeout</span> ${a.timeout_seconds !== null && a.timeout_seconds !== undefined ? a.timeout_seconds + 's' : 'none'}</div>
        <div><span class="fact-key">Output</span> ${a.output_file ? escapeHtml(a.output_file) : 'stdout'}${a.require_nonempty_output ? ' (must be non-empty)' : ''}</div>
        <div><span class="fact-key">Sandbox</span> ${escapeHtml(Object.entries(a.sandbox_by_mode || {}).map(([m, s]) => `${m}=${s}`).join(', ') || 'not configured')}</div>
      </div>
      <div class="agent-machines">
        ${a.machines.length ? a.machines.map(m => `
          <div class="agent-machine">
            <span>${escapeHtml(m.name)}</span>
            <span class="badge badge-${m.enabled ? 'done' : 'stopped'}">${m.enabled ? 'ENABLED' : 'DISABLED'}</span>
          </div>`).join('') : '<div>Not installed on any machine</div>'}
      </div>
      <div class="agent-panel-actions">
        ${a.machines.filter(m => m.enabled).map(m => `<button class="btn btn-sm btn-verify-agent" data-agent="${escapeHtml(a.name)}" data-machine="${escapeHtml(m.name)}">Verify on ${escapeHtml(m.name)}</button>`).join('')}
      </div>
    </div>
  `).join('');

  grid.querySelectorAll('.btn-verify-agent').forEach(btn => {
    btn.addEventListener('click', async () => {
      const agent = btn.getAttribute('data-agent');
      const machine = btn.getAttribute('data-machine');
      setButtonBusy(btn, 'Verifying...', true);
      try {
        const res = await apiRequest(`/api/machines/${encodeURIComponent(machine)}/test`, { method: 'POST' });
        const card = document.getElementById('diagnosticOutputCard');
        card.style.display = 'block';
        const found = res.success ? 'all configured binaries were found' : 'the probe did not succeed';
        document.getElementById('diagnosticOutputText').textContent =
          `Agent: ${agent}\nMachine: ${machine}\nSuccess: ${res.success}\nExit Code: ${res.exit_code}\n` +
          `Result: ${found}\nOutput:\n${res.stdout}\nErrors:\n${res.stderr || 'none'}`;
        showAlert(`${agent} verified on ${machine}: ${res.success ? 'available' : 'not available'}`, res.success ? 'success' : 'danger');
      } catch (err) {
        showAlert(`Verify error: ${err.message}`, 'danger');
      } finally {
        setButtonBusy(btn, '', false);
      }
    });
  });
}

function initMachinesControls() {
  document.getElementById('btnVerifyAgents').addEventListener('click', async () => {
    const btn = document.getElementById('btnVerifyAgents');
    setButtonBusy(btn, 'Verifying Fleet...', true);
    try {
      const res = await apiRequest('/api/machines/test-all', { method: 'POST' });
      const card = document.getElementById('diagnosticOutputCard');
      card.style.display = 'block';
      let text = '=== FLEET DIAGNOSTICS PROBE RESULT ===\n\n';
      Object.entries(res.results).forEach(([m, r]) => {
        text += `[${m}] — Success: ${r.success} (Exit: ${r.exit_code})\n${r.stdout || r.message || 'no output'}\n\n`;
      });
      document.getElementById('diagnosticOutputText').textContent = text;
      showAlert('Fleet probe complete', 'info');
    } catch (err) {
      showAlert(`Fleet probe error: ${err.message}`, 'danger');
    } finally {
      setButtonBusy(btn, '', false);
    }
  });
}

// Command Palette (Ctrl+K)
function initCommandPalette() {
  const modal = document.getElementById('cmdPaletteModal');
  const input = document.getElementById('cmdPaletteInput');
  const list = document.getElementById('cmdPaletteList');

  function openPalette() {
    modal.style.display = 'flex';
    input.value = '';
    filterCommands('');
    input.focus();
  }

  function closePalette() {
    modal.style.display = 'none';
  }

  function visibleItems() {
    return Array.from(list.querySelectorAll('.cmd-item')).filter(
      item => !item.classList.contains('cmd-item-hidden')
    );
  }

  function setActiveItem(item) {
    list.querySelectorAll('.cmd-item').forEach(el => el.classList.remove('cmd-item-active'));
    if (item) {
      item.classList.add('cmd-item-active');
      item.scrollIntoView({ block: 'nearest' });
    }
  }

  function filterCommands(query) {
    const needle = (query || '').trim().toLowerCase();
    let firstVisible = null;
    list.querySelectorAll('.cmd-item').forEach(item => {
      const label = (item.textContent || '').toLowerCase();
      const match = !needle || label.includes(needle);
      item.classList.toggle('cmd-item-hidden', !match);
      if (match && !firstVisible) firstVisible = item;
    });
    setActiveItem(firstVisible);
  }

  function moveActive(delta) {
    const items = visibleItems();
    if (!items.length) return;
    const current = items.findIndex(item => item.classList.contains('cmd-item-active'));
    const next = current === -1
      ? (delta > 0 ? 0 : items.length - 1)
      : (current + delta + items.length) % items.length;
    setActiveItem(items[next]);
  }

  function runItem(item) {
    if (!item) return;
    const action = item.getAttribute('data-action');
    closePalette();
    if (action.startsWith('tab-')) {
      document.querySelector(`[data-tab="${action}"]`).click();
    } else if (action === 'tick') {
      document.getElementById('btnTick').click();
    } else if (action === 'test-machines') {
      document.querySelector('[data-tab="tab-machines"]').click();
      document.getElementById('btnTestAllMachines').click();
    }
  }

  document.getElementById('btnCmdPalette').addEventListener('click', openPalette);
  document.getElementById('btnCloseCmdPalette').addEventListener('click', closePalette);

  input.addEventListener('input', () => filterCommands(input.value));

  window.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      openPalette();
      return;
    }
    if (modal.style.display !== 'flex') return;
    if (e.key === 'Escape') {
      closePalette();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      moveActive(1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      moveActive(-1);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const active = list.querySelector('.cmd-item-active') || visibleItems()[0];
      runItem(active);
    }
  });

  list.querySelectorAll('.cmd-item').forEach(item => {
    item.addEventListener('click', () => runItem(item));
  });
}

// Global App Initialization
window.addEventListener('DOMContentLoaded', () => {
  initTheme();
  initNavigation();
  initDashboardControls();
  initNewPlan();
  initPlanDetailControls();
  initConfigControls();
  initMachinesControls();
  initCommandPalette();
  loadDashboard().then(applyDeepLink);
});
