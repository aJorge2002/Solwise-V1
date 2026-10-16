/* Dashboard tabs: left and right arrow keys, Home and End move between the tab links (they stay ordinary links). */
(function () {
  "use strict";
  function nextIndex(index, key, count) {
    if (count < 1) { return -1; }
    if (key === "ArrowRight") { return (index + 1) % count; }
    if (key === "ArrowLeft") { return (index - 1 + count) % count; }
    if (key === "Home") { return 0; }
    if (key === "End") { return count - 1; }
    return -1;
  }
  var api = { nextIndex: nextIndex };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; }
  if (typeof document === "undefined") { return; }
  var links = Array.prototype.slice.call(document.querySelectorAll(".dash-tabs a"));
  links.forEach(function (link, index) {
    link.addEventListener("keydown", function (event) {
      var target = nextIndex(index, event.key, links.length);
      if (target >= 0) { event.preventDefault(); links[target].focus(); }
    });
  });
})();
