/* GCC Agents (Table and Map): the agent detail panel. Data comes from the page
   (GCC_AGENTS.rows, built by gcc_page.agent_rows); Turn on/off go through gcc_agents_toggle.js. */
(function () {
  'use strict';
  var U = window.GCCUtil, esc = U.esc;
  var A = window.GCC_AGENTS || {};
  var rows = {};
  (A.rows || []).forEach(function (r) { rows[r.action_type] = r; });
  var panel = document.getElementById('agentPanel');
  var board = document.getElementById('agentsBoard');
  var opener = null, current = null;
  if (!panel) return;

  function $(id) { return document.getElementById(id); }
  function list(xs) { return xs && xs.length ? xs.map(esc).join(', ') : 'Nothing'; }

  function open(at, from) {
    var r = rows[at];
    if (!r) return;
    current = at;
    opener = from || document.activeElement;
    $('apName').textContent = r.name;
    $('apDesc').textContent = r.description || '';
    $('apLayer').textContent = 'Layer ' + r.layer;
    $('apStatus').innerHTML = r.suggested ? '<span class="gcc-status suggested">Suggested</span>'
      : '<span class="gcc-status ' + esc(r.status) + '">' + esc(r.status_text) + '</span>' +
        (r.status === 'locked' && r.lock_condition ? ' · ' + esc(r.lock_condition) : '');
    $('apProduced').innerHTML = r.produced_url ? '<a href="' + esc(r.produced_url) + '">Open the latest document</a>' : 'Nothing yet';
    $('apUses').innerHTML = list(r.uses);
    $('apFeeds').innerHTML = list(r.feeds);
    $('apRan').textContent = r.last_ran;
    $('apValue').innerHTML = '<span class="gcc-sim"><span class="gcc-sim-tag">' + esc(A.simulatedLabel) + '</span>' +
      '<span>' + esc(r.value_text) + '</span><span class="gcc-sim-note">' + esc(A.simulatedNote) + '</span></span>';

    var act = $('apActions');
    var h = '';
    if (r.status === 'locked') {
      h = '<p class="gcc-small gcc-muted">This layer opens later' + (r.lock_condition ? ': ' + esc(r.lock_condition) : '') + '.</p>';
    } else if (r.triggered) {
      h = '<p class="gcc-small gcc-muted">This agent starts on its own when something happens, so it is always on.</p>';
    } else if (r.active) {
      h = '<a class="gcc-btn sm" href="' + esc(A.setupUrl) + '">Settings</a>' +
        (r.root ? '' : '<button type="button" class="gcc-btn sm" data-turn-off="' + esc(r.action_type) + '">Turn off</button>');
    } else {
      h = '<button type="button" class="gcc-btn sm gold" data-turn-on="' + esc(r.action_type) + '">Turn it on</button>' +
        '<a class="gcc-btn sm" href="' + esc(A.setupUrl) + '">Settings</a>' +
        '<p class="gcc-small gcc-muted" style="flex-basis:100%;margin:0">' + esc(A.turnOnNote) + '</p>';
    }
    act.innerHTML = h;
    var msg = panel.querySelector('.gcc-msg'); if (msg) msg.textContent = '';
    if (window.GCCAgents) window.GCCAgents.wire(act);
    if (window.GCCPanelExtra) window.GCCPanelExtra(at, $('apPeers'));

    document.querySelectorAll('.gcc-agent[aria-pressed="true"]').forEach(function (b) { b.setAttribute('aria-pressed', 'false'); });
    var card = document.getElementById('wewN_' + at);
    if (card) card.setAttribute('aria-pressed', 'true');
    panel.hidden = false;
    if (board) board.classList.remove('no-panel');
    panel.focus();
    var url = new URL(window.location); url.searchParams.set('agent', at);
    history.replaceState(null, '', url);
  }

  function close() {
    panel.hidden = true;
    if (board) board.classList.add('no-panel');
    document.querySelectorAll('.gcc-agent[aria-pressed="true"]').forEach(function (b) { b.setAttribute('aria-pressed', 'false'); });
    var url = new URL(window.location); url.searchParams.delete('agent');
    history.replaceState(null, '', url);
    current = null;
    if (opener && opener.focus) opener.focus();
  }

  $('apClose').addEventListener('click', close);
  panel.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-open-agent], .gcc-agent[data-agent]');
    if (!b) return;
    var at = b.getAttribute('data-open-agent') || b.getAttribute('data-agent');
    if (current === at && b.classList.contains('gcc-agent')) { close(); return; }
    open(at, b);
  });

  window.GCCPanel = { open: open, close: close, current: function () { return current; }, rows: rows };

  var want = new URLSearchParams(location.search).get('agent');
  if (want && rows[want]) setTimeout(function () { open(want, document.getElementById('wewN_' + want)); }, 0);
})();
