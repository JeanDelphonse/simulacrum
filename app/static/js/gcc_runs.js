/* GCC agent runs (brought back from the old Journey tab): Stop / Start now / Restart / Retry on
   each run, the "Latest run" filters on Agents -> Table, and a refresh of every run on the page
   while any of them is starting, running or waiting its turn. Cells come from the server
   (_run.html via /gcc/runs), so this file holds no status wording of its own. No model calls. */
(function () {
  'use strict';
  var U = window.GCCUtil, G = window.GCC || {};
  if (!U || !G.urls || !G.urls.runs) return;
  var POLL = Math.max(2000, G.runPollMs || 5000);
  var timer = null, busy = false;

  function cells() { return Array.prototype.slice.call(document.querySelectorAll('.gcc-run[data-run-key]')); }
  function anyActive() { return cells().some(function (c) { return c.getAttribute('data-run-active') === 'true'; }); }

  function schedule() {
    if (timer) { clearTimeout(timer); timer = null; }
    if (anyActive()) timer = setTimeout(refresh, POLL);
  }

  function refresh() {
    if (timer) { clearTimeout(timer); timer = null; }
    if (busy) return Promise.resolve();
    var keys = [];
    cells().forEach(function (c) {
      var k = c.getAttribute('data-run-key');
      if (keys.indexOf(k) === -1) keys.push(k);
    });
    if (!keys.length) return Promise.resolve();
    busy = true;
    return U.api(G.urls.runs + '?keys=' + encodeURIComponent(keys.join(','))).then(function (d) {
      var got = (d && d.cells) || {};
      cells().forEach(function (c) {
        var v = got[c.getAttribute('data-run-key')];
        if (!v) return;
        var had = c.contains(document.activeElement);
        var wrap = document.createElement('div');
        wrap.innerHTML = v.html.trim();
        var fresh = wrap.firstElementChild;
        if (!fresh) return;
        c.replaceWith(fresh);
        var row = fresh.closest('[data-run-row]');
        if (row) row.setAttribute('data-run-row', v.group);
        if (had) { var b = fresh.querySelector('button, a'); if (b) b.focus(); }
      });
      applyFilter();
    }).catch(function () { /* keep the last statuses; try again on the next tick */ })
      .then(function () { busy = false; schedule(); });
  }

  var WORDS = { stop: 'Stopped.', restart: 'Started again. It runs in the background.',
                requeue: 'Back in the queue. It starts in a minute or so.' };

  document.addEventListener('click', function (ev) {
    var btn = ev.target.closest('[data-run-act]');
    if (!btn) return;
    var act = btn.getAttribute('data-run-act'), id = btn.getAttribute('data-action');
    var cell = btn.closest('.gcc-run');
    if (!id || !cell) return;
    cell.querySelectorAll('button').forEach(function (b) { b.disabled = true; });
    var url = act === 'requeue' ? U.API + '/queue/' + encodeURIComponent(id) + '/retry'
                                : U.API + '/agents/' + encodeURIComponent(id) + '/' + act;
    U.api(url, { method: 'POST' }).then(function () {
      U.toast(WORDS[act] || 'Done.');
      return refresh();
    }).catch(function (e) {
      cell.querySelectorAll('button').forEach(function (b) { b.disabled = false; });
      U.toast('That did not work: ' + (e.message || 'please try again.'));
      refresh();
    });
  });

  /* Agents -> Table: show agents by their latest run */
  var current = 'all';
  function applyFilter() {
    var rows = document.querySelectorAll('tr[data-run-row]');
    if (!rows.length) return;
    var shown = 0;
    rows.forEach(function (tr) {
      var on = current === 'all' || tr.getAttribute('data-run-row') === current;
      tr.hidden = !on;
      if (on) shown++;
    });
    var counts = {};
    rows.forEach(function (tr) { var g = tr.getAttribute('data-run-row'); counts[g] = (counts[g] || 0) + 1; });
    document.querySelectorAll('[data-run-filter]').forEach(function (b) {
      var k = b.getAttribute('data-run-filter');
      var n = b.querySelector('.n');
      if (n) n.textContent = k === 'all' ? rows.length : (counts[k] || 0);
    });
    var empty = document.getElementById('runFilterEmpty');
    if (empty) empty.hidden = shown > 0;
  }
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-run-filter]');
    if (!b) return;
    current = b.getAttribute('data-run-filter');
    document.querySelectorAll('[data-run-filter]').forEach(function (x) {
      x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
    });
    applyFilter();
  });

  // Cycles added by "Load more" bring their own cells; pick them up for the refresh.
  window.GCCRuns = { refresh: refresh, schedule: schedule };
  schedule();
})();
