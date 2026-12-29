/* Turn an agent on or off from the GCC through the Manage Agents endpoints (GCC_V2_PLAN D5):
   PUT /agents when the selection is confirmed, POST /agents/confirm when it is not. The
   server applies the same lock and details rules as the Manage agents page. Turning an
   agent on lets it draft; the member still approves every send. */
(function () {
  'use strict';
  var U = window.GCCUtil;
  var sel = (window.GCC_TODAY && window.GCC_TODAY.selection) || (window.GCC_AGENTS && window.GCC_AGENTS.selection) ||
    { confirmed: true, picks: [] };

  function save(picks) {
    var path = U.API + '/agents' + (sel.confirmed ? '' : '/confirm');
    return U.api(path, { method: sel.confirmed ? 'PUT' : 'POST', body: { selected_agents: picks } });
  }

  function explain(e) {
    var d = (e && e.data) || {};
    if (d.error === 'needs_details') {
      var names = (d.agents || []).map(function (a) { return a.name || a.label || a.action_type; }).join(', ');
      return 'First add the details it needs on Manage agents' + (names ? ' (' + names + ')' : '') + '.';
    }
    return d.message || e.message || 'That did not work. Please try again.';
  }

  function turnOn(actionType) {
    var picks = sel.picks.slice();
    if (picks.indexOf(actionType) < 0) picks.push(actionType);
    return save(picks).then(function (d) { sel.picks = d.selected_agents || picks; sel.confirmed = true; return d; });
  }
  function turnOff(actionType) {
    var picks = sel.picks.filter(function (a) { return a !== actionType; });
    return save(picks).then(function (d) { sel.picks = d.selected_agents || picks; sel.confirmed = true; return d; });
  }

  /* Any [data-turn-on] / [data-turn-off] button on the page */
  function wire(root) {
    (root || document).querySelectorAll('[data-turn-on],[data-turn-off]').forEach(function (b) {
      if (b._gccWired) return;
      b._gccWired = true;
      b.addEventListener('click', function () {
        var on = b.hasAttribute('data-turn-on');
        var at = b.getAttribute(on ? 'data-turn-on' : 'data-turn-off');
        var box = b.closest('[data-msg-box]') || b.closest('section') || b.parentNode;
        var msg = box && box.querySelector('.gcc-msg');
        var label = b.textContent;
        b.disabled = true; b.textContent = on ? 'Turning on…' : 'Turning off…';
        (on ? turnOn(at) : turnOff(at)).then(function () {
          if (msg) msg.textContent = on ? 'On. It starts in your next cycle.' : 'Off. It will not run in your next cycle.';
          setTimeout(function () { window.location.reload(); }, 700);
        }).catch(function (e) {
          b.disabled = false; b.textContent = label;
          var text = explain(e);
          if (msg) msg.textContent = text; else U.toast(text);
        });
      });
    });
  }

  window.GCCAgents = { turnOn: turnOn, turnOff: turnOff, wire: wire, explain: explain, selection: sel };
  wire(document);
})();
