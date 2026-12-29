/* Growth Command Center v2 — shared header behaviour (GCC_V2_PLAN.md).
   Countdown, the one Run cycle button, the schedule settings modal and Ask Simi.
   Every call goes to an existing endpoint; nothing here calls a model on page load. */
(function () {
  'use strict';
  var G = window.GCC || {};
  var ROOT = G.root || '';
  var API = ROOT + '/api/simulations/' + G.simId;

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  /* fetch JSON from an existing endpoint; rejects with the server's message */
  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || 'GET', credentials: 'same-origin', headers: {} };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    var url = path.indexOf('/') === 0 && path.indexOf(ROOT) !== 0 ? ROOT + path : path;
    return fetch(url, init).then(function (r) {
      return r.text().then(function (t) {
        var data = {};
        try { data = t ? JSON.parse(t) : {}; } catch (e) { data = {}; }
        if (!r.ok) {
          var err = new Error(data.message || data.error || ('Request failed (' + r.status + ')'));
          err.status = r.status; err.data = data;
          throw err;
        }
        return data;
      });
    });
  }

  var toastTimer;
  function toast(msg) {
    var el = $('gccToast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'gccToast'; el.className = 'gcc-toast'; el.setAttribute('role', 'status');
      document.body.appendChild(el);
    }
    el.textContent = msg; el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, 5000);
  }

  function tabUrl(tab, extra) {
    var q = new URLSearchParams(extra || {});
    q.set('tab', tab);
    return G.urls.gcc + '?' + q.toString();
  }

  window.GCCUtil = { api: api, esc: esc, toast: toast, tabUrl: tabUrl, API: API, ROOT: ROOT };

  /* ── Countdown ─────────────────────────────────────────────────────────── */
  (function () {
    var el = $('gccNext');
    if (!el || !el.dataset.nextAt || el.dataset.running === 'true' || el.dataset.paused === 'true') return;
    var at = Date.parse(el.dataset.nextAt);
    if (isNaN(at)) return;
    function tick() {
      var secs = Math.floor((at - Date.now()) / 1000);
      if (secs <= 0) { el.textContent = 'Next cycle soon'; return; }
      var h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60);
      el.textContent = h < 48 ? 'Next cycle in ' + h + 'h ' + m + 'm' : 'Next cycle in ' + Math.floor(h / 24) + ' days';
    }
    tick();
    setInterval(tick, 60000);
  })();

  /* ── Run cycle now (the only Run cycle button; same endpoint and rules) ── */
  (function () {
    var btn = $('gccRun');
    if (!btn) return;
    btn.addEventListener('click', function () {
      if (btn.disabled) return;
      btn.disabled = true;
      btn.textContent = 'Running…';
      api(API + '/layer6/run', { method: 'POST' }).then(function (d) {
        if (d && d.skipped) {
          toast((d.reason || d.message || 'This cycle was skipped. Nothing new to run yet.') + ' Refreshing…');
          setTimeout(function () { window.location.reload(); }, 2500);
          return;
        }
        // Refresh this page (same tab and #anchor) so Needs you, the counts and the last cycle are current
        toast(d && d.cycle_number ? 'Cycle ' + d.cycle_number + ' finished. Refreshing…' : 'Cycle finished. Refreshing…');
        setTimeout(function () { window.location.reload(); }, 600);
      }).catch(function (e) {
        // The cycle may still have run (a slow request can time out at the gateway),
        // so refresh either way rather than leave decisions that may be out of date.
        toast('Could not confirm the cycle: ' + e.message + ' Refreshing…');
        setTimeout(function () { window.location.reload(); }, 2500);
      });
    });
  })();

  /* ── Schedule and approval settings ────────────────────────────────────── */
  var TRUST = {
    full_auto: { email: true, email_funnels: true, calendar: true, content: true },
    balanced: { email: true, email_funnels: true, calendar: false, content: false },
    review_all: { email: false, email_funnels: false, calendar: false, content: false }
  };
  var lastFocus = null;

  function openSettings() {
    var ov = $('l6sOverlay');
    if (!ov) return;
    lastFocus = document.activeElement;
    ov.classList.add('open');
    var first = $('l6sCadence');
    if (first) first.focus();
  }
  function closeSettings() {
    var ov = $('l6sOverlay');
    if (!ov) return;
    ov.classList.remove('open');
    var msg = $('l6sMsg'); if (msg) msg.textContent = '';
    try { localStorage.setItem('gcc_l6_seen_' + G.simId, '1'); } catch (e) { /* private mode */ }
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  function previewTrust(level) {
    var p = TRUST[level];
    if (!p) return;
    $('l6sChEmail').checked = p.email;
    $('l6sChFunnel').checked = p.email_funnels;
    $('l6sChCalendar').checked = p.calendar;
    $('l6sChContent').checked = p.content;
  }
  function mark(el) {
    if (!el) return;
    var f = el.closest('.l6s-field'); if (f) f.classList.add('l6s-suggested');
  }
  function setCheck(id, v) { var el = $(id); if (el) el.checked = !!v; }

  /* Suggestions call the model, so they load only when the member asks (GCC_V2_PLAN D15). */
  function loadSuggestions(btn) {
    var note = $('l6sSuggestNote');
    if (btn) { btn.disabled = true; btn.textContent = 'Working it out…'; }
    api(API + '/layer6/suggest').then(function (s) {
      var c = $('l6sCadence'); if (c && s.cadence) { c.value = s.cadence; mark(c); }
      var a = $('l6sActionsPerCycle'); if (a && s.actions_per_cycle != null) { a.value = s.actions_per_cycle; mark(a); }
      var sp = $('l6sSpendCeiling'); if (sp && s.spend_ceiling != null) { sp.value = s.spend_ceiling; mark(sp); }
      var sc = $('l6sContactScope'); if (sc && s.contact_scope) { sc.value = s.contact_scope; mark(sc); }
      if (s.trust_level) {
        var r = document.querySelector('input[name="l6sTrustLevel"][value="' + s.trust_level + '"]');
        if (r) { r.checked = true; previewTrust(s.trust_level); }
      }
      var ch = s.channel_approvals || {};
      setCheck('l6sChEmail', ch.email); setCheck('l6sChFunnel', ch.email_funnels);
      setCheck('l6sChCalendar', ch.calendar); setCheck('l6sChContent', ch.content);
      var b = s.blocked_actions || [];
      setCheck('l6sBlkTax', b.indexOf('tax') > -1); setCheck('l6sBlkInvest', b.indexOf('invest') > -1);
      setCheck('l6sBlkSocial', b.indexOf('social') > -1); setCheck('l6sBlkColdEmail', b.indexOf('cold_email') > -1);
      if (note) {
        note.textContent = 'Suggested: ' + (s.reason || 'based on your simulation') + '. Check each field, then press Start.';
        note.style.display = 'block';
      }
    }).catch(function () {
      if (note) { note.textContent = 'Simi could not suggest settings just now. The defaults are safe to start with.'; note.style.display = 'block'; }
    }).then(function () {
      if (btn) { btn.disabled = false; btn.textContent = 'Suggest settings for me'; }
    });
  }

  function payload() {
    var blocked = [];
    if ($('l6sBlkTax').checked) blocked.push('tax');
    if ($('l6sBlkInvest').checked) blocked.push('invest');
    if ($('l6sBlkSocial').checked) blocked.push('social');
    if ($('l6sBlkColdEmail').checked) blocked.push('cold_email');
    var tr = document.querySelector('input[name="l6sTrustLevel"]:checked');
    return {
      cadence: $('l6sCadence').value,
      actions_per_cycle: parseInt($('l6sActionsPerCycle').value, 10) || 3,
      spend_ceiling: parseFloat($('l6sSpendCeiling').value) || 0,
      contact_scope: $('l6sContactScope').value,
      trust_level: tr ? tr.value : 'review_all',
      channel_approvals: {
        email: $('l6sChEmail').checked,
        email_funnels: $('l6sChFunnel').checked,
        linkedin: false, // SimiSI never posts or messages on LinkedIn (COMPLIANCE_PLAN C6)
        calendar: $('l6sChCalendar').checked,
        content: $('l6sChContent').checked
      },
      blocked_actions: blocked,
      sandbox_email_routing: $('l6sSandboxEmail').checked
    };
  }

  function saveSettings() {
    var btn = $('l6sSaveBtn'), msg = $('l6sMsg');
    var label = btn.textContent;
    btn.disabled = true; btn.textContent = 'Saving…';
    msg.textContent = ''; msg.className = 'l6s-msg';
    var path = API + '/layer6/' + (G.configured ? 'config' : 'setup');
    api(path, { method: G.configured ? 'PUT' : 'POST', body: payload() }).then(function () {
      msg.textContent = G.configured ? 'Settings saved.' : 'Your schedule is on.';
      msg.className = 'l6s-msg ok';
      setTimeout(function () { window.location.reload(); }, 900);
    }).catch(function (e) {
      msg.textContent = e.message || 'Save failed. Please try again.';
      msg.className = 'l6s-msg err';
      btn.disabled = false; btn.textContent = label;
    });
  }

  function togglePause() {
    var btn = $('l6sPauseBtn');
    var active = btn.dataset.active === 'true';
    btn.disabled = true;
    api(API + '/layer6/' + (active ? 'pause' : 'resume'), { method: 'POST' }).then(function () {
      window.location.reload();
    }).catch(function (e) { toast(e.message); btn.disabled = false; });
  }

  (function () {
    var ov = $('l6sOverlay');
    if (!ov) return;
    var gear = $('l6SettingsBtn');
    if (gear) gear.addEventListener('click', openSettings);
    $('l6sClose').addEventListener('click', closeSettings);
    $('l6sCancel').addEventListener('click', closeSettings);
    $('l6sSaveBtn').addEventListener('click', saveSettings);
    ov.addEventListener('click', function (e) { if (e.target === ov) closeSettings(); });
    ov.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { closeSettings(); return; }
      if (e.key !== 'Tab') return;
      var f = ov.querySelectorAll('button:not([disabled]), input, select, a[href]');
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
    var pause = $('l6sPauseBtn'); if (pause) pause.addEventListener('click', togglePause);
    var sug = $('l6sSuggestBtn'); if (sug) sug.addEventListener('click', function () { loadSuggestions(sug); });
    document.querySelectorAll('input[name="l6sTrustLevel"]').forEach(function (r) {
      r.addEventListener('change', function () { previewTrust(r.value); });
    });
    document.querySelectorAll('[data-open-settings]').forEach(function (b) {
      b.addEventListener('click', function (e) { e.preventDefault(); openSettings(); });
    });
    // Same first-visit rule as before: open while unconfigured, and once after setup.
    var seen = false;
    try { seen = !!localStorage.getItem('gcc_l6_seen_' + G.simId); } catch (e) { /* private mode */ }
    if (!G.configured || !seen) {
      setTimeout(function () {
        openSettings();
        if (G.configured) { try { localStorage.setItem('gcc_l6_seen_' + G.simId, '1'); } catch (e) { /* */ } }
      }, 600);
    }
  })();

  window.GCCSettings = { open: openSettings, close: closeSettings };

  /* ── Ask Simi (same /simi/* endpoints) ─────────────────────────────────── */
  // The Simi service still knows the old tab names (GCC_V2_PLAN D13).
  var TO_SIMI = { today: 'journey', activity: 'cycle', results: 'income', agents: 'network', videos: 'visuals' };
  var FROM_SIMI = {
    journey: ['today'], action_queue: ['today', 'needs-you'], escalations: ['today', 'needs-you'],
    income: ['results'], momentum: ['results', 'signals'], cycle: ['activity'], visuals: ['videos'],
    agent_network: ['agents']
  };
  var simiTab = TO_SIMI[G.tab] || 'journey';
  var convId = null, loaded = false;

  function panel() { return $('copilotPanel'); }
  function append(type, text) {
    var msgs = $('copilotMessages');
    var div = document.createElement('div');
    div.className = 'copilot-msg ' + type;
    div.textContent = text;
    var pills = msgs.querySelector('.copilot-pills');
    if (pills && type === 'user') pills.remove();
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;
    return div;
  }
  function budget(total) {
    var bar = $('copilotBudgetBar');
    if (!bar) return;
    var pct = Math.round(total / 50000 * 100);
    if (total >= 50000) bar.textContent = 'Conversation budget reached. Start a new conversation.';
    else if (total >= 40000) bar.textContent = 'Running long (' + pct + '% of budget). Start a new conversation to continue with a fresh budget.';
    else bar.textContent = '';
  }
  function pills(list) {
    var msgs = $('copilotMessages');
    var wrap = document.createElement('div');
    wrap.className = 'copilot-pills';
    list.forEach(function (s) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'copilot-pill'; b.textContent = s;
      b.addEventListener('click', function () { $('copilotInput').value = s; send(); });
      wrap.appendChild(b);
    });
    msgs.appendChild(wrap);
  }
  function loadConversation() {
    var msgs = $('copilotMessages');
    msgs.innerHTML = '<div class="copilot-msg bot thinking">Loading…</div>';
    api(API + '/simi/open?tab=' + encodeURIComponent(simiTab)).then(function (d) {
      convId = d.conversation_id;
      msgs.innerHTML = '';
      if (d.history && d.history.length) {
        d.history.forEach(function (m) { append(m.role === 'user' ? 'user' : 'bot', m.content); });
      } else if (d.opening) {
        append('bot', d.opening);
        if (d.suggestions && d.suggestions.length) pills(d.suggestions);
      }
      budget(d.total_tokens || 0);
    }).catch(function () {
      msgs.innerHTML = '';
      append('bot', "Hi, I'm Simi. Ask me anything about your simulation.");
    });
  }
  function openSimi() {
    panel().classList.add('open');
    $('gccAskSimi').setAttribute('aria-expanded', 'true');
    if (!loaded) { loaded = true; loadConversation(); }
    $('copilotInput').focus();
  }
  function closeSimi() {
    panel().classList.remove('open');
    $('gccAskSimi').setAttribute('aria-expanded', 'false');
    $('gccAskSimi').focus();
  }
  function handleAction(a) {
    if (a.tool === 'navigate_to_tab') {
      var t = FROM_SIMI[a.tab_name];
      if (!t) return;
      if (t[0] === G.tab) {
        if (t[1]) { var el = $(t[1]); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
        return;
      }
      window.location.href = tabUrl(t[0]) + (t[1] ? '#' + t[1] : '');
    } else if (a.tool === 'highlight_element') {
      var id = a.element_id;
      var el2 = $(id) || document.querySelector('[data-id="' + id + '"]') || document.querySelector('[data-action-id="' + id + '"]');
      if (el2) {
        el2.classList.add('simi-highlight');
        el2.scrollIntoView({ behavior: 'smooth', block: 'center' });
        setTimeout(function () { el2.classList.remove('simi-highlight'); }, 5000);
      }
    } else if (a.tool === 'fill_form') {
      fillForm(a.fields || {});
    }
  }
  function fillForm(fields) {
    var map = { cadence: 'l6sCadence', actions_per_cycle: 'l6sActionsPerCycle', spend_ceiling: 'l6sSpendCeiling',
      contact_scope: 'l6sContactScope' };
    var n = 0;
    Object.keys(fields).forEach(function (k) {
      var v = fields[k];
      if (k === 'trust_level') {
        var r = document.querySelector('input[name="l6sTrustLevel"][value="' + v + '"]');
        if (r) { r.checked = true; previewTrust(v); n++; }
        return;
      }
      var el = map[k] && $(map[k]);
      if (!el) return;
      el.value = v; mark(el); n++;
    });
    if (n) {
      if (!$('l6sOverlay').classList.contains('open')) openSettings();
      $('simiFillBanner').style.display = 'flex';
    }
  }
  function send() {
    var input = $('copilotInput'), btn = $('copilotSendBtn');
    var msg = input.value.trim();
    if (!msg) return;
    input.value = ''; btn.disabled = true;
    append('user', msg);
    var thinking = append('bot', '…'); thinking.classList.add('thinking');
    api(API + '/simi/message', { method: 'POST', body: { message: msg, conversation_id: convId, current_tab: simiTab } })
      .then(function (d) {
        thinking.textContent = d.content || '(no response)';
        thinking.classList.remove('thinking');
        if (d.conversation_id) convId = d.conversation_id;
        if (d.total_tokens != null) budget(d.total_tokens);
        (d.ui_actions || []).forEach(handleAction);
      }).catch(function (e) {
        thinking.textContent = e.message || 'Something went wrong. Please try again.';
        thinking.classList.remove('thinking');
      }).then(function () { btn.disabled = false; input.focus(); });
  }
  function newConversation() {
    api(API + '/simi/conversation', { method: 'DELETE' }).then(function (d) {
      convId = d.conversation_id;
    }).catch(function () { /* the next open starts fresh anyway */ }).then(function () {
      budget(0);
      $('simiFillBanner').style.display = 'none';
      loadConversation();
    });
  }
  function refresh() {
    var btn = $('copilotRefresh');
    btn.disabled = true;
    api(API + '/simi/refresh', { method: 'POST', body: { current_tab: simiTab } }).then(function (d) {
      if (d.opening) { append('bot', 'Context refreshed.'); append('bot', d.opening); }
    }).catch(function () { /* keep the conversation as it is */ }).then(function () { btn.disabled = false; });
  }

  (function () {
    var p = panel(), open = $('gccAskSimi');
    if (!p || !open) return;
    open.addEventListener('click', function () { p.classList.contains('open') ? closeSimi() : openSimi(); });
    $('copilotClose').addEventListener('click', closeSimi);
    $('copilotSendBtn').addEventListener('click', send);
    $('copilotNew').addEventListener('click', newConversation);
    $('copilotRefresh').addEventListener('click', refresh);
    $('simiFillDismiss').addEventListener('click', function () { $('simiFillBanner').style.display = 'none'; });
    $('copilotInput').addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
    });
    p.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeSimi(); });
    document.querySelectorAll('[data-ask-simi]').forEach(function (b) {
      b.addEventListener('click', function (e) { e.preventDefault(); openSimi(); });
    });
  })();
  window.GCCSimi = { open: openSimi };
})();
