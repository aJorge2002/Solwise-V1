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
      button.textContent = 'Copied';
      setTimeout(function () { button.textContent = label; }, 1500);
    });
  });

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', start); } else { start(); }
})();
