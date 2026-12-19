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
  var provider = document.querySelector('select[name="provider_type"]');
  var other = document.getElementById("p-other");
  if (provider && other) {
    function syncProvider() {
      other.closest(".bp-field").hidden = provider.value !== "other";
      other.disabled = provider.value !== "other";
    }
    provider.addEventListener("change", syncProvider);
    syncProvider();
  }
  var suggestions = document.getElementById("sugg-form");
  if (suggestions) {
    function syncSelection() {
      var total = suggestions.querySelectorAll('input[name="category"]:checked').length;
      suggestions.querySelector("[data-count]").textContent = total ? total + " selected" : "Select the customer types you want to add.";
      suggestions.querySelectorAll("button").forEach(function (button) { button.disabled = !total; });
    }
    suggestions.addEventListener("change", syncSelection);
    syncSelection();
  }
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
