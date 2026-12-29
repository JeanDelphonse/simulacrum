/* The simulation page (SIMULATION_PAGE_V2_PLAN.md). Vanilla JS, no framework.
 *
 *  - Layer tabs: WAI-ARIA tabs (arrow keys, Home/End), ?layer=N kept in the URL
 *    with history.replaceState; switching never reloads.
 *  - Opportunities: accordion of real <button aria-expanded>.
 *  - More menu: menu button; Escape closes and returns focus.
 *  - Agent switches and "Turn on the N recommended" save through
 *    PUT /api/simulations/<id>/agents (the endpoint Manage Agents saves with),
 *    then re-render the live parts from GET /simulations/<id>/page-state. On a
 *    failure the switch goes back and the error is shown.
 *  - While generating: polls the simulation and reloads as layers arrive.
 *  - While an agent runs: refreshes the live parts every 10 s until none runs.
 */
(function () {
  'use strict';

  var dataEl = document.getElementById('spData');
  if (!dataEl) { return; }
  var D = JSON.parse(dataEl.textContent);
  var root = function () { return window.ROOT || ''; };
  var RUN_POLL_MS = 10000;      // same cadence as the page it replaces
  var GEN_POLL_MS = 3000;       // same cadence as sse.js
  var runTimer = null;

  function $(id) { return document.getElementById(id); }
  function qsa(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // ── Toast ────────────────────────────────────────────────────────────────
  function toast(msg) {
    var el = $('spToast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.classList.remove('show'); }, 4000);
  }

  // ── Tabs ─────────────────────────────────────────────────────────────────
  function tabs() { return qsa('#spTablist [role="tab"]'); }
  function currentLayer() {
    var t = document.querySelector('#spTablist [aria-selected="true"]');
    return t ? parseInt(t.dataset.layer, 10) : 1;
  }
  // Bring a tab into view inside the (mobile) scrolling tab row only; never
  // scroll the page itself.
  function revealTab(t, center) {
    var row = $('spTablist');
    if (!row || row.scrollWidth <= row.clientWidth) { return; }
    var left = t.offsetLeft - row.offsetLeft, right = left + t.offsetWidth;
    if (center) { row.scrollLeft = left - (row.clientWidth - t.offsetWidth) / 2; }
    else if (left < row.scrollLeft) { row.scrollLeft = left; }
    else if (right > row.scrollLeft + row.clientWidth) { row.scrollLeft = right - row.clientWidth; }
  }
  function selectLayer(n, focusTab) {
    tabs().forEach(function (t) {
      var on = parseInt(t.dataset.layer, 10) === n;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
      t.classList.toggle('is-active', on);
      if (on) {
        if (focusTab) { t.focus({ preventScroll: true }); }
        revealTab(t, false);
      }
    });
    qsa('.sp-panel').forEach(function (p) { p.hidden = parseInt(p.dataset.layer, 10) !== n; });
    var url = new URL(window.location.href);
    url.searchParams.set('layer', String(n));
    history.replaceState(history.state, '', url.pathname + url.search + url.hash);
  }
  $('spTabsWrap').addEventListener('click', function (e) {
    var t = e.target.closest('[role="tab"]');
    if (t) { selectLayer(parseInt(t.dataset.layer, 10), false); }
  });
  $('spTabsWrap').addEventListener('keydown', function (e) {
    var t = e.target.closest('[role="tab"]');
    if (!t) { return; }
    var list = tabs();
    var i = list.indexOf(t);
    var next = null;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { next = list[(i + 1) % list.length]; }
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { next = list[(i - 1 + list.length) % list.length]; }
    else if (e.key === 'Home') { next = list[0]; }
    else if (e.key === 'End') { next = list[list.length - 1]; }
    if (next) {
      e.preventDefault();
      selectLayer(parseInt(next.dataset.layer, 10), true);
    }
  });
  (function keepActiveTabInView() {
    var t = document.querySelector('#spTablist [aria-selected="true"]');
    if (t) { revealTab(t, true); }
  })();

  // ── Opportunities accordion ──────────────────────────────────────────────
  document.addEventListener('click', function (e) {
    var b = e.target.closest('.sp-opp-btn');
    if (!b) { return; }
    var body = $(b.getAttribute('aria-controls'));
    var open = b.getAttribute('aria-expanded') !== 'true';
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (body) { body.hidden = !open; }
    b.closest('.sp-opp').classList.toggle('is-open', open);
  });

  // ── More menu ────────────────────────────────────────────────────────────
  var moreBtn = $('spMoreBtn'), menu = $('spMoreMenu');
  function menuItems() { return qsa('[role="menuitem"]', menu); }
  function openMenu(focusFirst) {
    menu.hidden = false;
    moreBtn.setAttribute('aria-expanded', 'true');
    if (focusFirst !== false) { var it = menuItems()[0]; if (it) { it.focus(); } }
  }
  function closeMenu(returnFocus) {
    if (!menu || menu.hidden) { return; }
    menu.hidden = true;
    moreBtn.setAttribute('aria-expanded', 'false');
    if (returnFocus) { moreBtn.focus(); }
  }
  if (moreBtn && menu) {
    moreBtn.addEventListener('click', function () { if (menu.hidden) { openMenu(); } else { closeMenu(false); } });
    moreBtn.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openMenu(); }
    });
    menu.addEventListener('keydown', function (e) {
      var items = menuItems(), i = items.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); closeMenu(true); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
      else if (e.key === 'Home') { e.preventDefault(); items[0].focus(); }
      else if (e.key === 'End') { e.preventDefault(); items[items.length - 1].focus(); }
      else if (e.key === 'Tab') { closeMenu(false); }
    });
    document.addEventListener('click', function (e) {
      if (!menu.hidden && !e.target.closest('#spMore')) { closeMenu(false); }
    });
  }

  // ── Export PDF (owner, complete; same endpoint as before) ────────────────
  var exportBtn = $('spExportBtn');
  if (exportBtn) {
    exportBtn.addEventListener('click', function () {
      closeMenu(true);
      toast('Preparing your PDF…');
      fetch(root() + '/api/simulations/' + D.sim_id + '/export', { method: 'POST' }).then(function (res) {
        if (!res.ok) { throw new Error('Export failed'); }
        return res.blob();
      }).then(function (blob) {
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url; a.download = 'simisi_' + D.sim_id + '.pdf';
        document.body.appendChild(a); a.click(); a.remove();
        URL.revokeObjectURL(url);
      }).catch(function (e) { toast(e.message); });
    });
  }

  // ── Modals (share, bulk confirm) ─────────────────────────────────────────
  var modalReturn = null;
  function openModal(id, focusSel) {
    modalReturn = document.activeElement;
    var m = $(id);
    m.hidden = false;
    var f = m.querySelector(focusSel || 'input, button');
    if (f) { f.focus(); }
  }
  function closeModal(m) {
    m.hidden = true;
    if (modalReturn && document.body.contains(modalReturn)) { modalReturn.focus(); }
  }
  qsa('.sp-modal').forEach(function (m) {
    m.addEventListener('click', function (e) {
      if (e.target === m || e.target.closest('[data-close-modal]')) { closeModal(m); }
    });
    m.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { closeModal(m); return; }
      if (e.key !== 'Tab') { return; }
      var f = qsa('button, input, select, textarea, a[href]', m).filter(function (x) { return !x.disabled && x.offsetParent !== null; });
      if (!f.length) { return; }
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    });
  });

  $('spShareBtn').addEventListener('click', function () { openModal('spShareModal', '#shareEmail'); });
  $('spShareSend').addEventListener('click', function () {
    var err = $('shareError');
    err.hidden = true;
    fetch(root() + '/api/simulations/' + D.sim_id + '/collaborators', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: $('shareEmail').value, permission_level: $('sharePermission').value })
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (d) {
        if (!res.ok) { throw new Error(d.error || 'The invitation could not be sent.'); }
        closeModal($('spShareModal'));
        toast('Invitation sent.');
      });
    }).catch(function (e) { err.textContent = e.message; err.hidden = false; });
  });

  var resultsBtn = $('spResultsBtn');
  if (resultsBtn) {
    resultsBtn.addEventListener('click', function () {
      if (window.openFeedbackModal) { window.openFeedbackModal({ simulation_id: D.sim_id }); }
    });
  }

  // ── Saving the agent selection (PUT /agents, as Manage Agents does) ──────
  function saveSelection(list) {
    return fetch(root() + '/api/simulations/' + D.sim_id + '/agents', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ selected_agents: list })
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (d) {
        if (!res.ok) { throw new Error(d.message || d.error || 'Your change could not be saved.'); }
        D.selection = d.selected_agents || list;
        return d;
      });
    });
  }

  document.addEventListener('click', function (e) {
    var sw = e.target.closest('.sp-switch');
    if (!sw || sw.disabled || sw.getAttribute('aria-busy') === 'true') { return; }
    var at = sw.dataset.agent;
    var turnOn = sw.getAttribute('aria-checked') !== 'true';
    sw.setAttribute('aria-checked', turnOn ? 'true' : 'false');
    sw.setAttribute('aria-busy', 'true');
    var list = D.selection.filter(function (x) { return x !== at; });
    if (turnOn) { list.push(at); }
    saveSelection(list).then(function () {
      toast((D.agents[at] ? D.agents[at].label : 'Agent') + (turnOn ? ' is on. It drafts; you approve every send.' : ' is off.'));
      return refresh(false);
    }).catch(function (err) {
      sw.setAttribute('aria-checked', turnOn ? 'false' : 'true');
      toast(err.message);
    }).then(function () { sw.removeAttribute('aria-busy'); });
  });

  // ── Turn on the N recommended ────────────────────────────────────────────
  var bulkIds = [];
  document.addEventListener('click', function (e) {
    var b = e.target.closest('.sp-bulk');
    if (!b) { return; }
    bulkIds = (b.dataset.agents || '').split(' ').filter(Boolean);
    $('spBulkText').textContent = b.dataset.confirm || '';
    $('spBulkList').innerHTML = bulkIds.map(function (at) {
      var a = D.agents[at] || { label: at, description: '' };
      return '<li><strong>' + esc(a.label) + '</strong>' + (a.description ? '<span>' + esc(a.description) + '</span>' : '') + '</li>';
    }).join('');
    $('spBulkErr').hidden = true;
    openModal('spBulkModal', '#spBulkGo');
  });
  $('spBulkGo').addEventListener('click', function () {
    var go = $('spBulkGo');
    go.disabled = true;
    var list = D.selection.slice();
    bulkIds.forEach(function (at) { if (list.indexOf(at) < 0) { list.push(at); } });
    saveSelection(list).then(function () {
      closeModal($('spBulkModal'));
      toast(bulkIds.length + ' agents are on. They draft; you approve every send.');
      return refresh(false);
    }).catch(function (err) {
      $('spBulkErr').textContent = err.message;
      $('spBulkErr').hidden = false;
    }).then(function () { go.disabled = false; });
  });

  // ── Build this with agents: mark the agents that serve this opportunity ──
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-build]');
    if (!b) { return; }
    var ids = (b.closest('.sp-opp').dataset.agents || '').split(' ').filter(Boolean);
    var side = $('sp-side-' + b.dataset.build);
    if (!side) { return; }
    var first = null;
    qsa('.sp-agent', side).forEach(function (li) {
      var hit = ids.indexOf(li.dataset.agent) >= 0;
      li.classList.toggle('is-for', hit);
      var pill = li.querySelector('.sp-for');
      if (pill) { pill.hidden = !hit; }
      if (hit && !first) { first = li; }
    });
    var target = first || side;
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    var focusable = first && (first.querySelector('.sp-switch:not([disabled])') || first.querySelector('.sp-chip-btn, a'));
    if (focusable) { setTimeout(function () { focusable.focus({ preventScroll: true }); }, 350); }
  });

  // ── Run buttons + the next-step card ─────────────────────────────────────
  document.addEventListener('click', function (e) {
    var r = e.target.closest('[data-run]');
    if (r) { window.AgentRun.open(r.dataset.run); return; }
    var n = e.target.closest('[data-next]');
    if (!n) { return; }
    if (n.dataset.next === 'run') { window.AgentRun.open(n.dataset.agent); return; }
    var layer = parseInt(n.dataset.layer, 10);
    selectLayer(layer, false);
    var side = $('sp-side-' + layer);
    if (!side) { return; }
    var target = n.dataset.focus === 'bulk' ? (side.querySelector('.sp-bulk') || side.querySelector('.sp-switch:not([disabled])'))
      : (side.querySelector('[data-run]') || side);
    side.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (target && target.focus) { setTimeout(function () { target.focus({ preventScroll: true }); }, 350); }
  });

  // ── Refine this layer (same request as before; inline form, not prompt()) ─
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-refine]');
    if (!b) { return; }
    var form = $('sp-refine-' + b.dataset.refine);
    var open = form.hidden;
    form.hidden = !open;
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) { form.querySelector('textarea').focus(); }
  });
  document.addEventListener('submit', function (e) {
    var form = e.target.closest('.sp-refine-form');
    if (!form) { return; }
    e.preventDefault();
    var n = form.dataset.layer;
    var msg = form.querySelector('.sp-form-msg');
    var btn = form.querySelector('button[type="submit"]');
    var constraint = form.querySelector('textarea').value.trim();
    if (!constraint) { return; }
    btn.disabled = true;
    msg.textContent = 'Refining Layer ' + n + '… this can take a minute.';
    fetch(root() + '/api/simulations/' + D.sim_id + '/layers/' + n + '/refine', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ constraint: constraint })
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (d) {
        if (!res.ok || !d.layer_number) { throw new Error(d.error || 'Refinement failed.'); }
        window.location.href = window.location.pathname + '?layer=' + n;
      });
    }).catch(function (err) { msg.textContent = err.message; btn.disabled = false; });
  });

  // ── Live refresh of numbers, next step, tabs and sidebars ────────────────
  function refresh(startPolling) {
    var active = document.activeElement;
    var keep = active && active.dataset && active.dataset.agent ? { agent: active.dataset.agent, cls: active.className.split(' ')[0] } : null;
    var layer = currentLayer();
    return fetch(root() + '/simulations/' + D.sim_id + '/page-state?layer=' + layer, { headers: { 'Accept': 'application/json' } })
      .then(function (r) { if (!r.ok) { throw new Error('refresh failed'); } return r.json(); })
      .then(function (s) {
        $('spNumbersWrap').innerHTML = s.numbers_html;
        var hadTabFocus = active && active.getAttribute && active.getAttribute('role') === 'tab';
        $('spTabsWrap').innerHTML = s.tabs_html;
        selectLayer(layer, hadTabFocus);
        Object.keys(s.sidebars || {}).forEach(function (n) {
          var side = $('sp-side-' + n);
          if (side) { side.innerHTML = s.sidebars[n]; }
        });
        D.selection = s.selection;
        D.agents = s.agents;
        window.AgentRun.setAgents(s.agents);
        if (keep) {
          var again = document.querySelector('.' + keep.cls + '[data-agent="' + keep.agent + '"]');
          if (again) { again.focus({ preventScroll: true }); }
        }
        if ((s.any_running || startPolling) && !runTimer) {
          runTimer = setInterval(function () {
            refresh(false).then(function (st) {
              if (st && !st.any_running) { clearInterval(runTimer); runTimer = null; }
            });
          }, RUN_POLL_MS);
        }
        return s;
      }).catch(function () { return null; });
  }

  // ── While the simulation is being written ────────────────────────────────
  if (D.generating) {
    fetch(root() + '/api/simulations/' + D.sim_id + '/recover', { method: 'POST' }).catch(function () {});
    var genTimer = setInterval(function () {
      fetch(root() + '/api/simulations/' + D.sim_id).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) { return; }
          var n = (d.layers || []).length;
          if (d.status === 'error' || d.status === 'refunded') {
            clearInterval(genTimer);
            var t = $('spGeneratingText');
            if (t) { t.textContent = 'Generation failed.' + (d.status === 'refunded' ? ' Your payment was refunded automatically.' : ' Please contact support.'); }
            return;
          }
          if (n > D.layers_done || d.status === 'complete') { clearInterval(genTimer); window.location.reload(); }
        }).catch(function () {});
    }, GEN_POLL_MS);
  }

  // ── Print: open every disclosure, then put them back ─────────────────────
  var printOpened = [];
  window.addEventListener('beforeprint', function () {
    if (printOpened.length) { return; }        // fired twice: keep the first list
    printOpened = qsa('#spPage details:not([open])');
    printOpened.forEach(function (d) { d.open = true; });
  });
  window.addEventListener('afterprint', function () {
    printOpened.forEach(function (d) { d.open = false; });
    printOpened = [];
  });

  window.SimPage = { toast: toast, refresh: refresh, selectLayer: selectLayer };
  window.AgentRun.init(D);
  window.AgentRun.resumeAfterUpgrade();
  if (D.any_running) { refresh(true); }
})();
