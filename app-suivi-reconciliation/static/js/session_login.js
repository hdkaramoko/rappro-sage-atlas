document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('[data-login-state-url]');
  if (!form) return;
  let ready = false, pending = false;
  form.addEventListener('submit', async event => {
    if (ready) return;
    event.preventDefault();
    if (pending) return;
    pending = true;
    const error = document.querySelector('[data-login-session-error]');
    error.hidden = true;
    try {
      const response = await fetch(form.dataset.loginStateUrl, {credentials: 'same-origin', cache: 'no-store'});
      if (!response.ok) throw new Error('login-state');
      const state = await response.json();
      if (state.authenticated) {
        // LoginView applies its normal safe-next handling; don't resend passwords.
        window.location.reload();
        return;
      }
      form.elements.csrfmiddlewaretoken.value = state.csrfToken;
      ready = true;
      form.requestSubmit();
    } catch (_) {
      error.textContent = 'La connexion ne peut pas être vérifiée. Réessayez lorsque le réseau est disponible.';
      error.hidden = false;
    } finally { pending = false; }
  });
});
