/* L'aperçu facilite la saisie ; le service contrôle la cible sous verrou. */
(() => {
  function initialize(root) {
    root.querySelectorAll('[data-sign-error-preview]').forEach(preview => {
      const form = preview.closest('form');
      if (!form || form.dataset.signErrorReady) return;
      form.dataset.signErrorReady = '1';
      const reason = form.querySelector('[name="reason"]');
      const amount = form.querySelector('[name="amount"]');
      const comment = form.querySelector('[name="comment"]');
      let previous = amount.value;
      function update() {
        const selected = reason.value === 'SIGN_ERROR';
        if (selected && !amount.readOnly) previous = amount.value;
        if (!selected && amount.readOnly) amount.value = previous;
        preview.hidden = !selected;
        amount.readOnly = selected;
        comment.required = selected;
        if (selected) amount.value = preview.dataset.target.replace('.', ',');
      }
      reason.addEventListener('change', update);
      update();
    });
  }
  initialize(document);
  new MutationObserver(() => initialize(document)).observe(document.body, {childList: true, subtree: true});
})();
