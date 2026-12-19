/* Business profile pages (2026-12-19): warn before leaving a changed form, and filter long lists of customer types.
   Everything works without it. */
(function () {
  "use strict";
  document.querySelectorAll("form[data-guard]").forEach(function (form) {
    var dirty = false, status = form.querySelector("[data-dirty]");
    form.addEventListener("input", function () {
      dirty = true;
      if (status) { status.textContent = "Unsaved changes"; }
    });
    form.addEventListener("submit", function () { dirty = false; });
    window.addEventListener("beforeunload", function (event) {
      if (dirty) { event.preventDefault(); event.returnValue = ""; }
    });
  });
  document.querySelectorAll("[data-filter]").forEach(function (box) {
    var list = document.getElementById(box.getAttribute("data-filter"));
    if (!list) { return; }
    box.hidden = false;
    box.addEventListener("input", function () {
      var q = box.value.trim().toLowerCase(), shown = 0;
      list.querySelectorAll("[data-name]").forEach(function (item) {
        var hit = !q || item.getAttribute("data-name").indexOf(q) !== -1;
        item.hidden = !hit;
        if (hit) { shown += 1; }
      });
      var out = document.getElementById(box.getAttribute("data-filter") + "-count");
      if (out) { out.textContent = q ? shown + " matching" : ""; }
    });
  });
}());
