// Réponses synthétiques pour la recette visuelle hors connexion uniquement.
window.exportMock = {job: null, posts: 0, previews: 0, failure: null};
const actualFetch = window.fetch;
window.fetch = async (url, options = {}) => {
  if (!String(url).includes('/exports/async/')) return actualFetch(url, options);
  const mock = window.exportMock;
  const json = (body, status = 200) => new Response(JSON.stringify(body), {
    status, headers: {'Content-Type': 'application/json'}});
  if (String(url).includes('preview')) {
    mock.previews++;
    const params = new URL(String(url), 'https://local.test').searchParams;
    let projects = ['P', 'Q'];
    if (params.get('mode') === 'selection') {
      const selected = params.getAll('projects'), departments = params.getAll('departments');
      projects = projects.filter(p => (!selected.length || selected.includes(p)) &&
        (!departments.length || departments.includes(p === 'P' ? 'A' : 'B')));
    }
    return json({projects, counts: {total: projects.length * 1200}, selection: 'synthetic', partial: false});
  }
  if (options.method === 'POST') {
    mock.posts++; mock.csrf = Boolean(options.body.get('csrfmiddlewaretoken'));
    await new Promise(resolve => setTimeout(resolve, 50));
    if (mock.failure) return json({error: mock.failure}, 409);
    mock.job = {id: 'synthetic', state: 'WAITING', projects: ['P', 'Q'], size: 44259687,
      filename: 'JDD_corrige_portefeuille_20261218.xlsx', created_at: new Date().toISOString(),
      generated_at: new Date().toISOString(), expires_at: new Date(Date.now() + 3600000).toISOString(),
      status_url: '/rapprochements/exports/async/synthetic/',
      download_url: '/rapprochements/exports/async/synthetic/download/'};
    return json(mock.job, 202);
  }
  return json(String(url).includes('current') ? {export: mock.job} : mock.job);
};
window.checkExportInterface = async () => {
  const q = key => document.querySelector(`[data-${key}]`);
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  const checks = {};
  await wait(450);
  checks.initialPreview = q('row-count').textContent === '2 400';
  const first = exportMock.previews;
  const custom = document.querySelector('[name=mode][value=selection]');
  custom.click();
  const picker = q('export-picker'); picker.open = true;
  const search = picker.querySelector('[data-picker-search]');
  search.value = 'A'; search.dispatchEvent(new Event('input'));
  picker.querySelector('[data-picker-select]').click();
  checks.search = picker.querySelector('input[value=A]').checked && !picker.querySelector('input[value=B]').checked;
  await wait(400);
  checks.debounce = exportMock.previews === first + 1;
  checks.summary = q('project-count').textContent === '1';
  q('export-form').querySelector('[type=reset]').click(); await wait(400);
  checks.reset = document.querySelector('[name=mode][value=portfolio]').checked && q('project-count').textContent === '2';
  q('export-form').dispatchEvent(new Event('submit', {cancelable: true}));
  q('export-form').dispatchEvent(new Event('submit', {cancelable: true}));
  await wait(100);
  checks.noDouble = exportMock.posts === 1 && exportMock.csrf;
  checks.waiting = q('state-label').textContent === 'En attente';
  exportMock.job.state = 'RUNNING'; q('status-refresh').click(); await wait(50);
  checks.running = q('state-label').textContent === 'En cours' && q('export-generate').disabled;
  exportMock.job.state = 'FAILED'; exportMock.job.error = 'Échec synthétique';
  q('status-refresh').click(); await wait(50);
  checks.failure = q('state-message').textContent === 'Échec synthétique' && !q('export-retry').hidden;
  exportMock.job.state = 'READY'; q('status-refresh').click(); await wait(50);
  checks.ready = !q('export-download').hidden && q('file-details').textContent.includes('44,26');
  checks.nativeDownload = q('export-download').getAttribute('href').endsWith('/download/');
  exportMock.job.expires_at = new Date(Date.now() - 1000).toISOString();
  q('status-refresh').click(); await wait(50);
  checks.expired = q('export-download').hidden && q('state-label').textContent === 'Fichier expiré';
  exportMock.job = null; q('status-refresh').click(); await wait(50);
  exportMock.failure = 'Stockage des exports plein ; attendre la purge.';
  q('export-form').dispatchEvent(new Event('submit', {cancelable: true})); await wait(450);
  checks.capacity = q('create-message').textContent.includes('Stockage des exports plein');
  exportMock.failure = null;
  q('export-form').dispatchEvent(new Event('submit', {cancelable: true})); await wait(100);
  exportMock.job.state = 'READY'; q('status-refresh').click(); await wait(50);
  checks.layout = document.documentElement.scrollWidth <= innerWidth;
  return checks;
};
