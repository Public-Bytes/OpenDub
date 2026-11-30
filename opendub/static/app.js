const $ = id => document.getElementById(id);
let current = null, events = null, uploading = false, history = [], stageConfig = [];
const terminal = new Set(['complete', 'failed', 'cancelled', 'interrupted']);

function duration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  seconds = Math.max(0, Math.floor(seconds));
  const h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60), s = seconds % 60;
  return h ? `${h}h ${m}m ${s}s` : `${m}m ${String(s).padStart(2, '0')}s`;
}
function notice(message) { $('notice').textContent = message; $('notice').hidden = !message; }
function fileURL(id, type, download = false) { return `/api/jobs/${id}/files/${type}${download ? '?download=true' : ''}`; }

function stages(rows = stageConfig.map(s => ({ ...s, status: 'pending', fraction: 0 }))) {
  $('stages').replaceChildren(...rows.map((stage, index) => {
    const li = document.createElement('li'); li.className = `stage ${stage.status}`;
    const dot = document.createElement('span'); dot.className = 'stage-dot'; dot.setAttribute('aria-hidden', 'true');
    dot.textContent = stage.status === 'complete' ? '✓' : stage.status === 'running' ? '' : stage.status === 'failed' ? '!' : index + 1;
    const label = document.createElement('span'); label.className = 'stage-label'; label.textContent = stage.label;
    const state = document.createElement('span'); state.className = 'stage-state';
    state.textContent = stage.status === 'complete' ? 'DONE' : stage.status === 'running' ? (stage.fraction == null ? 'WORKING' : `${Math.round(stage.fraction * 100)}%`) : stage.status === 'failed' ? 'STOPPED' : 'WAITING';
    li.append(dot, label, state);
    if (stage.status === 'running' && stage.message) {
      const detail = document.createElement('div'); detail.className = 'stage-detail'; detail.textContent = stage.message; li.append(detail);
    }
    return li;
  }));
  const done = rows.filter(r => r.status === 'complete').length;
  $('stage-count').textContent = current ? `${done} / ${rows.length} complete` : `${rows.length} stages`;
}

function render(job) {
  const changed = !current || current.id !== job.id;
  const oldStatus = current?.status;
  current = job;
  localStorage.setItem('opendub-job', job.id);
  $('job-progress').hidden = false;
  $('filename').textContent = job.filename;
  $('job-language').textContent = job.language_name;
  $('status-message').textContent = job.message;
  $('overall-fill').style.width = `${job.overall}%`;
  $('overall').setAttribute('aria-valuenow', job.overall);
  $('overall-label').textContent = `${Math.floor(job.overall)}%`;
  $('job-badge').textContent = ({ complete: 'COMPLETE', running: 'IN PROGRESS', queued: 'QUEUED', cancelling: 'STOPPING', failed: 'NEEDS ATTENTION', cancelled: 'CANCELLED', interrupted: 'PAUSED' })[job.status] || job.status;
  $('job-badge').className = `job-badge push-right ${job.status}`;
  $('cancel').hidden = !['queued', 'running', 'cancelling'].includes(job.status);
  $('cancel').disabled = job.status === 'cancelling';
  $('retry').hidden = !['failed', 'cancelled', 'interrupted'].includes(job.status);
  $('error-details').hidden = job.status !== 'failed';
  $('error-message').textContent = 'Completed stages are saved. Resume will retry the stage that stopped.';
  $('error-log').textContent = job.error || '';
  const complete = job.status === 'complete';
  $('empty-preview').hidden = complete;
  $('player-wrap').hidden = !complete;
  $('downloads').hidden = !complete;
  if (complete && (changed || $('player').dataset.job !== job.id)) {
    $('player').replaceChildren();
    $('player').src = fileURL(job.id, 'video'); $('player').dataset.job = job.id;
    const track = document.createElement('track'); track.kind = 'subtitles'; track.label = job.language_name;
    track.srclang = job.language; track.src = fileURL(job.id, 'captions'); $('player').append(track);
  } else if (changed && !complete) {
    $('player').pause(); $('player').removeAttribute('src'); $('player').load();
  }
  for (const [id, type] of [['download-video', 'video'], ['download-subtitles', 'subtitles'], ['download-source', 'source-subtitles'], ['download-report', 'report']]) {
    $(id).href = fileURL(job.id, type, true);
  }
  const subsReady = job.stages.some(s => s.id === 'subtitles' && s.status === 'complete');
  $('early-subtitles').hidden = !subsReady || complete;
  $('early-subtitles').href = fileURL(job.id, 'subtitles', true);
  $('detail-metric').textContent = job.speakers ? `${job.speakers} speaker${job.speakers === 1 ? '' : 's'} identified` : '';
  $('eta-metric').textContent = job.active_stage === 'render' && job.status === 'running' && job.eta_seconds > 10 ? `Speech remaining ≈ ${duration(job.eta_seconds)}` : '';
  stages(job.stages); updateClock();
  if (oldStatus !== job.status) $('live-announcement').textContent = `${job.filename}: ${job.message}`;
  history = [job, ...history.filter(j => j.id !== job.id)].sort((a, b) => b.created_at - a.created_at);
  renderHistory();
}

