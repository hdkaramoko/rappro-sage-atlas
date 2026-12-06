/** Authorized project references only. Tables are still filtered by the server on Apply. */
document.addEventListener('DOMContentLoaded', () => {
  const data = document.getElementById('organization-cascade');
  if (!data) return;
  const {references} = JSON.parse(data.textContent);
  const form = document.querySelector('[data-multi-filter] input[name=department]').form;
  const menu = name => form.querySelector(`[data-multi-filter]:has(input[name="${name}"])`);
  const values = name => Array.from(menu(name).querySelectorAll('input:checked')).map(input => input.value).filter(Boolean);
  function options(name, available) {
    const element = menu(name), selected = values(name), fieldset = element.querySelector('fieldset');
    const inputs = new Set(available);
    const retained = selected.filter(value => inputs.has(value));
    const removed = retained.length !== selected.length;
    // Keep legend and the shared All control; only project reference labels change.
    fieldset.querySelectorAll('label').forEach(label => {
      if (!label.querySelector('[data-filter-all]')) label.remove();
    });
    for (const value of available) {
      const label = document.createElement('label'), input = document.createElement('input');
      input.type = 'checkbox'; input.name = name; input.value = value; input.checked = retained.includes(value);
      label.append(input, document.createTextNode(' ' + value)); fieldset.append(label);
    }
    element.dispatchEvent(new Event('filter-options-changed'));
    return removed;
  }
  function update() {
    const departments = values('department');
    const rows = references.filter(row => !departments.length || departments.includes(row[1]));
    const removedPole = options('pole', [...new Set(rows.map(row => row[2]))].sort());
    const poles = values('pole');
    const compatible = rows.filter(row => !poles.length || poles.includes(row[2]));
    const removedProject = options('project', compatible.map(row => row[0]));
    const notice = document.querySelector('[data-organization-notice]');
    if (removedPole || removedProject) {
      notice.textContent = 'Des sélections incompatibles avec le nouveau périmètre ont été retirées. Cliquez sur Appliquer pour actualiser les résultats.';
      notice.hidden = false;
    }
  }
  form.addEventListener('change', event => {
    if (['department', 'pole'].includes(event.target.name)) update();
  });
  // Data already normalized on the server. No fetch, no stale async response.
});
