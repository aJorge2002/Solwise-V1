/* gambit. shell behaviour: theme choice, collapsible sidebar and the mobile navigation drawer.
   Preferences live in localStorage; every access is guarded so private windows still work. */
(function () {
  'use strict';
  var root = document.documentElement;
  var darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
  var mobileQuery = window.matchMedia('(max-width: 900px)');
  var reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  function load(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function save(key, value) {
    try { if (value === null) { localStorage.removeItem(key); } else { localStorage.setItem(key, value); } } catch (e) {}
  }

  /* ---- theme: "system" follows the device; "light" and "dark" are explicit and persisted ---- */
  var themeButtons = document.querySelectorAll('[data-theme-choice]');

  function currentChoice() { return root.getAttribute('data-theme') || 'system'; }
  function isDark(choice) { return choice === 'dark' || (choice === 'system' && darkQuery.matches); }

  function syncThemeButtons() {
    var choice = currentChoice();
    themeButtons.forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.getAttribute('data-theme-choice') === choice));
    });
  }

  function applyTheme(choice) {
    if (choice === 'system') { root.removeAttribute('data-theme'); } else { root.setAttribute('data-theme', choice); }
    save('gambit.theme', choice === 'system' ? null : choice);
    syncThemeButtons();
  }

  function setTheme(choice, origin) {
    if (choice === currentChoice()) { return; }
    var visibleChange = isDark(choice) !== isDark(currentChoice());
    if (!visibleChange || reducedMotion.matches) { applyTheme(choice); return; }
    if (document.startViewTransition && origin) {
      // A circular reveal that grows from the button that was pressed.
      var box = origin.getBoundingClientRect();
      var x = box.left + box.width / 2;
      var y = box.top + box.height / 2;
      var radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
      var transition = document.startViewTransition(function () { applyTheme(choice); });
      transition.ready.then(function () {
        root.animate(
          { clipPath: ['circle(0 at ' + x + 'px ' + y + 'px)', 'circle(' + radius + 'px at ' + x + 'px ' + y + 'px)'] },
          { duration: 420, easing: 'cubic-bezier(.2,.7,.2,1)', pseudoElement: '::view-transition-new(root)' }
        );
      }).catch(function () {});
      return;
    }
    root.classList.add('theme-fade');
    applyTheme(choice);
    setTimeout(function () { root.classList.remove('theme-fade'); }, 320);
  }

  var order = ['system', 'light', 'dark'];
  themeButtons.forEach(function (button) {
    button.addEventListener('click', function () {
      var choice = button.getAttribute('data-theme-choice');
      // In the collapsed rail only the active choice is shown, so pressing it cycles.
      if (root.getAttribute('data-sidebar') === 'collapsed' && !mobileQuery.matches && choice === currentChoice()) {
        choice = order[(order.indexOf(choice) + 1) % order.length];
      }
      setTheme(choice, button);
    });
  });
  syncThemeButtons();

  /* ---- desktop sidebar: expanded or collapsed to an icon rail ---- */
  var collapseButton = document.querySelector('[data-sidebar-toggle]');

  function syncCollapse() {
    if (!collapseButton) { return; }
    var collapsed = root.getAttribute('data-sidebar') === 'collapsed';
    collapseButton.setAttribute('aria-expanded', String(!collapsed));
    collapseButton.setAttribute('aria-label', collapsed ? 'Expand sidebar' : 'Collapse sidebar');
  }

  if (collapseButton) {
    collapseButton.addEventListener('click', function () {
      var collapse = root.getAttribute('data-sidebar') !== 'collapsed';
      if (collapse) { root.setAttribute('data-sidebar', 'collapsed'); } else { root.removeAttribute('data-sidebar'); }
      save('gambit.sidebar', collapse ? 'collapsed' : null);
      syncCollapse();
    });
    syncCollapse();
  }

  /* ---- mobile drawer ---- */
  var sidebar = document.getElementById('sidebar');
  var openButton = document.querySelector('[data-nav-open]');
  var scrim = document.querySelector('.scrim');

  function drawerOpen() { return root.classList.contains('nav-open'); }

  function openDrawer() {
    root.classList.add('nav-open');
    scrim.hidden = false;
    openButton.setAttribute('aria-expanded', 'true');
    var first = sidebar.querySelector('.nav a');
    if (first) { first.focus(); }
  }

  function closeDrawer(restoreFocus) {
    if (!drawerOpen()) { return; }
    root.classList.remove('nav-open');
    scrim.hidden = true;
    openButton.setAttribute('aria-expanded', 'false');
    if (restoreFocus) { openButton.focus(); }
  }

  if (sidebar && openButton && scrim) {
    openButton.addEventListener('click', openDrawer);
    document.querySelectorAll('[data-nav-close]').forEach(function (el) {
      el.addEventListener('click', function () { closeDrawer(true); });
    });
    document.addEventListener('keydown', function (event) {
      if (!drawerOpen()) { return; }
      if (event.key === 'Escape') { closeDrawer(true); return; }
      if (event.key !== 'Tab') { return; }
      // Keep keyboard focus inside the open drawer.
      var focusable = Array.prototype.filter.call(
        sidebar.querySelectorAll('a[href], button:not([disabled])'),
        function (el) { return el.offsetParent !== null; }
      );
      if (!focusable.length) { return; }
      var first = focusable[0];
      var last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    });
    var onBreakpoint = function () { if (!mobileQuery.matches) { closeDrawer(false); } };
    if (mobileQuery.addEventListener) { mobileQuery.addEventListener('change', onBreakpoint); }
  }
})();

