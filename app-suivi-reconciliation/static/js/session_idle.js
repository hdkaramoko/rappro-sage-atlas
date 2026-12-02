/** The database owns expiry; tabs exchange hints and always verify with the server. */
document.addEventListener('DOMContentLoaded', () => {
  const element = document.getElementById('idle-session-config');
  if (!element) return;
  const config = JSON.parse(element.textContent);
  const dialog = document.getElementById('idle-session-dialog');
  const renewButton = dialog.querySelector('[data-idle-renew]');
  const error = dialog.querySelector('[data-idle-error]');
  let state = null, receivedAt = 0, receivedMonotonic = 0;
  let csrfToken = document.querySelector('[name=csrfmiddlewaretoken]')?.value || '';
  let busy = false, ended = false, lastRenewed = 0, lastVerified = 0;
  let returnFocus = null, channel = null, queuedAction = null;
  try { channel = new BroadcastChannel(config.channel); } catch (_) { /* Polling is the fallback. */ }
  const storageKey = config.channel + ':event';

  function broadcast(type) {
    const message = {type, scope: config.scope, nonce: Date.now() + Math.random()};
    channel?.postMessage(message);
    try { localStorage.setItem(storageKey, JSON.stringify(message)); } catch (_) { /* Storage is optional. */ }
  }
  function accept(message) {
    if (message?.scope === config.scope && !ended) verify();
  }
  if (channel) channel.onmessage = event => accept(event.data);
  window.addEventListener('storage', event => {
    if (event.key === storageKey && event.newValue) {
      try { accept(JSON.parse(event.newValue)); } catch (_) { /* Ignore unrelated data. */ }
    }
  });
  function closeWarning() {
    if (dialog.open) { dialog.close(); returnFocus?.focus(); }
  }
  function warning() {
    if (!dialog.open) { returnFocus = document.activeElement; dialog.showModal(); }
  }
  function endSession(changed = false) {
    if (ended) return;
    ended = true;
    closeWarning();
    broadcast(changed ? 'changed' : 'ended');
    // The destination rechecks authentication and safe-next; no POST is replayed.
    window.location.replace(config.loginUrl + '?next=' + encodeURIComponent(location.pathname + location.search));
  }
  function apply(payload) {
    state = payload;
    receivedAt = Date.now();
    receivedMonotonic = performance.now();
    csrfToken = payload.csrfToken;
    lastVerified = Date.now();
    error.hidden = true;
    tick();
  }
  function finish() {
    busy = false;
    const action = queuedAction;
    queuedAction = null;
    if (action && !ended) action();
  }
  async function call(url, method = 'GET') {
    return fetch(url, {method, credentials: 'same-origin', cache: 'no-store',
      signal: AbortSignal.timeout(10000),
      headers: {'X-Session-Scope': config.scope, 'X-Session-Automatic': '1',
        ...(method === 'POST' ? {'X-CSRFToken': csrfToken} : {})}});
  }
  async function verify() {
    if (busy || ended) return;
    busy = true;
    try {
      const response = await call(config.statusUrl);
      if (response.status === 401 || response.status === 409) {
        endSession(response.status === 409); return;
      }
      if (!response.ok) throw new Error('status');
      apply(await response.json());
    } catch (_) {
      error.textContent = 'Vérification impossible. La session ne sera pas prolongée sans confirmation du serveur.';
      error.hidden = false;
    } finally { finish(); }
  }
  async function renew(explicit = false) {
    if (ended) return;
    if (busy) { if (!queuedAction || explicit) queuedAction = () => renew(explicit); return; }
    if (!state) return;
    busy = true;
    renewButton.disabled = true;
    try {
      const response = await call(config.renewUrl, 'POST');
      if (response.status === 401 || response.status === 409) { endSession(response.status === 409); return; }
      if (!response.ok) throw new Error('renew');
      apply(await response.json());
      lastRenewed = Date.now();
      closeWarning();
      broadcast('renewed');
    } catch (_) {
      error.textContent = 'La prolongation a échoué. Vérifiez la connexion puis réessayez.';
      error.hidden = false;
      // Fetch a rotated CSRF token before the next deliberate attempt.
      setTimeout(verify, 0);
    } finally { renewButton.disabled = false; finish(); }
  }
  async function signOut(event) {
    event?.preventDefault();
    if (ended) return;
    if (busy) { queuedAction = () => signOut(); return; }
    busy = true;
    try {
      const response = await call(config.logoutUrl, 'POST');
      if (response.status === 409) { endSession(true); return; }
      if (!response.ok && response.status !== 401) throw new Error('logout');
      endSession();
    } catch (_) {
      warning(); error.hidden = false;
      error.textContent = 'La déconnexion n’a pas pu être confirmée. Réessayez.';
      setTimeout(verify, 0);
    } finally { finish(); }
  }
  function remaining() {
    // Date.now accounts for Windows sleep; performance.now resists clock rollback.
    const elapsed = Math.max(Date.now() - receivedAt, performance.now() - receivedMonotonic);
    return Math.max(0, Math.ceil(state.expiresAt - state.serverTime - elapsed / 1000));
  }
  function tick() {
    if (!state || ended) return;
    const seconds = remaining();
    dialog.querySelector('[data-idle-countdown]').textContent =
      `${Math.floor(seconds / 60).toString().padStart(2, '0')}:${(seconds % 60).toString().padStart(2, '0')}`;
    if (seconds <= config.warningSeconds) warning(); else closeWarning();
    if (seconds === 0 && Date.now() - lastVerified > 1000) verify();
  }
  function activity(event) {
    // Clicking the warning must remain an explicit choice, never an implicit renewal.
    if (!event.isTrusted || dialog.open || document.hidden ||
        event.target.closest?.('[data-session-logout], [data-idle-logout]') ||
        Date.now() - lastRenewed < 30000) return;
    renew();
  }
  for (const event of ['pointerdown', 'keydown', 'input', 'scroll']) {
    document.addEventListener(event, activity, {passive: true, capture: true});
  }
  renewButton.addEventListener('click', () => renew(true));
  dialog.querySelector('[data-idle-logout]').addEventListener('click', signOut);
  document.querySelectorAll('[data-session-logout]').forEach(form => form.addEventListener('submit', signOut));
  dialog.addEventListener('cancel', event => event.preventDefault());
  document.addEventListener('visibilitychange', () => { if (!document.hidden) verify(); });
  window.addEventListener('pageshow', verify);
  window.addEventListener('focus', verify);
  setInterval(tick, 1000);
  setInterval(() => { if (!document.hidden) verify(); }, 15000);
  verify();
});
