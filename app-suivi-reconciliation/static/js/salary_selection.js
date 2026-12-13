/* Sélection locale ; périmètre, références et montants restent contrôlés par Django. */
(() => {
  const configElement = document.getElementById('salary-selection-config');
  if (!configElement) return;
  const config = JSON.parse(configElement.textContent);
  const form = document.getElementById('salary-selection');
  const boxes = [...form.querySelectorAll('[data-salary-entry]')];
  const header = document.getElementById('salary-page-select');
  const bar = document.getElementById('salary-selection-bar');
  const countLabel = document.getElementById('salary-selected-count');
  const generate = document.getElementById('salary-generate');
  const all = document.getElementById('salary-select-all');
  const notice = document.getElementById('salary-selection-notice');
  const dialog = document.getElementById('salary-confirmation');
  const content = document.getElementById('salary-confirmation-content');
  let state = {scope: config.scope, mode: 'explicit', ids: [], excluded: []};
  let busy = false;
  let confirming = false;
  let refreshAfterClose = false;
  let returnFocus;
  let revision = 0;
  const count = () => state.mode === 'all' ? Math.max(0, config.eligible_count - state.excluded.length) : state.ids.length;
  function inform(message) { notice.textContent = message; notice.hidden = !message; }
  function persist() {
    revision++;
    try { sessionStorage.setItem(config.storage_key, JSON.stringify(state)); }
    catch { inform('La sélection ne peut pas être conservée entre les pages dans ce navigateur.'); }
  }
  function empty() {
    state = {scope: config.scope, mode: 'explicit', ids: [], excluded: []};
    persist(); render();
  }
  try {
    const saved = JSON.parse(sessionStorage.getItem(config.storage_key));
    if (saved && saved.scope === config.scope && ['explicit','all'].includes(saved.mode)
        && Array.isArray(saved.ids) && Array.isArray(saved.excluded)) {
      state = {...state, mode: saved.mode, ids: [...new Set(saved.ids.map(String))], excluded: [...new Set(saved.excluded.map(String))]};
    } else if (saved && (saved.mode === 'all' || saved.ids?.length)) {
      inform('La sélection a été réinitialisée car la recherche, les filtres ou la vue ont changé.');
      persist();
    }
  } catch { /* Un stockage absent ou périmé ne sélectionne aucune écriture. */ }
  function render() {
    boxes.forEach(box => { box.checked = state.mode === 'all' ? !state.excluded.includes(box.value) : state.ids.includes(box.value); });
    const checked = boxes.filter(box => box.checked).length;
    if (header) {
      header.checked = boxes.length > 0 && checked === boxes.length;
      header.indeterminate = checked > 0 && checked < boxes.length;
      header.disabled = !boxes.length;
    }
    const n = count(), suffix = n === 1 ? '' : 's';
    bar.hidden = n === 0 && state.mode !== 'all';
    countLabel.textContent = `${n} écriture${suffix} sélectionnée${suffix}`;
    generate.textContent = `${config.deletion ? 'Supprimer' : 'Générer'} ces ${n} ligne${suffix}`;
    generate.disabled = !n || busy;
    all.hidden = false;
    all.textContent = `Sélectionner toutes les ${config.eligible_count} lignes`;
    const pageButton = document.getElementById('salary-select-page');
    pageButton.hidden = !config.multiple_pages;
    pageButton.textContent = `Sélectionner les ${boxes.length} lignes de cette page`;
  }
  function setChecked(value, checked) {
    if (state.mode === 'all') {
      state.excluded = checked ? state.excluded.filter(id => id !== value) : [...new Set([...state.excluded, value])];
    } else {
      state.ids = checked ? [...new Set([...state.ids, value])] : state.ids.filter(id => id !== value);
    }
  }
  boxes.forEach(box => box.addEventListener('change', () => { setChecked(box.value, box.checked); persist(); render(); }));
  header?.addEventListener('change', () => { boxes.forEach(box => setChecked(box.value, header.checked)); persist(); render(); });
  all.addEventListener('click', () => { state.mode = 'all'; state.ids = []; state.excluded = []; persist(); render(); });
  document.getElementById('salary-select-page').addEventListener('click', () => {
    state.mode = 'explicit'; state.ids = boxes.map(box => box.value); state.excluded = []; persist(); render();
  });
  document.getElementById('salary-clear').addEventListener('click', () => { empty(); inform('Sélection annulée.'); header?.focus(); });
  const csrf = form.querySelector('[name=csrfmiddlewaretoken]').value;
  async function send(url, data) {
    if (data) data.set('campaign', config.campaign ?? '');
    const response = await fetch(url, {method: data ? 'POST' : 'GET', body: data,
      credentials: 'same-origin', headers: {'X-Requested-With':'XMLHttpRequest', 'X-CSRFToken':csrf}});
    const result = await response.json().catch(() => { throw new Error('La page a expiré ou le serveur est indisponible. Actualisez la page.'); });
    if (!response.ok) throw new Error(result.error || 'Cette action est indisponible. Actualisez la page.');
    return result;
  }
  function payload(action, selection) {
    const data = new FormData();
    data.set('action', action); data.set('selection', JSON.stringify(selection));
    return data;
  }
  async function restore() {
    if (!count() && state.mode !== 'all') return;
    const before = revision;
    busy = true; render();
    try {
      const result = await send(config.url, payload('selection_count', state));
      if (before !== revision) return;
      config.eligible_count = result.eligible_count;
      state.ids = result.ids.map(String); state.excluded = result.excluded.map(String);
      if (result.discarded.length) inform(`${result.discarded.length} écriture(s) ne sont plus générables et ont été retirées de la sélection.`);
      persist();
    } catch (error) { inform(error.message); }
    finally { busy = false; render(); }
  }
  function fillDialog(html) {
    content.innerHTML = html;
    const title = content.querySelector('h2');
    title?.setAttribute('tabindex', '-1'); title?.focus();
  }
  async function openConfirmation(individualId) {
    if (busy) return;
    returnFocus = document.activeElement;
    busy = true; render();
    fillDialog('<h2 id="salary-confirmation-title">Préparation de la confirmation…</h2><p role="status">Vérification des écritures sélectionnées.</p><button type="button" class="button ghost" data-salary-close>Annuler</button>');
    dialog.showModal();
    try {
      const selection = individualId ? {mode:'individual', ids:[individualId], excluded:[]} : state;
      const data = payload('preview', selection);
      data.set('expected_count', individualId ? '1' : String(count()));
      const result = await send(config.url, data);
      if (!individualId) {
        config.eligible_count = result.eligible_count;
        state.ids = result.ids.map(String); state.excluded = result.excluded.map(String);
        persist();
      }
      if (dialog.open) fillDialog(result.html);
    } catch (error) {
      dialog.close(); inform(error.message);
    } finally { busy = false; render(); }
  }
  generate.addEventListener('click', () => openConfirmation());
  document.querySelectorAll('[data-salary-examine]').forEach(button => button.addEventListener('click', () => openConfirmation(button.dataset.salaryExamine)));
  dialog.addEventListener('close', () => {
    if (refreshAfterClose) window.location.reload();
    else returnFocus?.focus();
  });
  dialog.addEventListener('cancel', event => { if (confirming) event.preventDefault(); });
  dialog.addEventListener('click', async event => {
    if (event.target.closest('[data-salary-close]') && !confirming) dialog.close();
    const pageLink = event.target.closest('[data-salary-preview-page]');
    if (!pageLink) return;
    event.preventDefault();
    if (busy) return;
    busy = true;
    try { const result = await send(pageLink.href); if (dialog.open) fillDialog(result.html); }
    catch (error) { const field = content.querySelector('[role=alert]'); field.textContent = error.message; field.hidden = false; }
    finally { busy = false; }
  });
  dialog.addEventListener('submit', async event => {
    const confirmation = event.target.closest('[data-salary-confirm]');
    if (!confirmation) return;
    event.preventDefault();
    if (busy) return;
    busy = true; confirming = true;
    const data = new FormData(confirmation);
    if (event.submitter?.name) data.set(event.submitter.name, event.submitter.value);
    confirmation.querySelectorAll('button').forEach(button => { button.disabled = true; });
    try {
      // Le champ métier nommé « action » masque form.action dans le DOM.
      const result = await send(confirmation.getAttribute('action'), data);
      if (result.html) { fillDialog(result.html); return; }
      empty(); window.location.assign(result.redirect);
    } catch (error) {
      const field = content.querySelector('[role=alert]'); field.textContent = error.message; field.hidden = false; field.focus();
      refreshAfterClose = true;
      confirmation.querySelectorAll('button').forEach(button => { button.disabled = false; });
    } finally { busy = false; confirming = false; render(); }
  });
  render(); restore();
})();
