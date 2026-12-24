(() => {
  const root = document.querySelector('[data-financial-control]');
  if (!root) return;
  const endpoint = root.dataset.url;
  const dialog = root.querySelector('dialog');
  const dialogTitle = dialog.querySelector('#financial-dialog-title');
  const status = root.querySelector('[data-financial-status]');
  const selections = new Map();
  let search = new URLSearchParams();
  let sageSelection = [], comment = '';
  let busy = false;
  const euro = value => Number.isFinite(value) ? new Intl.NumberFormat('fr-FR', {style: 'currency', currency: 'EUR'}).format(value) : 'Indéterminé';
  const number = value => String(value).trim() ? Number(String(value).replace(/[\s\u202f\u00a0]/g, '').replace(',', '.')) : NaN;
  function matchingSummary(dirty = true) {
    const editor = dialog.querySelector('[data-matching-editor]');
    if (!editor) return;
    const used = new Map();
    editor.querySelectorAll('[data-matching-plan]').forEach(plan => {
      let total = 0;
      plan.querySelectorAll('[data-matching-part]').forEach(part => {
        const id = part.querySelector('select').value;
        const amount = number(part.querySelector('input').value);
        total += amount;
        used.set(id, (used.get(id) || 0) + amount);
      });
      plan.querySelector('[data-matching-unallocated]').textContent = `Reste Atlas à affecter : ${euro(number(plan.dataset.retained) - total)}`;
    });
    editor.querySelectorAll('[data-matching-entry]').forEach(entry => {
      const available = number(entry.dataset.available);
      entry.querySelector('[data-matching-remaining]').textContent = euro(available - (used.get(entry.dataset.matchingEntry) || 0));
    });
    if (dirty) {
      const form = editor.closest('form');
      form.querySelector('[name="action"]').value = 'match_revise';
      form.querySelector('[data-matching-submit]').textContent = 'Vérifier les affectations';
      editor.querySelector('[data-matching-message]').textContent = 'Affectations modifiées : vérifiez le plan avant de confirmer.';
    }
  }
  async function response(url, options) {
    const res = await fetch(url, options);
    const type = res.headers.get('content-type') || '';
    const value = type.includes('application/json') ? await res.json() : await res.text();
    if (!res.ok) throw new Error(value.error || 'Action indisponible. Actualisez la page.');
    if (res.redirected) throw new Error('Votre session a expiré. Actualisez la page.');
    return value;
  }
  function remember() {
    const form = root.querySelector('[data-sent-content] [data-financial-form]');
    if (form) {
      sageSelection = [...form.querySelectorAll('[name="sage"]:checked')].map(input => input.value);
      comment = form.querySelector('[name="comment"]').value;
    }
    root.querySelectorAll('input[name="atlas"]').forEach(input => {
      const amount = root.querySelector(`[name="amount_${input.value}"]`);
      if (input.checked) selections.set(input.value, amount.dataset.edited ? amount.value : amount.dataset.originalExact);
      else selections.delete(input.value);
    });
  }
  function summary() {
    remember();
    root.querySelectorAll('[data-atlas-selection-count]').forEach(node => {
      node.textContent = `${selections.size} dépense${selections.size > 1 ? 's' : ''} sélectionnée${selections.size > 1 ? 's' : ''}`;
    });
    root.querySelectorAll('[data-selection-summary]').forEach(node => {
      const form = node.closest('form');
      const total = form.querySelector('[name="action"]').value === 'match_preview'
        ? [...selections.values()].reduce((sum, value) => sum + number(value), 0)
        : [...form.querySelectorAll('[data-generation-amount]:checked')].reduce((sum, input) => sum + number(input.dataset.generationAmount), 0);
      const gap = number(root.dataset.gap) + total;
      if (node.querySelector('[data-selection-total]')) {
        node.querySelector('[data-selection-total]').textContent = euro(total);
        node.querySelector('[data-selection-gap]').textContent = euro(gap);
        const sageTotal = node.querySelector('[data-selection-sage]');
        if (sageTotal) sageTotal.textContent = euro([...form.querySelectorAll('[data-sage-available]:checked')]
          .reduce((sum, input) => sum + number(input.dataset.sageAvailable), 0));
        const indicator = node.querySelector('[data-gap-indicator]');
        if (indicator) {
          // État visuel du montant affiché à deux décimales, sans décision métier.
          const balanced = Number.isFinite(gap) && Number(gap.toFixed(2)) === 0;
          indicator.dataset.gapState = !Number.isFinite(gap) ? 'unknown' : balanced ? 'balanced' : 'residual';
          node.querySelector('[data-gap-label]').textContent = !Number.isFinite(gap) ? 'À vérifier' : balanced ? 'Écart nul' : 'Écart résiduel';
        }
      } else node.textContent = `Total retenu : ${euro(total)} · Écart prévisionnel : ${euro(gap)}`;
    });
  }
  async function loadSent() {
    remember();
    const target = root.querySelector('[data-sent-content]');
    target.setAttribute('aria-busy', 'true');
    try {
      target.innerHTML = await response(endpoint + '?' + search.toString());
      target.querySelectorAll('[name="atlas"]').forEach(input => {
        if (selections.has(input.value)) {
          input.checked = true;
          const amount = target.querySelector(`[name="amount_${input.value}"]`);
          amount.value = euro(number(selections.get(input.value))).replace(/\s*€$/, '');
          amount.dataset.originalExact = selections.get(input.value);
        }
      });
      target.querySelectorAll('[name="sage"]').forEach(input => { input.checked = sageSelection.includes(input.value); });
      target.querySelector('[name="comment"]').value = comment;
      summary();
    } finally { target.removeAttribute('aria-busy'); }
  }
  function error(exc) {
    status.textContent = exc.message; status.setAttribute('role', 'alert');
    if (dialog.open) {
      let alert = dialog.querySelector('[data-dialog-error]');
      if (!alert) { alert = document.createElement('p'); alert.dataset.dialogError = ''; alert.setAttribute('role', 'alert'); dialog.prepend(alert); }
      alert.textContent = exc.message;
    }
  }
  root.querySelector('details').addEventListener('toggle', async event => {
    if (event.target.open && !event.target.dataset.loaded) {
      try { await loadSent(); event.target.dataset.loaded = 'yes'; } catch (exc) { error(exc); }
    }
  });
  root.addEventListener('input', event => {
    if (event.target.closest('[data-matching-editor]')) matchingSummary();
    if (event.target.name?.startsWith('amount_')) event.target.dataset.edited = 'yes';
    summary();
  });
  root.addEventListener('change', event => {
    if (event.target.closest('[data-matching-editor]')) matchingSummary();
    if (event.target.matches('[data-select-all]')) {
      event.target.closest('form').querySelectorAll('[data-generation-amount]').forEach(input => { input.checked = event.target.checked; });
    }
    summary();
  });
  document.addEventListener('click', async event => {
    if (!root.contains(event.target) && !event.target.closest('[data-financial-generation-actions]')) return;
    const add = event.target.closest('[data-add-matching]');
    const remove = event.target.closest('[data-remove-matching]');
    if (add) {
      const plan = add.closest('[data-matching-plan]');
      const part = dialog.querySelector('[data-matching-template]').content.cloneNode(true);
      part.querySelector('select').name = `row_${plan.dataset.matchingPlan}_sage`;
      part.querySelector('input').name = `row_${plan.dataset.matchingPlan}_amount`;
      plan.querySelector('[data-matching-parts]').append(part);
      matchingSummary(); return;
    }
    if (remove) { remove.closest('[data-matching-part]').remove(); matchingSummary(); return; }
    const close = event.target.closest('[data-close-financial]');
    if (close) { dialog.close(); return; }
    const generate = event.target.closest('[data-open-generation]');
    const paginate = event.target.closest('[data-sent-page]');
    const pageLink = event.target.closest('[data-sent-pagination] a');
    if (pageLink) event.preventDefault();
    try {
      if (generate) {
        dialogTitle.textContent = 'Générer des écritures Atlas';
        dialog.querySelector('[data-dialog-error]')?.remove();
        dialog.querySelector('[data-dialog-content]').innerHTML = '<p>Chargement…</p>';
        dialog.showModal();
        dialog.querySelector('[data-dialog-content]').innerHTML = await response(endpoint + '?mode=generation');
        summary();
      }
      if (paginate) { search.set('sent_page', paginate.dataset.sentPage); await loadSent(); }
      if (pageLink) { search = new URL(pageLink.href).searchParams; await loadSent(); }
    } catch (exc) { error(exc); }
  });
  root.addEventListener('submit', async event => {
    const form = event.target;
    if (!form.matches('[data-financial-form], [data-financial-search], [data-generation-search]')) return;
    event.preventDefault();
    if (busy) return;
    busy = true;
    status.textContent = 'Traitement en cours…';
    const buttons = [...root.querySelectorAll('button[type="submit"]')];
    buttons.forEach(button => { button.disabled = true; });
    try {
      dialog.querySelector('[data-dialog-error]')?.remove();
      if (form.matches('[data-generation-search]')) {
        const query = new URLSearchParams(new FormData(form)); query.set('mode', 'generation');
        dialog.querySelector('[data-dialog-content]').innerHTML = await response(endpoint + '?' + query.toString());
        summary(); status.textContent = ''; return;
      }
      if (form.matches('[data-financial-search]')) {
        search = new URLSearchParams(new FormData(form)); await loadSent(); status.textContent = ''; return;
      }
      remember();
      const data = new FormData(form);
      if (data.get('action') === 'match_preview') {
        data.delete('atlas');
        selections.forEach((value, id) => { data.append('atlas', id); data.set('amount_' + id, value); });
      }
      const value = await response(endpoint, {method: 'POST', body: data});
      if (typeof value === 'string') {
        dialog.querySelector('[data-dialog-content]').innerHTML = value;
        matchingSummary(false);
        dialogTitle.textContent = dialog.querySelector('[data-financial-title]')?.dataset.financialTitle || 'Générer des écritures Atlas';
        if (!dialog.open) dialog.showModal();
        status.textContent = '';
      } else {
        dialog.close();
        status.textContent = [value.success, ...(value.warnings || [])].join(' ');
        const fresh = new DOMParser().parseFromString(await response(location.href), 'text/html');
        const sent = root.querySelector('details');
        const wasOpen = sent.open;
        const scroll = window.scrollY;
        // Réactualiser les preuves/résultats en conservant le panneau et la navigation.
        const sections = [...document.querySelectorAll('.control-detail-stack > section')];
        fresh.querySelectorAll('.control-detail-stack > section').forEach((section, index) => {
          const current = sections[index];
          if (!current) return;
          const tbody = current.querySelector('tbody');
          if (tbody && section.querySelector('tbody')) {
            tbody.replaceWith(section.querySelector('tbody'));
            const oldFooter = current.querySelector('.table-footer');
            const newFooter = section.querySelector('.table-footer');
            if (oldFooter) oldFooter.remove();
            if (newFooter) current.append(newFooter);
          } else current.replaceWith(section);
        });
        const freshRoot = fresh.querySelector('[data-financial-control]');
        root.dataset.gap = freshRoot.dataset.gap;
        const actions = document.querySelector('[data-financial-generation-actions]');
        const freshActions = fresh.querySelector('[data-financial-generation-actions]');
        if (actions && freshActions) actions.innerHTML = freshActions.innerHTML;
        root.querySelector('[data-generated-lines]').innerHTML = freshRoot.querySelector('[data-generated-lines]').innerHTML;
        selections.clear();
        sageSelection = []; comment = '';
        root.querySelectorAll('[name="atlas"]').forEach(input => { input.checked = false; });
        root.querySelectorAll('[data-sent-content] [name="sage"]').forEach(input => { input.checked = false; });
        const commentInput = root.querySelector('[data-sent-content] [name="comment"]');
        if (commentInput) commentInput.value = '';
        if (wasOpen) await loadSent();
        window.scrollTo(0, scroll);
      }
    } catch (exc) { error(exc); }
    finally { busy = false; buttons.forEach(button => { button.disabled = false; }); }
  });
})();
