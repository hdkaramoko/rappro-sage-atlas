/* Parcours progressif ; les décisions restent contrôlées par le serveur. */
(() => {
  const root = document.querySelector('[data-reexamination]');
  const form = root?.querySelector('[data-reex-form]');
  if (!form) return;
  const correction = form.elements.correction_action;
  const review = form.elements.review_action;
  const amount = form.elements.amount;
  const selected = new Map();
  const saved = root.querySelector('[data-reex-saved]');
  const results = root.querySelector('[data-reex-results]');
  const currency = new Intl.NumberFormat('fr-FR', {style: 'currency', currency: 'EUR'});
  const number = value => Number(String(value).replace(/[\s\u00a0\u202f]/g, '').replace(',', '.'));
  for (const input of saved.querySelectorAll('[name="entries"]')) {
    selected.set(input.value, {amount: saved.querySelector(`[name="allocation_${input.value}"]`).value, document: input.dataset.document});
  }
  const labels = {PREVIOUS: 'Confirmer la reprise', MODIFY: 'Confirmer la modification', NONE: 'Terminer le réexamen'};
  // La reprise se choisit par sa carte, pas dans un deuxième menu concurrent.
  for (const option of review.options) {
    if (option.value === 'PREVIOUS') { option.hidden = true; option.disabled = true; }
  }
  if (review.value === 'PREVIOUS') review.value = 'NONE';
  function remember() {
    for (const input of results.querySelectorAll('input[name="entries"]')) {
      const allocation = results.querySelector(`[data-reex-allocation="${input.value}"]`);
      allocation.disabled = !input.checked;
      if (input.checked) selected.set(input.value, {amount: allocation.value, document: input.dataset.document});
      else selected.delete(input.value);
    }
  }
  function summary() {
    saved.replaceChildren();
    const visible = new Set([...results.querySelectorAll('input[name="entries"]')].map(e => e.value));
    for (const [id, entry] of selected) {
      if (visible.has(id)) continue;
      const label = document.createElement('label');
      label.className = 'field';
      const input = document.createElement('input');
      input.type = 'checkbox'; input.name = 'entries'; input.value = id; input.checked = true;
      input.addEventListener('change', () => { selected.delete(id); summary(); });
      const allocation = document.createElement('input');
      allocation.name = `allocation_${id}`; allocation.value = entry.amount; allocation.inputMode = 'decimal';
      allocation.setAttribute('aria-label', `Montant à rapprocher sur ${entry.document}`);
      allocation.addEventListener('change', () => { entry.amount = allocation.value; summary(); });
      label.append(input, document.createTextNode(` ${entry.document} (conservée hors de cette page)`), allocation);
      saved.append(label);
    }
    const total = [...selected.values()].reduce((sum, e) => sum + number(e.amount), 0);
    const retained = number(correction.value === 'SET' ? amount.value : correction.value === 'KEEP' ? form.dataset.reexPrevious : form.dataset.reexSource);
    root.querySelector('[data-reex-total]').textContent = Number.isFinite(total) && Number.isFinite(retained)
      ? `${selected.size} écriture(s) sélectionnée(s) · Atlas retenu : ${currency.format(retained)} · Montant Sage : ${currency.format(total)} · Écart : ${currency.format(retained - total)}. La disponibilité sera revérifiée à la confirmation.`
      : 'Vérifiez les montants saisis avant de confirmer.';
  }
  function update() {
    const treatment = form.querySelector('[name="treatment"]:checked')?.value || 'MODIFY';
    root.querySelectorAll('[data-reex-panel]').forEach(panel => { panel.hidden = panel.dataset.reexPanel !== treatment; });
    root.querySelector('[data-reex-amount]').hidden = correction.value !== 'SET';
    amount.required = treatment === 'MODIFY' && correction.value === 'SET';
    root.querySelector('[data-reex-selection]').hidden = review.value !== 'SELECT';
    root.querySelector('[data-reex-submit]').textContent = labels[treatment];
  }
  form.addEventListener('change', event => {
    if (event.target.closest('[data-reex-results]')) remember();
    summary();
    update();
  });
  let controller;
  async function search(url) {
    controller?.abort();
    controller = new AbortController();
    remember();
    const status = root.querySelector('[data-reex-search-status]');
    status.textContent = 'Recherche en cours…';
    results.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(url, {signal: controller.signal});
      if (!response.ok) throw new Error('search');
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      const next = doc.querySelector('[data-reex-results]');
      if (!next) throw new Error('search');
      results.replaceChildren(...next.childNodes);
      for (const input of results.querySelectorAll('input[name="entries"]')) {
        input.checked = selected.has(input.value);
        const allocation = results.querySelector(`[data-reex-allocation="${input.value}"]`);
        if (input.checked) allocation.value = selected.get(input.value).amount;
        allocation.disabled = !input.checked;
      }
      summary();
      status.textContent = 'Résultats actualisés. Vos saisies et votre sélection sont conservées.';
    } catch (error) {
      if (error.name !== 'AbortError') status.textContent = 'La recherche n’a pas abouti. Réessayez ; vos saisies sont conservées.';
    } finally { results.removeAttribute('aria-busy'); }
  }
  root.querySelector('#reex-search').addEventListener('submit', event => {
    event.preventDefault();
    const url = new URL(event.target.action);
    url.search = new URLSearchParams(new FormData(event.target)).toString();
    search(url);
  });
  results.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (link) { event.preventDefault(); search(link.href); }
  });
  remember(); summary(); update();
})();
