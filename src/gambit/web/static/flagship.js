/* Flagship homepage (2026-12-09): nav, signature demo, workflow signals, reveals, agent tabs.
   No network, no storage, no timers left running: the demo's clock is the CSS fill of the active step, so pausing the
   page (offscreen, hidden tab, user) pauses everything at once. */
(function () {
  "use strict";
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  var fineHover = window.matchMedia("(hover: hover) and (pointer: fine)");

  function ready(fn) { if (document.readyState !== "loading") fn(); else document.addEventListener("DOMContentLoaded", fn); }

  /* ------------------------------------------------------------ navigation */
  function initNav() {
    var nav = document.querySelector("[data-fx-nav]");
    if (!nav) return;
    var onScroll = function () { nav.classList.toggle("is-scrolled", window.scrollY > 8); };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });

    var dds = Array.prototype.slice.call(nav.querySelectorAll("[data-dd]"));
    var timers = new WeakMap();
    function set(dd, open) {
      var btn = dd.querySelector("button");
      if (open && !dd.classList.contains("is-open")) dd.setAttribute("data-opened", String(Date.now()));
      dd.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    }
    function closeAll(except) { dds.forEach(function (dd) { if (dd !== except) set(dd, false); }); }
    dds.forEach(function (dd) {
      var btn = dd.querySelector("button");
      btn.addEventListener("click", function () {
        // a click that lands just after hover opened the menu keeps it open instead of closing it again
        var fresh = Date.now() - Number(dd.getAttribute("data-opened") || 0) < 400;
        var open = !dd.classList.contains("is-open") || fresh;
        closeAll(dd); set(dd, open);
      });
      btn.addEventListener("keydown", function (e) {
        if (e.key === "ArrowDown") {
          e.preventDefault(); closeAll(dd); set(dd, true);
          var first = dd.querySelector(".fx-dd-link"); if (first) first.focus();
        }
      });
      dd.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && dd.classList.contains("is-open")) { set(dd, false); btn.focus(); }
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          var links = Array.prototype.slice.call(dd.querySelectorAll(".fx-dd-link"));
          var i = links.indexOf(document.activeElement);
          if (i < 0) return;
          e.preventDefault();
          links[(i + (e.key === "ArrowDown" ? 1 : links.length - 1)) % links.length].focus();
        }
      });
      dd.addEventListener("focusout", function (e) { if (!dd.contains(e.relatedTarget)) set(dd, false); });
      dd.addEventListener("mouseenter", function () {
        if (!fineHover.matches) return;
        clearTimeout(timers.get(dd));
        timers.set(dd, setTimeout(function () { closeAll(dd); set(dd, true); }, 70));
      });
      dd.addEventListener("mouseleave", function () {
        if (!fineHover.matches) return;
        clearTimeout(timers.get(dd));
        timers.set(dd, setTimeout(function () { set(dd, false); }, 140));
      });
    });
    document.addEventListener("click", function (e) { if (!nav.contains(e.target)) closeAll(); });

    var burger = nav.querySelector("[data-fx-burger]");
    var panel = nav.querySelector("[data-fx-mobile]");
    if (!burger || !panel) return;
    function setMobile(open) {
      nav.classList.toggle("is-open", open);
      burger.setAttribute("aria-expanded", open ? "true" : "false");
      burger.setAttribute("aria-label", open ? "Close menu" : "Open menu");
      document.documentElement.classList.toggle("fx-locked", open);
      if ("inert" in panel) panel.inert = !open;
      if (open) { var f = panel.querySelector("summary, a"); if (f) f.focus(); }
    }
    if ("inert" in panel) panel.inert = true;
    burger.addEventListener("click", function () { setMobile(burger.getAttribute("aria-expanded") !== "true"); });
    panel.addEventListener("click", function (e) { if (e.target.closest("a")) setMobile(false); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && nav.classList.contains("is-open")) { setMobile(false); burger.focus(); }
    });
    window.matchMedia("(min-width: 961px)").addEventListener("change", function (m) { if (m.matches) setMobile(false); });
  }

  /* ------------------------------------------------------------ signature demo */
  var LABELS = ["Discover", "Qualify", "Draft", "Review", "Client", "Invoice"];
  var SPOKEN = [
    "Step 1, Discover: prospects found around Riverside.",
    "Step 2, Qualify: Northgate Plumbing scores 9 of 10, with three sourced facts.",
    "Step 3, Draft: an email is written from that evidence.",
    "Step 4, Review: the draft waits for your OK, then is approved. Nothing is sent in this demo.",
    "Step 5, Client: the deal moves to Won.",
    "Step 6, Invoice: a monthly invoice is drafted and ready to send."
  ];

  function initDemo() {
    var demo = document.querySelector("[data-demo]");
    if (!demo) return;
    var steps = Array.prototype.slice.call(demo.querySelectorAll("[data-go]"));
    var rail = demo.querySelector(".fx-rail");
    var toggle = demo.querySelector("[data-demo-toggle]");
    var replay = demo.querySelector("[data-demo-replay]");
    var live = demo.querySelector("[data-demo-live]");
    var stage = 3, userPaused = false, visible = false, motion = !reduce.matches;

    function show(n, announce) {
      stage = n;
      demo.setAttribute("data-stage", String(n));
      steps.forEach(function (b, i) {
        if (i + 1 === n) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
        b.classList.toggle("is-done", i + 1 < n);
      });
      rail.setAttribute("data-label", "Step " + n + " of 6 · " + LABELS[n - 1]);
      if (announce && live) live.textContent = SPOKEN[n - 1];
    }
    function paint() {
      var paused = userPaused || !visible || document.hidden || !motion;
      if (paused) demo.setAttribute("data-paused", ""); else demo.removeAttribute("data-paused");
      toggle.setAttribute("aria-label", userPaused ? "Play demo" : "Pause demo");
    }
    function restart(n) {
      demo.classList.remove("is-running");
      show(n, false);
      void demo.offsetWidth;   // let the browser drop the old animations before they start again
      if (motion) demo.classList.add("is-running");
    }

    // the active step's fill is the clock: when it ends, move on
    demo.addEventListener("animationend", function (e) {
      if (e.animationName !== "fx-fill" || !e.target.closest(".fx-step[aria-current]")) return;
      restart(stage === 6 ? 1 : stage + 1);
    });
    steps.forEach(function (b) {
      b.addEventListener("click", function () {
        userPaused = true;   // the visitor takes over; motion never competes with them
        restart(Number(b.getAttribute("data-go")));
        if (live) live.textContent = SPOKEN[stage - 1];
        paint();
      });
    });
    toggle.addEventListener("click", function () { userPaused = !userPaused; paint(); });
    replay.addEventListener("click", function () { userPaused = false; restart(1); paint(); });

    function setMotion() {
      motion = !reduce.matches;
      toggle.hidden = replay.hidden = !motion;
      if (motion) restart(stage); else { demo.classList.remove("is-running"); }
      paint();
    }
    reduce.addEventListener("change", setMotion);
    document.addEventListener("visibilitychange", paint);
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) { visible = entries[0].isIntersecting; paint(); }, { threshold: 0.25 }).observe(demo);
    } else { visible = true; }

    // the markup's no-JS state is step 3; switch to step 1 without a visible crossfade
    demo.classList.add("fx-boot");
    if (motion) { show(1, false); } else { show(3, false); }
    setMotion();
    requestAnimationFrame(function () { requestAnimationFrame(function () { demo.classList.remove("fx-boot"); }); });
  }

  /* ------------------------------------------------------------ in-view helpers */
  function initInView() {
    if (!("IntersectionObserver" in window)) {
      document.querySelectorAll("[data-reveal]").forEach(function (el) { el.classList.add("is-in"); });
      return;
    }
    var reveal = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("is-in"); reveal.unobserve(e.target); } });
    }, { threshold: 0.2, rootMargin: "0px 0px -8% 0px" });
    document.querySelectorAll("[data-reveal]").forEach(function (el) { reveal.observe(el); });

    // looping motion only runs while it can be seen
    var liveIO = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { e.target.classList.toggle("is-live", e.isIntersecting && !document.hidden); });
    }, { threshold: 0.15 });
    document.querySelectorAll("[data-flow], .fx-close, .fx-hero").forEach(function (el) { liveIO.observe(el); });
  }

  /* ------------------------------------------------------------ agent tabs */
  function initAgent() {
    var root = document.querySelector("[data-agent]");
    if (!root) return;
    var tabs = Array.prototype.slice.call(root.querySelectorAll('[role="tab"]'));
    function select(tab, focus) {
      tabs.forEach(function (t) {
        var on = t === tab;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tab.focus();
    }
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function () { select(t, false); });
      t.addEventListener("keydown", function (e) {
        var j = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : null;
        if (j === null) return;
        e.preventDefault();
        select(tabs[(j + tabs.length) % tabs.length], true);
      });
    });
  }

  ready(function () { initNav(); initDemo(); initInView(); initAgent(); });
})();
