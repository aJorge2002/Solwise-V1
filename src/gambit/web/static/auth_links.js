// M5.3: Supabase's email links come back with the outcome in the #fragment (never sent to a server).
// Show the matching message, hand a reset token to the reset form only, then clear the fragment from the address bar.
(function () {
  var hash = new URLSearchParams(window.location.hash.replace(/^#/, ''));
  var failed = hash.has('error') || hash.has('error_code');
  var ok = document.querySelector('[data-link-ok]');
  var bad = document.querySelector('[data-link-failed]');
  var token = document.querySelector('[data-reset-token]');
  if (token) {
    if (hash.get('type') === 'recovery' && hash.get('access_token')) { token.value = hash.get('access_token'); }
    else if (!failed && !document.getElementById('reset-error')) { failed = true; }
  }
  if (ok && bad) {
    if (failed) { ok.hidden = true; bad.hidden = false; }
    else if (hash.toString()) { bad.hidden = true; }
  }
  if (window.location.hash && window.history && window.history.replaceState) {
    window.history.replaceState(null, '', window.location.pathname);
  }
})();
