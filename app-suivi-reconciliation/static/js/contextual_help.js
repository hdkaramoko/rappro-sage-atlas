(() => {
  const shell = document.querySelector('[data-help-shell]');
  if (!shell) return;
  const toggle = shell.querySelector('[data-help-toggle]');
  const panel = shell.querySelector('.help-panel');
  const body = shell.querySelector('[data-help-body]');
  let source, tip, popover;
  function closeTip(focus = false) {
    if (!tip) return;
    const restoreFocus = focus || popover?.contains(document.activeElement);
    tip.setAttribute('aria-expanded', 'false');
    tip.removeAttribute('aria-controls');
    tip.removeAttribute('aria-describedby');
    if (restoreFocus && tip.isConnected && !tip.closest('[hidden]')) tip.focus({preventScroll: true});
    popover?.remove(); tip = popover = null;
  }
  function positionTip() {
    if (!tip || !popover) return;
    const viewport = window.visualViewport;
    const left = viewport?.offsetLeft || 0;
    const top = viewport?.offsetTop || 0;
    const width = viewport?.width || document.documentElement.clientWidth;
    const height = viewport?.height || innerHeight;
    const rect = tip.getBoundingClientRect();
    if (rect.bottom <= top || rect.top >= top + height || rect.right <= left || rect.left >= left + width) {
      closeTip(); return;
    }
    // Close when the anchor scrolls out of a clipping ancestor, even if it is
    // still inside the viewport. The popup itself lives outside those ancestors.
    for (let ancestor = tip.parentElement; ancestor && ancestor !== document.body; ancestor = ancestor.parentElement) {
      const style = getComputedStyle(ancestor);
      const bounds = ancestor.getBoundingClientRect();
      if ((/(auto|scroll|hidden|clip)/.test(style.overflowX) && (rect.right <= bounds.left || rect.left >= bounds.right)) ||
          (/(auto|scroll|hidden|clip)/.test(style.overflowY) && (rect.bottom <= bounds.top || rect.top >= bounds.bottom))) {
        closeTip(); return;
      }
    }
    popover.style.maxWidth = `${Math.max(0, width - 24)}px`;
    const below = top + height - rect.bottom - 20;
    const above = rect.top - top - 20;
    popover.style.maxHeight = `${Math.max(0, Math.min(height - 24, Math.max(above, below)))}px`;
    const placeBelow = below >= popover.offsetHeight || below >= above;
    const y = placeBelow ? rect.bottom + 8 : rect.top - popover.offsetHeight - 8;
    popover.dataset.placement = placeBelow ? 'below' : 'above';
    popover.style.left = `${Math.max(left + 12, Math.min(rect.left, left + width - popover.offsetWidth - 12))}px`;
    popover.style.top = `${Math.max(top + 12, Math.min(y, top + height - popover.offsetHeight - 12))}px`;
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
    // Intercept before summaries, sortable headers and filter handlers. Native
    // buttons still provide keyboard/touch activation without submitting forms.
    event.preventDefault();
    event.stopImmediatePropagation();
    if (trigger === tip) { closeTip(true); return; }
    closeTip(); tip = trigger;
    popover = document.createElement('aside'); popover.className = 'help-popover';
    popover.id = 'context-help-tip';
    popover.setAttribute('role', 'region');
    popover.setAttribute('aria-labelledby', 'context-help-tip-title');
    popover.setAttribute('aria-describedby', 'context-help-tip-text');
    const heading = document.createElement('div'); heading.className = 'help-popover-heading';
    const title = document.createElement('strong'); title.id = 'context-help-tip-title';
    title.textContent = tip.dataset.helpTitle || tip.getAttribute('aria-label');
    const close = document.createElement('button'); close.type = 'button';
    close.className = 'help-popover-close';
    close.textContent = '×'; close.setAttribute('aria-label', shell.querySelector('[data-help-close]').getAttribute('aria-label'));
    close.addEventListener('click', () => closeTip(true));
    const text = document.createElement('p'); text.id = 'context-help-tip-text'; text.textContent = tip.dataset.helpTip;
    heading.append(title, close); popover.append(heading, text); document.body.append(popover);
    if (typeof popover.showPopover === 'function') {
      popover.setAttribute('popover', 'manual'); popover.showPopover();
    }
    tip.setAttribute('aria-expanded', 'true'); tip.setAttribute('aria-controls', popover.id);
    tip.setAttribute('aria-describedby', text.id);
    positionTip();
  }, true);
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    if (tip) { event.preventDefault(); event.stopImmediatePropagation(); closeTip(true); }
    else if (!panel.hidden) { event.preventDefault(); event.stopImmediatePropagation(); closePanel(true); }
  }, true);
  window.addEventListener('resize', positionTip);
  window.visualViewport?.addEventListener('resize', positionTip);
  window.visualViewport?.addEventListener('scroll', positionTip);
  document.addEventListener('scroll', event => { if (!event.target.closest?.('.help-popover')) positionTip(); }, true);
  document.addEventListener('click', event => {
    if (event.target.closest('[data-workflow-mode], [data-decision-tab], [data-business-mode]')) closeTip();
  });
  new MutationObserver(sync).observe(document.querySelector('main'), {childList:true, subtree:true, attributes:true, attributeFilter:['hidden']});
  sync();
})();
