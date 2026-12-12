// 2026-12-11 (one page agents): the check list follows the business and channel picked, and the words follow what
// starts the agent until someone changes them.
(function () {
  var form = document.querySelector('[data-agent-form]');
  if (!form) return;
  var prompt = form.querySelector('textarea[name="prompt"]');
  var last = prompt ? prompt.value : '';
  function picked(name) {
    var el = form.querySelector('input[name="' + name + '"]:checked') || form.querySelector('[name="' + name + '"]');
    return el ? el.value : '';
  }
  function update() {
    var key = picked('client') + '-' + picked('channel');
    document.querySelectorAll('[data-checks]').forEach(function (box) {
      box.hidden = box.getAttribute('data-checks') !== key;
    });
  }
  form.addEventListener('change', function (event) {
    var t = event.target;
    if (t.name === 'start' && prompt && t.getAttribute('data-prompt') !== null && prompt.value === last) {
      prompt.value = last = t.getAttribute('data-prompt');
    }
    update();
  });
  update();
})();
