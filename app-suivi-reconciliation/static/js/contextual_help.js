(() => {
  const shell = document.querySelector('[data-help-shell]');
  if (!shell) return;
  const toggle = shell.querySelector('[data-help-toggle]');
  const panel = shell.querySelector('.help-panel');
  const body = shell.querySelector('[data-help-body]');
  let source, tip, popover;
  function closeTip(focus = false) {
    if (!tip) return;
    tip.setAttribute('aria-expanded', 'false');
    tip.removeAttribute('aria-controls');
    if (focus && tip.isConnected) tip.focus();
    popover?.remove(); tip = popover = null;
  }
  function closePanel(focus = false) {
    panel.hidden = true; toggle.setAttribute('aria-expanded', 'false');
    if (focus) toggle.focus();
  }
  function sync() {
    const next = document.querySelector('[data-help-source]');
    if (next !== source) {
      source = next; closeTip(); closePanel();
      shell.hidden = !source;
      body.replaceChildren(...(source ? [source.content.cloneNode(true)] : []));
    }
    if (tip && (!tip.isConnected || tip.closest('[hidden]'))) closeTip();
    const correction = document.querySelector('[data-workflow-panel="correct"]');
    body.querySelectorAll('[data-help-flow]').forEach(section => {
      section.hidden = section.dataset.helpFlow === 'correct' ? !correction || correction.hidden : !!correction && !correction.hidden;
    });
  }
  toggle.addEventListener('click', () => {
    closeTip(); panel.hidden = !panel.hidden;
    toggle.setAttribute('aria-expanded', String(!panel.hidden));
  });
  shell.querySelector('[data-help-close]').addEventListener('click', () => closePanel(true));
  document.addEventListener('click', event => {
    const trigger = event.target.closest('[data-help-tip]');
    if (!trigger) { if (!event.target.closest('.help-popover')) closeTip(); return; }
    event.preventDefault();
    if (trigger === tip) { closeTip(true); return; }
    closeTip(); tip = trigger;
    popover = document.createElement('aside'); popover.className = 'help-popover';
    popover.id = 'context-help-tip'; popover.setAttribute('aria-label', tip.getAttribute('aria-label'));
    const close = document.createElement('button'); close.type = 'button';
    close.textContent = '×'; close.setAttribute('aria-label', shell.querySelector('[data-help-close]').getAttribute('aria-label'));
    close.addEventListener('click', () => closeTip(true));
    const text = document.createElement('p'); text.textContent = tip.dataset.helpTip;
    popover.append(close, text); document.body.append(popover);
    tip.setAttribute('aria-expanded', 'true'); tip.setAttribute('aria-controls', popover.id);
    const rect = tip.getBoundingClientRect();
    popover.style.left = `${Math.max(12, Math.min(rect.left, innerWidth - popover.offsetWidth - 12))}px`;
    popover.style.top = `${Math.max(12, Math.min(rect.bottom + 8, innerHeight - popover.offsetHeight - 12))}px`;
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    if (tip) { event.preventDefault(); event.stopImmediatePropagation(); closeTip(true); }
    else if (!panel.hidden) { event.preventDefault(); event.stopImmediatePropagation(); closePanel(true); }
  }, true);
  window.addEventListener('resize', () => closeTip());
  document.addEventListener('scroll', event => { if (!event.target.closest?.('.help-popover')) closeTip(); }, true);
  document.addEventListener('click', event => {
    if (event.target.closest('[data-workflow-mode], [data-decision-tab], [data-business-mode]')) closeTip();
  });
  new MutationObserver(sync).observe(document.querySelector('main'), {childList:true, subtree:true, attributes:true, attributeFilter:['hidden']});
  sync();
})();