/* gambit. workspace behaviour: the unified Evidence / AI panel, finding filters, and keyboard search.
   Everything is progressive: without JavaScript, evidence links jump to the Evidence table. */
(function () {
  'use strict';
  var root = document.documentElement;
  var reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  /* ---- "/" focuses the company search, like most analytical tools ---- */
  var searchInput = document.querySelector('[data-search-input]');
  document.addEventListener('keydown', function (event) {
    if (event.key !== '/' || !searchInput || event.ctrlKey || event.metaKey || event.altKey) { return; }
    var active = document.activeElement;
    var tag = (active && active.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (active && active.isContentEditable)) { return; }
    event.preventDefault();
    searchInput.focus();
    searchInput.select();
  });

  /* ---- company results: arrow keys move between results; phones jump to the chosen preview ---- */
  var resultList = document.querySelector('[data-result-list]');
  if (resultList) {
    resultList.addEventListener('keydown', function (event) {
      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') { return; }
      var links = Array.prototype.slice.call(resultList.querySelectorAll('a'));
      var index = links.indexOf(document.activeElement);
      if (index < 0) { return; }
      event.preventDefault();
      links[Math.max(0, Math.min(links.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)))].focus();
    });
    var preview = document.querySelector('[data-preview]');
    if (preview && /[?&]select=/.test(location.search) && window.matchMedia('(max-width: 900px)').matches) {
      preview.scrollIntoView({ block: 'start' });
    }
  }

  /* ---- findings: filter by evidence classification ---- */
  var filterGroup = document.querySelector('[data-filter-group]');
  if (filterGroup) {
    var findings = document.querySelectorAll('.finding[data-classification]');
    var status = document.querySelector('[data-filter-status]');
    filterGroup.addEventListener('click', function (event) {
      var button = event.target.closest('[data-filter]');
      if (!button || button.disabled) { return; }
      var wanted = button.getAttribute('data-filter');
      filterGroup.querySelectorAll('[data-filter]').forEach(function (b) { b.setAttribute('aria-pressed', String(b === button)); });
      var shown = 0;
      findings.forEach(function (row) {
        var match = wanted === 'all' || row.getAttribute('data-classification') === wanted;
        row.hidden = !match;
        if (match) { shown += 1; }
      });
      if (status) { status.textContent = 'Showing ' + shown + ' finding' + (shown === 1 ? '' : 's') + '.'; }
    });
  }

  /* ---- jump to a finding (from priorities or evidence) and open it ---- */
  function revealFinding(id) {
    var row = document.getElementById(id);
    if (!row) { return false; }
    if (row.hidden && filterGroup) { filterGroup.querySelector('[data-filter="all"]').click(); }
    var details = row.querySelector('details');
    if (details) { details.open = true; }
    row.scrollIntoView({ block: 'start', behavior: reducedMotion.matches ? 'auto' : 'smooth' });
    row.classList.remove('is-flash');
    void row.offsetWidth;
    row.classList.add('is-flash');
    var summary = row.querySelector('summary');
    if (summary) { summary.focus({ preventScroll: true }); }
    return true;
  }

  // Highlight the workspace section in view.
  var navLinks = document.querySelectorAll('.ws-nav a');
  if (navLinks.length && 'IntersectionObserver' in window) {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) { return; }
        navLinks.forEach(function (a) { a.classList.toggle('is-active', a.getAttribute('href') === '#' + entry.target.id); });
      });
    }, { rootMargin: '-45% 0px -50% 0px' });
    document.querySelectorAll('.ws-section').forEach(function (section) { observer.observe(section); });
  }

  // 2026-10-16: the upload drop zone. Dropping or choosing files names them and, when Solwise saves on its own, sends them
  // straight away (the submit button stays for forms without data-auto-submit and when scripts are off).
  document.querySelectorAll('[data-dropzone]').forEach(function (form) {
    var zone = form.querySelector('.dropzone');
    var input = form.querySelector('input[type="file"]');
    var chosen = form.querySelector('[data-dropzone-chosen]');
    if (!zone || !input) { return; }
    form.classList.add('is-enhanced');
    var send = function () {
      var files = Array.prototype.map.call(input.files || [], function (f) { return f.name; });
      if (!files.length) { return; }
      if (chosen) { chosen.textContent = files.length === 1 ? files[0] : files.length + ' files: ' + files.join(', '); }
      if (form.hasAttribute('data-auto-submit')) {
        zone.classList.add('is-sending');
        if (chosen) { chosen.textContent = 'Reading ' + chosen.textContent + '…'; }
        if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
      }
    };
    ['dragenter', 'dragover'].forEach(function (name) {
      zone.addEventListener(name, function (event) { event.preventDefault(); zone.classList.add('is-over'); });
    });
    ['dragleave', 'drop'].forEach(function (name) {
      zone.addEventListener(name, function () { zone.classList.remove('is-over'); });
    });
    zone.addEventListener('drop', function (event) {
      event.preventDefault();
      if (event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files.length) {
        input.files = event.dataTransfer.files;
        send();
      }
    });
    input.addEventListener('change', send);
  });

  // A busy state for long-running forms, so a slow request is not sent twice.
  document.querySelectorAll('[data-busy-form]').forEach(function (form) {
    form.addEventListener('submit', function () {
      var button = form.querySelector('button[type="submit"]');
      if (button) { button.classList.add('is-busy'); button.disabled = true; }
    });
  });

  /* ---- the unified Evidence / AI panel ---- */
  var panel = document.querySelector('[data-inspector]');
  if (!panel) {
    document.addEventListener('click', function (event) {
      var link = event.target.closest('[data-open-finding]');
      if (link && revealFinding(link.getAttribute('data-open-finding'))) { event.preventDefault(); }
    });
    return;
  }
  var toggle = document.querySelector('[data-inspector-open]');
  var tabs = panel.querySelectorAll('[role="tab"]');
  var contextLabel = panel.querySelector('[data-inspector-context]');
  var aiContextLabel = panel.querySelector('[data-ai-context-label]');
  var items = panel.querySelectorAll('[data-ev-item]');
  var showAll = panel.querySelector('[data-evidence-all]');
  var companyName = aiContextLabel ? aiContextLabel.textContent : '';
  var sheetQuery = window.matchMedia('(max-width: 1279px)');  // overlay or full-screen: behave as a dialog
  var lastTrigger = null;

  function isOpen() { return !panel.hidden; }

  function selectTab(name, focusTab) {
    tabs.forEach(function (tab) {
      var on = tab.getAttribute('data-tab') === name;
      tab.setAttribute('aria-selected', String(on));
      tab.tabIndex = on ? 0 : -1;
      document.getElementById(tab.getAttribute('aria-controls')).hidden = !on;
      if (on && focusTab) { tab.focus(); }
    });
  }

  function showEvidence(id) {
    var found = false;
    items.forEach(function (item) {
      var match = !id || item.id === id;
      item.hidden = !match;
      if (match && id) { found = true; }
    });
    if (id && !found) { items.forEach(function (item) { item.hidden = false; }); }
    if (showAll) { showAll.hidden = !(id && found); }
    document.querySelectorAll('[data-evidence].is-current').forEach(function (el) { el.classList.remove('is-current'); });
    if (id && found) {
      document.querySelectorAll('[data-evidence="' + id + '"]').forEach(function (el) { el.classList.add('is-current'); });
    }
    var pane = document.getElementById('pane-evidence');
    if (pane) { pane.scrollTop = 0; }
  }

  function setContext(text) {
    if (contextLabel) { contextLabel.textContent = text || 'All evidence'; }
    if (aiContextLabel) { aiContextLabel.textContent = text ? companyName + ' — ' + text : companyName; }
  }

  function open(options) {
    var wasOpen = isOpen();
    lastTrigger = options.trigger || lastTrigger;
    selectTab(options.tab || 'evidence', false);
    if (options.tab !== 'ai') { showEvidence(options.evidence || null); }
    setContext(options.context || '');
    panel.hidden = false;
    root.classList.add('insp-open');
    var modal = sheetQuery.matches;
    if (modal) { panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true'); }
    else { panel.removeAttribute('role'); panel.removeAttribute('aria-modal'); }
    if (toggle) { toggle.setAttribute('aria-expanded', 'true'); }
    // Move focus into the panel so keyboard and screen-reader users land on what they asked for.
    if (!wasOpen || modal) {
      var target = panel.querySelector('[role="tab"][aria-selected="true"]');
      if (target) { target.focus({ preventScroll: true }); }
    }
  }

  function close() {
    if (!isOpen()) { return; }
    panel.hidden = true;
    root.classList.remove('insp-open');
    if (toggle) { toggle.setAttribute('aria-expanded', 'false'); }
    document.querySelectorAll('[data-evidence].is-current').forEach(function (el) { el.classList.remove('is-current'); });
    var back = lastTrigger && document.body.contains(lastTrigger) && lastTrigger.offsetParent !== null ? lastTrigger : toggle;
    if (back) { back.focus({ preventScroll: true }); }
  }

  document.addEventListener('click', function (event) {
    var evidence = event.target.closest('[data-evidence]');
    if (evidence) {
      event.preventDefault();
      open({ tab: 'evidence', evidence: evidence.getAttribute('data-evidence'), context: evidence.getAttribute('data-context'), trigger: evidence });
      return;
    }
    var ai = event.target.closest('[data-ai-context]');
    if (ai) {
      open({ tab: 'ai', context: ai.getAttribute('data-ai-context'), trigger: ai });
      return;
    }
    var findingLink = event.target.closest('[data-open-finding]');
    if (findingLink && revealFinding(findingLink.getAttribute('data-open-finding'))) {
      event.preventDefault();
      if (sheetQuery.matches && panel.contains(findingLink)) { lastTrigger = null; close(); revealFinding(findingLink.getAttribute('data-open-finding')); }
    }
  });

  if (toggle) {
    toggle.addEventListener('click', function () {
      if (isOpen()) { close(); } else { open({ tab: 'evidence', trigger: toggle }); }
    });
  }
  panel.querySelector('[data-inspector-close]').addEventListener('click', close);
  if (showAll) {
    showAll.addEventListener('click', function () { showEvidence(null); setContext(''); });
  }

  // ARIA tabs: arrow keys, Home and End move between Evidence and AI.
  panel.querySelector('[role="tablist"]').addEventListener('keydown', function (event) {
    if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].indexOf(event.key) < 0) { return; }
    event.preventDefault();
    var list = Array.prototype.slice.call(tabs);
    var index = list.indexOf(document.activeElement);
    if (event.key === 'Home') { index = 0; }
    else if (event.key === 'End') { index = list.length - 1; }
    else { index = (index + (event.key === 'ArrowRight' ? 1 : -1) + list.length) % list.length; }
    selectTab(list[index].getAttribute('data-tab'), true);
  });
  tabs.forEach(function (tab) {
    tab.addEventListener('click', function () { selectTab(tab.getAttribute('data-tab'), false); });
  });

  document.addEventListener('keydown', function (event) {
    if (!isOpen()) { return; }
    if (event.key === 'Escape' && !root.classList.contains('nav-open')) { close(); return; }
    if (event.key !== 'Tab' || !sheetQuery.matches) { return; }
    // As an overlay or full-screen sheet, keep keyboard focus inside the panel.
    var focusable = Array.prototype.filter.call(
      panel.querySelectorAll('a[href], button:not([disabled]), [tabindex="0"]'),
      function (el) { return el.offsetParent !== null; }
    );
    if (!focusable.length) { return; }
    var first = focusable[0];
    var last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  });

  // Crossing the breakpoint while open: re-evaluate whether the panel is a dialog.
  var onSheetChange = function () { if (isOpen()) { open({ tab: panel.querySelector('[aria-selected="true"]').getAttribute('data-tab') }); } };
  if (sheetQuery.addEventListener) { sheetQuery.addEventListener('change', onSheetChange); }
})();

