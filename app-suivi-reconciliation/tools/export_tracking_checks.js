// Complément de recette : mêmes filtres, uniquement les états du suivi changent.
const previousFetch = window.fetch;
window.fetch = async (url, options = {}) => {
  if (String(url).endsWith('/cancel/')) {
    exportMock.cancelCalls = (exportMock.cancelCalls || 0) + 1;
    exportMock.cancelCsrf = Boolean(options.body.get('csrfmiddlewaretoken'));
    exportMock.job.cancel_requested_at = new Date().toISOString();
    return new Response(JSON.stringify(exportMock.job), {status: 202,
      headers: {'Content-Type': 'application/json'}});
  }
  return previousFetch(url, options);
};
window.trackingState = async state => {
  const now = new Date(), ago = seconds => new Date(now - seconds * 1000).toISOString();
  exportMock.job = {
    id: 'synthetic', state: 'RUNNING', projects: ['P', 'Q'], size: 44259687,
    filename: 'JDD_corrige_portefeuille_20261218.xlsx', created_at: ago(140),
    started_at: ago(20), finished_at: null, elapsed_seconds: 20,
    generated_at: now.toISOString(), expires_at: new Date(+now + 3600000).toISOString(),
    processed_rows: 1200, total_rows: 2400, phase: 'WRITING', progress_percent: 50,
    cancel_requested_at: null, cancel_url: '/rapprochements/exports/async/synthetic/cancel/',
    status_url: '/rapprochements/exports/async/synthetic/',
    download_url: '/rapprochements/exports/async/synthetic/download/',
  };
  const job = exportMock.job;
  if (state === 'WAITING') Object.assign(job, {state, started_at: null, elapsed_seconds: 140,
    processed_rows: 0, total_rows: null, progress_percent: null, phase: 'PREPARING'});
  if (['FINALIZING', 'PUBLISHING'].includes(state)) Object.assign(job,
    {phase: state, processed_rows: 2400, progress_percent: 100});
  if (state === 'CANCELLING') job.cancel_requested_at = now.toISOString();
  if (['READY', 'CANCELLED', 'FAILED'].includes(state)) Object.assign(job,
    {state, finished_at: now.toISOString(), cancel_url: null, processed_rows: 2400,
      error: state === 'FAILED' ? 'La génération a échoué. Vous pouvez relancer.' : ''});
  document.querySelector('[data-status-refresh]').click();
  await new Promise(resolve => setTimeout(resolve, 70));
};
window.checkExportTracking = async () => {
  const q = key => document.querySelector(`[data-${key}]`), checks = {};
  await new Promise(resolve => setTimeout(resolve, 450));
  await trackingState('WAITING');
  checks.waiting = q('state-message').textContent.includes('pas encore démarré') &&
    !q('waiting-warning').hidden && q('live-elapsed').textContent === '00:02:20';
  await trackingState('RUNNING');
  checks.realProgress = q('live-bar').value === 50 && q('live-count').textContent.includes('1 200 / 2 400');
  const elapsed = q('live-elapsed').textContent;
  await new Promise(resolve => setTimeout(resolve, 1100));
  checks.clock = q('live-elapsed').textContent !== elapsed;
  await trackingState('FINALIZING');
  checks.finalization = q('live-bar').value === 100 && q('state-label').textContent === 'En cours' &&
    q('live-phase').textContent === 'Finalisation et compression' && q('export-download').hidden;
  await trackingState('PUBLISHING');
  checks.publication = q('live-phase').textContent === 'Mise à disposition du fichier';
  window.confirm = () => false;
  q('export-cancel').click();
  checks.confirmation = !exportMock.cancelCalls;
  window.confirm = () => true;
  q('export-cancel').click();
  await new Promise(resolve => setTimeout(resolve, 70));
  checks.cancelRequest = exportMock.cancelCalls === 1 && exportMock.cancelCsrf &&
    q('state-label').textContent === 'Annulation en cours' && q('export-generate').disabled;
  await trackingState('CANCELLED');
  checks.cancelled = q('state-label').textContent === 'Annulé' && !q('export-retry').hidden &&
    q('export-cancel').hidden && !q('export-generate').disabled;
  await trackingState('READY');
  checks.completedStats = q('file-details').textContent.includes('2 400') &&
    q('file-details').textContent.includes('00:00:20');
  checks.layout = document.documentElement.scrollWidth <= innerWidth;
  return checks;
};
