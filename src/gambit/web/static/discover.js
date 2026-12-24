/* Discover (2026-12-23). The page works without this file: every link and form carries the whole search in its address. With it,
   a press fetches that same address and swaps the parts marked data-part, so the list keeps its place and back still works.
   - one request at a time: a newer press takes the place of a page still loading, and waits for a change (save, stop matching),
     which is never cut short
   - a form that changes something says where the person is now, so more rows and the open opportunity stay as they are
   - focus stays on the control that was used, or moves to the next one when it is gone; what changed is read out
   - if a request fails, the list stays and the page says so, with a way to try again */
(function () {
  'use strict';
  /* ---- parts with no page in them, tested in tests/js/discover.test.cjs */
  var api = {
    line: function (run) {
      var now = null, waiting = [];
      function start(job) {
        now = job;
        function next() { if (now === job) { now = null; if (waiting.length) { start(waiting.shift()); } } }
        run(job).then(next, next);
      }
      return {
        add: function (job) {
          if (now && now.change) {
            if (!job.change) { waiting = waiting.filter(function (j) { return j.change; }); }
            waiting.push(job);
            return;
          }
          if (now) { now.stop(); }
          start(job);
        },
        current: function (job) { return now === job; }
      };
    },
    fromHere: function (body, search) { if (body.has('back')) { body.set('back', search.replace(/^\?/, '')); } }
  };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

  /* ---- the skills page: find one by typing */
  var find = document.querySelector('[data-find]');
  if (find) {
    var groups = Array.prototype.slice.call(document.querySelectorAll('#you-add ~ details'));
    find.parentNode.hidden = false;
    find.addEventListener('input', function () {
      var words = find.value.trim().toLowerCase(), n = 0;
      groups.forEach(function (g) {
        var hit = 0;
        g.querySelectorAll('li').forEach(function (li) { var on = !words || li.textContent.toLowerCase().indexOf(words) >= 0; li.hidden = !on; hit += on ? 1 : 0; });
        g.hidden = !hit; if (words) { g.open = hit > 0; } n += hit;
      });
      document.querySelector('[data-found]').textContent = !words ? '' : n ? n + (n === 1 ? ' skill' : ' skills') : 'Not in our list, so it cannot be compared yet.';
    });
    find.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); } });
  }

  var root = document.querySelector('[data-discover]');
  if (!root || !window.fetch || !window.DOMParser || !window.AbortController) { return; }
  var home = root.getAttribute('data-discover');
  var status = document.getElementById('disc-status');
  var shown = window.location.pathname + window.location.search;   // the address the page is drawn for
  var retry = null;
  root.classList.add('is-live');

  function sideBySide() { return getComputedStyle(document.getElementById('disc-list') || root).display !== 'none' && root.clientWidth >= 736; }

  /* ---- tabs of the open opportunity: links to its parts, shown one at a time */
  function tabs(keep) {
    var bar = root.querySelector('[data-tabs]');
    if (!bar || bar.hasAttribute('data-ready')) { return; }   // the same panel as before: it already listens
    bar.setAttribute('data-ready', '');
    bar.setAttribute('role', 'tablist');
    bar.setAttribute('aria-label', 'About this opportunity');
    var links = Array.prototype.slice.call(bar.querySelectorAll('a'));
    links.forEach(function (a) {
      var panel = document.getElementById(a.hash.slice(1));
      a.setAttribute('role', 'tab');
      a.id = 'tab-' + a.hash.slice(1);
      a.setAttribute('aria-controls', a.hash.slice(1));
      panel.setAttribute('role', 'tabpanel');
      panel.removeAttribute('aria-label');
      panel.setAttribute('aria-labelledby', a.id);
      panel.tabIndex = 0;
    });
    show(links.filter(function (a) { return a.hash === keep; })[0] || links[0], false);
    function show(link, focus) {
      links.forEach(function (a) {
        var on = a === link;
        a.setAttribute('aria-selected', String(on));
        a.tabIndex = on ? 0 : -1;
        document.getElementById(a.hash.slice(1)).hidden = !on;
      });
      var body = root.querySelector('.disc-open-body');
      if (body && focus !== false) { body.scrollTop = 0; }
      if (focus) { link.focus(); }
    }
    bar.addEventListener('click', function (e) {
      var a = e.target.closest('a');
      if (a) { e.preventDefault(); show(a, true); }
    });
    bar.addEventListener('keydown', function (e) {
      var i = links.indexOf(document.activeElement);
      var to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: links.length - 1 }[e.key];
      if (i < 0 || to === undefined) { return; }
      e.preventDefault();
      show(links[(to + links.length) % links.length], true);
    });
  }

  function copyButton() {
    if (!navigator.clipboard) { return; }
    root.querySelectorAll('[data-copy], [data-copy-from]').forEach(function (b) {
      if (b.hasAttribute('data-ready')) { return; }
      b.setAttribute('data-ready', '');
      b.hidden = false;
      b.addEventListener('click', function () {
        var from = document.getElementById(b.getAttribute('data-copy-from') || '');
        navigator.clipboard.writeText(from ? from.value : b.getAttribute('data-copy')).then(function () {
          var words = b.querySelector('span'), old = words ? words.textContent : '';
          b.classList.add('is-on');
          if (words) { words.textContent = 'Copied'; }
          say(from ? 'Note copied.' : 'Link to the official posting copied.');
          setTimeout(function () { b.classList.remove('is-on'); if (words) { words.textContent = old; } }, 1600);
        });
      });
    });
  }

  /* one message in one place: fixed at the bottom, gone after a while unless the person is on it */
  var fading = 0;
  function fade() {
    var box = root.querySelector('[data-toast]');
    clearTimeout(fading);
    if (!box) { return; }
    fading = setTimeout(function () { if (box.matches(':hover') || box.contains(document.activeElement)) { fade(); } else { box.remove(); } }, 8000);
  }
  var cameFrom = '';

  function toast(words, href, link) {
    var old = root.querySelector('[data-toast]'), box = document.createElement('div'), p = document.createElement('p');
    if (old) { old.remove(); }
    box.className = 'disc-toast'; box.setAttribute('data-toast', ''); p.textContent = words + (href ? ' ' : ''); box.appendChild(p);
    if (href) { var a = document.createElement('a'); a.href = href; a.textContent = link; p.appendChild(a); }
    root.appendChild(box); say(words); fade();
  }

  function say(words) { if (status) { status.textContent = ''; setTimeout(function () { status.textContent = words; }, 30); } }

  /* what went wrong: with a way to try again, or with where to go when trying again would not help */
  function failed(again, words, where) {
    var box = document.getElementById('disc-failed');
    retry = again;
    cameFrom = document.activeElement && document.activeElement.id || '';
    if (!box) { return; }
    var said = box.querySelector('p'), button = box.querySelector('[data-retry]'), link = box.querySelector('[data-where]');
    if (!box.hasAttribute('data-words')) { box.setAttribute('data-words', said.textContent); }
    said.textContent = words || box.getAttribute('data-words');
    button.hidden = !again;
    link.hidden = !where;
    if (where) { link.setAttribute('href', where); }
    box.hidden = false;
    (again ? button : where ? link : box).focus();
  }

  function groupsOpen() {
    var open = {};
    root.querySelectorAll('details[data-group]').forEach(function (d) { open[d.getAttribute('data-group')] = d.open; });
    return open;
  }

  /* ---- one request, then the parts that changed */
  var line = api.line(load);
  function go(url, options) { options = options || {}; line.add({ url: url, options: options, change: !!options.body }); }

  function load(job) {
    var url = job.url, options = job.options, mine = new AbortController();
    job.stop = function () { mine.abort(); };
    var box = document.getElementById('disc-failed');
    if (box) { box.hidden = true; }
    root.setAttribute('aria-busy', 'true');
    var init = { signal: mine.signal, credentials: 'same-origin', headers: { Accept: 'text/html' } };
    if (options.body) { init.method = 'POST'; init.body = options.body; }
    return fetch(url, init).then(function (answer) {
      var there = new URL(answer.url);
      if (job.change && (answer.headers.get('Content-Type') || '').indexOf('json') >= 0) {   // not allowed now, and why
        return answer.json().then(function (why) { throw { say: why.message || 'That was not saved.', where: /^\/[^\/\\]/.test(why.url || '') ? why.url : '' }; });
      }
      if (answer.status >= 500) { throw { say: job.change ? 'That was not saved. Something went wrong on our side.' : 'That did not load. Something went wrong on our side.', again: true }; }
      if (!answer.ok || there.pathname !== home) { throw new Error('open it'); }
      return answer.text().then(function (text) { return { text: text, url: there.pathname + there.search }; });
    }).then(function (got) {
      if (!line.current(job)) { return; }
      var next = new DOMParser().parseFromString(got.text, 'text/html').querySelector('[data-discover]');
      if (!next) { throw new Error('open it'); }
      document.title = next.ownerDocument.title;
      swap(next, options);
      if (options.push !== false) { history.pushState({ discover: true }, '', got.url); }
      shown = window.location.pathname + window.location.search;
      root.removeAttribute('aria-busy');
    }).catch(function (error) {
      if (error.name === 'AbortError' || !line.current(job)) { return; }
      root.removeAttribute('aria-busy');
      var again = function () { go(url, options); };
      document.querySelectorAll('form[data-filters]').forEach(function (f) { f.reset(); });   // the boxes say what the list shows
      if (error.say) { failed(error.again ? again : null, error.say, error.where); return; }
      if (error.message !== 'open it') { failed(again, job.change ? 'That was not saved. Check your connection.' : ''); return; }
      if (options.body) { window.location.reload(); } else { window.location.href = url; }
    });
  }

  function swap(next, options) {
    var active = document.activeElement;
    var focusId = active && root.contains(active) ? active.id : '';
    options.held = options.held || active && root.contains(active) && active !== root;
    var typed = document.getElementById('disc-q');
    var changed = typed && typed.value !== typed.defaultValue && !options.searched;   // typed but not searched yet: kept
    var draft = typed && !options.back && (active === typed || changed) ? { value: typed.value, at: active === typed ? typed.selectionStart : -1 } : null;
    var place = focusId.replace(/\d+$/, '');
    var groups = groupsOpen();
    var tab = root.querySelector('[data-tabs] [aria-selected=true]');
    var before = root.querySelector('#disc-open-h');
    var filters = document.getElementById('disc-filters');
    var scroll = filters ? filters.scrollTop : 0;
    next.querySelectorAll('[data-part]').forEach(function (part) {
      var old = document.getElementById(part.id);
      if (old && !(options.only && options.only.indexOf(part.id) < 0)) { old.replaceWith(document.importNode(part, true)); }
    });
    root.classList.toggle('has-pick', next.classList.contains('has-pick'));
    if (root.classList.contains('is-filtering')) { cover(true); }   // what was drawn anew is still behind the open filters
    root.querySelectorAll('details[data-group]').forEach(function (d) {
      var key = d.getAttribute('data-group');
      if (key in groups) { d.open = groups[key] || d.open && !(key in groups); }
    });
    if (document.getElementById('disc-filters')) { document.getElementById('disc-filters').scrollTop = scroll; }
    var after = root.querySelector('#disc-open-h');
    var same = before && after && before.textContent === after.textContent;
    tabs(same && tab ? tab.hash : '');
    copyButton();
    if (draft) {
      typed = document.getElementById('disc-q');
      typed.value = draft.value;
      if (draft.at >= 0) { typed.focus(); typed.setSelectionRange(draft.at, draft.at); }
    }
    var target = options.focus ? root.querySelector(options.focus) : focusId ? document.getElementById(focusId) : null;
    if (!target && /^(skill|chip)-$/.test(place)) {   // the one removed was the last of its kind: go to the one before it
      var others = root.querySelectorAll('[id^="' + place + '"]');
      target = others[others.length - 1] || null;
    }
    if (!target && /^add-/.test(focusId || '')) { target = root.querySelector('.disc-fit'); if (target) { target.tabIndex = -1; } }   // "I know R": to what the person has now
    if (!target && (focusId || active && active.id === '' && options.held)) { target = document.getElementById('disc-count'); }
    if (target && !(draft && draft.at >= 0)) {
      target.focus({ preventScroll: true });
      var at = target.getBoundingClientRect();
      if (options.focus && (at.top < 72 || at.bottom > window.innerHeight - 24)) { target.scrollIntoView({ block: 'start' }); }
    }
    var count = document.getElementById('disc-count');
    var told = options.body && next.querySelector('[data-toast]');
    if (told && options.only && options.only.indexOf('disc-top') < 0) { toast(told.getAttribute('data-say')); return; }
    fade();
    say(told ? told.getAttribute('data-say') : options.say === 'open' && after ? after.textContent + ' is open.' : count ? count.getAttribute('data-say') : '');
  }

  function formUrl(form) {
    var pairs = [];
    new FormData(form).forEach(function (v, k) { if (v !== '') { pairs.push(encodeURIComponent(k) + '=' + encodeURIComponent(v)); } });
    return form.getAttribute('action') + (pairs.length ? '?' + pairs.join('&') : '');
  }

  /* ---- presses */
  root.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) { return; }
    var a = e.target.closest('a[href]');
    if (a && a.hasAttribute('data-open-filters')) { e.preventDefault(); openFilters(true); return; }
    if (a && a.hasAttribute('data-pick') && sideBySide()) {
      e.preventDefault();
      // opened from the keyboard: go to what was opened (Escape comes back to the row)
      go(a.getAttribute('href'), { only: ['disc-list', 'disc-open'], say: 'open', focus: e.detail === 0 ? '#disc-open-h' : '' });
      return;
    }
    if (a && a.hasAttribute('data-swap')) {
      e.preventDefault();
      var stay = a.getAttribute('data-swap') === 'stay';
      var last = stay ? root.querySelectorAll('[data-rows] > li').length : 0;
      go(a.getAttribute('href'), stay ? { only: ['disc-list'], focus: '[data-rows] > li:nth-child(' + (last + 1) + ') .disc-row-title' } : { focus: '#disc-count' });
      return;
    }
    if (e.target.closest('[data-done]')) { openFilters(false); }
    if (e.target.closest('[data-retry]') && retry) { retry(); (document.getElementById(cameFrom) || document.getElementById('disc-count')).focus({ preventScroll: true }); }
  });

  root.addEventListener('change', function (e) {
    var form = e.target.form;
    if (form && form.hasAttribute('data-filters')) { go(formUrl(form)); }
    if (form && form.hasAttribute('data-auto')) { send(form, null, ['disc-list']); }
  });

  root.addEventListener('submit', function (e) {
    var form = e.target;
    if (form.hasAttribute('data-go')) {
      e.preventDefault();
      go(formUrl(form), { focus: '#disc-count', searched: true });
    } else if (form.hasAttribute('data-filters')) {
      e.preventDefault();
      go(formUrl(form));
    } else if (form.hasAttribute('data-auto')) {
      e.preventDefault();
      send(form, null, ['disc-list']);
    } else if (form.hasAttribute('data-add')) {
      e.preventDefault();
      fetch(form.getAttribute('action'), { method: 'POST', credentials: 'same-origin', body: new URLSearchParams(new FormData(form)) }).then(function (answer) {
        if (!answer.ok) { throw new Error(); }
        toast(form.getAttribute('data-add'), answer.url, 'See calendar');
      }).catch(function () { failed(null, 'That was not added. Try again in a moment.'); });
    } else if (form.hasAttribute('data-swap')) {
      e.preventDefault();
      send(form, e.submitter);
    }
  });

  function send(form, by, only) {
    var body = new URLSearchParams(new FormData(form));
    if (by && by.name) { body.set(by.name, by.value); }
    api.fromHere(body, window.location.search);
    go(form.getAttribute('action'), { body: body, push: false, only: only });
  }

  window.addEventListener('popstate', function () {
    var there = window.location.pathname + window.location.search;
    if (there !== shown) { go(there, { push: false, back: true }); }   // the same address with another # is only a jump on this page
  });

  /* ---- up and down move through the results */
  root.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && e.target.closest('#disc-open') && sideBySide()) {
      var row = root.querySelector('[data-rows] [aria-current=true]');
      if (row) { row.focus(); row.closest('li').scrollIntoView({ block: 'nearest' }); }
      return;
    }
    if ((e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || !e.target.closest('[data-rows]')) { return; }
    var all = Array.prototype.slice.call(root.querySelectorAll('[data-rows] .disc-row-title'));
    var here = e.target.closest('li').querySelector('.disc-row-title');
    var to = all[all.indexOf(here) + (e.key === 'ArrowDown' ? 1 : -1)];
    if (to) { e.preventDefault(); to.focus(); to.closest('li').scrollIntoView({ block: 'nearest' }); }
  });

  /* ---- on a narrow page the filters cover it, and Tab stays inside them */
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && root.classList.contains('is-filtering')) { openFilters(false); } });
  function cover(open) {
    document.documentElement.style.overflow = open ? 'hidden' : '';
    [root.querySelector('.disc-top'), document.getElementById('disc-list'), document.getElementById('disc-open'), document.getElementById('disc-foot'),
      document.querySelector('.ui-topbar'), document.querySelector('.ui-side'), document.querySelector('.ui-foot'), document.querySelector('.ui-trail')].forEach(function (el) { if (el) { el.inert = open; } });
  }
  function openFilters(open) {
    root.classList.toggle('is-filtering', open);
    cover(open);
    var to = open ? document.getElementById('disc-filters-h') : root.querySelector('[data-open-filters]');
    if (to) { to.focus({ preventScroll: open }); }
  }
  // when the page grows wide enough to show the filters beside the list, they are no longer a cover: let the rest go
  if (window.ResizeObserver) {
    new ResizeObserver(function () {
      var panel = document.getElementById('disc-filters');
      if (root.classList.contains('is-filtering') && panel && getComputedStyle(panel).position !== 'fixed') { openFilters(false); }
    }).observe(root);
  }

  tabs('');
  copyButton();
  fade();
}());