/* 2026-10-18 redesign: "See evidence" opens its disclosure; "Ask about this report" opens an accessible dialog (native
   <dialog>: focus moves in, Escape closes, focus returns to the button). Without JavaScript the dialog's content is
   reachable through the #chat link, so nothing depends on this script. */
(function () {
  document.addEventListener('click', function (e) {
    var reveal = e.target.closest && e.target.closest('[data-reveal]');
    if (reveal) {
      var d = document.getElementById(reveal.getAttribute('data-reveal'));
      if (d && d.tagName === 'DETAILS') { d.open = true; }
    }
    var opener = e.target.closest && e.target.closest('[data-dialog-open]');
    if (opener) {
      var dlg = document.getElementById(opener.getAttribute('data-dialog-open'));
      if (dlg && typeof dlg.showModal === 'function') { e.preventDefault(); dlg.showModal(); dlg._opener = opener;
        var first = dlg.querySelector('textarea, input:not([type=hidden]), button'); if (first) { first.focus(); } }
    }
    var closer = e.target.closest && e.target.closest('[data-dialog-close]');
    if (closer) { var c = closer.closest('dialog'); if (c) { c.close(); } }
  });
  document.addEventListener('close', function (e) {
    if (e.target.tagName === 'DIALOG' && e.target._opener) { e.target._opener.focus(); }
  }, true);
  document.addEventListener('DOMContentLoaded', function () {
    // after asking, the page comes back at #chat or #chat-latest: reopen the dialog so the answer is in view
    if (/^#chat/.test(location.hash)) {
      var dlg = document.getElementById('ask-dialog');
      if (dlg && typeof dlg.showModal === 'function' && !dlg.open) { dlg.showModal(); var t = document.getElementById('chat-latest'); if (t) { t.focus(); } }
    }
  });
})();

