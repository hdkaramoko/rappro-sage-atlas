/** Parts en milliardièmes EUR ; le serveur revalide les montants sous verrou. */
(() => {
  const units = value => {
    const raw = String(value ?? '').replace(/[\s\u202f\u00a0]/g, '').replace(',', '.');
    if (!/^-?\d+(\.\d{1,9})?$/.test(raw)) return null;
    const [whole, fraction = ''] = raw.replace('-', '').split('.');
    return (BigInt(whole) * 1000000000n + BigInt(fraction.padEnd(9, '0'))) * (raw.startsWith('-') ? -1n : 1n);
  };
  const format = value => {
    const negative = value < 0n;
    const positive = negative ? -value : value;
    // Afficher les sous-centimes s'ils existent, sans les réserver par arrondi.
    const fraction = String(positive % 1000000000n).padStart(9, '0').replace(/0+$/, '').padEnd(2, '0');
    return `${negative ? '-' : ''}${positive / 1000000000n},${fraction} €`;
  };
  const inputFormat = value => {
    const negative = value < 0n;
    const positive = negative ? -value : value;
    let cents = positive / 10000000n;
    const remainder = positive % 10000000n;
    if (remainder > 5000000n || (remainder === 5000000n && cents % 2n)) cents += 1n;
    const whole = String(cents / 100n).replace(/\B(?=(\d{3})+(?!\d))/g, '\u202f');
    return `${negative && cents ? '-' : ''}${whole},${String(cents % 100n).padStart(2, '0')}`;
  };
  function initialize() {
    const error = document.querySelector('[data-correction-error]:not([data-error-presented])');
    if (error) {
      error.dataset.errorPresented = '1';
      requestAnimationFrame(() => {
        error.focus({preventScroll: true});
        error.scrollIntoView({block: 'center', behavior: 'instant'});
      });
    }
    for (const form of document.querySelectorAll('[data-partial-selection]:not([data-partial-ready])')) {
    form.dataset.partialReady = '1';
    const atlas = units(form.dataset.atlasAmount);
    const output = form.querySelector('[data-partial-total]');
    function update() {
      let total = 0n, valid = true;
      for (const row of form.querySelectorAll('[data-partial-row]')) {
        const box = row.querySelector('[name=entries]');
        const input = row.querySelector('[data-partial-amount]');
        const exact = row.querySelector('[data-partial-exact]');
        input.disabled = !box.checked || box.disabled;
        input.closest('td').classList.toggle('allocation-selected', !input.disabled);
        exact.disabled = input.disabled;
        if (!box.checked) { input.value = ''; exact.value = ''; }
        if (input.disabled) { input.setCustomValidity(''); continue; }
        const amount = units(exact.value), available = units(input.dataset.available);
        const invalid = amount === null || available === null || amount === 0n ||
          amount * available <= 0n || (amount < 0n ? -amount : amount) > (available < 0n ? -available : available);
        input.setCustomValidity(invalid ? 'Vérifiez le montant et le solde disponible.' : '');
        valid &&= !invalid;
        if (amount !== null) total += amount;
      }
      output.textContent = valid ? `Cumul affecté : ${format(total)} · reste à couvrir : ${atlas === null ? 'inconnu' : format(atlas - total)}` : 'Vérifiez les montants affectés.';
    }
    form.addEventListener('change', event => {
      if (event.target.matches('[name=entries]') && event.target.checked) {
        const row = event.target.closest('[data-partial-row]');
        const input = row.querySelector('[data-partial-amount]');
        const exact = row.querySelector('[data-partial-exact]');
        const proposed = units(input.dataset.proposedAmount);
        exact.value = proposed === null ? '' : input.dataset.proposedAmount;
        input.value = proposed === null ? '' : inputFormat(proposed);
      }
      update();
    });
    form.addEventListener('input', event => {
      if (event.target.matches('[data-partial-amount]')) {
        // Une frappe explicite remplace la valeur métier. Le simple formatage,
        // la sélection et le flou ne touchent jamais les décimales conservées.
        event.target.closest('[data-partial-row]').querySelector('[data-partial-exact]').value = event.target.value;
      }
      update();
    });
    form.addEventListener('focusout', event => {
      if (!event.target.matches('[data-partial-amount]')) return;
      const value = units(event.target.closest('[data-partial-row]').querySelector('[data-partial-exact]').value);
      if (value !== null) event.target.value = inputFormat(value);
    });
    update();
    }
    for (const form of document.querySelectorAll('[data-manual-confirm]:not([data-confirm-ready])')) {
      form.dataset.confirmReady = '1';
      const choice = form.querySelector('[data-manual-adjust]');
      const comment = form.querySelector('[name=comment]');
      const summary = form.closest('[data-reconciliation-summary]');
      const gap = summary.querySelector('[data-manual-gap]');
      function updateChoice() {
        form.querySelector('[data-manual-confirm-label]').textContent = choice?.checked ?
          'Confirmer le rapprochement et la correction' : 'Confirmer le rapprochement manuel';
        if (comment) comment.required = Boolean(choice?.checked);
        const initialGap = units(gap?.dataset.initialGap);
        if (gap && initialGap !== null) gap.textContent = format(choice?.checked ? 0n : -initialGap);
      }
      const selection = summary.closest('[data-business-panel]')?.querySelector('[data-partial-selection]');
      let stale = false;
      function preserveComment() {
        if (comment && selection && stale) {
          let saved = selection.querySelector('[name=comment]');
          if (!saved) { saved = document.createElement('input'); saved.type = 'hidden'; saved.name = 'comment'; selection.append(saved); }
          saved.value = comment.value;
        }
      }
      function invalidate() {
        stale = true;
        if (choice) choice.checked = false;
        updateChoice();
        form.querySelector('[data-manual-confirm-label]').disabled = true;
        form.querySelector('[value=preview]').disabled = true;
        if (gap) gap.textContent = 'Sélection modifiée : cliquez sur « Voir le récapitulatif » pour confirmer à nouveau.';
        preserveComment();
      }
      comment?.addEventListener('input', preserveComment);
      selection?.addEventListener('input', invalidate);
      selection?.addEventListener('change', invalidate);
      choice?.addEventListener('change', updateChoice);
      updateChoice();
    }
    for (const summary of document.querySelectorAll('[data-reconciliation-summary]:not([data-summary-revealed])')) {
      summary.dataset.summaryRevealed = '1';
      for (let parent = summary.parentElement; parent; parent = parent.parentElement) {
        if (parent.matches('details')) parent.open = true;
      }
      requestAnimationFrame(() => {
        const title = summary.querySelector('h2,h3');
        if (!title) return;
        title.focus({preventScroll: true});
        title.scrollIntoView({block: 'start', behavior: 'instant'});
      });
    }
  }
  document.addEventListener('DOMContentLoaded', () => {
    initialize();
    new MutationObserver(initialize).observe(document.body, {childList: true, subtree: true});
  });
  // Run after native anchor/scroll restoration, only on the successful GET.
  // Preview and rejected POST responses keep their summary focus and scroll.
  const completed = document.querySelector('[data-validation-complete], [data-correction-complete]');
  if (completed) {
    const restoration = history.scrollRestoration;
    history.scrollRestoration = 'manual';
    window.addEventListener('pageshow', () => {
      requestAnimationFrame(() => {
        completed.focus({preventScroll: true});
        if (completed.hasAttribute('data-correction-complete')) window.scrollTo({top: 0, behavior: 'instant'});
        else completed.scrollIntoView({block: 'start', behavior: 'instant'});
        history.scrollRestoration = restoration;
      });
    }, {once: true});
  }
})();
