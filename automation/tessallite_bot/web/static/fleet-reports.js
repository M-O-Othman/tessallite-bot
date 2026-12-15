// Share one evidence read between the dashboard and reports. Reuse the
// workspace monitor's project, cancellation and polling lifecycle.
import { dashboardResults } from './dashboard.js';
import { api } from './common.js';
import { openJob } from './attention.js';

const disclosure = document.getElementById('fleetJobs');
const reports = document.getElementById('jobReports');
const resultReports=document.getElementById('resultReports');
const count=document.getElementById('activeJobCount');
let rendered, latest;
const needed = () => !document.getElementById('livePanel').hidden;

export function resetReports() {
  rendered = undefined;
  latest=undefined;
  count.textContent='';
  reports.textContent=resultReports.textContent='Reading jobs and results…';
}

disclosure.addEventListener('reports:open',()=>{if(latest) renderReports(latest);});

window.addEventListener('workspace:page', () => {
  resetReports();
  if (needed()) window.dispatchEvent(new Event('ops:refresh'));
});

function report(title, detail, plan) {
  const button = document.createElement('button');
  button.type = 'button';
  const heading = document.createElement('strong');
  heading.textContent = title;
  const evidence = document.createElement('span');
  evidence.textContent = detail;
  button.append(heading, evidence);
  button.dataset.plan = plan;
  button.onclick = () => openJob(plan);
  return button;
}

export async function refreshReports({suffix, signal, stale}) {
  if (!needed()) return;
  try {
    const data=await api('/api/operations/current'+suffix,{signal});
    if(stale() || !needed()) return;
    latest={...data,jobs:data.jobs.filter(job=>!job.waiting_approval)};
    count.textContent=latest.jobs.length;
    dashboardResults(latest.results,latest.project);
    if(disclosure.open) renderReports(latest);
  } catch(error) {
    if(stale() || !needed()) return;
    resetReports();
    dashboardResults(null);
    reports.textContent=resultReports.textContent='Could not read jobs and results. '+error.message;
  }
}

function renderReports({project,jobs,results,bots}) {
  const key = JSON.stringify([project, jobs, results, bots]);
  if (key === rendered) return;
  const names = new Map(bots.map(bot => [bot.id, bot.name]));
  const scoped = (repo, title) => !project && repo ? repo + ' / ' + title : title;
  const nodes = [];
  for (const job of jobs) {
    const worker = names.get(job.operator) || job.operator || job.harness;
    nodes.push(report(scoped(job.repository, job.branch || job.purpose || job.id),
      [job.state === 'RUNNING' ? 'Running' : 'Queued', worker, job.machine, 'Open job'].filter(Boolean).join(' · '), job.plan_id));
  }
  if (!nodes.length) nodes.push('No active jobs outside approvals.');
  const outcomes=[];
  if(!results.length) outcomes.push('No recorded results.');
  for (const result of results) {
    outcomes.push(report(scoped(result.project, result.branch || result.title),
      [result.state.toLowerCase(), result.verification, result.end_sha?.slice(0,12),
       result.branch && result.title !== result.branch ? result.title : '',
       new Date(result.updated_utc).toLocaleString(), 'Open report'].filter(Boolean).join(' · '), result.plan_id));
  }
  for(const [target,rows] of [[reports,nodes],[resultReports,outcomes]]) {
    const focused=target.contains(document.activeElement) && document.activeElement.dataset.plan;
    target.replaceChildren(...rows);
    if(focused) rows.find(row=>row.dataset?.plan===focused)?.focus({preventScroll:true});
  }
  rendered=key;
}