/* destructive actions ask once more (the form still works without JavaScript, behind its own disclosure) */
document.addEventListener('submit', function (e) {
  var f = e.target;
  if (f.matches && f.matches('form.fin-delete, form[data-confirm]')) {
    var msg = f.getAttribute('data-confirm') || 'Delete this permanently? This cannot be undone.';
    if (!window.confirm(msg)) { e.preventDefault(); }
  }
}, true);

/* Sol can be minimised to a small tab; the choice is remembered on this device only */
(function () {
  function apply() { var s = document.getElementById('sol'); if (!s) { return; }
    try { s.classList.toggle('is-min', localStorage.getItem('sol-min') === '1'); } catch (e) {} }
  document.addEventListener('DOMContentLoaded', apply);
  document.addEventListener('click', function (e) {
    var min = e.target.closest && e.target.closest('[data-sol-min]');
    var back = e.target.closest && e.target.closest('[data-sol-restore]');
    if (!min && !back) { return; }
    try { localStorage.setItem('sol-min', min ? '1' : '0'); } catch (err) {}
    apply();
    var focus = document.getElementById(min ? 'sol' : 'sol-open'); if (focus && !min) { focus.focus(); }
    if (min) { var r = document.querySelector('[data-sol-restore]'); if (r) { r.focus(); } }
  });
})();

