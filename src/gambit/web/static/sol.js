/* Sol, the helper, on every page. Signed in: every typed question goes to the AI (the server checks the answer); suggestion chips
   marked "guide" are answered instantly from the fixed guide. Signed out: guide answers and a sign-in prompt. The pure helpers
   (blocksFor, pageHints) are exported for the Node tests; the rest runs only where #sol exists. Nothing is stored in the browser. */
(function () {
  "use strict";

  var SAFE_ID = /^[A-Za-z0-9_-]{1,80}$/;

  function blocksFor(data) {
    var blocks = [];
    if (!data || typeof data !== "object") { return blocks; }
    if (typeof data.text === "string" && data.text) { blocks.push({ kind: "text", text: data.text }); }
    // Solwise's own calculation (a profit bridge, the largest cost increases): code-written lines, shown as text
    (Array.isArray(data.sections) ? data.sections.slice(0, 3) : []).forEach(function (sec) {
      if (sec && Array.isArray(sec.lines) && sec.lines.length) {
        blocks.push({ kind: "section", title: String(sec.title || ""), lines: sec.lines.slice(0, 12).map(String) });
      }
    });
    var figures = Array.isArray(data.figures) ? data.figures.slice(0, 12) : [];
    if (figures.length) {
      blocks.push({ kind: "figures", items: figures.map(function (f) {
        return { label: String(f.subject || f.label || ""), period: String(f.period || ""), value: String(f.value || ""), how: String(f.formula || f.how || ""), source: String(f.source || "") };
      }) });
    }
    if (typeof data.next_step === "string" && data.next_step) { blocks.push({ kind: "next", text: data.next_step }); }
    (Array.isArray(data.links) ? data.links : []).forEach(function (l) {
      if (l && typeof l.url === "string" && l.url.charAt(0) === "/" && l.url.charAt(1) !== "/" && !/[\\\x00- ]/.test(l.url) && !/%(?:5c|2f|0[0-9a-f]|1[0-9a-f]|20)/i.test(l.url)) {
        blocks.push({ kind: "link", label: String(l.label || "Open"), url: l.url });
      }
    });
    return blocks;
  }

  function pageHints(loc) {
    var params = new URLSearchParams(loc.search || "");
    var hints = { path: String(loc.pathname || "").slice(0, 120) };
    var tab = params.get("tab");
    if (tab && /^[a-z]{1,20}$/.test(tab)) { hints.tab = tab; }
    var report = params.get("report");
    var onReport = /^\/financials\/reports\/([A-Za-z0-9_-]{1,80})\/?$/.exec(hints.path);
    if (onReport) { report = onReport[1]; }
    if (report && SAFE_ID.test(report)) { hints.report = report; }
    var sales = params.get("sales");
    var onSales = /^\/financials\/sales\/([A-Za-z0-9_-]{1,80})\/?$/.exec(hints.path);
    if (onSales) { sales = onSales[1]; }
    if (sales && SAFE_ID.test(sales)) { hints.sales = sales; }
    return hints;
  }

  // Suggestions help only before a conversation starts: never while the owner is typing, never once a question is
  // asked (tester feedback 2026-10-15: they covered the conversation and the box on a phone).
  function chipsVisible(typed, asked) {
    return !asked && !String(typed || "").trim();
  }

  var api = { blocksFor: blocksFor, pageHints: pageHints, chipsVisible: chipsVisible };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; }
  var root = typeof document !== "undefined" ? document.getElementById("sol") : null;
  if (!root) { return; }

  var panel = document.getElementById("sol-panel");
  var opener = document.getElementById("sol-open");
  var log = document.getElementById("sol-log");
  var form = document.getElementById("sol-form");
  var input = document.getElementById("sol-input");
  var hello = document.getElementById("sol-hello");
  var chipsBox = document.getElementById("sol-chips");
  var consentBox = document.getElementById("sol-consent");
  var clearButton = document.getElementById("sol-clear");
  var signedIn = root.getAttribute("data-signed-in") === "yes";
  var csrf = root.getAttribute("data-csrf") || "";
  var consented = false;
  var loaded = false;
  var pending = "";
  var loading = null;
  var busy = false;
  var asked = false;
  function updateChips() { chipsBox.hidden = !chipsVisible(input.value, asked); }
  function setBusy(value) {
    busy = value;
    form.querySelector("button").disabled = value;
    if (clearButton) { clearButton.disabled = value; }
    form.setAttribute("aria-busy", value ? "true" : "false");
  }
  function hintsForPage() {
    var hints = pageHints(window.location);
    ["report", "sales"].forEach(function (key) {
      var shown = root.getAttribute("data-" + key);
      if (shown && SAFE_ID.test(shown)) { hints[key] = shown; }
    });
    return hints;
  }
  function readJson(response) {
    if (response.redirected) { throw new Error("Sign in again to continue"); }
    return response.json();
  }

  function node(tag, className, text) {
    var el = document.createElement(tag);
    if (className) { el.className = className; }
    if (text !== undefined) { el.textContent = text; }
    return el;
  }
  function scroll() { log.scrollTop = log.scrollHeight; }
  function say(text, who) {
    var p = node("p", "sol-msg " + (who === "me" ? "sol-me" : "sol-bot"), text);
    log.appendChild(p);
    scroll();
    return p;
  }
  function action(label, handler, href) {
    var el = node(href ? "a" : "button", "sol-chip sol-action", label);
    if (href) { el.href = href; } else { el.type = "button"; el.addEventListener("click", handler); }
    log.appendChild(el);
    scroll();
    return el;
  }

  function answerNode(data) {
    var wrap = node("div", "sol-msg sol-bot");
    blocksFor(data).forEach(function (block) {
      if (block.kind === "text") { wrap.appendChild(node("p", "sol-text", block.text)); }
      else if (block.kind === "next") {
        var next = node("p", "sol-next");
        next.appendChild(node("strong", "", "Next: "));
        next.appendChild(document.createTextNode(block.text));
        wrap.appendChild(next);
      } else if (block.kind === "section") {
        var sec = node("div", "sol-section");
        if (block.title) { sec.appendChild(node("p", "sol-section-title", block.title)); }
        var lines = node("ul", "sol-figlist");
        block.lines.forEach(function (line) { lines.appendChild(node("li", "", line)); });
        sec.appendChild(lines);
        wrap.appendChild(sec);
      } else if (block.kind === "figures") {
        var details = node("details", "sol-figs");
        details.appendChild(node("summary", "", "Figures used"));
        var list = node("ul", "sol-figlist");
        block.items.forEach(function (item) {
          var li = node("li", "", item.label + (item.period ? " (" + item.period + "): " : ": ") + item.value);
          if (item.how) { li.appendChild(node("small", "sol-how", " " + item.how)); }
          if (item.source) { li.appendChild(node("small", "sol-how", " Source: " + item.source)); }
          list.appendChild(li);
        });
        details.appendChild(list);
        wrap.appendChild(details);
      } else if (block.kind === "link") {
        var a = node("a", "sol-chip sol-action", block.label);
        a.href = block.url;
        wrap.appendChild(a);
      }
    });
    return wrap;
  }

  function setChips(chips) {
    chipsBox.textContent = "";
    chips.forEach(function (chip) {
      var button = node("button", "sol-chip", chip.text);
      button.type = "button";
      button.setAttribute("data-sol-ask", chip.text);
      button.setAttribute("data-sol-kind", chip.kind === "ai" ? "ai" : "guide");
      chipsBox.appendChild(button);
    });
  }

  function open() {
    panel.hidden = false;
    root.classList.add("is-open");
    opener.setAttribute("aria-expanded", "true");
    if (hello) { hello.hidden = true; }
    try { sessionStorage.setItem("sol-seen", "1"); } catch (e) { /* storage may be blocked */ }
    if (signedIn && !loaded) { loadPanel(); }
    input.focus();
  }
  function close() {
    panel.hidden = true;
    root.classList.remove("is-open");
    opener.setAttribute("aria-expanded", "false");
    opener.focus();
  }
  opener.addEventListener("click", function () { if (panel.hidden) { open(); } else { close(); } });
  panel.querySelector("[data-sol-close]").addEventListener("click", close);
  document.addEventListener("keydown", function (event) { if (event.key === "Escape" && !panel.hidden) { close(); } });
  try {
    if (sessionStorage.getItem("sol-seen") === "1" && hello) { hello.hidden = true; }
    else if (hello) { setTimeout(function () { hello.hidden = true; }, 9000); }
  } catch (e) { /* storage may be blocked */ }

  function postForm(url, fields) {
    var body = new URLSearchParams();
    body.set("csrf", csrf);
    Object.keys(fields || {}).forEach(function (k) { body.set(k, fields[k]); });
    return fetch(url, { method: "POST", body: body, credentials: "same-origin" });
  }

  function loadPanel() {
    if (loading) { return loading; }
    loaded = true;
    setBusy(true);
    var hints = hintsForPage();
    var query = new URLSearchParams({ path: hints.path });
    if (hints.tab) { query.set("tab", hints.tab); }
    loading = fetch(root.getAttribute("data-panel-url") + "?" + query.toString(), { credentials: "same-origin" })
      .then(readJson)
      .then(function (data) {
        consented = !!data.consented;
        setChips(data.chips || []);
        if ((data.history || []).length) { asked = true; }
        updateChips();
        (data.history || []).forEach(function (item) {
          if (item.role === "me") { say(item.text, "me"); } else { log.appendChild(answerNode(item)); }
        });
        scroll();
        if (consentBox) { consentBox.hidden = consented; }
      })
      .catch(function () { loaded = false; say("I could not load our chat. Reopen Sol to try again, or use the Help guide.", "bot"); })
      .finally(function () { loading = null; setBusy(false); });
    return loading;
  }

  function askGuide(question, thenAi) {
    say(question, "me");
    fetch(root.getAttribute("data-search-url") + "?q=" + encodeURIComponent(question), { credentials: "same-origin" })
      .then(readJson)
      .then(function (data) {
        var matches = data.matches || [];
        if (matches.length) {
          var first = answerNode({ text: matches[0].a });
          first.insertBefore(node("strong", "sol-q", matches[0].q), first.firstChild);
          log.appendChild(first);
          matches.slice(1).forEach(function (m) { action(m.q, function () { askGuide(m.q); }); });
          scroll();
        } else if (signedIn && thenAi) { say("The guide does not cover that. I can check your figures if you ask it as a question below.", "bot"); input.value = question; }
        else {
          say("Sign in to ask about your saved figures. Until then, my guide has the basics.", "bot");
          action("Sign in", null, root.getAttribute("data-login-url"));
          action("Open the Help page", null, root.getAttribute("data-help-url"));
        }
      })
      .catch(function () { say("Oops, I lost my train of thought. Try again, or open the Help page.", "bot"); });
  }

  function sendToAi(question, showQuestion) {
    if (busy) { return; }
    setBusy(true);
    if (showQuestion !== false) { say(question, "me"); }
    var thinking = say("Let me look at your figures...", "bot");
    var fields = hintsForPage();
    fields.question = question;
    postForm(root.getAttribute("data-ask-url"), fields)
      .then(readJson)
      .then(function (data) {
        if (data.state !== "answered") { input.value = question; }
        if (data.state === "consent_needed") {
          consented = false;
          thinking.remove();
          pending = question;
          if (consentBox) { consentBox.hidden = false; }
          return;
        }
        thinking.parentNode.replaceChild(answerNode(data), thinking);
        scroll();
        if (data.state === "unavailable" || data.state === "failed") { action("Search the Help guide", function () { askGuide(question); }); }
      })
      .catch(function () { input.value = question; thinking.textContent = "I could not reach Sol. Your question is still in the box; try again or use the Help guide."; })
      .finally(function () { setBusy(false); input.focus(); });
  }

  function ask(question, kind) {
    question = (question || "").trim();
    if (!question) { return; }
    asked = true;
    updateChips();
    if (!signedIn) { askGuide(question, false); return; }
    if (loading) { loading.then(function () { if (loaded) { ask(question, kind); } else { input.value = question; } }); return; }
    if (busy) { return; }
    if (!loaded) { loadPanel().then(function () { if (loaded) { ask(question, kind); } else { input.value = question; } }); return; }
    if (kind === "guide") { askGuide(question, true); return; }
    if (!consented) { pending = question; if (consentBox) { consentBox.hidden = false; } return; }
    sendToAi(question, true);
  }

  if (consentBox) {
    document.getElementById("sol-consent-yes").addEventListener("click", function () {
      if (busy) { return; }
      setBusy(true);
      postForm(root.getAttribute("data-consent-url"), {}).then(readJson).then(function (data) {
        if (!data.ok) { throw new Error("Consent was not saved"); }
        setBusy(false);
        consented = true;
        consentBox.hidden = true;
        if (pending) { var q = pending; pending = ""; sendToAi(q, true); }
      }).catch(function () { setBusy(false); say("I could not save that agreement. Try again; nothing has been sent to the AI.", "bot"); });
    });
  }
  if (clearButton) {
    clearButton.addEventListener("click", function () {
      if (busy) { return; }
      setBusy(true);
      postForm(root.getAttribute("data-clear-url"), {}).then(readJson).then(function (data) {
        if (!data.ok) { throw new Error("Conversation was not cleared"); }
        pending = "";
        input.value = "";
        var keep = log.firstElementChild;
        log.textContent = "";
        if (keep) { log.appendChild(keep); }
        asked = false;
        updateChips();
      }).catch(function () { say("I could not clear our chat. Try again in a moment.", "bot"); })
        .finally(function () { setBusy(false); });
    });
  }

  input.addEventListener("input", updateChips);
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (busy && !loading) { return; }
    var value = input.value;
    input.value = "";
    ask(value, "ai");
  });
  chipsBox.addEventListener("click", function (event) {
    var chip = event.target.closest("[data-sol-ask]");
    if (!chip) { return; }
    if (panel.hidden) { open(); }
    ask(chip.getAttribute("data-sol-ask"), chip.getAttribute("data-sol-kind"));
  });
  // 2026-10-24: a question asked from the page itself (the Overview's follow-up box, "Ask about this" on a finding) opens
  // Sol and asks it, with the reports the page shows (data-report / data-sales). Without scripts they are plain links.
  document.addEventListener("click", function (event) {
    var link = event.target.closest("[data-sol-ask]");
    if (!link || root.contains(link)) { return; }
    event.preventDefault();
    if (panel.hidden) { open(); }
    ask(link.getAttribute("data-sol-ask"), link.getAttribute("data-sol-kind") || "ai");
  });
  document.addEventListener("submit", function (event) {
    var pageForm = event.target.closest("form[data-sol-form]");
    if (!pageForm) { return; }
    var field = pageForm.querySelector("[name=ask]");
    var value = field ? field.value.trim() : "";
    event.preventDefault();
    if (!value) { if (field) { field.focus(); } return; }
    field.value = "";
    if (panel.hidden) { open(); }
    ask(value, "ai");
  });
})();
