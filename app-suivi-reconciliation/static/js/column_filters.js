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
    panel.querySelector('form').addEventListener('submit', event => {
      const main = document.querySelector('form.filter-bar input[name=department]')?.form;
      if (!main) return;
      // Include edits still awaiting Apply in the shared organization form.
      event.preventDefault();
      const query = new URLSearchParams(new FormData(event.target));
      const current = new FormData(main);
      for (const control of main.elements) if (control.name) query.delete(control.name);
      for (const [name, value] of current) query.append(name, value);
      const prefix = panel.querySelector('[data-column-operator]').name.slice(0, -3);
      const own = new FormData(event.target);
      for (const suffix of ['op', 'value', 'end']) {
        const name = prefix + '_' + suffix;
        query.delete(name);
        for (const value of own.getAll(name)) query.append(name, value);
      }
      query.delete('page'); query.delete('sage_page');
      const url = new URL(location.href); url.search = query.toString(); url.hash = '';
      location.assign(url);
    });
    panel.addEventListener('toggle', event => {
      if (event.newState !== 'open') return;
      const trigger = document.querySelector(`[popovertarget="${panel.id}"]`);
      const rect = trigger.getBoundingClientRect();
      panel.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - panel.offsetWidth - 8))}px`;
      panel.style.top = `${Math.max(8, Math.min(rect.bottom + 5, innerHeight - panel.offsetHeight - 8))}px`;
    });
  });
});
