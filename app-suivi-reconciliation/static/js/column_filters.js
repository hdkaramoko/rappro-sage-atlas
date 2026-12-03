document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('[data-column-operator]').forEach(select => {
    const update = () => {
      const end = select.form.querySelector('[data-column-end]');
      end.hidden = select.value !== 'between';
      end.querySelector('input').disabled = end.hidden;
      end.querySelector('input').required = !end.hidden;
    };
    select.addEventListener('change', update);
    update();
  });
  document.querySelectorAll('.column-filter-panel').forEach(panel => {
    panel.addEventListener('toggle', event => {
      if (event.newState !== 'open') return;
      const trigger = document.querySelector(`[popovertarget="${panel.id}"]`);
      const rect = trigger.getBoundingClientRect();
      panel.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - panel.offsetWidth - 8))}px`;
      panel.style.top = `${Math.max(8, Math.min(rect.bottom + 5, innerHeight - panel.offsetHeight - 8))}px`;
    });
  });
});
