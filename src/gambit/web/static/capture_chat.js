/* Website chat window (2026-11-23, project 4). Sends the visitor's messages, asks every 4 seconds for replies (read only) while
   open, and asks once for an email or phone. The visitor's token stays in this window's own storage. */
(function () {
  "use strict";
  var root = document.getElementById("chat");
  if (!root) { return; }
  var base = root.getAttribute("data-base");
  var stamp = root.getAttribute("data-t") || "";   /* the page's signed time: needed to start a new chat */
  var log = document.getElementById("log");
  var send = document.getElementById("send");
  var details = document.getElementById("details");
  var problem = document.getElementById("problem");
  var key = "solwise-chat:" + base;
  var token = "";
  var last = 0;
  try { token = window.localStorage.getItem(key) || ""; } catch (e) { token = ""; }

  function show(text, direction) {
    var li = document.createElement("li");
    li.className = "ui-msg " + (direction === "in" ? "ui-msg--in" : "ui-msg--out");   /* UI revamp 5: ui.css classes */
    li.textContent = text;
    log.appendChild(li);
    log.scrollTop = log.scrollHeight;
  }
  function say(text) {
    problem.textContent = text || "";
    problem.hidden = !text;
  }
  function remember(value) {
    token = value;
    try { window.localStorage.setItem(key, value); } catch (e) { /* private window: this chat lasts until it closes */ }
  }
  function post(path, body) {
    return fetch(base + path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
      .then(function (r) { return r.json().then(function (data) { return {ok: r.ok, data: data}; }); });
  }
  function poll() {
    if (!token) { return; }
    fetch(base + "/poll?token=" + encodeURIComponent(token) + "&after=" + last)
      .then(function (r) { return r.json(); })
      .then(function (data) {
        (data.messages || []).forEach(function (m) {
          if (m.id > last) { last = m.id; show(m.body, m.direction); }
        });
      })
      .catch(function () { /* try again on the next tick */ });
  }
  function freshStamp() {   /* review R6: read a new signed time from this window's own address, as a reload would */
    return fetch(base).then(function (r) { return r.text(); }).then(function (page) {
      var found = /data-t="([^"]+)"/.exec(page);
      if (found) { stamp = found[1]; }
      return !!found;
    });
  }
  function sendText(box, text, retried) {
    post("/send", {token: token, body: text, t: stamp}).then(function (res) {
      if (!res.ok && res.data.code === "stale" && !retried) {   /* the window was open over 2 hours: refresh once */
        freshStamp().then(function (ok) {
          /* a token made just now is refused as too new (2 seconds), so wait a little before sending again */
          if (ok) { setTimeout(function () { sendText(box, text, true); }, 2500); } else { say(res.data.error); }
        }).catch(function () { say(res.data.error); });
        return;
      }
      if (!res.ok) { say(res.data.error || "Your message did not go through. Try again."); return; }
      say("");
      remember(res.data.token);
      box.value = "";
      poll();
      if (details.hidden && !details.getAttribute("data-done")) { details.hidden = false; }
    }).catch(function () { say("Your message did not go through. Try again."); });
  }
  send.addEventListener("submit", function (event) {
    event.preventDefault();
    var box = send.querySelector("textarea");
    var text = box.value.trim();
    if (!text) { return; }
    sendText(box, text, false);
  });
  details.addEventListener("submit", function (event) {
    event.preventDefault();
    var value = details.querySelector("[name=contact]").value.trim();
    var body = {token: token, name: details.querySelector("[name=name]").value.trim()};
    if (value.indexOf("@") > 0) { body.email = value; } else { body.phone = value; }
    post("/details", body).then(function (res) {
      if (!res.ok) { say(res.data.error || "That did not work. Check it and try again."); return; }
      say("");
      details.hidden = true;
      details.setAttribute("data-done", "1");
      show("Thanks, we will reach you there if you leave.", "out");
    });
  });
  poll();
  window.setInterval(function () { if (!document.hidden) { poll(); } }, 4000);
})();
