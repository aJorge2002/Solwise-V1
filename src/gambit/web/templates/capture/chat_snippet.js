/* Solwise website chat: adds a chat bubble that opens the business's chat window. */
(function () {
  if (window.__solwiseChat) { return; }
  window.__solwiseChat = true;
  var src = {{ src|safe }};
  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("aria-label", "Chat with us");
  button.textContent = "Chat";
  button.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:2147483000;border:0;border-radius:999px;" +
    "padding:14px 20px;font:600 15px/1 system-ui,sans-serif;background:#1d4ed8;color:#fff;cursor:pointer;" +
    "box-shadow:0 6px 20px rgba(0,0,0,.25)";
  var frame = null;
  button.addEventListener("click", function () {
    if (!frame) {
      frame = document.createElement("iframe");
      frame.src = src;
      frame.title = "Chat";
      frame.style.cssText = "position:fixed;right:20px;bottom:80px;z-index:2147483000;width:min(360px,calc(100vw - 40px));" +
        "height:min(520px,calc(100vh - 120px));border:1px solid #d4d4d8;border-radius:14px;background:#fff;" +
        "box-shadow:0 10px 30px rgba(0,0,0,.25)";
      document.body.appendChild(frame);
      button.textContent = "Close";
      return;
    }
    var open = frame.style.display !== "none";
    frame.style.display = open ? "none" : "block";
    button.textContent = open ? "Chat" : "Close";
  });
  document.body.appendChild(button);
})();
