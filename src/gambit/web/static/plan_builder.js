/* solwise. Plan Builder (2026-10-20). The page works without this file: the builder is one form, Save recalculates on the
   server. With it: every change recalculates here at once (a line-by-line port of gambit/workspace/plan_model.py, checked
   against it by tests/test_plan_builder.py), the plan autosaves, blocks are added and removed in place (with Undo), dragged
   to reorder, and numbers inside the sentences can be dragged sideways to scrub. The server re-checks everything it saves. */
(function () {
  'use strict';

  /* ================================================================ the engine (mirror of plan_model.py) */

  var SCENARIOS = { likely: [1.0, 1.0, 1.0], cautious: [0.7, 1.15, 1.5], hopeful: [1.2, 1.0, 0.75] };
  var LEVELS = ['low', 'medium', 'high'];
  var WEEKS_PER_MONTH = 52 / 12;
  var LEVER_STEP = 0.2;
  var TIMING = { ramp: 1, start: 1, month: 1, months: 1, stays: 1, win: 1, years: 1 };
  var RANGES = { money: [0, 10000000], num: [0, 1000000], pct: [0, 100], spct: [-100, 500], month: [1, 36], span: [0, 120],
    ramp: [0, 36], rate: [0, 60], years: [1, 30], hours: [0, 168] };
  var WHOLE = { month: 1, span: 1, ramp: 1, years: 1 };

  function r2(x) { return Math.floor(x * 100 + 0.5) / 100; }
  function r4(x) { return Math.floor(x * 10000 + 0.5) / 10000; }
  function addUp(values) { var t = 0.0; for (var i = 0; i < values.length; i++) { t += values[i]; } return t; }
  function zeros(n) { var out = []; for (var i = 0; i < n; i++) { out.push(0.0); } return out; }

  function number(raw, kind, fallback) {
    var value;
    if (typeof raw === 'number' && isFinite(raw)) { value = raw; } else {
      var text = String(raw == null ? '' : raw).replace(/[^0-9.\-]/g, '');
      value = (text === '' || text === '-' || text === '.' || text === '-.') ? fallback : parseFloat(text);
      if (!isFinite(value)) { value = fallback; }
    }
    var range = RANGES[kind];
    value = Math.min(Math.max(value, range[0]), range[1]);
    if (WHOLE[kind]) { value = Math.trunc(value); }
    return value;
  }

  function ramp(t, months, stretch) {
    var span = months * stretch;
    return span <= 0 ? 1.0 : Math.min(1.0, t / span);
  }

  function blockSeries(block, horizon, scenario) {
    var s = SCENARIOS[scenario], g = s[0], c = s[1], stretch = s[2];
    var v = block.v, kind = block.type;
    var gain = zeros(horizon), cost = zeros(horizon), cash = zeros(horizon);
    for (var i = 0; i < horizon; i++) {
      var t = i + 1;
      if (kind === 'sales') {
        gain[i] = v.orders * v.sale * v.margin / 100 * ramp(t, v.ramp, stretch) * g;
      } else if (kind === 'customers') {
        var win = v.win > 0 ? v.win : horizon;
        var first = Math.max(1, t - v.stays + 1);
        var last = Math.min(t, win);
        var active = v['new'] * Math.max(0, last - first + 1);
        gain[i] = active * v.visits / 12 * v.sale * v.margin / 100 * g;
      } else if (kind === 'price') {
        var p = v.change / 100, q = v.orders / 100;
        var delta = v.revenue * ((1 + p) * (1 + q) - 1) - v.revenue * (1 - v.margin / 100) * q;
        if (delta >= 0) { gain[i] = delta * g; } else { cost[i] = -delta * c; }
      } else if (kind === 'product') {
        var each = v.price - v.unit_cost;
        var amount = v.units * each * ramp(t, v.ramp, stretch);
        if (amount >= 0) { gain[i] = amount * g; } else { cost[i] = -amount * c; }
      } else if (kind === 'saving') {
        gain[i] = t >= v.start ? v.amount * g : 0.0;
      } else if (kind === 'time') {
        gain[i] = v.hours * WEEKS_PER_MONTH * v.value * g;
      } else if (kind === 'one_time') {
        cost[i] = t === v.month ? v.amount * c : 0.0;
      } else if (kind === 'monthly' || kind === 'marketing') {
        var end = v.months <= 0 ? (kind === 'monthly' ? horizon : v.start - 1) : v.start + v.months - 1;
        cost[i] = (v.start <= t && t <= end) ? v.amount * c : 0.0;
      } else if (kind === 'hire') {
        cost[i] = t >= v.start ? v.hours * WEEKS_PER_MONTH * v.pay * (1 + v.extras / 100) * c : 0.0;
      }
    }
    if (kind === 'loan') {
      var rate = v.rate / 1200;
      var count = Math.trunc(v.years) * 12;
      var payment = rate === 0 ? v.amount / count : v.amount * rate / (1 - Math.pow(1 + rate, -count));
      var balance = v.amount;
      for (var k = 0; k < Math.min(horizon, count); k++) {
        var interest = balance * rate;
        var principal = payment - interest;
        balance -= principal;
        cost[k] = interest;
        cash[k] = -principal;
      }
      if (horizon) { cash[0] += v.amount; }
    }
    return [gain, cost, cash];
  }

  function project(blocks, horizon, scenario, specs) {
    var gain = zeros(horizon), cost = zeros(horizon), cash = zeros(horizon), noncash = zeros(horizon), perBlock = {};
    blocks.forEach(function (block) {
      var lane = specs[block.type].lane;
      if (lane !== 'in' && lane !== 'out') { return; }
      var s = blockSeries(block, horizon, scenario);
      for (var i = 0; i < horizon; i++) {
        gain[i] += s[0][i]; cost[i] += s[1][i]; cash[i] += s[2][i];
        if (block.type === 'time') { noncash[i] += s[0][i]; }
      }
      perBlock[block.id] = [addUp(s[0]), addUp(s[1])];
    });
    return { gain: gain, cost: cost, cash: cash, noncash: noncash, perBlock: perBlock };
  }

  function payback(cumulative, anyGain) {
    var lastNegative = 0;
    for (var i = 0; i < cumulative.length; i++) { if (cumulative[i] < -0.005) { lastNegative = i + 1; } }
    if (lastNegative === 0) { return anyGain ? 0 : null; }
    return lastNegative < cumulative.length ? lastNegative + 1 : null;
  }

  function totals(p, horizon, rate) {
    var months = [], cum = 0.0, cumCash = 0.0, cums = [], cashCums = [];
    for (var i = 0; i < horizon; i++) {
      var net = p.gain[i] - p.cost[i];
      cum += net;
      cumCash += net + p.cash[i] - p.noncash[i];
      cums.push(cum);
      cashCums.push(cumCash);
      months.push({ t: i + 1, gain: r2(p.gain[i]), cost: r2(p.cost[i]), net: r2(net), cum: r2(cum), cash: r2(cumCash) });
    }
    var totalGain = addUp(p.gain), totalCost = addUp(p.cost), netAll = totalGain - totalCost;
    var first = Math.min(12, horizon);
    var gain12 = addUp(p.gain.slice(0, first)), cost12 = addUp(p.cost.slice(0, first));
    var low = cashCums.length ? Math.min.apply(null, cashCums) : 0.0;
    var yearly = rate / 100, dGain = 0.0, dCost = 0.0, dCum = 0.0, dCums = [];
    for (var j = 0; j < horizon; j++) {
      var factor = Math.pow(1 + yearly, -(j + 1) / 12);
      dGain += p.gain[j] * factor;
      dCost += p.cost[j] * factor;
      dCum += (p.gain[j] - p.cost[j]) * factor;
      dCums.push(dCum);
    }
    return {
      months: months, total_gain: r2(totalGain), total_cost: r2(totalCost), net: r2(netAll),
      roi: totalCost > 0.005 ? r4(netAll / totalCost) : null,
      net_12: r2(gain12 - cost12), roi_12: cost12 > 0.005 ? r4((gain12 - cost12) / cost12) : null,
      payback: payback(cums, totalGain > 0.005),
      cash_needed: low < -0.005 ? r2(-low) : 0.0,
      cash_low_month: low < -0.005 ? cashCums.indexOf(low) + 1 : null,
      works_at: (totalGain > 0.005 && totalCost > 0.005) ? r4(totalCost / totalGain) : null,
      npv: r2(dGain - dCost), droi: dCost > 0.005 ? r4((dGain - dCost) / dCost) : null,
      dpayback: payback(dCums, dGain > 0.005)
    };
  }

  function verdict(t, horizon, hasGain, hasCost) {
    if (!hasGain) { return { key: 'empty', word: 'Add a gain', line: 'Add what you expect to gain (Money in) to see whether it pays.' }; }
    if (!hasCost) { return { key: 'strong', word: 'Strong', line: 'No costs added yet: add what this will cost to see a real payback.' }; }
    if (t.payback === null) { return { key: 'no', word: "Doesn't pay back", line: "It doesn't pay for itself within " + horizon + ' months.' }; }
    if (t.payback <= 12 && t.roi !== null && t.roi >= 1) { return { key: 'strong', word: 'Strong', line: 'Pays back within a year and more than doubles what it costs.' }; }
    if (t.payback > horizon * 2 / 3 || (t.cash_needed > 0 && t.net > 0 && t.cash_needed > t.net * 2)) {
      return { key: 'stretch', word: 'Stretch', line: 'It pays, but late or with a deep cash dip: check the Cautious view.' };
    }
    return { key: 'pays', word: 'Pays off', line: 'Pays for itself within the plan and leaves a gain.' };
  }

  function beliefs(blocks, perBlock, totalGain, totalCost, specs, horizon, scenario) {
    var out = [];
    blocks.forEach(function (block) {
      var key = specs[block.type].key;
      if (!key || !perBlock[block.id]) { return; }
      var own = perBlock[block.id][0];
      if (own <= 0.005) { return; }
      var need = totalCost - (totalGain - own);
      var factor = Math.max(0.0, need / own);
      out.push({ id: block.id, field: key, value: block.v[key], needed: r2(block.v[key] * factor), covered: need <= 0, gain: r2(own) });
    });
    var sc = SCENARIOS[scenario || 'likely'];
    blocks.forEach(function (block) {
      if (block.type === 'price' && block.v.change > 0 && block.v.revenue > 0 && horizon > 0) {
        var p = block.v.change / 100, m = block.v.margin / 100;
        var own = perBlock[block.id] || [0.0, 0.0];
        var need = (totalCost - own[1]) - (totalGain - own[0]);
        var k = need >= 0 ? sc[0] : sc[1];
        var q = (need / (horizon * k * block.v.revenue) - p) / (p + m);
        out.push({ id: block.id, field: 'orders', value: block.v.orders, needed: r2(Math.max(-100.0, 100 * q)), covered: false,
          gain: r2(own[0]), price: true });
      }
    });
    out.sort(function (a, b) { return b.gain - a.gain; });
    return out.slice(0, 3);
  }

  function levers(blocks, horizon, scenario, baseNet, specs) {
    var out = [];
    blocks.forEach(function (block, index) {
      var lane = specs[block.type].lane;
      if (lane !== 'in' && lane !== 'out') { return; }
      specs[block.type].fields.forEach(function (f) {
        var name = f[0];
        if (TIMING[name] || !block.v[name]) { return; }
        var nets = [];
        [1 + LEVER_STEP, 1 - LEVER_STEP].forEach(function (step) {
          var moved = blocks.map(function (b, i) {
            if (i !== index) { return b; }
            var v = {}; for (var k in b.v) { v[k] = b.v[k]; } v[name] = b.v[name] * step;
            return { id: b.id, type: b.type, v: v };
          });
          var p = project(moved, horizon, scenario, specs);
          nets.push(addUp(p.gain) - addUp(p.cost));
        });
        var swing = (nets[0] - nets[1]) / 2;
        if (Math.abs(swing) > 0.5) { out.push({ id: block.id, field: name, swing: r2(swing), up: r2(nets[0] - baseNet), down: r2(nets[1] - baseNet) }); }
      });
    });
    out.sort(function (a, b) { return Math.abs(b.swing) - Math.abs(a.swing); });
    return out.slice(0, 3);
  }

  function risk(blocks) {
    var risks = [];
    blocks.forEach(function (b) {
      if (b.type === 'risk') { risks.push({ id: b.id, score: (LEVELS.indexOf(b.v.likelihood) + 1) * (LEVELS.indexOf(b.v.impact) + 1) }); }
    });
    var top = risks.reduce(function (m, r) { return Math.max(m, r.score); }, 0);
    var level = !risks.length ? 'none' : top >= 6 ? 'high' : top >= 3 ? 'medium' : 'low';
    return { level: level, count: risks.length };
  }

  function effects(blocks, horizon, scenario, specs) {
    var out = {};
    blocks.forEach(function (block) {
      var lane = specs[block.type].lane;
      if (lane !== 'in' && lane !== 'out') { return; }
      var s = blockSeries(block, horizon, scenario);
      var when = block.type === 'one_time' ? block.v.month : block.v.start;
      if (when !== undefined && when > horizon) { out[block.id] = { kind: 'later', amount: 0.0, month: when }; }
      else if (block.type === 'one_time') { out[block.id] = { kind: 'once', amount: r2(addUp(s[1])) }; }
      else if (block.type === 'loan') { out[block.id] = { kind: 'loan', amount: r2(block.v.amount), interest: r2(addUp(s[1])) }; }
      else { out[block.id] = { kind: 'month', amount: r2(Math.max.apply(null, s[0]) - Math.max.apply(null, s[1])) }; }
    });
    return out;
  }

  function compute(model, specs, scenario) {
    var horizon = model.horizon || 24;
    var chosen = SCENARIOS[scenario || model.scenario] ? (scenario || model.scenario) : 'likely';
    var blocks = model.blocks || [];
    var p = project(blocks, horizon, chosen, specs);
    var t = totals(p, horizon, model.rate || 0);
    var gainAll = addUp(p.gain), costAll = addUp(p.cost);
    var hasGain = blocks.some(function (b) { return specs[b.type].lane === 'in'; }) && gainAll > 0.005;
    var hasCost = costAll > 0.005 || blocks.some(function (b) { return b.type === 'loan'; });
    var milestones = blocks.filter(function (b) { return b.type === 'milestone'; });
    var scope = blocks.filter(function (b) { return b.type === 'scope'; })[0];
    t.scenario = chosen;
    t.horizon = horizon;
    t.verdict = verdict(t, horizon, hasGain, hasCost);
    t.beliefs = beliefs(blocks, p.perBlock, gainAll, costAll, specs, horizon, chosen);
    t.levers = levers(blocks, horizon, chosen, gainAll - costAll, specs);
    t.effects = effects(blocks, horizon, chosen, specs);
    t.risk = risk(blocks);
    t.triple = { scope: scope ? scope.v.included.split('\n').filter(function (l) { return l; }).length : 0,
      time: milestones.reduce(function (m, b) { return Math.max(m, b.v.month); }, 0), cost: t.total_cost };
    return t;
  }

  /* ================================================================ words (mirror of web/plan_builder.py) */

  var SYMBOLS = { USD: '$', CAD: 'CA$', AUD: 'A$', NZD: 'NZ$', EUR: '€', GBP: '£', JPY: '¥', INR: '₹', MXN: 'MX$' };

  function group(n, decimals) {   // half up first (as the server does), then thousands separators
    var scale = Math.pow(10, decimals);
    return (Math.floor(n * scale + 0.5) / scale).toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  }
  function money(value, currency, sign) {
    if (value === null || value === undefined) { return 'Not available'; }
    var symbol = SYMBOLS[currency] || (currency + ' ');
    var whole = Math.abs(value) >= 100 || Number.isInteger(value);
    var text = symbol + group(Math.abs(value), whole ? 0 : 2);
    if (value < 0) { return '−' + text; }
    return (sign && value > 0) ? '+' + text : text;
  }
  function roiText(value) {
    if (value === null || value === undefined) { return 'No cost yet'; }
    if (value >= 10) { return 'Over 10x'; }
    var shown = group(Math.abs(value) * 100, 0);
    return (value < 0 && shown !== '0' ? '−' : '') + shown + '%';
  }
  function paybackText(month, horizon) {
    if (month === null || month === undefined) { return 'Not within ' + horizon + ' months'; }
    if (month === 0) { return 'From the first month'; }
    return 'Month ' + month;
  }
  function worksText(worksAt) {
    if (worksAt === null || worksAt === undefined) { return 'Add a gain and a cost'; }
    var share = group(worksAt * 100, 0) + '%';
    return worksAt <= 1 ? 'Works at ' + share + ' of your gains' : 'Needs ' + share + ' of your gains';
  }
  function effectText(effect, currency) {
    if (!effect) { return ''; }
    if (effect.kind === 'once') { return money(effect.amount, currency) + ' once'; }
    if (effect.kind === 'later') { return 'Month ' + effect.month + ': after the plan ends'; }
    if (effect.kind === 'loan') { return money(effect.amount, currency) + ' in, ' + money(effect.interest, currency) + ' interest'; }
    return money(effect.amount, currency, true) + ' a month';
  }
  function oneDecimal(n) { var t = group(n, 1); return t.slice(-2) === '.0' ? t.slice(0, -2) : t; }
  function amountText(value, kind, currency) {
    if (kind === 'money') { return money(value, currency); }
    return oneDecimal(value) + ((kind === 'pct' || kind === 'spct' || kind === 'rate') ? '%' : '');
  }
  function fieldOf(specs, type, name) { return specs[type].fields.filter(function (f) { return f[0] === name; })[0]; }
  function titleOf(block, specs) { return block.name || specs[block.type].title; }
  function beliefText(b, byId, specs, currency) {
    var block = byId[b.id], title = titleOf(block, specs);
    if (b.price) {
      return b.needed < 0
        ? title + ': the whole plan still pays if orders fall by no more than ' + oneDecimal(Math.abs(b.needed)) + '% (you expect ' + oneDecimal(b.value) + '%).'
        : title + ': orders must grow by at least ' + oneDecimal(b.needed) + '% for the whole plan to pay (you expect ' + oneDecimal(b.value) + '%).';
    }
    var f = fieldOf(specs, block.type, b.field);
    if (b.covered) { return title + ': your other gains already cover the costs, even without this.'; }
    return title + ': at least ' + amountText(b.needed, f[1], currency) + ' ' + f[3] + ' (you expect ' + amountText(b.value, f[1], currency) + ').';
  }
  function leverText(l, byId, specs, currency) {
    var block = byId[l.id];
    return titleOf(block, specs) + ', ' + fieldOf(specs, block.type, l.field)[3] + ': 20% either way moves the net gain by ' + money(Math.abs(l.swing), currency);
  }

  /* ================================================================ the chart (mirror of web/plan_builder.chart) */

  function chart(result, planned, actual) {
    var width = 640, height = 220, pad = 14;
    var series = result.months.map(function (m) { return m.cum; });
    var cash = result.months.map(function (m) { return m.cash; });
    var every = series.concat(cash, (planned || []).map(function (m) { return m.cum; }), (actual || []).map(function (a) { return a.cum; }), [0.0]);
    var top = Math.max.apply(null, every), bottom = Math.min.apply(null, every);
    var span = (top - bottom) || 1.0, count = Math.max(1, series.length);
    function x(t) { return Math.round((pad + (width - 2 * pad) * (t - 0.5) / count) * 10) / 10; }
    function y(v) { return Math.round((pad + (height - 2 * pad) * (top - v) / span) * 10) / 10; }
    function path(points) { return points.map(function (pt, i) { return (i === 0 ? 'M' : 'L') + pt[0] + ',' + pt[1]; }).join(' '); }
    var line = path(series.map(function (v, i) { return [x(i + 1), y(v)]; }));
    var differs = cash.some(function (c, i) { return c !== series[i]; });
    var ticks = [];
    for (var t = 1; t <= count; t++) { if (t === 1 || t % 6 === 0) { ticks.push({ x: x(t), label: String(t) }); } }
    return {
      width: width, height: height, zero: y(0.0), line: line,
      area: series.length ? line + ' L' + x(count) + ',' + y(0) + ' L' + x(1) + ',' + y(0) + ' Z' : '',
      cash: differs ? path(cash.map(function (v, i) { return [x(i + 1), y(v)]; })) : '',
      planned: path((planned || []).map(function (m) { return [x(m.t), y(m.cum)]; })),
      actual: path((actual || []).map(function (a) { return [x(a.t), y(a.cum)]; })),
      actualDots: (actual || []).map(function (a) { return { x: x(a.t), y: y(a.cum) }; }),
      paybackX: result.payback ? x(result.payback) : null, ticks: ticks
    };
  }

  var api = { compute: compute, number: number, r2: r2, money: money, roiText: roiText, paybackText: paybackText,
    worksText: worksText, effectText: effectText, beliefText: beliefText, leverText: leverText, chart: chart, SCENARIOS: SCENARIOS };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  if (typeof document === 'undefined') { return; }

  /* ================================================================ the page */

  var root = document.querySelector('[data-pb]');
  var dataEl = document.getElementById('pb-data');
  if (!root || !dataEl) { return; }
  var data;
  try { data = JSON.parse(dataEl.textContent); } catch (e) { return; }
  root.classList.add('js');
  var specs = {};
  Object.keys(data.specs).forEach(function (k) { specs[k] = data.specs[k]; });
  var model = data.model, currency = data.currency;
  var form = document.getElementById('pb-form');
  var stateEl = root.querySelector('[data-save-state]');
  var closed = !!data.closed;
  var known = {};   // block id -> {src, notes} as last saved
  model.blocks.forEach(function (b) { known[b.id] = { src: b.src || {}, notes: b.notes || {} }; });
  var tempId = 0;

  if (closed) {
    form.querySelectorAll('input, textarea, select, button').forEach(function (el) {
      if ((!el.closest('.pb-results') || el.matches('[data-setting]')) && el.getAttribute('form') !== 'pb-dup') { el.disabled = true; }
    });
  }

  function blocksInDom() { return Array.prototype.slice.call(form.querySelectorAll('[data-block]')); }

  function readBlock(el) {
    var type = el.getAttribute('data-type'), id = el.getAttribute('data-id'), spec = specs[type], v = {};
    spec.fields.forEach(function (f) {
      var input = el.querySelector('[data-field="' + f[0] + '"]');
      var raw = input ? input.value : f[2];
      if (f[1] === 'text') { v[f[0]] = String(raw || '').split(/\s+/).filter(Boolean).join(' ').slice(0, 200); }
      else if (f[1] === 'lines') { v[f[0]] = String(raw || '').split('\n').map(function (l) { return l.split(/\s+/).filter(Boolean).join(' '); }).filter(Boolean).join('\n'); }
      else if (f[1] === 'level') { v[f[0]] = LEVELS.indexOf(raw) >= 0 ? raw : f[2]; }
      else if (String(raw).trim() === '') { v[f[0]] = number(RANGES[f[1]][0], f[1], f[2]); }   // an emptied box means nothing
      else { v[f[0]] = number(raw, f[1], f[2]); }
    });
    var name = el.querySelector('.pb-block-name');
    var k = known[id] || { src: {}, notes: {} };
    return { id: id, type: type, name: name ? name.value : '', v: v, src: k.src, notes: k.notes };
  }

  function readSettings() {
    var out = {};
    var checked = form.querySelector('[data-setting="scenario"]:checked');
    out.scenario = checked ? checked.value : model.scenario;
    var hz = form.querySelector('[data-setting="horizon"]'); if (hz) { out.horizon = parseInt(hz.value, 10) || 24; }
    var rate = form.querySelector('[data-setting="rate"]'); if (rate) { out.rate = number(rate.value, 'rate', 10); }
    var conf = form.querySelector('[data-setting="confidence"]'); if (conf) { out.confidence = parseInt(conf.value, 10) || 3; }
    return out;
  }

  function readPlan() {
    var out = {};
    form.querySelectorAll('[data-plan-field]').forEach(function (el) { out[el.getAttribute('data-plan-field')] = el.value; });
    return out;
  }

  function current() {
    var s = readSettings();
    return { horizon: s.horizon, scenario: s.scenario, rate: s.rate, confidence: s.confidence, blocks: blocksInDom().map(readBlock) };
  }

  /* ---- render ---- */

  function setAll(selector, text) { root.querySelectorAll(selector).forEach(function (el) { if (el.textContent !== text) { el.textContent = text; } }); }

  function setList(el, items, empty) {
    if (!el) { return; }
    el.textContent = '';
    if (!items.length) { var li = document.createElement('li'); li.className = 'pb-muted'; li.textContent = empty; el.appendChild(li); return; }
    items.forEach(function (text) { var li = document.createElement('li'); li.textContent = text; el.appendChild(li); });
  }

  function render() {
    var m = current();
    var r = compute(m, specs);
    var byId = {}; m.blocks.forEach(function (b) { byId[b.id] = b; });
    root.querySelectorAll('[data-verdict-class]').forEach(function (el) {
      el.className = el.className.replace(/pb-verdict-\w+/g, '').trim() + ' pb-verdict-' + r.verdict.key;
    });
    setAll('[data-out="verdict-word"]', r.verdict.word);
    setAll('[data-out="verdict-line"]', r.verdict.line);
    setAll('[data-out="payback"]', paybackText(r.payback, r.horizon));
    setAll('[data-out="horizon"]', String(r.horizon));
    setAll('[data-out="net"]', money(r.net, currency, true));
    root.querySelectorAll('dd[data-out="net"]').forEach(function (el) { el.classList.toggle('is-neg', r.net < 0); el.classList.toggle('is-pos', r.net >= 0); });
    setAll('[data-out="roi"]', roiText(r.roi));
    setAll('[data-out="cash"]', money(r.cash_needed, currency));
    setAll('[data-out="cash-when"]', r.cash_low_month ? 'lowest in month ' + r.cash_low_month : 'never dips');
    setAll('[data-out="works"]', worksText(r.works_at));
    setAll('[data-out="npv"]', money(r.npv, currency, true));
    setAll('[data-out="droi"]', roiText(r.droi));
    setAll('[data-out="dpayback"]', paybackText(r.dpayback, r.horizon));
    setAll('[data-out="risk"]', { none: 'none listed', low: 'low', medium: 'medium', high: 'high' }[r.risk.level]);
    setAll('[data-out="t-scope"]', String(r.triple.scope));
    setAll('[data-out="t-time"]', r.triple.time ? String(r.triple.time) : '–');
    setAll('[data-out="t-cost"]', money(r.triple.cost, currency));
    setList(root.querySelector('[data-out="beliefs"]'), r.beliefs.map(function (b) { return beliefText(b, byId, specs, currency); }),
      'Add a gain to see what the plan depends on.');
    setList(root.querySelector('[data-out="levers"]'), r.levers.map(function (l) { return leverText(l, byId, specs, currency); }),
      'Add money blocks to see which number moves the result most.');
    root.querySelectorAll('[data-lane-total]').forEach(function (el) {
      var lane = el.getAttribute('data-lane-total');
      el.textContent = money(lane === 'in' ? r.total_gain : r.total_cost, currency) + ' over ' + r.horizon + ' months';
    });
    blocksInDom().forEach(function (el) {
      var chip = el.querySelector('[data-effect]');
      if (chip) { chip.textContent = effectText(r.effects[el.getAttribute('data-id')], currency); }
    });
    ['cautious', 'likely', 'hopeful'].forEach(function (key) {
      var card = root.querySelector('[data-case="' + key + '"]');
      if (!card) { return; }
      var s = key === r.scenario ? r : compute(m, specs, key);
      card.querySelector('[data-case-pay]').textContent = paybackText(s.payback, s.horizon);
      card.querySelector('[data-case-net]').textContent = money(s.net, currency, true);
      card.classList.toggle('is-on', key === r.scenario);
    });
    drawChart(r);
    return r;
  }

  function drawChart(r) {
    var svg = root.querySelector('[data-chart]');
    if (!svg) { return; }
    var c = chart(r, data.planned, data.actual);
    svg.querySelector('[data-chart-zero]').setAttribute('y1', c.zero);
    svg.querySelector('[data-chart-zero]').setAttribute('y2', c.zero);
    svg.querySelector('[data-chart-area]').setAttribute('d', c.area);
    svg.querySelector('[data-chart-line]').setAttribute('d', c.line);
    svg.querySelector('[data-chart-cash]').setAttribute('d', c.cash);
    var cashKey = root.querySelector('[data-cash-key]');
    if (cashKey) { cashKey.hidden = !c.cash; }
    svg.querySelector('[data-chart-planned]').setAttribute('d', c.planned);
    svg.querySelector('[data-chart-actual]').setAttribute('d', c.actual);
    svg.querySelectorAll('.pb-actual-dot').forEach(function (dot, i) {
      if (c.actualDots[i]) { dot.setAttribute('cx', c.actualDots[i].x); dot.setAttribute('cy', c.actualDots[i].y); }
    });
    var pb = svg.querySelector('[data-chart-payback]');
    pb.setAttribute('x1', c.paybackX === null ? 0 : c.paybackX);
    pb.setAttribute('x2', c.paybackX === null ? 0 : c.paybackX);
    pb.setAttribute('visibility', c.paybackX === null ? 'hidden' : 'visible');
    var ticks = root.querySelector('[data-chart-ticks]');
    if (ticks) {
      ticks.textContent = '';
      c.ticks.forEach(function (t) {
        var s = document.createElement('span'); s.style.left = (t.x / c.width * 100).toFixed(2) + '%'; s.textContent = t.label; ticks.appendChild(s);
      });
    }
  }

  /* ---- saving ---- */

  var timer = null, inFlight = false, again = false, lastError = '';

  function say(text, isError) {
    if (!stateEl) { return; }
    stateEl.textContent = text;
    stateEl.classList.toggle('is-error', !!isError);
  }

  var dirty = false;   // cleared only by a successful save
  function schedule(delay) {
    if (closed) { return; }
    dirty = true;
    say('Unsaved changes');
    clearTimeout(timer);
    timer = setTimeout(save, delay === undefined ? 700 : delay);
  }

  function save() {
    if (inFlight) { again = true; return; }
    var elements = blocksInDom();
    var m = current();
    var body = new FormData();
    body.append('csrf', root.getAttribute('data-csrf'));
    body.append('payload', JSON.stringify({ blocks: m.blocks, settings: readSettings(), plan: readPlan() }));
    inFlight = true;
    say('Saving…');
    fetch(root.getAttribute('data-save-url'), { method: 'POST', body: body, credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (response) {
        if (response.redirected || (response.headers.get('content-type') || '').indexOf('json') < 0) { throw new Error('signed-out'); }
        return response.json().then(function (json) { return { ok: response.ok, json: json }; });
      })
      .then(function (res) {
        inFlight = false;
        if (!res.ok || !res.json.ok) {
          var errors = (res.json && res.json.errors) || {};
          lastError = Object.keys(errors).map(function (k) { return errors[k]; }).join(' ') || 'The plan was not saved.';
          say('Not saved: ' + lastError, true);
          return;
        }
        var saved = res.json.model.blocks;
        if (saved.length === elements.length) {
          elements.forEach(function (el, i) {
            var b = saved[i];
            if (el.getAttribute('data-id') !== b.id) { renameBlock(el, b.id); }
            known[b.id] = { src: b.src || {}, notes: b.notes || {} };
            Object.keys(b.v).forEach(function (name) {
              var tok = el.querySelector('[data-field="' + name + '"]');
              tok = tok && tok.closest('.pb-tok');
              if (tok) { tok.className = tok.className.replace(/pb-src-\w+/g, '').trim() + ' pb-src-' + ((b.src || {})[name] || 'estimate'); }
            });
          });
        }
        if (!again) { dirty = false; }
        say('Saved');
        if (again) { again = false; save(); }
      })
      .catch(function (error) {
        inFlight = false;
        if (error && error.message === 'signed-out') { say('Not saved: you were signed out. Sign in again in another tab, then press any key here to save.', true); return; }
        say('Not saved: no connection. It will retry.', true);
        clearTimeout(timer);
        timer = setTimeout(save, 5000);
      });
  }

  function renameBlock(el, id) {
    var old = el.getAttribute('data-id');
    el.setAttribute('data-id', id);
    el.id = 'block-' + id;
    el.querySelectorAll('[name]').forEach(function (input) {
      input.name = input.name.replace('b.' + old + '.', 'b.' + id + '.');
      if (input.name === 'order') { input.value = id; }
    });
    el.querySelectorAll('[id^="f-' + old + '-"]').forEach(function (input) { input.id = input.id.replace('f-' + old + '-', 'f-' + id + '-'); });
    el.querySelectorAll('button[value="' + old + '"]').forEach(function (b) { b.value = id; });
  }

  /* ---- editing ---- */

  function sizeInput(input) {
    if (input.closest('.pb-tok')) { input.style.setProperty('--len', Math.max(1, String(input.value).length)); }
  }

  form.addEventListener('input', function (event) {
    var el = event.target;
    sizeInput(el);
    if (el.matches('[data-setting="confidence"]')) {
      var out = root.querySelector('[data-confidence-out]');
      var word = ['', 'A hunch', 'Somewhat', 'Fairly', 'Quite', 'Very'][parseInt(el.value, 10)] || '';
      if (out) { out.textContent = word; }
      el.setAttribute('aria-valuetext', el.value + ' of 5, ' + word.toLowerCase());
    }
    var tok = el.closest('.pb-tok');
    if (tok && tok.closest('[data-block]')) { tok.className = tok.className.replace(/pb-src-\w+/g, '').trim() + ' pb-src-estimate'; }
    render();
    schedule();
  });
  form.addEventListener('change', function (event) {
    if (event.target.matches('select, [type=radio], [type=date]')) { render(); schedule(300); }
  });
  form.addEventListener('submit', function (event) {
    var button = event.submitter;
    if (!button) { event.preventDefault(); clearTimeout(timer); save(); return; }
    if (button.hasAttribute('data-add')) { event.preventDefault(); addBlock(button.getAttribute('data-add')); return; }
    if (button.hasAttribute('data-remove')) { event.preventDefault(); removeBlock(button.closest('[data-block]')); return; }
    if (button.hasAttribute('data-move')) { event.preventDefault(); moveBlock(button.closest('[data-block]'), button.getAttribute('data-move')); return; }
    if (button.hasAttribute('data-save-button')) { event.preventDefault(); clearTimeout(timer); save(); }
  });

  root.addEventListener('click', function (event) {
    var card = event.target.closest('[data-case]');
    if (!card) { return; }
    var radio = form.querySelector('[data-setting="scenario"][value="' + card.getAttribute('data-case') + '"]');
    if (radio) { radio.checked = true; render(); schedule(300); }
  });

  function addBlock(type) {
    if (closed) { return; }
    var template = root.querySelector('[data-block-template="' + type + '"]');
    var stack = form.querySelector('[data-stack="' + specs[type].lane + '"]');
    if (!template || !stack) { return; }
    tempId += 1;
    var holder = document.createElement('div');
    holder.innerHTML = template.innerHTML.split('__ID__').join('new' + tempId);
    var el = holder.firstElementChild;
    stack.appendChild(el);
    el.classList.add('is-new');
    el.querySelectorAll('.pb-tok input').forEach(sizeInput);
    var first = el.querySelector('.pb-tok input, .pb-text, textarea');
    if (first) { first.focus({ preventScroll: true }); if (first.select) { first.select(); } }
    el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    render();
    schedule(150);
  }

  var undo = null;
  function removeBlock(el) {
    if (!el || closed) { return; }
    var parent = el.parentNode, next = el.nextSibling;
    el.classList.add('is-leaving');
    setTimeout(function () {
      el.remove();
      el.classList.remove('is-leaving');
      render();
      schedule(150);
      showUndo(function () { parent.insertBefore(el, next && next.parentNode === parent ? next : null); render(); schedule(150); });
    }, 140);
  }
  function showUndo(restore) {
    var slot = root.querySelector('[data-undo]');
    if (!slot) { return; }
    clearTimeout(undo);
    slot.textContent = 'Block removed. ';
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-link btn-small';
    button.textContent = 'Undo';
    button.addEventListener('click', function () { clearTimeout(undo); slot.textContent = ''; restore(); });
    slot.appendChild(button);
    undo = setTimeout(function () { slot.textContent = ''; }, 8000);
  }

  function moveBlock(el, direction) {
    if (!el || closed) { return; }
    var sibling = direction === 'up' ? el.previousElementSibling : el.nextElementSibling;
    if (!sibling) { return; }
    if (direction === 'up') { el.parentNode.insertBefore(el, sibling); } else { el.parentNode.insertBefore(sibling, el); }
    var button = el.querySelector('[data-move="' + direction + '"]');
    if (button) { button.focus(); }
    render();
    schedule(300);
  }

  /* ---- drag to reorder (within its lane) ---- */

  var dragging = null;
  form.addEventListener('pointerdown', function (event) {
    var grip = event.target.closest('[data-grip]');
    if (grip && !closed) { var block = grip.closest('[data-block]'); block.setAttribute('draggable', 'true'); }
  });
  form.addEventListener('dragstart', function (event) {
    var block = event.target.closest && event.target.closest('[data-block]');
    if (!block || block.getAttribute('draggable') !== 'true') { return; }
    dragging = block;
    event.dataTransfer.effectAllowed = 'move';
    try { event.dataTransfer.setData('text/plain', block.getAttribute('data-id')); } catch (e) { /* older browsers */ }
    setTimeout(function () { block.classList.add('is-dragging'); }, 0);
    block.parentNode.classList.add('is-target');
  });
  form.addEventListener('dragover', function (event) {
    if (!dragging) { return; }
    var stack = event.target.closest && event.target.closest('[data-stack]');
    if (!stack || stack !== dragging.parentNode) { return; }
    event.preventDefault();
    var after = null;
    Array.prototype.slice.call(stack.children).forEach(function (child) {
      if (child === dragging || after) { return; }
      var box = child.getBoundingClientRect();
      if (event.clientY < box.top + box.height / 2) { after = child; }
    });
    if (after) { stack.insertBefore(dragging, after); } else { stack.appendChild(dragging); }
  });
  function endDrag() {
    if (!dragging) { return; }
    dragging.classList.remove('is-dragging');
    dragging.removeAttribute('draggable');
    dragging.parentNode.classList.remove('is-target');
    dragging = null;
    render();
    schedule(300);
  }
  form.addEventListener('drop', function (event) { if (dragging) { event.preventDefault(); endDrag(); } });
  form.addEventListener('dragend', endDrag);

  /* ---- scrub a number by dragging it sideways (mouse and pen), arrow keys step it ---- */

  function stepFor(kind, value) {
    var a = Math.abs(value);
    if (kind === 'money') { return a < 20 ? 1 : a < 200 ? 5 : a < 2000 ? 10 : a < 20000 ? 100 : 1000; }
    if (kind === 'pct' || kind === 'spct' || kind === 'rate') { return 0.5; }
    if (kind === 'num') { return a < 20 ? 1 : a < 200 ? 5 : 10; }
    return 1;
  }
  function tidy(value, step) { return Math.round(value / step) * step; }

  var scrub = null;
  form.addEventListener('pointerdown', function (event) {
    var input = event.target.closest && event.target.closest('.pb-tok input[data-kind]');
    if (!input || closed || document.activeElement === input || event.pointerType === 'touch' || event.button !== 0) { return; }
    event.preventDefault();
    scrub = { input: input, x: event.clientX, start: parseFloat(input.value) || 0, moved: false, id: event.pointerId };
    try { input.setPointerCapture(event.pointerId); } catch (e) { /* keeps working without capture */ }
  });
  form.addEventListener('pointermove', function (event) {
    if (!scrub || event.pointerId !== scrub.id) { return; }
    var dx = event.clientX - scrub.x;
    if (!scrub.moved && Math.abs(dx) < 4) { return; }
    scrub.moved = true;
    scrub.input.closest('.pb-tok').classList.add('is-scrubbing');
    var kind = scrub.input.getAttribute('data-kind');
    var step = stepFor(kind, scrub.start);
    var value = number(tidy(scrub.start + Math.round(dx / 6) * step, step), kind, scrub.start);
    if (String(value) !== scrub.input.value) {
      scrub.input.value = String(Math.round(value * 100) / 100);
      scrub.input.dispatchEvent(new Event('input', { bubbles: true }));
    }
  });
  function endScrub(event) {
    if (!scrub || (event && event.pointerId !== scrub.id)) { return; }
    var s = scrub;
    scrub = null;
    s.input.closest('.pb-tok').classList.remove('is-scrubbing');
    if (!s.moved) { s.input.focus(); s.input.select(); }
  }
  form.addEventListener('pointerup', endScrub);
  form.addEventListener('pointercancel', endScrub);
  form.addEventListener('keydown', function (event) {
    var input = event.target;
    if (!input.matches || !input.matches('.pb-tok input[data-kind]') || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown')) { return; }
    event.preventDefault();
    var kind = input.getAttribute('data-kind'), current = parseFloat(input.value) || 0;
    var step = stepFor(kind, current) * (event.shiftKey ? 10 : 1);
    var value = number(tidy(current + (event.key === 'ArrowUp' ? step : -step), step), kind, current);
    input.value = String(Math.round(value * 100) / 100);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });

  window.addEventListener('beforeunload', function (event) {
    if (inFlight || dirty) { save(); event.preventDefault(); event.returnValue = ''; }
  });

  form.querySelectorAll('.pb-tok input').forEach(sizeInput);
  render();
  if (stateEl && !stateEl.textContent) { say('Saved'); }
})();
