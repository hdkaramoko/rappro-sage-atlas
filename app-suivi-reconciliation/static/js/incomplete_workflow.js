/** Progressive, page-local workflow. Drafts never write; the server owns all checks. */
document.addEventListener('DOMContentLoaded', () => {
  if (!document.querySelector('[data-incomplete-workspace]')) return;
  const initial = document.getElementById('workflow-initial-selection');
  const selected = new Set(initial ? JSON.parse(initial.textContent).map(String) : []);
  let busy = false;
  const root = () => document.querySelector('[data-incomplete-workspace]');
  const field = (form, name) => form?.elements.namedItem(name);

  function syncSelection() {
    const workspace = root();
    if (!workspace) return;
    const boxes = Array.from(workspace.querySelectorAll('[data-workflow-selection] input[type=checkbox][name=entries]'));
    boxes.forEach(box => { box.checked = selected.has(box.value); });
    const offpage = workspace.querySelector('[data-workflow-offpage]');
    offpage.replaceChildren();
    for (const id of selected) {
      if (boxes.some(box => box.value === id && !box.disabled)) continue;
      const input = document.createElement('input');
      input.type = 'hidden'; input.name = 'entries'; input.value = id; offpage.append(input);
    }
    workspace.querySelector('[data-workflow-selection-count]').textContent = `${selected.size} écriture(s) sélectionnée(s)`;
  }
  function switchStep(summary) {
    root().querySelector('[data-workflow-search]').hidden = summary;
    root().querySelector('[data-workflow-summary]').hidden = !summary;
  }
  function showError(text) {
    const error = root()?.querySelector('[data-workflow-error]');
    if (error) { error.textContent = text; error.hidden = false; }
  }
  function dirtyDraft() {
    const button = root().querySelector('[data-workflow-recap] [value=workflow_confirm]');
    if (button) button.disabled = true;
    const conformity = root().querySelector('[data-workflow-conformity]');
    if (conformity) {
      conformity.textContent = 'Brouillon modifié : actualisez l’aperçu avant de confirmer.';
      conformity.className = 'notice warning';
    }
  }
  async function send(form, submitter, overrideUrl) {
    if (busy) return;
    if (selected.size > 100) { showError('Sélectionnez au maximum cent écritures.'); return; }
    const method = overrideUrl ? 'GET' : form.method.toUpperCase();
    const data = form ? new FormData(form) : new FormData();
    if (submitter?.name) data.set(submitter.name, submitter.value);
    if (form?.matches('[data-workflow-selection]')) {
      const draft = root().querySelector('[data-workflow-recap]');
      for (const name of ['request_id', 'version', 'corrected_amount', 'correction_comment', 'comment']) {
        if (field(draft, name)) data.set(name, field(draft, name).value);
      }
      for (const name of ['apply_correction', 'replace_existing']) {
        if (field(draft, name)?.checked) data.set(name, 'on'); else data.delete(name);
      }
    }
    if (!form?.matches('[data-workflow-independent]')) {
      data.delete('entries'); selected.forEach(id => data.append('entries', id));
    }
    const url = new URL(overrideUrl || location.href);
    url.hash = '';
    url.searchParams.delete('outcome');
    if (method === 'GET') {
      if (!overrideUrl) { url.search = new URLSearchParams(data).toString(); url.searchParams.delete('page'); }
      url.searchParams.delete('entries'); selected.forEach(id => url.searchParams.append('entries', id));
      url.searchParams.set('workspace', '1');
    }
    const searchForm = root().querySelector('[data-workflow-search-form]');
    const criteria = new FormData(searchForm);
    busy = true;
    root().querySelector('[data-workflow-loading]').hidden = false;
    root().querySelector('[data-workflow-error]').hidden = true;
    root().setAttribute('aria-busy', 'true');
    const controls = Array.from(root().querySelectorAll('button,input,select,textarea'));
    const disabled = controls.map(control => control.disabled);
    controls.forEach(control => { control.disabled = true; });
    try {
      const response = await fetch(url, {method, credentials: 'same-origin',
        signal: AbortSignal.timeout(30000),
        headers: {'X-Incomplete-Workflow': '1', 'X-Workflow-Part': method === 'GET' ? 'results' : 'workspace'},
        ...(method === 'GET' ? {} : {body: data})});
      if (!response.ok || !response.headers.get('Content-Type')?.includes('application/json')) {
        throw new Error(response.status === 403 ? 'La session ou les droits ont changé. Vérifiez votre connexion avant de réessayer.' :
          'La réponse n’a pas pu être confirmée. Vos saisies sont conservées ; vérifiez la connexion puis réessayez.');
      }
      const payload = await response.json();
      if (payload.target === 'detail') {
        document.getElementById('inventory-detail-content').outerHTML = payload.html;
        const target = new URL(response.url);
        target.searchParams.delete('outcome'); target.hash = '';
        history.replaceState(null, '', target);
        if (payload.confirmed) selected.clear();
        else if (root()) {
          const fresh = root().querySelector('[data-workflow-search-form]');
          for (const [name, value] of criteria) if (field(fresh, name)) field(fresh, name).value = value;
        }
        if (payload.confirmed || payload.correction_completed) {
          document.getElementById('inventory-heading')?.focus({preventScroll: true});
          window.scrollTo({top: 0, behavior: 'instant'});
        }
      } else if (payload.target === 'summary') {
        root().querySelector('[data-workflow-summary]').innerHTML = payload.html;
        switchStep(true);
      } else if (payload.target === 'results') {
        root().querySelector('[data-workflow-results]').innerHTML = payload.html;
        history.replaceState(null, '', url);
      } else if (payload.target === 'correction') {
        root().querySelector('[data-workflow-panel=correct]').innerHTML = payload.html;
      } else if (payload.target === 'workspace') {
        root().outerHTML = payload.html;
      }
    } catch (error) {
      showError(error.name === 'Error' ? error.message :
        'La réponse n’a pas pu être confirmée. Vos saisies et sélections sont conservées ; vérifiez la connexion puis réessayez.');
    }
    finally {
      controls.forEach((control, index) => { if (control.isConnected) control.disabled = disabled[index]; });
      if (root()) {
        root().querySelector('[data-workflow-loading]').hidden = true;
        root().removeAttribute('aria-busy');
        syncSelection();
      }
      busy = false;
    }
  }
  document.addEventListener('submit', event => {
    if (!event.target.closest('[data-incomplete-workspace]')) return;
    event.preventDefault(); send(event.target, event.submitter);
  });
  document.addEventListener('change', event => {
    if (!event.target.closest('[data-incomplete-workspace]')) return;
    if (event.target.name === 'entries') {
      if (event.target.checked) selected.add(event.target.value); else selected.delete(event.target.value);
      syncSelection();
    }
    if (['apply_correction', 'corrected_amount', 'correction_comment'].includes(event.target.name)) dirtyDraft();
  });
  document.addEventListener('input', event => {
    if (event.target.closest('[data-workflow-recap]') && ['corrected_amount', 'correction_comment'].includes(event.target.name)) dirtyDraft();
  });
  document.addEventListener('click', event => {
    const workspace = event.target.closest('[data-incomplete-workspace]');
    if (!workspace || busy) return;
    if (event.target.closest('[data-workflow-back]')) { switchStep(false); syncSelection(); }
    if (event.target.closest('[data-workflow-clear]')) { selected.clear(); syncSelection(); }
    const mode = event.target.closest('[data-workflow-mode]');
    if (mode) {
      event.preventDefault();
      workspace.querySelectorAll('[data-workflow-panel]').forEach(panel => { panel.hidden = panel.dataset.workflowPanel !== mode.dataset.workflowMode; });
      workspace.querySelectorAll('[data-workflow-mode]').forEach(tab => tab.setAttribute('aria-pressed', String(tab === mode)));
      const url = new URL(location.href); url.searchParams.set('mode', mode.dataset.workflowMode);
      url.searchParams.set('workspace', '1'); url.hash = ''; history.replaceState(null, '', url);
    }
    const page = event.target.closest('[data-workflow-pagination] a');
    if (page) { event.preventDefault(); send(null, null, page.href); }
    const prefill = event.target.closest('[data-workflow-prefill]');
    if (prefill) {
      const form = prefill.closest('form');
      field(form, 'apply_correction').checked = true;
      field(form, 'corrected_amount').value = prefill.dataset.workflowPrefill;
      dirtyDraft();
    }
    if (event.target.closest('[data-workflow-cancel-draft]')) {
      const form = event.target.closest('form'); field(form, 'apply_correction').checked = false;
      send(form, {name: 'action', value: 'workflow_preview'});
    }
  });
  syncSelection();
});
