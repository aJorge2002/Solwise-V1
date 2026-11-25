/* 2026-11-08 onboarding: small helpers on top of plain forms that work without them. A suggestion chip fills the
   editable answer (never submits it); the heading takes focus after Continue; the final button says it is working. */
(function () {
  "use strict";
  document.addEventListener("click", function (event) {
    var chip = event.target.closest && event.target.closest("[data-ob-chip]");
    if (!chip) return;
    var box = document.querySelector("[data-ob-chip-target]");
    if (!box) return;
    box.value = chip.getAttribute("data-ob-chip");
    box.focus();
    box.setSelectionRange(box.value.length, box.value.length);
  });

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form.matches || !form.matches("form[data-ob-final], form[data-ob-site]")) return;
    if (form.dataset.sent) { event.preventDefault(); return; }
    form.dataset.sent = "1";
    var button = form.querySelector("[data-ob-submit]");
    var url = form.querySelector("#website_url");
    var busy = form.matches("form[data-ob-site]") ? (url && url.value.trim() ? "Reading your site…" : "Continuing…") : "Creating your brief…";
    if (button) { button.setAttribute("aria-disabled", "true"); button.textContent = busy; }
  });

  document.addEventListener("DOMContentLoaded", function () {
    var rail = document.querySelector(".ob-rail-box");   // on narrow screens the question comes first; context is one tap away
    if (rail && window.matchMedia && window.matchMedia("(max-width: 1023px)").matches) rail.open = false;
    var heading = document.querySelector("[data-ob-heading]");
    if (heading && document.referrer && document.referrer.indexOf("/get-started") !== -1) heading.focus({ preventScroll: true });
  });
})();
