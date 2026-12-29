/* GCC Agents → Map: scope and layer filters, Compare with peers, and the replay surface.
   It implements window.WealthWorldReplay (ready/show/focus/pulse/stopAuto/reduced) on the
   server-rendered board, so the existing world_replay.js plays any past cycle here
   unchanged (GCC_V2_PLAN D2). Nothing here calls a model; replay reads stored records. */
(function () {
  'use strict';
  var U = window.GCCUtil, esc = U.esc;
  var A = window.GCC_AGENTS || {};
  var root = document.getElementById('wewRoot');
  if (!root) return;
  var reduced = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var announce = function (t) { var a = document.getElementById('mapAnnounce'); if (a) a.textContent = t; };

  /* ── Scope (My N / All) and layer filter ─────────────────────────────── */
  var scope = 'mine';
  function setScope(s) {
    scope = s;
    root.setAttribute('data-scope', s);
    root.querySelectorAll('.gcc-scope button').forEach(function (b) {
      b.setAttribute('aria-pressed', b.getAttribute('data-scope') === s ? 'true' : 'false');
    });
    root.querySelectorAll('li.is-other').forEach(function (li) { li.hidden = s !== 'all'; });
    root.querySelectorAll('.gcc-lane:not(.locked)').forEach(function (lane) {
      var visible = lane.querySelectorAll('.gcc-cards > li:not([hidden])').length;
      var empty = lane.querySelector('.gcc-lane-empty');
      if (!visible && !empty) {
        empty = document.createElement('p');
        empty.className = 'gcc-lane-empty gcc-small gcc-muted';
        empty.textContent = 'No agents on in this layer. Choose All to see what you could turn on.';
        lane.querySelector('.gcc-cards').after(empty);
      } else if (empty) {
        empty.hidden = !!visible;
      }
    });
    var url = new URL(window.location);
    if (s === 'all') url.searchParams.set('scope', 'all'); else url.searchParams.delete('scope');
    history.replaceState(null, '', url);
  }
  root.querySelectorAll('.gcc-scope button').forEach(function (b) {
    b.addEventListener('click', function () { setScope(b.getAttribute('data-scope')); });
  });
  var layerSel = document.getElementById('mapLayer');
  if (layerSel) {
    layerSel.addEventListener('change', function () {
      var v = layerSel.value;
      root.querySelectorAll('.gcc-lane').forEach(function (lane) {
        lane.hidden = !!v && lane.getAttribute('data-layer') !== v;
      });
    });
  }
  var params = new URLSearchParams(location.search);
  var wantAgent = params.get('agent');
  var wantRow = wantAgent && (A.rows || []).filter(function (r) { return r.action_type === wantAgent; })[0];
  setScope(params.get('scope') === 'all' || (wantRow && !wantRow.active && !wantRow.suggested) ? 'all' : 'mine');

  /* ── The replay surface for world_replay.js ──────────────────────────── */
  function card(at) { return document.getElementById('wewN_' + at); }
  function pulse(at) {
    var c = card(at);
    if (!c || reduced) return;
    c.classList.remove('wew-pulse');
    void c.offsetWidth;
    c.classList.add('wew-pulse');
  }
  window.WealthWorldReplay = {
    ready: function () { return true; },
    show: function (types) {
      var known = (types || []).filter(function (at) { return !!card(at); });
      var hidden = known.some(function (at) { var li = card(at).closest('li'); return li && li.hidden; });
      if (hidden) setScope('all');
      if (layerSel && layerSel.value) { layerSel.value = ''; layerSel.dispatchEvent(new Event('change')); }
      return known;
    },
    focus: function (types, orch) {
      var on = {};
      (types || []).forEach(function (at) { on[at] = true; });
      root.querySelectorAll('.gcc-agent').forEach(function (c) {
        var at = c.getAttribute('data-agent');
        c.classList.toggle('wrp-dim', types !== null && !on[at]);
        c.classList.toggle('wrp-lit', !!on[at]);
      });
      var o = document.getElementById('wewOrc');
      if (o) o.classList.toggle('wrp-lit', !!orch);
      root.classList.toggle('wrp-on', types !== null);
      var first = (types || [])[0];
      if (first && card(first) && card(first).scrollIntoView) {
        card(first).scrollIntoView({ block: 'nearest', behavior: reduced ? 'auto' : 'smooth' });
      }
    },
    pulse: pulse,
    stopAuto: function () { /* the Map has no auto mode (GCC_V2_PLAN D3) */ },
    reduced: function () { return reduced; }
  };

  /* Nothing to play: say why, with the same words as the Activity storyboard */
  var replayMsg = document.getElementById('mapReplayMsg');
  function noReplay(d) {
    if (!replayMsg) return;
    var why = {
      before_launch: 'Cycle replays start with cycles that finish after replays were turned on. Your next cycle will have one.',
      settling: 'The replay for this cycle appears once its agents finish.',
      running: 'The replay for this cycle appears once its agents finish.',
      unavailable: 'A replay could not be made for this cycle.'
    };
    replayMsg.textContent = (d.state === 'quiet' && d.message) || why[d.state] || 'There is no replay for this cycle yet.';
    replayMsg.hidden = false;
  }
  function startReplay(id) {
    if (replayMsg) replayMsg.hidden = true;
    window.WorldReplay.start(id, U.API, noReplay);
  }
  var replayBtn = document.getElementById('mapReplay');
  if (replayBtn && window.WorldReplay) {
    replayBtn.addEventListener('click', function () { startReplay(replayBtn.getAttribute('data-cycle')); });
  }
  var replayId = params.get('replay');
  if (replayId && window.WorldReplay) startReplay(replayId);

  /* ── Compare with peers (same /world/peer-signal and /api/blends endpoints) ── */
  var peersOn = false, peerModel = null;
  var peersBtn = document.getElementById('mapPeers');
  function peerEntry(at) { return peerModel && peerModel.agents ? peerModel.agents[at] : null; }
  function blendsFor(at) {
    return (peerModel && peerModel.blends || []).filter(function (b) { return b.agent_key === at; });
  }
  function fmt(v, unit) {
    if (v === null || v === undefined || v === '') return '—';
    var n = Number(v);
    if (isNaN(n)) return String(v);
    if (unit === 'USD') return '$' + Math.round(n).toLocaleString();
    if (unit === '%') return (Math.round(n * 10) / 10) + '%';
    return (Math.round(n * 100) / 100) + (unit ? ' ' + unit : '');
  }
  function badges() {
    root.querySelectorAll('[data-peer-badge]').forEach(function (b) {
      var at = b.closest('.gcc-agent').getAttribute('data-agent');
      var e = peersOn ? peerEntry(at) : null;
      var n = e ? (e.pending || 0) + (e.blends || 0) : 0;
      b.hidden = !n;
      b.textContent = n ? n + ' from peers' : '';
    });
  }
  function loadPeers() {
    return U.api(U.API + '/world/peer-signal').then(function (m) { peerModel = m; return m; });
  }
  function setPeers(on) {
    if (!peersBtn) return;
    if (!on) {
      peersOn = false;
      peersBtn.setAttribute('aria-pressed', 'false');
      document.getElementById('mapPeersNote').hidden = true;
      badges(); refreshPanel();
      announce('Peer suggestions hidden.');
      return;
    }
    peersBtn.disabled = true;
    loadPeers().then(function (m) {
      if (!m || m.enabled === false) { U.toast('Compare with peers is switched off for this platform.'); return; }
      peersOn = true;
      peersBtn.setAttribute('aria-pressed', 'true');
      document.getElementById('mapPeersNote').hidden = false;
      badges(); refreshPanel();
      announce('Peer suggestions shown. ' + (m.pending_total || 0) + ' waiting.');
    }).catch(function (e) { U.toast('Could not load peer suggestions: ' + e.message); })
      .then(function () { peersBtn.disabled = false; });
  }
  if (peersBtn) peersBtn.addEventListener('click', function () { setPeers(!peersOn); });

  function refreshPanel() {
    var cur = window.GCCPanel && window.GCCPanel.current();
    if (cur) window.GCCPanelExtra(cur, document.getElementById('apPeers'));
  }
  window.GCCPanelExtra = function (at, box) {
    if (!box) return;
    var e = peersOn ? peerEntry(at) : null;
    if (!e) { box.hidden = true; box.innerHTML = ''; return; }
    var h = '<b>From your calibration circle</b>';
    blendsFor(at).forEach(function (b) {
      h += '<div class="gcc-blend"><div class="gcc-small"><b>' + esc(b.param_label || b.param_key) + '</b></div>';
      if (b.locked) {
        h += '<p class="gcc-small gcc-muted">' + esc((peerModel.reciprocity && peerModel.reciprocity.reason) ||
          'Contribute on a peer\'s engine to unlock this recommendation.') + '</p></div>';
        return;
      }
      var bits = [];
      if (b.owner_prior !== null && b.owner_prior !== undefined && b.owner_prior !== '') bits.push('Yours: ' + esc(fmt(b.owner_prior, b.unit)));
      if (b.range_low !== null && b.range_high !== null) bits.push('peers: ' + esc(fmt(b.range_low, b.unit)) + ' to ' + esc(fmt(b.range_high, b.unit)));
      if (bits.length) h += '<p class="gcc-small" style="margin:.2rem 0">' + bits.join(' · ') + '</p>';
      h += '<p class="gcc-small" style="margin:.2rem 0">Suggested: <b>' + esc(fmt(b.recommendation, b.unit)) + '</b>' +
        (b.spread_signal ? ' (' + (b.spread_signal === 'tight' ? 'peers mostly agree' : 'peers differ a lot') + ')' : '') + '</p>';
      if (b.rationale) h += '<p class="gcc-small gcc-muted" style="margin:.2rem 0">' + esc(b.rationale) + '</p>';
      h += '<div class="gcc-row"><button type="button" class="gcc-btn sm navy" data-blend="' + esc(b.id) + '" data-decision="accepted">Accept</button>' +
        '<button type="button" class="gcc-btn sm" data-blend="' + esc(b.id) + '" data-decision="kept">Keep mine</button></div></div>';
    });
    if (e.pending) {
      h += '<p class="gcc-small gcc-muted">' + e.pending + ' suggestion' + (e.pending === 1 ? '' : 's') + ' from ' +
        (e.contributors || 0) + ' peer' + (e.contributors === 1 ? '' : 's') + ' waiting. They are combined at your next cycle.</p>';
    } else if (!blendsFor(at).length) {
      h += '<p class="gcc-small gcc-muted">Shared with your circle. No suggestions yet.</p>';
    }
    box.innerHTML = h;
    box.hidden = false;
  };
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-blend]');
    if (!b) return;
    var at = window.GCCPanel && window.GCCPanel.current();
    b.disabled = true;
    U.api('/api/blends/' + encodeURIComponent(b.getAttribute('data-blend')) + '/decision',
      { method: 'POST', body: { decision: b.getAttribute('data-decision') } }).then(function () {
      U.toast(b.getAttribute('data-decision') === 'accepted' ? 'Applied. It runs on the combined value next cycle.' : 'Kept your own value. Nothing changed.');
      return loadPeers();
    }).then(function () { badges(); if (at) window.GCCPanelExtra(at, document.getElementById('apPeers')); })
      .catch(function (e) { b.disabled = false; U.toast(e.message); });
  });
  if (params.get('peers') === '1') setPeers(true);
})();
