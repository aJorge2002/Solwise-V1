/* Outreach live feed (2026-11-22): while a search runs, ask for new events every 1.5 seconds and add them to the list.
   Reads only (GET); when the search finishes the page reloads to show the drafts. Without scripts, the page refreshes
   itself instead (noscript). */
(function () {
  'use strict';

  function start() {
    var feed = document.getElementById('or-feed');
    if (!feed || feed.getAttribute('data-status') !== 'running') { return; }
    var url = feed.getAttribute('data-url');
    var after = parseInt(feed.getAttribute('data-after') || '0', 10) || 0;
    var counts = document.getElementById('or-counts');
    var busy = false;
    var failures = 0;

    function add(ev) {
      var li = document.createElement('li');
      li.className = 'or-ev or-ev-' + String(ev.kind).replace(/[^a-z]/g, '') + ' or-ev-new';
      li.textContent = ev.text;                      // text only: never parsed as HTML
      feed.appendChild(li);
      feed.scrollTop = feed.scrollHeight;
    }

    function tick() {
      if (busy) { return; }
      busy = true;
      fetch(url + '?after=' + after, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
        .then(function (r) {
          if (!r.ok) { failures += 1; if (failures >= 3 || r.status === 404) { clearInterval(timer); } return null; }
          failures = 0;
          return r.json();
        })
        .then(function (data) {
          busy = false;
          if (!data) { return; }
          (data.events || []).forEach(function (ev) { add(ev); after = Math.max(after, ev.seq); });
          if (counts && data.counts) {
            var c = data.counts;
            counts.textContent = (data.status === 'running' ? 'Working… ' : '') + 'Leads ' + c.leads + ' of ' + data.wanted +
              ' · emails drafted ' + c.drafted + ' · checked ' + c.found + ' · skipped ' + c.skipped;
          }
          if (data.status !== 'running') {
            clearInterval(timer);
            setTimeout(function () { window.location.reload(); }, 1200);
          }
        })
        .catch(function () { busy = false; });
    }

    var timer = setInterval(tick, 1500);
    tick();
  }

  // 2026-11-26 (Outreach Pro): Copy buttons on the email, call opener and text.
  document.addEventListener('click', function (event) {
    var button = event.target.closest ? event.target.closest('[data-copy]') : null;
    if (!button) { return; }
    var source = document.getElementById(button.getAttribute('data-copy'));
    if (!source || !navigator.clipboard) { return; }
    navigator.clipboard.writeText(source.textContent).then(function () {
      var label = button.textContent;
      var named = button.getAttribute('aria-label');   // 2026-12-19: a labelled button says Copied to screen readers too
      button.textContent = 'Copied';
      if (named) { button.setAttribute('aria-label', 'Copied: ' + named); }
      setTimeout(function () {
        button.textContent = label;
        if (named) { button.setAttribute('aria-label', named); }
      }, 1500);
    });
  });

  // 2026-11-27 (Stage 4): keys on the lead list. j and k move, a accepts, r rejects, e opens the email. Never while typing.
  document.addEventListener('keydown', function (event) {
    var list = document.querySelector('[data-keys]');
    if (!list || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) { return; }
    var here = event.target;
    if (here && (here.isContentEditable || /^(INPUT|TEXTAREA|SELECT|BUTTON|A|SUMMARY)$/.test(here.tagName))) { return; }
    var cards = Array.prototype.slice.call(list.querySelectorAll('.ui-lead'));
    if (!cards.length) { return; }
    var key = event.key;
    // review I2: the keys act on the card that has focus, never on one remembered from before
    var card = document.activeElement && document.activeElement.closest ? document.activeElement.closest('.ui-lead') : null;
    if (key === "j" || key === "k") {
      var at = Math.max(0, Math.min(cards.length - 1, cards.indexOf(card) + (key === "j" ? 1 : card ? -1 : 0)));
      cards[at].setAttribute('tabindex', '-1');
      cards[at].focus();
      cards[at].scrollIntoView({block: 'nearest'});
      event.preventDefault();
      return;
    }
    if (!card || (key !== "a" && key !== "r" && key !== "e")) { return; }
    if (key === "e") {
      var mail = card.querySelector('details.ui-lead-msg');
      if (mail) { mail.open = true; mail.querySelector('summary').focus(); }
    } else {
      var form = card.querySelector('form[action$="/' + (key === "a" ? 'accept' : 'reject') + '"]');
      if (form) { form.requestSubmit ? form.requestSubmit() : form.submit(); }
    }
    event.preventDefault();
  });

  // 2026-12-13 (Part 3): a form marked data-picks counts the boxes ticked for it (form="<its id>") anywhere on the page.
  // With none ticked its [data-picks-some] parts (or the whole form, with data-picks-hide) are hidden; with some, the
  // count shows and [data-picks-none] hides. Without scripts everything stays shown, so nothing is out of reach.
  function picks(form) {
    var n = document.querySelectorAll('input[type=checkbox][form="' + form.id + '"]:checked').length;
    form.querySelectorAll('[data-picks-count]').forEach(function (el) { el.textContent = String(n); });
    form.querySelectorAll('[data-picks-some]').forEach(function (el) { el.hidden = n === 0; });
    form.querySelectorAll('[data-picks-none]').forEach(function (el) { el.hidden = n > 0; });
    if (form.hasAttribute('data-picks-hide')) { form.hidden = n === 0; }
  }
  document.querySelectorAll('form[data-picks]').forEach(picks);
  document.addEventListener('change', function (event) {
    var box = event.target;
    if (!box || box.type !== 'checkbox' || !box.getAttribute('form')) { return; }
    var form = document.getElementById(box.getAttribute('form'));
    if (form && form.hasAttribute('data-picks')) { picks(form); }
  });

  // 2026-12-13 (Part 4): after a press the page comes back to that lead (#draft-N); a lead inside a closed fold (Weaker
  // matches) opens it, and its email review, so the user sees what changed.
  function reveal() {
    var id = decodeURIComponent((window.location.hash || '').slice(1));
    var target = id && document.getElementById(id);
    if (!target || !/^draft-\d+$/.test(id)) { return; }
    for (var el = target.parentElement; el; el = el.parentElement) { if (el.tagName === 'DETAILS') { el.open = true; } }
    var review = target.closest('.ui-lead') && target.closest('.ui-lead').querySelector('details.ui-lead-msg');
    if (review) { review.open = true; }
    target.scrollIntoView({block: 'start'});
  }
  reveal();
  window.addEventListener('hashchange', reveal);

  // 2026-11-27 (Stage 6): Undo instead of confirm. The Undo beside "Rejected" leaves after 10 seconds.
  document.querySelectorAll('[data-undo]').forEach(function (form) {
    setTimeout(function () { form.remove(); }, 10000);
  });

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', start); } else { start(); }
})();
