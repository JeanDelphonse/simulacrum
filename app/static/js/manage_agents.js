/* Manage agents page (MANAGE_AGENTS_V2_PLAN.md).
 *
 * One state object, initialised from the server's JSON (#maData). Every count
 * on the page (layer list, panel eyebrow, chips, save bar) comes from counts(),
 * so the numbers cannot disagree. No reloads: switching layers, filtering,
 * ticking and "Pick both" are client-side; only saves, parameter autosave and
 * "Start from" call the server, and the server re-checks every rule.
 */
(function () {
  'use strict';
  var dataEl = document.getElementById('maData');
  if (!dataEl) return;
  var D = JSON.parse(dataEl.textContent);
  var ROOT = (window.ROOT || '').replace(/\/+$/, '');
  var API = ROOT + '/api/simulations/' + D.sim_id;

  var S = {
    picks: new Set(D.picks),
    saved: new Set(D.picks),
    completed: new Set(D.completed),
    current: D.current_layer || D.default_layer || 1,
    filters: {},
    pending: {},          // agent -> timer id (parameter autosave)
    inflight: [],         // autosave promises
  };
  var AG = D.agents;
  var unlocked = {};
  D.layers.forEach(function (l) { unlocked[l.n] = l.unlocked; });

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var plural = function (n, one, many) { return n === 1 ? one : many; };
  var msgEl = document.getElementById('maMsg');
  function say(text) { if (msgEl) msgEl.textContent = text || ''; }

  // ── Rules (mirror manage_agents_page.py) ──────────────────────────────────
  function choosable(key) { var a = AG[key]; return a && !a.triggered && unlocked[a.layer]; }
  function isOpen(key) {
    var a = AG[key];
    if (!a || !unlocked[a.layer]) return false;
    if (a.triggered) return true;
    return a.prereqs.every(function (p) { return S.completed.has(p) || S.picks.has(p); });
  }
  function fieldValue(layer, fkey) {
    var els = $$('.ma-input[data-layer="' + layer + '"][data-key="' + fkey + '"]');
    for (var i = 0; i < els.length; i++) { if ((els[i].value || '').trim()) return els[i].value.trim(); }
    return '';
  }
  function missing(key) {
    var a = AG[key];
    if (!a || a.triggered) return [];
    return a.required.filter(function (f) { return !f.guessable && !fieldValue(a.layer, f.key); })
      .map(function (f) { return f.key; });
  }
  function state(key) {
    if (S.picks.has(key)) return missing(key).length ? 'needs' : 'picked';
    return isOpen(key) ? 'available' : 'locked';
  }
  function counts() {
    var per = {}, total = 0, needs = 0, withPicks = 0, empty = [];
    D.layers.forEach(function (l) {
      var c = { picked: 0, needs: 0, available: 0, locked: 0, total: 0 };
      if (l.unlocked) {
        Object.keys(AG).forEach(function (k) {
          if (AG[k].layer !== l.n || !choosable(k)) return;
          c.total++;
          var st = state(k);
          if (st === 'picked' || st === 'needs') c.picked++;
          if (st === 'needs') c.needs++;
          if (st === 'available') c.available++;
          if (st === 'locked') c.locked++;
        });
        if (!c.picked) empty.push(l.n);
      }
      per[l.n] = c; total += c.picked; needs += c.needs; withPicks += c.picked ? 1 : 0;
    });
    return { layers: per, picked: total, needs: needs, withPicks: withPicks, empty: empty };
  }
  function dirty() {
    var a = payload(S.picks), b = payload(S.saved);
    if (a.length !== b.length) return true;
    var sb = new Set(b);
    return a.some(function (k) { return !sb.has(k); });
  }
  // Picks the save sends: the unlocked layers plus the always-on agents (the
  // server adds those anyway). Locked layers are not sent, as before.
  function payload(set) {
    return Array.from(set).filter(function (k) { return AG[k] && (unlocked[AG[k].layer] || AG[k].root || AG[k].triggered); }).sort();
  }

  // ── Changing picks ────────────────────────────────────────────────────────
  function unpick(key, removed) {
    if (!S.picks.has(key) || AG[key].root || AG[key].triggered) return;
    S.picks.delete(key);
    // Anything picked that needed it (and hasn't run it) goes too.
    Object.keys(AG).forEach(function (k) {
      if (S.picks.has(k) && choosable(k) && AG[k].prereqs.indexOf(key) >= 0 && !S.completed.has(key)) {
        removed.push(AG[k].name);
        unpick(k, removed);
      }
    });
  }
  function setPick(key, on) {
    var removed = [];
    if (on) { if (isOpen(key)) S.picks.add(key); }
    else unpick(key, removed);
    say(removed.length ? 'Also removed ' + removed.join(', ') + ', which ' + plural(removed.length, 'needs', 'need') + ' it.' : '');
    render();
  }
  function missingPrereqs(key) {
    return AG[key].prereqs.filter(function (p) { return !S.completed.has(p) && !S.picks.has(p); });
  }
  function pickBoth(key) {
    var need = missingPrereqs(key);
    need.forEach(function (p) { if (isOpen(p)) S.picks.add(p); });
    if (isOpen(key)) S.picks.add(key);
    render();
    var cb = document.getElementById('maCb-' + key);
    if (cb) cb.focus();
  }
  function pickRecommended(layer) {
    var removed = [];
    Object.keys(AG).forEach(function (k) {
      if (AG[k].layer === layer && choosable(k) && !AG[k].recommended && !AG[k].root) unpick(k, removed);
    });
    var changed = true;
    while (changed) {
      changed = false;
      Object.keys(AG).forEach(function (k) {
        if (AG[k].layer === layer && choosable(k) && AG[k].recommended && !S.picks.has(k) && isOpen(k)) {
          S.picks.add(k); changed = true;
        }
      });
    }
    say(removed.length ? 'Also removed ' + removed.join(', ') + '.' : '');
    render();
  }
  function clearLayer(layer) {
    var removed = [];
    Object.keys(AG).forEach(function (k) {
      if (AG[k].layer === layer && choosable(k)) unpick(k, removed);
    });
    var other = removed.filter(function (n) { return !Object.keys(AG).some(function (k) { return AG[k].name === n && AG[k].layer === layer; }); });
    say(other.length ? 'Also removed ' + other.join(', ') + ', which ' + plural(other.length, 'needs', 'need') + ' it.' : '');
    render();
  }

  // ── Rendering ─────────────────────────────────────────────────────────────
  function renderRow(row) {
    var key = row.getAttribute('data-agent');
    var a = AG[key];
    var st = state(key);
    row.className = 'ma-row is-' + st;
    var check = $('.ma-check', row), lock = $('.ma-lock', row), cb = $('.ma-cb', row);
    check.hidden = st === 'locked';
    lock.hidden = st !== 'locked';
    cb.checked = S.picks.has(key);

    var miss = missing(key);
    var statusText = $('[data-status-text]', row);
    statusText.innerHTML = '';
    if (S.picks.has(key)) {
      var pill = document.createElement('span');
      pill.className = 'ma-pill ' + (miss.length ? 'ma-pill-needs' : 'ma-pill-ready');
      pill.textContent = miss.length ? 'Needs ' + miss.length + ' ' + plural(miss.length, 'detail', 'details') : 'Ready';
      statusText.appendChild(pill);
    }

    // Lock line: locked rows, and picked rows whose prerequisite isn't picked.
    var line = $('[data-lockline]', row), reason = $('[data-lock-reason]', row), both = $('[data-pick-both]', row);
    var need = missingPrereqs(key);
    if (st === 'locked' || (S.picks.has(key) && need.length)) {
      var names = need.map(function (p) { return AG[p] ? AG[p].name : p; });
      reason.textContent = 'Needs ' + names.join(' and ') + '.';
      var canPick = need.length && need.every(function (p) { return isOpen(p); });
      both.hidden = !canPick;
      both.textContent = S.picks.has(key) ? 'Pick ' + names.join(' and ') : 'Pick both';
      if (canPick && need.length > 1 && !S.picks.has(key)) both.textContent = 'Pick all ' + (need.length + 1);
      if (!canPick) reason.textContent += ' It isn\'t available yet.';
      line.hidden = false;
    } else {
      line.hidden = true;
    }

    // Parameters: open under a row that needs details; behind Settings otherwise.
    var btn = $('[data-settings]', row), fields = $('[data-fields]', row);
    if (btn && fields) {
      btn.hidden = !S.picks.has(key);
      if (!S.picks.has(key)) { fields.hidden = true; btn.setAttribute('aria-expanded', 'false'); }
      else if (miss.length && fields.hidden) { fields.hidden = false; btn.setAttribute('aria-expanded', 'true'); }
      var note = $('[data-fields-note]', row);
      if (note && S.picks.has(key)) {
        if (miss.length === 1) note.textContent = D.text.needs_one;
        else if (miss.length > 1) note.textContent = D.text.needs_many.replace('{n}', miss.length);
        else note.textContent = D.text.settings;
      }
    }
  }

  function renderPanel(panel, c) {
    var n = +panel.getAttribute('data-layer');
    $('[data-eyebrow]', panel).textContent = c.picked + ' of ' + c.total;
    ['all', 'picked', 'available', 'locked'].forEach(function (f) {
      var el = $('[data-chip="' + f + '"]', panel);
      if (el) el.textContent = f === 'all' ? c.total : c[f];
    });
    var filter = S.filters[n] || 'all';
    $$('.ma-chip', panel).forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-filter') === filter ? 'true' : 'false'); });
    var shown = 0;
    $$('.ma-row', panel).forEach(function (row) {
      var st = state(row.getAttribute('data-agent'));
      var show = filter === 'all' || (filter === 'picked' && (st === 'picked' || st === 'needs')) ||
                 (filter === st);
      row.hidden = !show;
      if (show) shown++;
    });
    $('[data-filter-empty]', panel).hidden = shown > 0;
  }

  function layerSub(c) {
    if (!c.picked) return 'None picked yet';
    if (c.needs) return c.picked + ' picked · ' + c.needs + ' ' + plural(c.needs, 'needs', 'need') + ' details';
    return c.picked + ' ' + plural(c.picked, 'agent', 'agents') + ' picked';
  }

  function render() {
    $$('.ma-row').forEach(renderRow);
    var c = counts();
    $$('.ma-panel').forEach(function (p) { renderPanel(p, c.layers[+p.getAttribute('data-layer')]); });
    $$('a.ma-layer').forEach(function (a) {
      var n = +a.getAttribute('data-layer'), lc = c.layers[n];
      var st = !lc.picked ? 'empty' : (lc.needs ? 'needs' : 'done');
      a.className = 'ma-layer is-' + st + (n === S.current ? ' is-current' : '');
      if (n === S.current) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
      $('[data-sub]', a).textContent = layerSub(lc);
    });
    // Save bar
    $('[data-total]').textContent = c.picked + ' ' + plural(c.picked, 'agent', 'agents') + ' picked';
    $('[data-across]').textContent = c.picked ? ' across ' + c.withPicks + ' ' + plural(c.withPicks, 'layer', 'layers') : '';
    var needsEl = $('[data-needs]');
    needsEl.hidden = !c.needs;
    needsEl.innerHTML = ' · <strong></strong>';
    needsEl.querySelector('strong').textContent = c.needs + ' ' + plural(c.needs, 'needs', 'need') + ' details';
    $('[data-dirty]').hidden = !dirty();
    var warn = $('[data-empty-warn]');
    warn.hidden = !c.empty.length;
    if (c.empty.length === 1) warn.textContent = 'Layer ' + c.empty[0] + ' has no agents, so that income stream won\'t be built.';
    else if (c.empty.length > 1) warn.textContent = 'Layers ' + c.empty.slice(0, -1).join(', ') + ' and ' + c.empty[c.empty.length - 1] +
      ' have no agents, so those income streams won\'t be built.';
    return c;
  }

  // ── Layers ────────────────────────────────────────────────────────────────
  function showLayer(n, focus) {
    if (!unlocked[n]) return;
    S.current = n;
    $$('.ma-panel').forEach(function (p) { p.hidden = +p.getAttribute('data-layer') !== n; });
    var url = new URL(window.location.href);
    url.searchParams.set('layer', n);
    history.replaceState(null, '', url.pathname + url.search + url.hash);
    render();
    var link = $('a.ma-layer[data-layer="' + n + '"]');
    var list = document.getElementById('maLayerList');
    if (link && list && list.scrollWidth > list.clientWidth) {      // sideways list: keep the current one in view
      var li = link.parentNode;
      if (li.offsetLeft < list.scrollLeft || li.offsetLeft + li.offsetWidth > list.scrollLeft + list.clientWidth) {
        list.scrollLeft = li.offsetLeft - 8;
      }
    }
    if (focus) { var h = document.getElementById('maH' + n); if (h) h.focus(); }
  }

  // ── Parameters: debounced autosave to the existing endpoint ───────────────
  var DEBOUNCE_MS = 700;
  function rowInputs(row) { return $$('.ma-input', row); }
  function saveParams(key) {
    var row = document.getElementById('maRow-' + key);
    if (!row) return Promise.resolve(true);
    var inputs = {};
    rowInputs(row).forEach(function (el) { inputs[el.getAttribute('data-key')] = el.value; });
    var stateEl = $('[data-save-state]', row);
    if (stateEl) stateEl.textContent = 'Saving…';
    var p = fetch(API + '/agents/' + encodeURIComponent(key) + '/params', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
      body: JSON.stringify({ inputs: inputs }),
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        var errors = (res.j && res.j.errors) || {};
        rowInputs(row).forEach(function (el) {
          var err = document.getElementById(el.id + '-err');
          var m = errors[el.getAttribute('data-key')];
          el.setAttribute('aria-invalid', m ? 'true' : 'false');
          if (err) { err.textContent = m || ''; err.hidden = !m; }
        });
        if (stateEl) stateEl.textContent = res.ok ? 'Saved.' : (res.j && res.j.errors ? 'Fix the field marked above.' : 'Could not save. Try again.');
        return res.ok;
      })
      .catch(function () { if (stateEl) stateEl.textContent = 'Could not save. Check your connection.'; return false; });
    S.inflight.push(p);
    p.then(function () { S.inflight = S.inflight.filter(function (x) { return x !== p; }); });
    return p;
  }
  function queueSave(key) {
    clearTimeout(S.pending[key]);
    S.pending[key] = setTimeout(function () { delete S.pending[key]; saveParams(key); }, DEBOUNCE_MS);
  }
  function flushSaves() {
    var keys = Object.keys(S.pending);
    keys.forEach(function (k) { clearTimeout(S.pending[k]); delete S.pending[k]; });
    return Promise.all(keys.map(saveParams).concat(S.inflight)).then(function (r) {
      return r.every(function (x) { return x !== false; });
    });
  }

  // Suggestions for empty fields, shown as placeholders (the values the agent
  // falls back to). Same read-only endpoint the previous page used; no model call.
  var suggested = {};
  function loadSuggestions(key, row) {
    if (suggested[key]) return;
    suggested[key] = true;
    fetch(API + '/agents/' + encodeURIComponent(key) + '/prefill-suggestions', { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        var s = (j && j.suggestions) || {};
        rowInputs(row).forEach(function (el) {
          var sug = s[el.getAttribute('data-key')];
          if (sug && sug.value && el.tagName !== 'SELECT' && !el.value) el.placeholder = 'Suggested: ' + sug.value;
        });
      }).catch(function () {});
  }

  // ── Saving ────────────────────────────────────────────────────────────────
  var busy = false;
  function locked(j) {
    var list = (j.agents || []).map(function (a) { return a.name + (a.reason ? ' (' + a.reason + ')' : ''); });
    return 'These can\'t be picked yet: ' + list.join(', ') + '.';
  }
  function goToNeeds(keys, count) {
    var first = keys[0];
    if (!first || !AG[first]) return;
    showLayer(AG[first].layer, false);
    var row = document.getElementById('maRow-' + first);
    if (!row) return;
    var fields = $('[data-fields]', row), btn = $('[data-settings]', row);
    if (fields) { fields.hidden = false; if (btn) btn.setAttribute('aria-expanded', 'true'); }
    row.scrollIntoView({ block: 'center' });
    var empty = rowInputs(row).filter(function (el) { return !el.value.trim() && el.getAttribute('aria-required') === 'true'; })[0];
    (empty || $('.ma-cb', row)).focus();
    say(count + ' ' + plural(count, 'agent still needs', 'agents still need') + ' details before launch.');
  }
  function save(launch) {
    if (busy) return;
    busy = true;
    say('Saving…');
    flushSaves().then(function () {
      var c = render();
      if (launch && D.block_launch && c.needs) {
        var keys = Object.keys(AG).filter(function (k) {
          return choosable(k) && S.picks.has(k) && missing(k).length;
        }).sort(function (a, b) { return AG[a].layer - AG[b].layer; });
        busy = false;
        goToNeeds(keys, c.needs);
        return;
      }
      var url = launch ? API + '/agents/confirm' : API + '/agents';
      return fetch(url, {
        method: launch ? 'POST' : 'PUT', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
        body: JSON.stringify({ selected_agents: payload(S.picks) }),
      }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          busy = false;
          if (res.ok) {
            S.saved = new Set(S.picks);
            render();
            if (launch) { say('Saved. Opening your simulation…'); window.location.href = ROOT + '/simulations/' + D.sim_id; }
            else say('Saved. Nothing was started.');
            return;
          }
          if (res.j && res.j.error === 'needs_details') {
            goToNeeds(res.j.agents.map(function (a) { return a.action_type; }), res.j.agents.length);
          } else if (res.j && res.j.error === 'locked') {
            say(res.j.message || locked(res.j));
          } else {
            say('Could not save. Try again.');
          }
        });
    }).catch(function () { busy = false; say('Could not save. Check your connection.'); });
  }

  function startFrom(body) {
    if (dirty() && !window.confirm('Replace your current picks? Your unsaved changes will be lost.')) return;
    say('Loading…');
    fetch(API + '/agents/start-from', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
      body: JSON.stringify(body),
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (!res.ok) { say((res.j && res.j.error) || 'Could not load those picks.'); return; }
        var keep = Array.from(S.picks).filter(function (k) { return AG[k] && !unlocked[AG[k].layer]; });
        S.picks = new Set(res.j.picks.concat(keep));
        var c = render();
        say('Loaded ' + c.picked + ' ' + plural(c.picked, 'agent', 'agents') + '. Save to keep them.');
      }).catch(function () { say('Could not load those picks. Check your connection.'); });
  }

  // ── Events ────────────────────────────────────────────────────────────────
  document.addEventListener('change', function (e) {
    var t = e.target;
    if (t.classList.contains('ma-cb')) setPick(t.getAttribute('data-agent'), t.checked);
  });
  document.addEventListener('input', function (e) {
    var t = e.target;
    if (!t.classList.contains('ma-input')) return;
    // The same detail is shared by the layer's agents: keep their copies in step.
    $$('.ma-input[data-layer="' + t.getAttribute('data-layer') + '"][data-key="' + t.getAttribute('data-key') + '"]')
      .forEach(function (el) { if (el !== t) el.value = t.value; });
    var row = t.closest('.ma-row');
    queueSave(row.getAttribute('data-agent'));
    // Fields stay open under the cursor; only the counts and pills move.
    render();
  });
  document.addEventListener('click', function (e) {
    var t = e.target.closest('button, a');
    if (!t) return;
    var panel = t.closest('.ma-panel');
    if (t.matches('a.ma-layer')) { e.preventDefault(); showLayer(+t.getAttribute('data-layer'), true); return; }
    if (t.matches('[data-layer-link]')) { e.preventDefault(); showLayer(+t.getAttribute('data-layer-link'), true); return; }
    if (t.matches('.ma-chip')) { S.filters[+panel.getAttribute('data-layer')] = t.getAttribute('data-filter'); render(); return; }
    if (t.matches('[data-pick-rec]')) { pickRecommended(+panel.getAttribute('data-layer')); return; }
    if (t.matches('[data-clear]')) { clearLayer(+panel.getAttribute('data-layer')); return; }
    if (t.matches('[data-pick-both]')) { pickBoth(t.closest('.ma-row').getAttribute('data-agent')); return; }
    if (t.matches('[data-settings]')) {
      var row = t.closest('.ma-row'), fields = $('[data-fields]', row);
      var open = fields.hidden;
      fields.hidden = !open;
      t.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) loadSuggestions(row.getAttribute('data-agent'), row);
      return;
    }
    if (t.id === 'maSaveLater') { save(false); return; }
    if (t.id === 'maLaunch') { save(true); return; }
    if (t.id === 'maAiPicks') { startFrom({ source: 'ai' }); return; }
    if (t.id === 'maApplyTemplate') {
      var v = document.getElementById('maTemplate').value;
      if (!v) { say('Choose who you are first.'); document.getElementById('maTemplate').focus(); return; }
      startFrom({ source: 'template', template: v });
      return;
    }
    // Leaving through an in-page link with unsaved picks asks first.
    if (t.tagName === 'A' && t.href && dirty() && !t.target &&
        !window.confirm('Leave without saving your picks?')) { e.preventDefault(); }
  });
  window.addEventListener('beforeunload', function (e) {
    if (dirty() || Object.keys(S.pending).length) { e.preventDefault(); e.returnValue = ''; }
  });

  // Show the server's choice of layer and bring the URL in line with it.
  showLayer(S.current, false);
})();