/* Stage 3 (2026-11-27): Find anything. Ctrl K (Cmd K) or the Search link opens the box; typing asks /agency/search
   (POST, so the words never reach an address); Arrow keys move, Enter opens, Escape closes. Without this script the
   Search link simply opens the Find page. */
(function () {
  var box = document.getElementById('fa-box');
  var field = document.getElementById('fa-q');
  var list = document.getElementById('fa-list');
  var status = document.getElementById('fa-status');
  if (!box || !field || !list || typeof box.showModal !== 'function') { return; }
  var openers = document.querySelectorAll('[data-find]');
  var results = [];
  var active = -1;
  var timer = null;
  var asked = 0;

  function open() {
    if (!box.open) { box.showModal(); }
    field.focus();
    field.select();
    if (!results.length) { ask(); }
  }

  function choose(index) {
    var options = list.querySelectorAll('[role="option"]');
    active = index;
    for (var i = 0; i < options.length; i++) {
      options[i].setAttribute('aria-selected', i === index ? 'true' : 'false');
    }
    if (index >= 0 && options[index]) {
      field.setAttribute('aria-activedescendant', options[index].id);
      options[index].scrollIntoView({ block: 'nearest' });
    } else {
      field.removeAttribute('aria-activedescendant');
    }
  }

  function show(found) {
    results = found;
    list.textContent = '';
    var group = '';
    var holder = list;
    found.forEach(function (r, i) {
      if (r.group !== group) {
        group = r.group;
        var wrap = document.createElement('li');
        wrap.setAttribute('role', 'none');
        var head = document.createElement('span');
        head.className = 'ui-side-group';
        head.id = 'fa-group-' + i;
        head.textContent = group;
        holder = document.createElement('ul');
        holder.className = 'ui-list';
        holder.setAttribute('role', 'group');
        holder.setAttribute('aria-labelledby', head.id);
        wrap.appendChild(head);
        wrap.appendChild(holder);
        list.appendChild(wrap);
      }
      var item = document.createElement('li');
      item.id = 'fa-option-' + i;
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', 'false');
      item.className = 'ui-row ui-find-option';
      var link = document.createElement('a');
      link.href = r.url;
      link.tabIndex = -1;
      link.textContent = r.label;
      var sub = document.createElement('span');
      sub.className = 'ui-note';
      sub.textContent = ' ' + r.sub;
      link.appendChild(sub);
      item.appendChild(link);
      item.addEventListener('mousedown', function (e) { e.preventDefault(); go(i); });
      holder.appendChild(item);
    });
    field.setAttribute('aria-expanded', found.length ? 'true' : 'false');
    status.textContent = found.length ? (found.length === 1 ? '1 result.' : found.length + ' results.') :
      (field.value.trim().length < 2 ? 'Type at least 2 letters.' : 'Nothing matches.');
    choose(found.length ? 0 : -1);
  }

  function ask() {
    var number = ++asked;
    var data = new FormData();
    data.append('csrf', box.getAttribute('data-csrf') || '');
    data.append('q', field.value);
    fetch(box.getAttribute('data-search') || '/agency/search', {
      method: 'POST', body: data, credentials: 'same-origin', headers: { 'Accept': 'application/json' }
    }).then(function (r) { return r.ok ? r.json() : { results: [] }; })
      .then(function (body) { if (number === asked) { show(body.results || []); } })
      .catch(function () { if (number === asked) { status.textContent = 'Search is not available right now.'; } });
  }

  function go(index) {
    var r = results[index];
    if (r) { window.location.href = r.url; }
  }

  openers.forEach(function (link) {
    link.addEventListener('click', function (e) { e.preventDefault(); open(); });
  });
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.isComposing && e.key && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      open();
    }
  });
  field.addEventListener('input', function () {
    results = []; active = -1;   /* review I2: Enter before the answer never opens an older result */
    field.removeAttribute('aria-activedescendant');
    clearTimeout(timer);
    timer = setTimeout(ask, 180);
  });
  field.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') { e.preventDefault(); choose(Math.min(results.length - 1, active + 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); choose(Math.max(0, active - 1)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (active >= 0) { go(active); } else { ask(); } }
  });
  box.addEventListener('click', function (e) { if (e.target === box) { box.close(); } });
  box.addEventListener('close', function () {
    field.setAttribute('aria-expanded', 'false');
    field.removeAttribute('aria-activedescendant');
  });
})();

