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
    if (target && log.contains(target)) { log.scrollTop = target.offsetTop - 16; window.scrollTo(0, 0); } else { toBottom(); }
  }
  if (log) { place(); window.addEventListener('load', function () { setTimeout(place, 0); }); }   // after the browser's own jump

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
    if (starter && text) { text.value = starter.getAttribute('data-work-starter') + ' '; text.focus(); text.dispatchEvent(new Event('input')); }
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
    var consent = form.querySelector('input[name="consent"]');
    if (consent && !consent.checked) { say('Tick the box to agree first. Your message is still here.', true); consent.focus(); return; }
    var start = log.querySelector('.wk-start');
    if (start) { start.remove(); }
    pendingNodes(message).forEach(function (n) { log.appendChild(n); });
    toBottom();
    busy(true);
    say('');
    controller = new AbortController();
    var data = new FormData(form);
    fetch(form.action, { method: 'POST', body: data, headers: { Accept: 'application/json' }, credentials: 'same-origin', signal: controller.signal })
      .then(function (response) {
        return response.json().catch(function () { return { ok: false, message: 'Something went wrong. Your message is still here; send it again.' }; });
      })
      .then(function (reply) {
        clearTemp();
        busy(false);
        if (!reply.ok) { say(reply.message || 'That did not go through. Your message is still here.', true); return; }
        var holder = document.createElement('div');
        holder.innerHTML = reply.html;
        Array.prototype.slice.call(holder.children).forEach(function (n) { log.appendChild(n); });
        store(draftKey(), null);
        var agreed = form.querySelector('.wk-consent');
        if (agreed) { agreed.remove(); }   // agreed once, for this account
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
        keyInput.value = newKey();   // a new message gets a new key; a retry of this one would have kept it
        say(reply.state === 'failed' ? 'The assistant could not answer. Your message is saved: use Try again below.' : '', reply.state === 'failed');
        toBottom();
        text.focus();
      })
      .catch(function (error) {
        clearTemp();
        busy(false);
        // the same key stays, so sending again returns the saved message instead of a second copy
        say(error && error.name === 'AbortError'
          ? 'Stopped waiting. Your message is still here. If the assistant finishes, its reply appears when you reload; sending again will not duplicate it.'
          : 'The connection dropped. Your message is still here; send it again (it will not be duplicated).', true);
      });
  });
})();
