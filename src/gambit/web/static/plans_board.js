/* solwise. Plans board (2026-10-20): tick a next step in place (then the strip and the board are refreshed from the server,
   so the following step appears), and drag a plan card to another column to change its status (or use its "Move to" list,
   which also works by keyboard). Without this file every control is a plain form. */
(function () {
  'use strict';
  var board = document.querySelector('[data-board]');
  if (!board || !window.fetch) { return; }
  board.classList.add('js');

  var live = document.createElement('p');
  live.className = 'sr-only'; live.setAttribute('role', 'status'); live.setAttribute('aria-live', 'polite');
  board.appendChild(live);
  function announce(text) { live.textContent = ''; setTimeout(function () { live.textContent = text; }, 50); }

  function post(url, body) {
    return fetch(url, { method: 'POST', body: body, credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) { throw new Error(String(r.status)); } return r.json(); });
  }

  /* refresh the strip and the board from the server (the next step of a plan, progress bars, counts) */
  function refresh() {
    return fetch(location.pathname + location.search, { credentials: 'same-origin' })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, 'text/html');
        ['[data-board-next]', '[data-board-columns]'].forEach(function (sel) {
          var fresh = doc.querySelector(sel), old = board.querySelector(sel);
          if (fresh && old) { old.replaceWith(document.importNode(fresh, true)); }
        });
        wire();
      });
  }

  /* ---- tick a next step ---- */
  board.addEventListener('submit', function (event) {
    var form = event.target;
    if (form.matches('[data-tick]')) {
      event.preventDefault();
      var item = form.closest('[data-next-item]') || form.closest('.pl-card-next');
      form.querySelector('.pl-tick').classList.add('is-done');
      post(form.action, new FormData(form))
        .then(function () {
          if (item) { item.classList.add('is-leaving'); }
          setTimeout(function () {
            refresh().then(function () {
              var nextTick = board.querySelector('[data-next-item] .pl-tick, .pl-card-next .pl-tick');
              if (nextTick) { nextTick.focus(); }
              announce('Done. ' + (nextTick ? 'Next: ' + nextTick.getAttribute('aria-label').replace(/^Done: /, '') : 'Nothing else waiting.'));
            });
          }, 260);
        })
        .catch(function () { form.submit(); });
    } else if (form.matches('.pl-move')) {
      event.preventDefault();
      move(form.closest('[data-card]'), form.querySelector('[data-move-select]').value);
    }
  });

  /* ---- move a card ---- */
  function move(card, status) {
    if (!card) { return; }
    var body = new FormData();
    body.append('csrf', card.querySelector('input[name=csrf]').value);
    body.append('status', status);
    var target = board.querySelector('[data-drop="' + status + '"]');
    if (target && card.parentNode !== target) { target.insertBefore(card, target.querySelector('[data-drop-hint]')); card.classList.add('is-moved'); }
    if (!target) { card.remove(); }   // archived: off the board
    counts();
    var id = card.getAttribute('data-card');
    post(card.getAttribute('data-edit'), body).then(refresh).then(function () {
      var select = document.getElementById('move-' + id);
      if (select) { select.focus(); }
      announce('Moved to ' + ({ draft: 'Weighing up', active: 'Doing', completed: 'Done', archived: 'Archive' }[status] || status) + '.');
    }).catch(function () { location.reload(); });
  }
  function counts() {
    board.querySelectorAll('[data-column]').forEach(function (col) {
      var n = col.querySelectorAll('[data-card]').length;
      col.querySelector('[data-col-count]').textContent = n;
      var hint = col.querySelector('[data-drop-hint]');
      if (hint) { hint.hidden = n > 0; }
    });
  }

  var dragging = null;
  function wire() {
    /* the Move button confirms: arrowing through the list (which fires change on Windows) moves nothing */
  }
  board.addEventListener('dragstart', function (event) {
    var card = event.target.closest && event.target.closest('[data-card]');
    if (!card) { return; }
    dragging = card;
    event.dataTransfer.effectAllowed = 'move';
    try { event.dataTransfer.setData('text/plain', card.getAttribute('data-card')); } catch (e) { /* older browsers */ }
    setTimeout(function () { card.classList.add('is-dragging'); }, 0);
  });
  board.addEventListener('dragover', function (event) {
    var zone = dragging && event.target.closest && event.target.closest('[data-drop]');
    if (!zone) { return; }
    event.preventDefault();
    board.querySelectorAll('.is-over').forEach(function (z) { if (z !== zone) { z.classList.remove('is-over'); } });
    zone.classList.add('is-over');
  });
  board.addEventListener('drop', function (event) {
    var zone = dragging && event.target.closest && event.target.closest('[data-drop]');
    if (!zone) { return; }
    event.preventDefault();
    var card = dragging;
    zone.classList.remove('is-over');
    var status = zone.getAttribute('data-drop');
    if (card.closest('[data-drop]') !== zone) {
      var select = card.querySelector('[data-move-select]');
      if (select) { select.value = status; }
      move(card, status);
    }
  });
  board.addEventListener('dragend', function () {
    if (dragging) { dragging.classList.remove('is-dragging'); }
    board.querySelectorAll('.is-over').forEach(function (z) { z.classList.remove('is-over'); });
    dragging = null;
  });
  wire();
})();
