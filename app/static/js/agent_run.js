/* Configure & Run slide-over for the simulation page (moved out of
 * simulations/detail.html, behaviour unchanged):
 *  - prompt_form fields, a localStorage draft per agent (sim_draft_<sim>_<type>),
 *    else the last inputs, else AI prefill (GET .../agents/<type>/prefill);
 *  - prospect count for contact agents, with the paid upgrade through Stripe;
 *    the return URL (?tier_upgraded&run_agent&run_layer) dispatches the agent;
 *  - Run = POST /api/simulations/<id>/agents/<type>/run {params}.
 * "Deploys to" pills now come from agents.json integrations (was a stale map).
 * Exposes window.AgentRun = {init, open, setAgents, resumeAfterUpgrade}.
 */
(function () {
  'use strict';

  var D = null;            // page data: sim_id, agents, prospect
  var current = null;      // the agent open in the panel
  var lastFocus = null;
  var root = function () { return window.ROOT || ''; };

  function $(id) { return document.getElementById(id); }
  function esc(str) {
    return String(str == null ? '' : str).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function toast(msg) { if (window.SimPage) { window.SimPage.toast(msg); } }
  function draftKey(at) { return 'sim_draft_' + D.sim_id + '_' + at; }

  function readForm(agent, trim) {
    var out = {};
    (agent.prompt_form || []).forEach(function (f) {
      var el = $('sf-' + f.key);
      if (!el) { return; }
      var v = f.type === 'toggle' ? el.checked : (trim ? el.value.trim() : el.value);
      if (v !== '' && v !== false) { out[f.key] = v; }
    });
    return out;
  }

  function saveDraft(agent) {
    try {
      var draft = readForm(agent, true);
      if (Object.keys(draft).length) { localStorage.setItem(draftKey(agent.action_type), JSON.stringify(draft)); }
      else { localStorage.removeItem(draftKey(agent.action_type)); }
    } catch (e) { /* storage full or blocked */ }
  }

  function prospectOptions() { return (D.prospect && D.prospect.options) || []; }
  function prospectCurrent() { return (D.prospect && D.prospect.current) || 1; }

  function runLabel() {
    return current && current.state === 'done' ? 'Run again' : 'Run agent';
  }

  function updateRunBtn() {
    var btn = $('slideRunBtn');
    var sel = $('sfProspectTier');
    var opt = null;
    if (sel) {
      var t = parseInt(sel.value, 10);
      opt = prospectOptions().filter(function (o) { return o.tier === t; })[0];
    }
    if (opt && opt.delta_cents > 0) {
      btn.textContent = 'Upgrade and run (' + opt.delta_usd + ')';
      btn.classList.add('sp-btn-gold'); btn.classList.remove('sp-btn-teal');
    } else {
      btn.textContent = runLabel();
      btn.classList.add('sp-btn-teal'); btn.classList.remove('sp-btn-gold');
    }
  }

  function open(actionType) {
    var agent = D && D.agents[actionType];
    if (!agent) { return; }
    current = agent;
    lastFocus = document.activeElement;
    $('slideAgentName').textContent = agent.label;
    $('slideAgentDesc').textContent = agent.description || '';
    var html = '';
    if (agent.state === 'done') {
      html += '<div class="slide-complete-banner"><span aria-hidden="true">✓</span><div>' +
        '<p class="slide-complete-title">Already completed</p>' +
        '<p class="slide-complete-sub">Run again with different settings to make a new version.</p></div></div>';
    }
    html += '<h3 class="slide-params-title">Settings</h3>';
    var form = agent.prompt_form || [];
    if (!form.length) {
      html += '<p class="slide-no-params">No settings to fill in. It runs with your simulation\'s details.</p>';
    }
    form.forEach(function (f) {
      var id = 'sf-' + esc(f.key);
      html += '<div class="slide-form-group">';
      if (f.type === 'toggle') {
        html += '<label class="slide-toggle-row" for="' + id + '"><span>' + esc(f.label) + '</span>' +
          '<input type="checkbox" id="' + id + '" checked></label>';
      } else {
        html += '<label class="slide-label" for="' + id + '">' + esc(f.label) + (f.required ? ' <span aria-hidden="true">*</span><span class="sp-sr">(required)</span>' : '') + '</label>';
        if (f.type === 'select') {
          html += '<select class="sp-input" id="' + id + '">' + (f.options || []).map(function (o) {
            return '<option>' + esc(o) + '</option>';
          }).join('') + '</select>';
        } else if (f.type === 'textarea') {
          html += '<textarea class="sp-input" id="' + id + '" rows="3"></textarea>';
        } else {
          html += '<input type="text" class="sp-input" id="' + id + '">';
        }
      }
      html += '</div>';
    });
    if (agent.contact && prospectOptions().length) {
      html += '<div class="slide-form-group"><label class="slide-label" for="sfProspectTier">Prospect count</label>' +
        '<select class="sp-input" id="sfProspectTier">';
      prospectOptions().forEach(function (o) {
        var label = o.count + ' prospects';
        if (o.is_current) { label += ' (current)'; }
        else if (o.delta_cents > 0) { label += ' (+' + o.delta_usd + ')'; }
        else if (o.tier < prospectCurrent()) { label += ' (included)'; }
        html += '<option value="' + o.tier + '"' + (o.is_current ? ' selected' : '') + '>' + esc(label) + '</option>';
      });
      html += '</select></div>';
    }
    if ((agent.integrations || []).length) {
      html += '<div class="slide-deploys"><p class="slide-label">Deploys to</p><ul class="sp-pills">' +
        agent.integrations.map(function (i) { return '<li class="sp-pill">' + esc(i) + '</li>'; }).join('') +
        '</ul></div>';
    }
    html += '<p class="sp-form-err" id="slideError" role="alert" hidden></p>';
    $('slideBody').innerHTML = html;

    var draft = {};
    try { draft = JSON.parse(localStorage.getItem(draftKey(agent.action_type)) || '{}'); } catch (e) { draft = {}; }
    var saved = Object.keys(draft).length ? draft : (agent.last_inputs || {});
    form.forEach(function (f) {
      var el = $('sf-' + f.key);
      if (!el) { return; }
      if (f.key in saved) {
        if (f.type === 'toggle') { el.checked = !!saved[f.key]; } else { el.value = saved[f.key]; }
      }
      el.addEventListener(f.type === 'toggle' ? 'change' : 'input', function () { saveDraft(agent); });
    });
    var tierSel = $('sfProspectTier');
    if (tierSel) { tierSel.addEventListener('change', updateRunBtn); }
    $('slideRunBtn').disabled = false;
    updateRunBtn();

    $('slideBackdrop').classList.add('open');
    var panel = $('slidePanel');
    panel.hidden = false;
    panel.classList.add('open');
    var first = panel.querySelector('input, select, textarea') || $('slideRunBtn');
    setTimeout(function () { first.focus(); }, 30);

    if (!Object.keys(saved).length && form.length) {
      fetch(root() + '/api/simulations/' + D.sim_id + '/agents/' + agent.action_type + '/prefill')
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !data.prefill || current !== agent) { return; }
          form.forEach(function (f) {
            var el = $('sf-' + f.key);
            if (!el || !Object.prototype.hasOwnProperty.call(data.prefill, f.key)) { return; }
            if (f.type !== 'toggle' && el.value.trim()) { return; }
            if (f.type === 'toggle') { el.checked = !!data.prefill[f.key]; } else { el.value = data.prefill[f.key]; }
            var g = el.closest('.slide-form-group');
            if (g) {
              g.classList.add('slide-suggested');
              el.addEventListener('input', function () { g.classList.remove('slide-suggested'); }, { once: true });
            }
          });
        }).catch(function () {});
    }
  }

  function close() {
    if (current && (current.prompt_form || []).length) { saveDraft(current); }
    $('slideBackdrop').classList.remove('open');
    var panel = $('slidePanel');
    panel.classList.remove('open');
    panel.hidden = true;
    current = null;
    if (lastFocus && document.body.contains(lastFocus)) { lastFocus.focus(); }
  }

  function showErr(msg) {
    var el = $('slideError');
    if (el) { el.textContent = msg; el.hidden = false; }
  }

  function dispatch(actionType, params, label) {
    return fetch(root() + '/api/simulations/' + D.sim_id + '/agents/' + actionType + '/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ params: params || {} })
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) { throw new Error(data.message || data.error || 'The agent could not start.'); }
        try { localStorage.removeItem(draftKey(actionType)); } catch (e) { /* ignore */ }
        toast((label || 'The agent') + ' is running. Its result will appear in your Action Queue.');
        if (window.SimPage) { window.SimPage.refresh(true); }
      });
    });
  }

  function run() {
    if (!current) { return; }
    var agent = current;
    var btn = $('slideRunBtn');
    var err = $('slideError');
    if (err) { err.hidden = true; }
    var form = agent.prompt_form || [];
    for (var i = 0; i < form.length; i++) {
      var f = form[i];
      var el = $('sf-' + f.key);
      if (!el || f.type === 'toggle') { continue; }
      if (f.required && !el.value.trim()) {
        showErr('"' + f.label + '" is required.');
        el.focus();
        return;
      }
    }
    var params = readForm(agent, true);

    var tierSel = $('sfProspectTier');
    if (tierSel) {
      var tier = parseInt(tierSel.value, 10);
      var opt = prospectOptions().filter(function (o) { return o.tier === tier; })[0];
      if (tier > prospectCurrent() && opt && opt.delta_cents > 0) {
        btn.disabled = true;
        btn.textContent = 'Opening payment…';
        fetch(root() + '/api/simulations/' + D.sim_id + '/prospect-tier/upgrade', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target_tier: tier, action_type: agent.action_type, layer_number: agent.layer })
        }).then(function (r) {
          return r.json().catch(function () { return {}; }).then(function (d) {
            if (!r.ok) { throw new Error(d.error || 'The upgrade could not start.'); }
            window.location.href = d.checkout_url;
          });
        }).catch(function (e) { showErr(e.message); btn.disabled = false; updateRunBtn(); });
        return;
      }
    }

    btn.disabled = true;
    btn.textContent = 'Starting…';
    var at = agent.action_type, label = agent.label;
    close();
    dispatch(at, params, label).catch(function (e) { toast(e.message); });
  }

  /* After Stripe Checkout: wait (up to 15 s) for the webhook to record the new
     tier, then dispatch the agent the member chose. Same as before. */
  function resumeAfterUpgrade() {
    var q = new URLSearchParams(window.location.search);
    var tierUp = q.get('tier_upgraded'), runAgent = q.get('run_agent'), runLayer = q.get('run_layer');
    if (!(tierUp && runAgent && runLayer)) { return; }
    history.replaceState({}, '', window.location.pathname + '?layer=' + encodeURIComponent(runLayer));
    if (window.SimPage) { window.SimPage.selectLayer(parseInt(runLayer, 10) || 1, false); }
    // One request at a time, and one dispatch at most: an interval with
    // overlapping fetches could dispatch the agent several times.
    var attempts = 0, dispatched = false;
    function finish(tier) {
      if (dispatched) { return; }
      dispatched = true;
      if (D.prospect && tier) { D.prospect.current = tier; }
      toast('Tier upgraded. Starting ' + runAgent.replace(/_/g, ' ') + '…');
      dispatch(runAgent, {}, null).catch(function (e) { toast(e.message); });
    }
    function poll() {
      attempts++;
      fetch(root() + '/api/simulations/' + D.sim_id + '/prospect-tier')
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d.prospect_tier >= parseInt(tierUp, 10) || attempts >= 15) { finish(d.prospect_tier); }
          else { setTimeout(poll, 1000); }
        })
        .catch(function () { if (attempts >= 15) { finish(null); } else { setTimeout(poll, 1000); } });
    }
    poll();
  }

  function init(data) {
    D = data;
    $('slideBackdrop').addEventListener('click', close);
    $('slideClose').addEventListener('click', close);
    $('slideCancel').addEventListener('click', close);
    $('slideRunBtn').addEventListener('click', run);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && current) { close(); }
    });
  }

  window.AgentRun = {
    init: init,
    open: open,
    setAgents: function (agents) { if (D) { D.agents = agents; } },
    resumeAfterUpgrade: resumeAfterUpgrade
  };
})();
