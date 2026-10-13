/* Sol, the helper character. Free answers come from /help/search (the fixed guide); the AI is one optional press of a button.
   No question text is ever stored in the browser. Everything is written with textContent, never as HTML. */
(function () {
  "use strict";
  var root = document.getElementById("sol");
  if (!root) { return; }
  var panel = document.getElementById("sol-panel");
  var opener = document.getElementById("sol-open");
  var log = document.getElementById("sol-log");
  var form = document.getElementById("sol-form");
  var input = document.getElementById("sol-input");
  var hello = document.getElementById("sol-hello");
  var signedIn = root.getAttribute("data-signed-in") === "yes";

  function say(text, who, title) {
    var p = document.createElement("p");
    p.className = "sol-msg " + (who === "me" ? "sol-me" : "sol-bot");
    if (title) {
      var strong = document.createElement("strong");
      strong.textContent = title;
      p.appendChild(strong);
    }
    p.appendChild(document.createTextNode(text));
    log.appendChild(p);
    log.scrollTop = log.scrollHeight;
    return p;
  }

  function addButton(label, handler, href) {
    var el = document.createElement(href ? "a" : "button");
    el.className = "sol-chip sol-action";
    el.textContent = label;
    if (href) { el.href = href; } else { el.type = "button"; el.addEventListener("click", handler); }
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
    return el;
  }

  function open() {
    panel.hidden = false;
    root.classList.add("is-open");
    opener.setAttribute("aria-expanded", "true");
    if (hello) { hello.hidden = true; }
    try { sessionStorage.setItem("sol-seen", "1"); } catch (e) { /* storage may be blocked */ }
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

  function askAi(question, thinking) {
    var body = new URLSearchParams();
    body.set("csrf", root.getAttribute("data-csrf"));
    body.set("question", question);
    thinking.textContent = "Let me think about that...";
    fetch(root.getAttribute("data-ask-url"), { method: "POST", body: body, credentials: "same-origin" })
      .then(function (response) { return response.json(); })
      .then(function (data) { thinking.textContent = data.text || "Sorry, I could not answer that one."; })
      .catch(function () { thinking.textContent = "Oops, I could not reach the AI. The guide on the Help page can still help."; });
  }

  function notSure(question) {
    say("Hmm, I am not sure about that one in my guide.", "bot");
    if (signedIn) {
      addButton("Ask the AI (uses 1 credit)", function (event) {
        event.currentTarget.remove();
        askAi(question, say("", "bot"));
      });
    } else {
      addButton("Sign in to ask the AI", null, root.getAttribute("data-login-url"));
    }
    addButton("Open the Help page", null, root.getAttribute("data-help-url"));
  }

  function ask(question) {
    question = (question || "").trim();
    if (!question) { return; }
    say(question, "me");
    fetch(root.getAttribute("data-search-url") + "?q=" + encodeURIComponent(question), { credentials: "same-origin" })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        var matches = data.matches || [];
        if (!matches.length) { notSure(question); return; }
        say(matches[0].a, "bot", matches[0].q);
        matches.slice(1).forEach(function (m) { addButton(m.q, function () { ask(m.q); }); });
      })
      .catch(function () { say("Oops, I lost my train of thought. Try again, or open the Help page.", "bot"); });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var value = input.value;
    input.value = "";
    ask(value);
  });
  Array.prototype.forEach.call(root.querySelectorAll("[data-sol-ask]"), function (chip) {
    chip.addEventListener("click", function () { if (panel.hidden) { open(); } ask(chip.getAttribute("data-sol-ask")); });
  });
})();
