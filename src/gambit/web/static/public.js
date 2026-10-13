/* gambit. public site behaviour. Loaded in <head> on public pages only (it is small).

   The pure logic is exported for Node's built-in test runner (tests/js/); the DOM wiring below
   runs only in a browser, after the document has been parsed. Nothing here talks to the network.

   The welcome questionnaire (/start) works without this file: every answer is a link. With it,
   answers are also remembered in this browser (when storage is allowed) so the home page can offer
   "Welcome back. Continue as ..." It never redirects anyone and never opens the questionnaire by
   itself: a stored answer is a suggestion the visitor can follow or ignore. */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) { module.exports = api; }
  else { root.GambitPublic = api; }
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  var KEY = 'gambit.visitor';
  var ROLES = ['owner', 'analyst', 'explorer'];
  var GOALS = { owner: ['understand', 'opportunities', 'example'], analyst: ['research', 'platform', 'example'] };
  var PAGES = { owner: '/for/owners', analyst: '/for/analysts', explorer: '/demo/apple' };
  var LABELS = { owner: 'Continue as a business owner', analyst: 'Continue as an analyst', explorer: 'Continue the Apple example' };

  function has(list, value) { return Array.prototype.indexOf.call(list, value) >= 0; }

  /* A stored preference reduced to known values only; anything else becomes null. */
  function normalize(data) {
    if (!data || typeof data !== 'object' || Array.isArray(data) || data.v !== 1) { return null; }
    var role = has(ROLES, data.role) ? data.role : null;
    if (data.role != null && role === null) { return null; }
    var goal = role && GOALS[role] && has(GOALS[role], data.goal) ? data.goal : null;
    return { v: 1, role: role, goal: goal, skipped: data.skipped === true };
  }

  function read(storage) {
    try {
      if (!storage) { return { available: false, pref: null }; }
      var raw = storage.getItem(KEY);
      var pref = null;
      if (raw !== null) { try { pref = normalize(JSON.parse(raw)); } catch (e) { pref = null; } }
      return { available: true, pref: pref };
    } catch (e) { return { available: false, pref: null }; }
  }

  function write(storage, choice) {
    var pref = normalize({ v: 1, role: choice.role == null ? null : choice.role, goal: choice.goal, skipped: choice.skipped === true });
    if (!pref) { return false; }
    try { storage.setItem(KEY, JSON.stringify(pref)); return true; } catch (e) { return false; }
  }

  function urlFor(role, goal) {
    if (!PAGES[role]) { return '/start'; }
    return PAGES[role] + (GOALS[role] && has(GOALS[role], goal) ? '?goal=' + goal : '');
  }

  /* What the home page may offer a returning visitor, or null. Only a known role counts. */
  function resumeFor(pref) {
    if (!pref || !has(ROLES, pref.role)) { return null; }
    return { url: urlFor(pref.role, pref.goal), label: LABELS[pref.role] };
  }

  return { KEY: KEY, ROLES: ROLES, GOALS: GOALS, read: read, write: write, urlFor: urlFor, resumeFor: resumeFor };
});

(function () {
  'use strict';
  if (typeof document === 'undefined') { return; }
  var api = (typeof self !== 'undefined' ? self : this).GambitPublic;

  function ready(fn) {
    if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', fn); } else { fn(); }
  }
  function storage() { try { return window.localStorage; } catch (e) { return null; } }

  ready(function () {
    /* ---- questionnaire answers: remembered when storage allows; the link still navigates ---- */
    document.addEventListener('click', function (event) {
      var link = event.target.closest && event.target.closest('[data-welcome-role], [data-welcome-skip]');
      if (!link || !api) { return; }
      if (link.hasAttribute('data-welcome-skip')) {
        api.write(storage(), { role: link.getAttribute('data-role'), goal: null, skipped: true });
        return;
      }
      api.write(storage(), { role: link.getAttribute('data-welcome-role'), goal: link.getAttribute('data-welcome-goal') });
      if (link.classList.contains('answer')) { link.classList.add('is-chosen'); }  // acknowledge before the next page paints
    });

    /* ---- home: a quiet "welcome back" for a returning visitor ---- */
    var slot = document.querySelector('[data-resume-slot]');
    var resume = slot && api ? api.resumeFor(api.read(storage()).pref) : null;
    if (resume) {
      var go = slot.querySelector('[data-resume-link]');
      go.setAttribute('href', resume.url);
      go.textContent = resume.label;
      slot.hidden = false;
    }

    /* ---- phone menu: a disclosure, closed by Escape, a link choice or a wider screen ---- */
    var header = document.querySelector('.pub-nav');
    var button = document.querySelector('[data-pub-menu]');
    if (!header || !button) { return; }
    var wide = window.matchMedia('(min-width: 861px)');

    function setOpen(open, restoreFocus) {
      header.classList.toggle('is-open', open);
      button.setAttribute('aria-expanded', String(open));
      button.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
      if (!open && restoreFocus) { button.focus(); }
    }

    button.addEventListener('click', function () { setOpen(!header.classList.contains('is-open'), false); });
    header.addEventListener('click', function (event) {
      if (event.target.closest('.pub-links a')) { setOpen(false, false); }
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && header.classList.contains('is-open')) { setOpen(false, true); }
    });
    var onWide = function () { if (wide.matches) { setOpen(false, false); } };
    if (wide.addEventListener) { wide.addEventListener('change', onWide); }
  });
})();
