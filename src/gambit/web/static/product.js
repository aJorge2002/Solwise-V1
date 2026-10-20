/* solwise. product behaviours (2026-10-20 redesign), signed-in pages only. Everything still works without this file: the
   upload form posts normally, "Add reports" links go to the panel, "View evidence" links go to the full report.
   - an upload panel that is sending says so (no invented progress: only that Solwise is reading the files)
   - #add-reports opens the Add reports dialog when the page has one
   - after an upload, the "Just added" list takes focus so keyboard and screen-reader users land on the result */
(function () {
  'use strict';

  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form.matches || !form.matches('[data-upload-panel]')) { return; }
    var input = form.querySelector('input[type="file"]');
    var count = input && input.files ? input.files.length : 0;
    if (!count) { return; }
    form.classList.add('is-busy');
    var busy = form.querySelector('[data-upload-busy]');
    if (busy) {
      var strong = busy.querySelector('strong');
      if (strong) { strong.textContent = count === 1 ? 'Reading your report.' : 'Reading your ' + count + ' reports.'; }
      busy.hidden = false;
    }
  });

  function openAddReports() {
    var target = document.getElementById('add-reports');
    if (!target) { return false; }
    var drop = target.querySelector('input[type="file"]');
    if (target.tagName === 'DIALOG' && typeof target.showModal === 'function') {
      if (!target.open) { target.showModal(); }
    } else {
      target.scrollIntoView({ block: 'start' });   // the first-visit screen: the panel is on the page itself
    }
    if (drop) { drop.focus({ preventScroll: true }); }
    return true;
  }

  document.addEventListener('click', function (event) {
    var link = event.target.closest && event.target.closest('a[href$="#add-reports"], a[href$="#upload"]');
    if (link && openAddReports()) { event.preventDefault(); }
  });

  function onHash() {
    if (location.hash === '#add-reports' || location.hash === '#upload') { openAddReports(); }
    if (location.hash === '#just-added') {
      var added = document.getElementById('just-added');
      if (added) { window.scrollTo(0, 0); added.focus({ preventScroll: true }); }
    }
  }
  window.addEventListener('hashchange', onHash);
  window.addEventListener('load', function () { setTimeout(onHash, 0); });   // after the browser's own jump to the anchor

  /* a dialog's backdrop click closes it (the drawer covers the right side; clicking the dimmed page returns to it) */
  document.addEventListener('click', function (event) {
    var dialog = event.target;
    if (dialog.tagName === 'DIALOG' && dialog.classList.contains('drawer') && dialog.open) {
      var box = dialog.getBoundingClientRect();
      var inside = event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
      if (!inside) { dialog.close(); }
    }
  });
})();