// Native summary activation covers click, Enter and Space, even without this enhancement.
document.querySelectorAll('[data-places]').forEach(function (menu) {
  const button = menu.querySelector('summary');
  const panel = menu.querySelector('.ui-places-panel');
  let animation;

  function showCurrent() {
    const link = panel.querySelector('[aria-current="page"]');
    if (!link || !menu.offsetWidth) return;
    const scroller = panel;
    const bounds = scroller.getBoundingClientRect();
    const item = link.getBoundingClientRect();
    if (item.bottom > bounds.bottom || item.top < bounds.top) {
      scroller.scrollTop += item.top - bounds.top - bounds.height / 2;
    }
  }

  function toggle(open) {
    if (animation) animation.cancel();
    button.setAttribute('aria-expanded', String(open));
    if (open) menu.open = true;
    else button.focus();
    const duration = parseFloat(getComputedStyle(menu).getPropertyValue('--places-duration'));
    if (!duration || !panel.animate) {
      menu.open = open;
      if (open) showCurrent();
      return;
    }
    animation = panel.animate([
      {height: '0px', opacity: 0, transform: 'translateY(-5px)', overflow: 'hidden'},
      {height: getComputedStyle(panel).height, opacity: 1, transform: 'translateY(0)', overflow: 'hidden'}
    ], {duration, easing: 'ease-out', direction: open ? 'normal' : 'reverse'});
    animation.onfinish = function () {
      animation = null;
      menu.open = open;
      if (open) showCurrent();
    };
  }

  button.addEventListener('click', function (event) {
    event.preventDefault();
    toggle(button.getAttribute('aria-expanded') !== 'true');
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && menu.open && menu.offsetWidth) toggle(false);
  });
  document.addEventListener('click', function (event) {
    if (menu.open && menu.offsetWidth && !menu.contains(event.target)) toggle(false);
  });
  if (menu.open) showCurrent();
});
