/* solwise. Workspace map (2026-10-20): draws a soft curve from the business in the middle to each branch, redrawn when the
   page changes size, and lights a branch's curve while the pointer or focus is in it. Without this file the map is the same
   cards with no curves. Nothing here fetches or saves. */
(function () {
  'use strict';
  var map = document.querySelector('[data-map]');
  if (!map) { return; }
  var svg = map.querySelector('[data-map-lines]');
  var center = map.querySelector('[data-map-center]');
  var NS = 'http://www.w3.org/2000/svg';
  var drawn = false;

  function draw() {
    while (svg.firstChild) { svg.removeChild(svg.firstChild); }
    if (getComputedStyle(svg).display === 'none') { return; }
    var box = map.getBoundingClientRect();
    var c = center.getBoundingClientRect();
    var cy = c.top + c.height / 2 - box.top;
    map.querySelectorAll('[data-branch]').forEach(function (branch) {
      var b = branch.getBoundingClientRect();
      var left = b.left + b.width / 2 < c.left + c.width / 2;
      var x1 = left ? c.left - box.left : c.right - box.left;
      var y1 = cy + Math.max(-c.height / 3, Math.min(c.height / 3, (b.top + b.height / 2 - box.top - cy) * 0.25));
      var x2 = left ? b.right - box.left : b.left - box.left;
      var y2 = b.top - box.top + Math.min(34, b.height / 2);
      var bend = Math.abs(x2 - x1) * 0.5;
      var path = document.createElementNS(NS, 'path');
      path.setAttribute('d', 'M' + x1 + ',' + y1 + ' C' + (x1 + (left ? -bend : bend)) + ',' + y1 + ' ' + (x2 + (left ? bend : -bend)) + ',' + y2 + ' ' + x2 + ',' + y2);
      path.setAttribute('class', 'wm-' + branch.getAttribute('data-branch'));
      path.setAttribute('data-for', branch.getAttribute('data-branch'));
      var colour = getComputedStyle(branch).getPropertyValue('--c').trim();
      if (colour) { path.style.stroke = colour; }
      svg.appendChild(path);
      try { path.style.setProperty('--len', Math.ceil(path.getTotalLength())); } catch (e) { /* older browsers: no draw-in */ }
      var dot = document.createElementNS(NS, 'circle');
      dot.setAttribute('cx', x2); dot.setAttribute('cy', y2); dot.setAttribute('r', 4);
      if (lit[branch.getAttribute('data-branch')]) { path.classList.add('is-hot'); }
      if (drawn) { path.style.animation = 'none'; }
      dot.setAttribute('class', 'wm-' + branch.getAttribute('data-branch'));
      if (colour) { dot.style.fill = colour; }
      svg.appendChild(dot);
    });
    drawn = true;   // the draw-in plays once, not on every resize

  }

  var lit = {};   // ids lit by hover, focus or the address, re-applied after every redraw
  function hot(id, on) {
    if (on) { lit[id] = true; } else { delete lit[id]; }
    var path = svg.querySelector('path[data-for="' + id + '"]');
    if (path) { path.classList.toggle('is-hot', on); }
  }
  map.querySelectorAll('[data-branch]').forEach(function (branch) {
    var id = branch.getAttribute('data-branch');
    ['mouseenter', 'focusin'].forEach(function (e) { branch.addEventListener(e, function () { hot(id, true); }); });
    ['mouseleave', 'focusout'].forEach(function (e) { branch.addEventListener(e, function () { hot(id, false); }); });
  });

  var pending = null;
  function later() { cancelAnimationFrame(pending); pending = requestAnimationFrame(draw); }
  if (window.ResizeObserver) { new ResizeObserver(later).observe(map); } else { window.addEventListener('resize', later); }
  draw();

  /* a link to /work#plans (from the Plans board, for example) brings that branch forward */
  function focusFromHash() {
    var id = location.hash.slice(1);
    var branch = id && /^[a-z]+$/.test(id) && map.querySelector('[data-branch="' + id + '"]');
    map.querySelectorAll('.is-focus').forEach(function (b) { b.classList.remove('is-focus'); });
    if (!branch) { return; }
    branch.classList.add('is-focus');
    branch.scrollIntoView({ block: 'center', behavior: 'smooth' });
    hot(id, true);
  }
  window.addEventListener('hashchange', focusFromHash);
  focusFromHash();
})();