function updateClock() {
  if (!current) return;
  $('elapsed').textContent = current.started_at ? duration((current.finished_at || Date.now() / 1000) - current.started_at) : 'Waiting';
}
setInterval(updateClock, 1000);

function selectJob(job) {
  if (events) events.close();
  render(job);
  if (terminal.has(job.status)) return;
  const id = job.id;
  events = new EventSource(`/api/jobs/${id}/events`);
  events.onmessage = event => {
    if (current?.id !== id) return;
    const state = JSON.parse(event.data); render(state);
    if (terminal.has(state.status)) events.close();
  };
}

function renderHistory() {
  $('history-section').hidden = history.length === 0;
  $('history').replaceChildren(...history.slice(0, 9).map(job => {
    const button = document.createElement('button'); button.className = `history-item${current?.id === job.id ? ' selected' : ''}`;
    const title = document.createElement('strong'); title.textContent = job.filename;
    const meta = document.createElement('span'); meta.textContent = `${job.language_name} · ${new Date(job.created_at * 1000).toLocaleDateString()}`;
    const state = document.createElement('span'); state.className = 'history-status'; state.textContent = `${job.status === 'complete' ? '✓ Complete' : job.status} · ${Math.floor(job.overall)}%`;
    button.append(title, meta, state);
    button.onclick = async () => {
      try { const response = await fetch(`/api/jobs/${job.id}`); if (!response.ok) throw new Error('Could not load this job'); selectJob(await response.json()); } catch(e) { notice(e.message); }
    };
    return button;
  }));
}

async function upload(file) {
  if (!file || uploading) return;
  if (!file.size) { notice('The video file is empty. Choose a video with audio.'); return; }
  if (file.size > 8 * 1024 ** 3) { notice('Choose a video smaller than the 8 GB local upload limit.'); return; }
  uploading = true; notice('');
  $('dropzone').classList.add('busy'); $('language').disabled = true; $('upload-progress').hidden = false;
  $('upload-bar').value = 0; $('upload-percent').textContent = '0%';
  const form = new FormData(); form.append('video', file); form.append('language', $('language').value);
  const xhr = new XMLHttpRequest(); xhr.open('POST', '/api/jobs'); xhr.responseType = 'json';
  xhr.upload.onprogress = event => {
    if (event.lengthComputable) {
      const percent = Math.round(event.loaded / event.total * 100);
      $('upload-bar').value = percent; $('upload-percent').textContent = `${percent}%`;
    }
  };
  xhr.onload = () => {
    if (xhr.status >= 200 && xhr.status < 300) selectJob(xhr.response);
    else notice(xhr.response?.detail || 'The video could not be uploaded. Please try again.');
  };
  xhr.onerror = () => notice('Could not reach the local app. Check that OpenDub is running.');
  xhr.onloadend = () => {
    uploading = false; $('dropzone').classList.remove('busy'); $('language').disabled = false;
    $('upload-progress').hidden = true; $('file').value = '';
  };
  xhr.send(form);
}
$('dropzone').onclick = () => { if (!uploading) $('file').click(); };
$('dropzone').onkeydown = event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); $('dropzone').click(); } };
$('file').onchange = () => upload($('file').files[0]);
for (const type of ['dragenter', 'dragover']) $('dropzone').addEventListener(type, event => { event.preventDefault(); $('dropzone').classList.add('dragging'); });
for (const type of ['dragleave', 'drop']) $('dropzone').addEventListener(type, event => { event.preventDefault(); $('dropzone').classList.remove('dragging'); });
$('dropzone').addEventListener('drop', event => upload(event.dataTransfer.files[0]));
document.addEventListener('dragover', event => event.preventDefault());
document.addEventListener('drop', event => event.preventDefault());

async function action(name, button) {
  if (!current) return;
  button.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${current.id}/${name}`, { method: 'POST' });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'Action failed');
    selectJob(result);
  } catch(e) { notice(e.message); } finally { button.disabled = false; }
}
$('cancel').onclick = () => action('cancel', $('cancel'));
$('retry').onclick = () => action('retry', $('retry'));

async function init() {
  try {
    const [configResponse, jobsResponse] = await Promise.all([fetch('/api/config'), fetch('/api/jobs')]);
    if (!configResponse.ok || !jobsResponse.ok) throw new Error('Could not connect to the local app');
    const config = await configResponse.json(); stageConfig = config.stages;
    $('language').replaceChildren(...Object.entries(config.languages).map(([value, name]) => { const option = document.createElement('option'); option.value = value; option.textContent = name; return option; }));
    stages(); history = await jobsResponse.json(); renderHistory();
    const saved = localStorage.getItem('opendub-job');
    const last = history.find(j => j.id === saved) || history[0];
    if (last) selectJob(last);
  } catch(e) { notice(e.message); }
}
init();
