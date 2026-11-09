/* 2026-11-08 billing pages: a checkout button works once per click, and the return page waits (bounded) for the
   server to confirm the subscription from Stripe. Without JavaScript the pages still work: refresh shows the state. */
(function () {
  "use strict";

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form.matches || !form.matches("form[data-once]")) return;
    if (form.dataset.sent) { event.preventDefault(); return; }
    form.dataset.sent = "1";
    var button = form.querySelector("button[type=submit]");
    if (button) { button.setAttribute("aria-disabled", "true"); button.textContent = "Opening secure checkout…"; }
  });

  function confirmSubscription(box) {
    if (box.hasAttribute("data-done")) return;
    var url = box.getAttribute("data-billing-confirm");
    var tries = 0, maxTries = 20, delay = 2000;
    function show(name) {
      ["br-pending", "br-slow", "br-done"].forEach(function (cls) {
        var part = box.querySelector("." + cls);
        if (part) part.hidden = cls !== name;
      });
    }
    function check() {
      tries += 1;
      fetch(url, { credentials: "same-origin", headers: { "Accept": "application/json" }, cache: "no-store" })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (data) {
          if (data && data.active) { show("br-done"); return; }
          if (tries >= maxTries) { show("br-slow"); return; }
          window.setTimeout(check, delay);
        })
        .catch(function () {
          if (tries >= maxTries) { show("br-slow"); return; }
          window.setTimeout(check, delay);
        });
    }
    window.setTimeout(check, 1200);
  }

  // Monthly / Yearly: switch in place (the links still work without scripts) and keep the choice in the address.
  document.addEventListener("click", function (event) {
    var choice = event.target.closest && event.target.closest("[data-billing-choice]");
    if (!choice) return;
    var page = document.querySelector("[data-billing]");
    if (!page) return;
    event.preventDefault();
    var value = choice.getAttribute("data-billing-choice");
    page.setAttribute("data-billing", value);
    document.querySelectorAll("[data-billing-choice]").forEach(function (b) {
      b.setAttribute("aria-pressed", b === choice ? "true" : "false");
    });
    if (window.history && history.replaceState) {
      var url = new URL(window.location.href);
      url.searchParams.set("billing", value);
      history.replaceState(null, "", url.toString());
    }
  });

  document.addEventListener("DOMContentLoaded", function () {
    var box = document.querySelector("[data-billing-confirm]");
    if (box) confirmSubscription(box);
  });
})();
