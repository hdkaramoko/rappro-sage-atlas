document.addEventListener('DOMContentLoaded', () => {
  const navigation = document.querySelector('[data-origin-shortcuts]');
  if (!navigation) return;
  const form = document.querySelector('input[name=origin]').form;
  const links = Array.from(navigation.querySelectorAll('a'));
  function synchronize() {
    const chosen = Array.from(form.querySelectorAll('input[name=origin]:checked')).map(input => input.value).filter(Boolean);
    for (const link of links) {
      const active = chosen.length === 0 ? link.dataset.origin === '' : chosen.length === 1 && link.dataset.origin === chosen[0];
      if (active) link.setAttribute('aria-current', 'true'); else link.removeAttribute('aria-current');
    }
  }
  form.addEventListener('change', event => { if (event.target.name === 'origin') synchronize(); });
  navigation.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const query = new URLSearchParams(new FormData(form));
    query.delete('origin'); query.append('origin', link.dataset.origin); query.delete('page');
    const url = new URL(form.action || location.href); url.search = query.toString(); url.hash = '';
    location.assign(url);
  });
});
