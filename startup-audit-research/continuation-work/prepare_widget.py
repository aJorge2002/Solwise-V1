"""Stage the existing plan's widget, then apply the verified continuation refinements."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
plan = Path('C:/Users/ajorg/Solwise V2/docs/superpowers/plans/2026-10-13-sol-everywhere-and-dashboard.md').read_text(encoding='utf-8')
task = plan.split('### Task 9:', 1)[1].split('### Task 10:', 1)[0]
template = re.search(r'```jinja\n(.*?)\n```', task, re.S).group(1)
javascript = max(re.findall(r'```js\n(.*?)\n```', task, re.S), key=len)
css = re.search(r'```css\n(.*?)\n```', task, re.S).group(1)
template = template.replace('{% if nav_user %}data-panel-url=', 'data-panel-url=').replace('url_for(\'sol_clear\') }}"{% endif %}>', 'url_for(\'sol_clear\') }}">')
template = template.replace('Ask me anything about your business or how Solwise works.', 'Ask about your figures or how Solwise works. I can explain a result, add figures or work out a percentage.')
template = template.replace('Every number I give you is checked against your figures.', 'Solwise calculates follow-up sums and percentages and shows the source figures. AI explanations may still need your review. Our last 20 messages are saved to your account until you clear them.')
template = template.replace('Got it</button>', 'Agree and continue</button>')
template = template.replace('Answers are checked against your numbers.', 'Calculation and source figures are shown. AI explanations may need review.')
template = template.replace('Sign in and Sol can answer anything about your own figures.', 'Guide help is free. Sign in to ask about your saved figures.')
template = template.replace('class="sol" data-signed-in=', 'class="sol" data-report="{{ report_id|default(report_arg|default(\'\')) }}" data-sales="{{ sales_arg|default(\'\') }}" data-signed-in=')
javascript = javascript.replace('String(f.label || "")', 'String(f.subject || f.label || "")')
javascript = javascript.replace('l.url.charAt(1) !== "/"', 'l.url.charAt(1) !== "/" && !/[\\\\\x00-\x20]/.test(l.url) && !/%(?:5c|2f|0[0-9a-f]|1[0-9a-f]|20)/i.test(l.url)')
javascript = javascript.replace('var onReport = /^\\/financials\\/reports\\/([A-Za-z0-9_-]{1,80})/.exec(hints.path);', 'var onReport = /^\\/financials\\/reports\\/([A-Za-z0-9_-]{1,80})\\/?$/.exec(hints.path);')
javascript = javascript.replace('if (sales && SAFE_ID.test(sales))', 'var onSales = /^\\/financials\\/sales\\/([A-Za-z0-9_-]{1,80})\\/?$/.exec(hints.path);\n    if (onSales) { sales = onSales[1]; }\n    if (sales && SAFE_ID.test(sales))')
javascript = javascript.replace('var pending = "";', 'var pending = "";\n  var loading = null;\n  var busy = false;\n  function setBusy(value) {\n    busy = value;\n    form.querySelector("button").disabled = value;\n    if (clearButton) { clearButton.disabled = value; }\n    form.setAttribute("aria-busy", value ? "true" : "false");\n  }\n  function hintsForPage() {\n    var hints = pageHints(window.location);\n    ["report", "sales"].forEach(function (key) {\n      var shown = root.getAttribute("data-" + key);\n      if (shown && SAFE_ID.test(shown)) { hints[key] = shown; }\n    });\n    return hints;\n  }\n  function readJson(response) {\n    if (response.redirected) { throw new Error("Sign in again to continue"); }\n    return response.json();\n  }')
javascript = javascript.replace('function loadPanel() {\n    loaded = true;', 'function loadPanel() {\n    if (loading) { return loading; }\n    loaded = true;\n    setBusy(true);')
javascript = javascript.replace('var hints = pageHints(window.location);\n    var query', 'var hints = hintsForPage();\n    var query')
javascript = javascript.replace('fetch(root.getAttribute("data-panel-url")', 'loading = fetch(root.getAttribute("data-panel-url")')
javascript = javascript.replace('.then(function (r) { return r.json(); })', '.then(readJson)')
javascript = javascript.replace('.catch(function () { loaded = false; say("I could not load our chat. Try again in a moment.", "bot"); });', '.catch(function () { loaded = false; say("I could not load our chat. Reopen Sol to try again, or use the Help guide.", "bot"); })\n      .finally(function () { loading = null; setBusy(false); });\n    return loading;')
javascript = javascript.replace('function sendToAi(question, showQuestion) {', 'function sendToAi(question, showQuestion) {\n    if (busy) { return; }\n    setBusy(true);')
javascript = javascript.replace('var fields = pageHints(window.location);', 'var fields = hintsForPage();')
javascript = javascript.replace('.then(function (r) { return r.json().catch(function () { return { state: "failed", text: "Sol could not answer this time. Try again in a minute." }; }); })', '.then(readJson)')
javascript = javascript.replace('if (data.state === "consent_needed") {', 'if (data.state !== "answered") { input.value = question; }\n        if (data.state === "consent_needed") {\n          consented = false;')
javascript = javascript.replace('.catch(function () { thinking.textContent = "Oops, I could not reach Sol\'s AI. The Help page can still help."; });', '.catch(function () { input.value = question; thinking.textContent = "I could not reach Sol. Your question is still in the box; try again or use the Help guide."; })\n      .finally(function () { setBusy(false); input.focus(); });')
javascript = javascript.replace('if (!signedIn) { askGuide(question, false); return; }', 'if (!signedIn) { askGuide(question, false); return; }\n    if (loading) { loading.then(function () { if (loaded) { ask(question, kind); } else { input.value = question; } }); return; }\n    if (busy) { return; }\n    if (!loaded) { loadPanel().then(function () { if (loaded) { ask(question, kind); } else { input.value = question; } }); return; }')
javascript = javascript.replace('postForm(root.getAttribute("data-consent-url"), {})', 'if (busy) { return; }\n      setBusy(true);\n      postForm(root.getAttribute("data-consent-url"), {})')
javascript = javascript.replace('if (!data.ok) { return; }\n        consented = true;', 'if (!data.ok) { throw new Error("Consent was not saved"); }\n        setBusy(false);\n        consented = true;')
javascript = javascript.replace('.catch(function () { say("I could not save that. Try again in a moment.", "bot"); });', '.catch(function () { setBusy(false); say("I could not save that agreement. Try again; nothing has been sent to the AI.", "bot"); });')
javascript = javascript.replace('postForm(root.getAttribute("data-clear-url"), {})', 'if (busy) { return; }\n      setBusy(true);\n      postForm(root.getAttribute("data-clear-url"), {})')
javascript = javascript.replace('if (!data.ok) { return; }\n        var keep', 'if (!data.ok) { throw new Error("Conversation was not cleared"); }\n        pending = "";\n        input.value = "";\n        var keep')
javascript = javascript.replace('.catch(function () { say("I could not clear our chat. Try again in a moment.", "bot"); });', '.catch(function () { say("I could not clear our chat. Try again in a moment.", "bot"); })\n        .finally(function () { setBusy(false); });')
# A guide lookup never automatically becomes a provider request.
javascript = javascript.replace('else if (signedIn && thenAi) { sendToAi(question, false); }', 'else if (signedIn && thenAi) { say("The guide does not cover that. I can check your figures if you ask it as a question below.", "bot"); input.value = question; }')
javascript = javascript.replace('I can answer anything about your own figures once you sign in.', 'Sign in to ask about your saved figures.')
(ROOT / 'src/gambit/web/templates/_sol_widget.html').write_text(template + '\n', encoding='utf-8')
(ROOT / 'src/gambit/web/static/sol.js').write_text(javascript + '\n', encoding='utf-8')
css_path = ROOT / 'src/gambit/web/static/sol.css'
css_path.write_text(css_path.read_text(encoding='utf-8').split('/* Sol v2: AI answers, figures, consent */')[0] + '\n' + css + '\n' + '''
.sol-panel { grid-template-rows: auto minmax(4rem, 1fr) auto auto auto auto; }
.sol-msg { overflow-wrap: anywhere; }
.sol-chip, .sol-send, .sol-x, .sol-clear { min-height: 44px; }
.sol-figlist { padding-left: 1rem; }
.sol-send:disabled, .sol-clear:disabled { opacity: .6; cursor: wait; }
.sol-consent { padding: .7rem; border-radius: .7rem; }
@media (max-width: 520px) { .sol-panel { max-height: calc(100dvh - 7rem); } .site-footer, .pub-footer { padding-bottom: 6rem; } }
''', encoding='utf-8')
for name in ('base.html', '_public_base.html'):
    p = ROOT / 'src/gambit/web/templates' / name
    text = p.read_text(encoding='utf-8').replace('{% include "_sol_widget.html" %}\n  ', '')
    text = text.replace('{% block scripts %}{% endblock %}', '{% include "_sol_widget.html" %}\n  {% block scripts %}{% endblock %}')
    p.write_text(text, encoding='utf-8')
for name in ('help.html', 'areas.html'):
    p = ROOT / 'src/gambit/web/templates' / name
    p.write_text(p.read_text(encoding='utf-8').replace('{% include "_sol_widget.html" %}', ''), encoding='utf-8')
print('Staged the shared widget and recovery behavior.')
