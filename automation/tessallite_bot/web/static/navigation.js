// A page has one URL. Hash navigation keeps message drafts and the current
// project alive, and browser Back returns to the previous activity.
const pages = [...document.querySelectorAll('[data-page]')];
const links = [...document.querySelectorAll('.topbar .mode-nav a[href^="#"]')];
const dialog=document.getElementById('fleetJobs');
const panels=[...dialog.querySelectorAll('[data-report]')];
const reportLinks=[...dialog.querySelectorAll('nav a')];
const isReport=page=>panels.some(panel=>panel.dataset.report===page);
let current;

function showReport(page) {
  if(!isReport(page)) {
    if(dialog.open) dialog.close();
    return;
  }
  for(const panel of panels) panel.hidden=panel.dataset.report!==page;
  for(const link of reportLinks) {
    if(link.hash==='#'+page) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  dialog.querySelector('.reports-scroll').scrollTop=0;
  if(!dialog.open) {
    dialog.showModal();
    dialog.dispatchEvent(new Event('reports:open'));
  }
}

function dismiss() {
  if(history.state?.fromDashboard) history.back();
  else {
    history.replaceState(null,'','#work');
    display();
  }
}
dialog.querySelector('[data-close]').onclick=dismiss;
dialog.oncancel=event=>{event.preventDefault();dismiss();};
dialog.onclick=event=>{if(event.target===dialog) dismiss();};
for(const link of document.querySelectorAll('.report-links a, #fleetJobs nav a')) {
  link.onclick=event=>{
    if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey) return;
    event.preventDefault();
    navigate(link.hash.slice(1));
  };
}

function display() {
  const route=location.hash==='#inbox'?'chat':location.hash.slice(1);
  if(location.hash==='#inbox') window.dispatchEvent(new Event('inbox:open'));
  const selected = pages.find(p=>p.dataset.page===route) || pages[0];
  showReport(route);
  if (current === selected) return;
  const scroller = document.getElementById('chatScroll');
  const follow = !scroller.dataset.visited || Number(scroller.dataset.gap) < 1;
  if(current?.dataset.page==='chat') {
    scroller.dataset.gap = String(scroller.scrollHeight-scroller.scrollTop-scroller.clientHeight);
  }
  current = selected;
  for(const page of pages) page.hidden = page!==selected;
  for(const link of links) {
    if(link.hash==='#'+selected.dataset.page) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  if(selected.dataset.page==='chat') {
    if(follow) scroller.scrollTop=scroller.scrollHeight;
    scroller.dataset.visited='true';
  }
  window.dispatchEvent(new CustomEvent('workspace:page',{detail:selected.dataset.page}));
}

export function navigate(page) {
  if(isReport(page)) {
    if(dialog.open) history.replaceState(history.state,'','#'+page);
    else history.pushState({fromDashboard:true},'','#'+page);
  } else if(location.hash!=='#'+page) location.hash=page;
  display();
}
window.addEventListener('hashchange',display);
document.getElementById('assignWork').addEventListener('click',event=>{
  event.preventDefault();
  navigate('chat');
  document.getElementById('chatInput').focus();
});
display();
