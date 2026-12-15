const byId = id => document.getElementById(id);

function showSnapshot({captured, counts}) {
  const entries = Object.entries(counts);
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  if (!total || entries.some(([, n]) => !Number.isInteger(n) || n < 0)) throw Error('Invalid run counts');
  const date = new Date(captured).toUTCString();
  byId('capture').textContent = `Latest ${total} runs by creation order, captured ${date}. These counts stay fixed during playback.`;
  for (const [name, count] of entries) {
    const segment = document.createElement('span');
    segment.style.flexGrow = count;
    byId('bar').append(segment);
    const item = document.createElement('li');
    item.textContent = `${name} · ${count}`;
    byId('counts').append(item);
  }
}

function start({title, branch, steps, intervalMs, snapshot}) {
  if (!steps?.length || !Number.isFinite(intervalMs) || intervalMs <= 0 ||
      !steps.at(-1).choices?.length || steps.at(-1).choices.some(choice => !choice.result)) {
    throw Error('Check the steps, final decision and playback interval');
  }
  showSnapshot(snapshot);
  byId('notice').textContent = 'Sample branch and simulated times. Your choices affect this page only.';
  byId('title').textContent = title;
  byId('branch').textContent = branch;
  byId('preview').hidden = false;
  const play = byId('play'), step = byId('step'), events = byId('events');
  const choices = byId('choices');
  let index, timer;
  function playback(running) {
    clearTimeout(timer);
    timer = running ? setTimeout(() => show(steps[++index], true), intervalMs) : null;
    play.textContent = running ? 'Pause' : 'Play';
  }
  function show(frame, running = false) {
    const finished = index === steps.length;
    byId('progress').max=steps.length+1;
    byId('progress').value=index+1;
    byId('position').textContent=finished ? 'Complete' : 'Step '+(index+1)+' of '+steps.length;
    const canAdvance = !finished && !frame.choices;
    playback(canAdvance && running);
    play.hidden = step.hidden = !canAdvance;
    byId('stage').textContent = `${frame.stage} · ${frame.actor}`;
    for (const field of ['headline', 'detail', 'next']) byId(field).textContent = frame[field] || '';
    byId('next').hidden = !frame.next;
    choices.replaceChildren();
    for (const [i, choice] of (frame.choices || []).entries()) {
      const button = document.createElement('button');
      button.className = i ? 'btn' : 'btn btn-primary';
      button.textContent = choice.label;
      button.onclick = () => {
        index = steps.length;
        show(choice.result);
        byId('restart').focus();
      };
      choices.append(button);
    }
    const row = document.createElement('li');
    const time = document.createElement('time');
    time.textContent = frame.time;
    row.append(time, frame.stage+' · '+frame.actor);
    events.lastElementChild?.removeAttribute('aria-current');
    row.setAttribute('aria-current','step');
    events.append(row);
    if (!canAdvance && !finished && !running) choices.firstElementChild.focus();
  }
  function restart() {
    index = 0;
    events.replaceChildren();
    show(steps[index], !matchMedia('(prefers-reduced-motion: reduce)').matches);
  }
  play.onclick = () => playback(timer === null);
  step.onclick = () => show(steps[++index]);
  byId('restart').onclick = restart;
  document.addEventListener('visibilitychange', () => { if (document.hidden) playback(false); });
  restart();
}

try {
  const response = await fetch('working-status.json', {cache: 'no-store'});
  if (!response.ok) throw Error(`HTTP ${response.status}`);
  start(await response.json());
} catch (error) {
  byId('notice').textContent = `Could not load working-status.json. ${error.message}`;
}
