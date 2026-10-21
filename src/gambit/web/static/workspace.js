/* solwise. Workspace (2026-10-20). Everything works without this file: the composer posts and the page reloads with the reply.
   With it: the reply arrives in place, a "Stop waiting" button, a retry that never duplicates (the same client key is sent
   again and the server returns the message it already saved), drafts kept per conversation in this browser, Enter to send,
   starter prompts, the conversation list and details panel toggles, and the owner's timezone read from the browser once.
   Nothing here decides what is saved: every save is a server-checked form. */
(function () {
  'use strict';

  function store(key, value) {
    try { if (value === undefined) { return localStorage.getItem(key); } if (value === null) { localStorage.removeItem(key); } else { localStorage.setItem(key, value); } } catch (e) { return null; }
    return null;
  }
  function newKey() {
    var bytes = new Uint8Array(18);
    (window.crypto || window.msCrypto).getRandomValues(bytes);
    return 'c' + Array.prototype.map.call(bytes, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
  }

  /* ---- timezone, once ---- */
  var tzNote = document.querySelector('[data-tz-detect]');
  if (tzNote && window.Intl && Intl.DateTimeFormat) {
    var zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone) {
      var body = new FormData();
      body.append('csrf', tzNote.getAttribute('data-csrf'));
      body.append('timezone', zone);
      fetch(tzNote.getAttribute('data-url'), { method: 'POST', body: body, headers: { Accept: 'application/json' }, credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) { if (data && data.ok) { location.reload(); } })
        .catch(function () {});
    }
  }

  /* ---- copy a booking link (the owner shares it themself) ---- */
  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('[data-copy]');
    if (!button) { return; }
    var text = button.getAttribute('data-copy');
    var field = button.parentNode.querySelector('input[readonly]');
    if (field) { field.select(); }
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(function () { button.textContent = 'Copied'; setTimeout(function () { button.textContent = 'Copy'; }, 1500); });
    }
  });

  /* ---- a task's smaller steps: sent in place, one change at a time per task, the list redrawn from the server's answer.
     Each change names the step's text as well as its place, so a stale click is refused instead of changing another step;
     focus stays on the control the owner used, and the result is announced. ---- */
  function stepForm(url, csrf, next, op, index, item) {
    var f = document.createElement('form');
    f.method = 'post'; f.action = url; f.setAttribute('data-step-form', '');
    [['csrf', csrf], ['next', next], ['op', op], ['index', String(index)], ['expect', item.text]].concat(op === 'toggle' ? [['done', item.done ? '0' : '1']] : [])
      .forEach(function (pair) { var i = document.createElement('input'); i.type = 'hidden'; i.name = pair[0]; i.value = pair[1]; f.appendChild(i); });
    return f;
  }
  function drawSteps(box, data) {
    var list = box.querySelector('[data-steps-list]');
    var add = box.querySelector('.wk-step-add');
    var csrf = add.querySelector('input[name="csrf"]').value;
    var next = add.querySelector('input[name="next"]').value;
    var url = box.getAttribute('data-url');
    list.textContent = '';
    data.checklist.forEach(function (item, index) {
      var li = document.createElement('li');
      li.className = 'wk-step' + (item.done ? ' is-done' : '');
      var tick = stepForm(url, csrf, next, 'toggle', index, item);
      var check = document.createElement('button');
      check.type = 'submit'; check.className = 'wk-step-check';
      check.setAttribute('aria-pressed', String(item.done));
      check.setAttribute('aria-label', (item.done ? 'Mark not done: ' : 'Mark done: ') + item.text);
      check.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-check"/></svg>';
      tick.appendChild(check);
      var span = document.createElement('span');
      span.className = 'wk-step-text'; span.textContent = item.text;
      var remove = stepForm(url, csrf, next, 'remove', index, item);
      var x = document.createElement('button');
      x.type = 'submit'; x.className = 'wk-step-remove'; x.innerHTML = '&times;';
      x.setAttribute('aria-label', 'Remove step: ' + item.text);
      remove.appendChild(x);
      li.appendChild(tick); li.appendChild(span); li.appendChild(remove);
      list.appendChild(li);
    });
    var count = box.querySelector('[data-steps-count]');
    var bar = box.querySelector('.wk-steps-bar');
    if (data.total) {
      count.textContent = data.done + ' of ' + data.total + ' step' + (data.total === 1 ? '' : 's');
      if (!bar) { bar = document.createElement('span'); bar.className = 'wk-steps-bar'; bar.setAttribute('aria-hidden', 'true'); bar.appendChild(document.createElement('i')); count.parentNode.insertBefore(bar, count); }
      bar.firstChild.style.width = Math.round(data.done * 100 / data.total) + '%';
    } else {
      count.textContent = 'Break it into smaller steps';
      if (bar) { bar.remove(); }
    }
  }
  function stepNote(box, text, isError) {
    var note = box.querySelector('[data-steps-note]');
    if (!note) { return; }
    note.textContent = text || '';
    note.classList.toggle('is-error', !!isError);
  }
  document.addEventListener('submit', function (event) {
    var f = event.target;
    if (!f.matches || !f.matches('[data-step-form]') || !window.fetch) { return; }
    event.preventDefault();
    var box = f.closest('[data-steps]');
    if (box.getAttribute('aria-busy') === 'true') { return; }   // one change at a time: a double click is not a second change
    var body = new FormData(f);
    var op = body.get('op'), index = parseInt(body.get('index') || '0', 10);
    box.setAttribute('aria-busy', 'true');
    fetch(box.getAttribute('data-url'), { method: 'POST', body: body, headers: { Accept: 'application/json' }, credentials: 'same-origin' })
      .then(function (r) {
        if (r.redirected || (r.headers.get('content-type') || '').indexOf('json') < 0) { throw new Error('signed-out'); }
        return r.json();
      })
      .then(function (data) {
        box.removeAttribute('aria-busy');
        if (!data.ok) {
          var errors = data.errors || {};
          stepNote(box, Object.keys(errors).map(function (k) { return errors[k]; }).join(' ') || 'That change was not saved.', true);
          return;
        }
        drawSteps(box, data);
        var rows = box.querySelectorAll('.wk-step');
        if (op === 'add') {
          var input = box.querySelector('.wk-step-add input[name=text]'); input.value = ''; input.focus();
          stepNote(box, 'Step added. ' + data.done + ' of ' + data.total + ' done.');
        } else if (op === 'toggle') {
          if (rows[index]) { rows[index].querySelector('.wk-step-check').focus(); }
          stepNote(box, data.done + ' of ' + data.total + ' steps done.');
        } else {
          var target = rows[Math.min(index, rows.length - 1)];
          (target ? target.querySelector('.wk-step-check') : box.querySelector('.wk-step-add input[name=text]')).focus();
          stepNote(box, 'Step removed.');
        }
      })
      .catch(function (error) {
        box.removeAttribute('aria-busy');
        if (error && error.message === 'signed-out') { stepNote(box, 'You were signed out. Sign in again, then reload this page.', true); return; }
        f.submit();
      });
  });

  /* ---- toggles: conversation list and details panel ---- */
  var chat = document.querySelector('[data-work-chat]');
  if (chat) {
    if (store('wk-convs') === 'hidden') { chat.classList.add('convs-hidden'); }
    document.addEventListener('click', function (event) {
      var button = event.target.closest && event.target.closest('[data-work-toggle]');
      if (!button) { return; }
      var which = button.getAttribute('data-work-toggle');
      if (which === 'convs') {
        var hidden = chat.classList.toggle('convs-hidden');
        store('wk-convs', hidden ? 'hidden' : null);
        document.querySelectorAll('[data-work-toggle="convs"]').forEach(function (b) { b.setAttribute('aria-expanded', String(!hidden)); });
      } else if (which === 'panel') {
        var panel = document.getElementById('wk-panel');
        if (!panel) { return; }
        panel.hidden = !panel.hidden;
        chat.classList.toggle('has-panel', !panel.hidden);
        document.querySelectorAll('[data-work-toggle="panel"]').forEach(function (b) { b.setAttribute('aria-expanded', String(!panel.hidden)); });
        if (!panel.hidden) { var first = panel.querySelector('input, button, a'); if (first) { first.focus(); } } else { button.focus(); }
      }
    });
  }

  /* ---- the log: start at the newest message (or the one the address names) ---- */
  var log = document.getElementById('wk-log');
  function toBottom() { if (log) { log.scrollTop = log.scrollHeight; } }
  function place() {
    var at = new URLSearchParams(location.search).get('at') || location.hash.slice(1);   // ?at=m-<id> (no page jump)
    var target = at && /^m-[A-Za-z0-9_-]+$/.test(at) && document.getElementById(at);
    if (target && log.contains(target)) { log.scrollTop = target.offsetTop - 16; window.scrollTo(0, 0); }
    else if (log.querySelector('.wk-start')) { log.scrollTop = 0; }   // the welcome reads from the top
    else { toBottom(); }
  }
  if (log) { place(); window.addEventListener('load', function () { setTimeout(place, 0); }); }   // after the browser's own jump

  /* ---- the "what the assistant reads" popover closes on a click outside, on Escape and when a message is sent ---- */
  var ctxPop = document.querySelector('.wk-ctx-pop');
  if (ctxPop) {
    document.addEventListener('click', function (event) { if (ctxPop.open && !ctxPop.contains(event.target)) { ctxPop.open = false; } });
    ctxPop.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && ctxPop.open) { ctxPop.open = false; ctxPop.querySelector('summary').focus(); }
    });
  }

  /* ---- the composer ---- */
  var form = document.querySelector('[data-work-composer]');
  if (!form) { return; }
  var text = form.querySelector('[data-work-text]');
  var keyInput = form.querySelector('[data-work-key]');
  var status = form.querySelector('[data-work-status]');
  var stop = form.querySelector('[data-work-stop]');
  var send = form.querySelector('[data-work-send]');
  var cidInput = form.querySelector('input[name="conversation_id"]');
  var controller = null;
  function draftKey() { return 'wk-draft:' + (cidInput.value || 'new'); }
  function say(message, isError) { status.textContent = message || ''; status.classList.toggle('is-error', !!isError); }

  if (text && !text.value) { var saved = store(draftKey()); if (saved) { text.value = saved; } }
  function grow() { if (!text) { return; } text.style.height = 'auto'; text.style.height = Math.min(text.scrollHeight + 2, Math.round(window.innerHeight * 0.3)) + 'px'; }
  if (text) { text.addEventListener('input', grow); grow(); }
  var timer = null;
  if (text) {
    text.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(function () { store(draftKey(), text.value.trim() ? text.value : null); }, 300);
    });
    text.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
      }
    });
  }
  document.addEventListener('click', function (event) {
    var starter = event.target.closest && event.target.closest('[data-work-starter]');
    if (starter && text) { text.value = starter.getAttribute('data-work-starter') + ' '; text.focus(); text.setSelectionRange(text.value.length, text.value.length); text.dispatchEvent(new Event('input')); }
  });
  if (keyInput) { keyInput.value = newKey(); }

  function pendingNodes(message) {
    var mine = document.createElement('article');
    mine.className = 'wk-msg is-owner wk-temp';
    var bubble = document.createElement('div');
    bubble.className = 'wk-bubble';
    bubble.textContent = message;
    mine.appendChild(bubble);
    var wait = document.createElement('article');
    wait.className = 'wk-msg is-assistant wk-pending wk-temp';
    wait.innerHTML = '<p class="wk-dots" aria-label="The assistant is thinking"><span></span><span></span><span></span>&nbsp; Thinking it through…</p>';
    return [mine, wait];
  }
  function clearTemp() { document.querySelectorAll('.wk-temp').forEach(function (n) { n.remove(); }); }
  function busy(on) {
    send.disabled = on; stop.hidden = !on;
    send.classList.toggle('is-busy', on);
  }

  stop.addEventListener('click', function () {
    if (controller) { controller.abort(); }
  });

  form.addEventListener('submit', function (event) {
    if (!window.fetch || !text) { return; }
    event.preventDefault();
    var message = text.value.trim();
    if (!message) { say('Type a message first.', true); return; }
    var consent = form.elements.namedItem('consent');   // on the welcome screen it sits outside the form (form="wk-composer")
    if (consent && !consent.checked) { say('Tick the box to agree first. Your message is still here.', true); consent.focus(); return; }
    var data = new FormData(form);   // first: the agreement box lives on the welcome screen, which is hidden next
    if (ctxPop) { ctxPop.open = false; }
    var start = log.querySelector('.wk-start');
    if (start) { start.hidden = true; }   // hidden, not removed: it comes back if the send fails
    pendingNodes(message).forEach(function (n) { log.appendChild(n); });
    toBottom();
    busy(true);
    say('');
    controller = new AbortController();
    fetch(form.action, { method: 'POST', body: data, headers: { Accept: 'application/json' }, credentials: 'same-origin', signal: controller.signal })
      .then(function (response) {
        return response.json().catch(function () { return { ok: false, message: 'Something went wrong. Your message is still here; send it again.' }; });
      })
      .then(function (reply) {
        clearTemp();
        busy(false);
        if (!reply.ok) { if (start) { start.hidden = false; } say(reply.message || 'That did not go through. Your message is still here.', true); return; }
        if (start) { start.remove(); }
        var holder = document.createElement('div');
        holder.innerHTML = reply.html;
        Array.prototype.slice.call(holder.children).forEach(function (n) { log.appendChild(n); });
        store(draftKey(), null);
        document.querySelectorAll('.wk-consent').forEach(function (n) { n.remove(); });   // agreed once, for this account
        if (!cidInput.value && reply.conversation_id) {
          cidInput.value = reply.conversation_id;
          chat.setAttribute('data-conversation', reply.conversation_id);
          if (history.replaceState) { history.replaceState(null, '', reply.conversation_url); }
          var list = document.querySelector('.wk-conv-list');
          if (list) {
            var empty = list.querySelector('.wk-empty-list'); if (empty) { empty.remove(); }
            var li = document.createElement('li'); var a = document.createElement('a');
            a.href = reply.conversation_url; a.textContent = reply.title; a.setAttribute('aria-current', 'page');
            li.appendChild(a); list.insertBefore(li, list.firstChild);
          }
        }
        text.value = '';
        grow();
        keyInput.value = newKey();   // a new message gets a new key; a retry of this one would have kept it
        say(reply.state === 'failed' ? 'The assistant could not answer. Your message is saved: use Try again below.' : '', reply.state === 'failed');
        toBottom();
        text.focus();
      })
      .catch(function (error) {
        clearTemp();
        busy(false);
        if (start && start.isConnected) { start.hidden = false; }
        // the same key stays, so sending again returns the saved message instead of a second copy
        say(error && error.name === 'AbortError'
          ? 'Stopped waiting. Your message is still here. If the assistant finishes, its reply appears when you reload; sending again will not duplicate it.'
          : 'The connection dropped. Your message is still here; send it again (it will not be duplicated).', true);
      });
  });
})();
