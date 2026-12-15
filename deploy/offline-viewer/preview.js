document.title='VM1 snapshot · Tessallite Bot';
document.querySelector('.brand-title').textContent='VM1 snapshot';
const notice=document.createElement('div');
notice.className='snapshot-caption';
notice.textContent='Recorded activity is read only. Job logs and external report files are not in the database.';
document.querySelector('#chatScroll').before(notice);

function mark(){
 for(const button of document.querySelectorAll('.decision-actions button:not(:disabled),#attentionFeed button.link-button:not(.live-more):not(.report-open):not(:disabled)'))button.disabled=true;
}
new MutationObserver(mark).observe(document.body,{childList:true,subtree:true});
mark();
