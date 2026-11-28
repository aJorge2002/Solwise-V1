/* The free client report (2026-11-28): the progress poll and the "what these leads could be worth" sum. */
(function () {
  'use strict';
  var wait = document.querySelector('[data-report-wait]');
  if (wait) {
    var stage = document.querySelector('[data-report-stage]');
    var poll = function () {
      fetch(wait.getAttribute('data-report-wait'), { credentials: 'same-origin', cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : { status: 'done' }; })
        .then(function (data) {
          if (data.status !== 'running') { window.location.reload(); return; }
          if (stage && data.stage) { stage.textContent = data.stage; }
          window.setTimeout(poll, 1500);
        })
        .catch(function () { window.setTimeout(poll, 3000); });
    };
    window.setTimeout(poll, 1200);
  }

  var calc = document.querySelector('[data-calc]');
  if (calc) {
    var price = calc.querySelector('[data-calc-price]');
    var won = calc.querySelector('[data-calc-won]');
    var out = calc.querySelector('[data-calc-out]');
    var money = function (n) { return '$' + Math.round(n).toLocaleString('en-US'); };
    var show = function () {
      var p = parseFloat(price.value);
      var w = parseInt(won.value, 10) || 1;
      out.textContent = p > 0 ? w + (w === 1 ? ' client' : ' clients') + ' × ' + money(p) + ' = ' + money(p * w) + ' a month'
                              : 'Type your price';
    };
    price.addEventListener('input', show);
    won.addEventListener('input', show);
    show();
  }
})();
