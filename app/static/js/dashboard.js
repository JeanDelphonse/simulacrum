/* Dashboard v2: filter chips, "Show all", and the "+ Add" source toggle.
   Works on the server-rendered rows; without JS every chip-less view still works
   and "Show all" is a plain link (?all=1). */
(function () {
  'use strict';
  var rows = Array.prototype.slice.call(document.querySelectorAll('#dashRows > .dash-row'));
  var chips = Array.prototype.slice.call(document.querySelectorAll('.dash-chip[data-filter]'));
  var more = document.getElementById('dashShowAll');
  var none = document.getElementById('dashFilterEmpty');
  var expanded = false;

  function apply(filter) {
    var shown = 0;
    rows.forEach(function (r) {
      var match = filter === 'all' || r.getAttribute('data-group') === filter;
      // The cap applies only under All; a filtered view lists every match.
      var capped = filter === 'all' && !expanded && r.hasAttribute('data-extra');
      r.hidden = !match || capped;
      if (!r.hidden) shown++;
    });
    chips.forEach(function (c) { c.setAttribute('aria-pressed', c.getAttribute('data-filter') === filter ? 'true' : 'false'); });
    if (more) more.hidden = filter !== 'all' || expanded;
    if (none) none.hidden = shown > 0;
  }

  chips.forEach(function (c) {
    c.addEventListener('click', function () { apply(c.getAttribute('data-filter')); });
  });
  if (more) {
    more.addEventListener('click', function (e) {
      e.preventDefault();
      expanded = true;
      var first = rows.filter(function (r) { return r.hasAttribute('data-extra'); })[0];
      apply('all');
      if (first) { var a = first.querySelector('a, button'); if (a) a.focus(); }
    });
  }

  var b = document.getElementById('srcAddBtn'), box = document.getElementById('srcAdd');
  if (b && box) {
    b.addEventListener('click', function () {
      var open = box.hidden; box.hidden = !open; b.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) { var f = box.querySelector('input[type=file]'); if (f) f.focus(); }
    });
  }
})();
