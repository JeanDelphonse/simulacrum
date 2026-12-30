/* GCC Activity: cycle disclosures, per-cycle details (/activity), Load more (server HTML),
   Compare (/layer6/diff), Share (/layer6/share), the explore/focus switch (/layer6/phase),
   the run video storyboard and the run-order DAG (the existing orchestrator_diagram.js,
   loaded only when a member asks for it). */
(function () {
  'use strict';
  var U = window.GCCUtil, esc = U.esc;
  var A = window.GCC_ACTIVITY || {};
  var L6 = U.API + '/layer6';
  // orchestrator_diagram.js reads these two globals.
  window.API = L6;
  window.basePath = U.ROOT;

  function words(s) { return String(s || '').replace(/_/g, ' ').replace(/^\w/, function (c) { return c.toUpperCase(); }); }

  /* ── Disclosures ─────────────────────────────────────────────────────── */
  function setOpen(li, open) {
    var btn = li.querySelector('.gcc-cycle-toggle');
    var body = li.querySelector('.gcc-cycle-body');
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    body.hidden = !open;
    if (open) loadDetail(li.getAttribute('data-cycle'));
  }

  /* ── Per-cycle details from /cycles/<id>/activity ───────────────────── */
  function section(title, count, body) {
    return '<section class="gcc-section"><h4>' + esc(title) + (count != null ? ' <span class="gcc-muted">(' + esc(count) + ')</span>' : '') +
      '</h4>' + body + '</section>';
  }
  function loadDetail(cid) {
    var el = document.getElementById('cycDetail-' + cid);
    if (!el || el.getAttribute('data-loaded') !== 'false') return;
    el.setAttribute('data-loaded', 'loading');
    el.innerHTML = '<p class="gcc-small gcc-muted">Loading what happened…</p>';
    U.api(L6 + '/cycles/' + cid + '/activity').then(function (d) {
      var h = '';
      var emails = d.emails || [];
      if (emails.length) {
        h += section('Emails sent', emails.length, '<ul>' + emails.map(function (e) {
          return '<li>' + esc(e.contact_name) + (e.company ? ' · ' + esc(e.company) : '') + ' — ' + esc(e.subject) +
            ' <b>' + esc(words(e.display_status)) + '</b></li>';
        }).join('') + '</ul>');
      }
      var contacts = d.contacts || [];
      if (contacts.length) {
        h += section('Contacts added to your CRM', contacts.length, '<ul>' + contacts.map(function (c) {
          return '<li>' + esc(c.name) + (c.company ? ' · ' + esc(c.company) : '') + ' (' + esc(words(c.pipeline_stage)) + ')</li>';
        }).join('') + '</ul>');
      }
      var proc = d.steps_processed || [], up = d.steps_upcoming || [];
      if (up.length) {
        h += comingUp(cid, up);
      }
      if (proc.length) {
        h += section('Steps done or skipped', proc.length, '<ul>' + proc.map(function (s) {
          return '<li>' + esc(s.type_word || words(s.step_type)) + (s.to_name ? ' to ' + esc(s.to_name) : '') +
            (s.subject ? ' — ' + esc(s.subject) : '') + ': ' +
            (s.status === 'executed' ? 'done' : esc(s.skip_reason || 'skipped')) + '</li>';
        }).join('') + '</ul>');
      }
      var bookings = d.bookings || [];
      if (bookings.length) {
        h += section('Calls booked', bookings.length, '<ul>' + bookings.map(function (b) {
          return '<li>' + esc(b.contact_name || 'Unknown') + (b.company ? ' · ' + esc(b.company) : '') + ' — ' +
            esc(b.session_type || 'Call') + ' ' + esc(b.booking_date || '') + '</li>';
        }).join('') + '</ul>');
      }
      var failed = (d.agents || []).filter(function (a) { return a.status === 'failed'; });
      if (failed.length) {
        h += section('Did not finish', failed.length, '<ul>' + failed.map(function (a) {
          return '<li>' + esc(words(a.action_type)) + ' — ' + esc(a.fail_reason || 'It can run again next cycle.') + '</li>';
        }).join('') + '</ul>');
      }
      el.innerHTML = h;
      el.setAttribute('data-loaded', 'true');
    }).catch(function () {
      el.innerHTML = '<p class="gcc-small gcc-muted">Could not load this cycle\'s details.</p>';
      el.setAttribute('data-loaded', 'false');
    });
  }

  /* ── Upcoming steps: who they go to, edit or stop before they send ──── */
  function localWhen(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return '';
    return d.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }
  function localInput(iso) {
    var d = new Date(iso), p = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + 'T' + p(d.getHours()) + ':' + p(d.getMinutes());
  }
  function upcomingSummary(s) {
    return '<div class="gcc-up-top"><b>' + esc(s.type_word) + (s.step_of ? ' · ' + esc(s.step_of) : '') + '</b>' +
      (s.to_name ? ' <span>to <b>' + esc(s.to_name) + '</b>' + (s.to_company ? ' · ' + esc(s.to_company) : '') + '</span>' : '') +
      (s.no_recipient ? ' <span class="gcc-err">No recipient</span>' : '') +
      (s.edited ? ' <span class="gcc-tag">Edited by you</span>' : '') + '</div>' +
      '<div class="gcc-up-when"><b>' + esc(s.when_words) + '</b> · ' + esc(localWhen(s.when_iso)) +
      (s.status === 'suspended' ? ' · on hold while your schedule is paused' : '') + '</div>' +
      (s.subject ? '<div class="gcc-up-subject"><span class="gcc-muted">Subject:</span> ' + esc(s.subject) + '</div>' : '') +
      '<div class="gcc-small gcc-muted">' + esc(s.agent_label || '') + (s.condition ? (s.agent_label ? ' · ' : '') + esc(s.condition) : '') + '</div>' +
      (s.wont_send ? '<p class="gcc-small gcc-err">Won\'t send: ' + esc(s.wont_send) + '</p>' : '');
  }
  // Coming up starts closed: a one-line summary of the next send, opened only when needed.
  function comingUp(cid, up) {
    var next = up[0], warn = up.filter(function (s) { return s.wont_send; }).length;
    var line = 'Next: ' + esc(next.type_word) + (next.to_name ? ' to ' + esc(next.to_name) : '') + ' · ' +
      esc(next.when_words) + (up.length > 1 ? ' · and ' + (up.length - 1) + ' more' : '');
    return '<section class="gcc-section gcc-coming">' +
      '<h4><button type="button" class="gcc-coming-toggle" aria-expanded="false" aria-controls="upBody-' + esc(cid) + '">' +
      '<svg class="gcc-chev" width="16" height="16" viewBox="0 0 20 20" aria-hidden="true"><path d="M5 7.5l5 5 5-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
      'Coming up <span class="gcc-muted">(' + up.length + ')</span></button></h4>' +
      '<p class="gcc-small gcc-coming-line">' + line +
      (warn ? ' · <span class="gcc-err">' + warn + ' won\'t send</span>' : '') + '</p>' +
      '<div id="upBody-' + esc(cid) + '" hidden><ul class="gcc-upcoming">' + up.map(upcomingItem).join('') + '</ul>' +
      '<p class="gcc-small gcc-muted">You can change or stop any of these before they send.</p></div></section>';
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('.gcc-coming-toggle');
    if (!b) return;
    var open = b.getAttribute('aria-expanded') !== 'true';
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    document.getElementById(b.getAttribute('aria-controls')).hidden = !open;
    b.closest('.gcc-coming').querySelector('.gcc-coming-line').hidden = open;
  });
  function upcomingItem(s) {
    return '<li class="gcc-up" data-step="' + esc(s.id) + '">' +
      '<div class="gcc-up-sum">' + upcomingSummary(s) + '</div>' +
      (s.editable ? '<div class="gcc-up-actions">' +
        (s.no_recipient || s.already_sent ? '' : '<button type="button" class="gcc-btn sm navy" data-step-edit aria-expanded="false">' + (s.is_email ? 'View and edit' : 'Change the time') +
        '<span class="gcc-sr"> ' + esc(s.type_word) + (s.to_name ? ' to ' + esc(s.to_name) : '') + '</span></button>') +
        '<button type="button" class="gcc-btn sm" data-step-cancel>Don\'t send<span class="gcc-sr"> ' + esc(s.type_word) +
        (s.to_name ? ' to ' + esc(s.to_name) : '') + '</span></button></div>' : '') +
      '<div class="gcc-up-editor" hidden></div>' +
      '<p class="gcc-small gcc-up-msg" role="status"></p></li>';
  }
  function upMsg(li, text, bad) {
    var m = li.querySelector('.gcc-up-msg');
    m.textContent = text || '';
    m.classList.toggle('gcc-err', !!bad);
  }
  function openEditor(li, btn) {
    var box = li.querySelector('.gcc-up-editor');
    if (!box.hidden) { box.hidden = true; btn.setAttribute('aria-expanded', 'false'); return; }
    var id = li.getAttribute('data-step');
    btn.disabled = true; upMsg(li, 'Loading…');
    U.api(L6 + '/steps/' + encodeURIComponent(id)).then(function (s) {
      btn.disabled = false; upMsg(li, '');
      var f = 'stepEd-' + id;
      box.innerHTML = '<form class="gcc-up-form" novalidate>' +
        (s.is_email ? '<p class="gcc-small"><span class="gcc-muted">To:</span> <b>' + esc(s.to_name) + '</b>' +
          (s.to_email ? ' &lt;' + esc(s.to_email) + '&gt;' : '') + (s.to_company ? ' · ' + esc(s.to_company) : '') + '</p>' +
          '<label for="' + f + '-s">Subject</label>' +
          '<input id="' + f + '-s" name="subject" type="text" maxlength="' + esc(s.max_subject) + '" value="' + esc(s.subject) + '" required>' +
          '<label for="' + f + '-b">Message</label>' +
          '<textarea id="' + f + '-b" name="body" rows="12" maxlength="' + esc(s.max_body) + '" aria-describedby="' + f + '-bh" required>' + esc(s.body) + '</textarea>' +
          '<p class="gcc-small gcc-muted" id="' + f + '-bh">' +
          (s.body ? '' : '<b>Simi didn\'t write this message.</b> Write it here, or it will be skipped when it is due. ') +
          'Sent with your paragraphs kept.' +
          (s.first_name ? ' {{first_name}} becomes ' + esc(s.first_name) + ' when it sends.' : '') + '</p>' : '') +
        '<label for="' + f + '-w">Send on</label>' +
        '<input id="' + f + '-w" name="when" type="datetime-local" value="' + esc(localInput(s.when_iso)) + '" aria-describedby="' + f + '-wh" required>' +
        '<p class="gcc-small gcc-muted" id="' + f + '-wh">In your time zone.' + (s.condition ? ' ' + esc(s.condition) + '.' : '') + '</p>' +
        '<div class="gcc-up-actions"><button type="submit" class="gcc-btn sm navy">Save changes</button>' +
        '<button type="button" class="gcc-btn sm" data-step-close>Close without saving</button></div></form>';
      box.hidden = false; btn.setAttribute('aria-expanded', 'true');
      var form = box.querySelector('form');
      form._orig = { subject: s.subject, body: s.body, when: localInput(s.when_iso) };
      var first = form.querySelector('input, textarea'); if (first) first.focus();
    }).catch(function (e) { btn.disabled = false; upMsg(li, e.message, true); });
  }
  function saveEditor(li, form) {
    var o = form._orig || {}, data = {};
    var subj = form.elements.subject, body = form.elements.body, when = form.elements.when;
    if (subj && subj.value.trim() !== o.subject) data.subject = subj.value;
    if (body && body.value.trim() !== o.body) data.body = body.value;
    if (when.value && when.value !== o.when) {
      var d = new Date(when.value);
      if (isNaN(d)) { upMsg(li, 'Choose a valid date and time.', true); when.focus(); return; }
      data.scheduled_for = d.toISOString();
    }
    if (!Object.keys(data).length) { upMsg(li, 'Nothing changed.'); return; }
    var btns = form.querySelectorAll('button'); btns.forEach(function (b) { b.disabled = true; });
    U.api(L6 + '/steps/' + encodeURIComponent(li.getAttribute('data-step')), { method: 'PATCH', body: data }).then(function (s) {
      li.querySelector('.gcc-up-sum').innerHTML = upcomingSummary(s);
      var box = li.querySelector('.gcc-up-editor'); box.hidden = true; box.innerHTML = '';
      var eb = li.querySelector('[data-step-edit]'); if (eb) { eb.setAttribute('aria-expanded', 'false'); eb.focus(); }
      upMsg(li, 'Saved. It sends ' + localWhen(s.when_iso) + '.');
    }).catch(function (e) {
      btns.forEach(function (b) { b.disabled = false; });
      upMsg(li, e.message, true);
      if (e.status === 409) li.querySelectorAll('.gcc-up-actions button').forEach(function (b) { b.disabled = true; });
    });
  }
  function cancelStep(li, btn) {
    if (btn.getAttribute('data-sure') !== 'true') {
      btn.setAttribute('data-sure', 'true');
      btn.firstChild.textContent = 'Yes, don\'t send it';
      upMsg(li, 'Press again to stop this step. It will not run.');
      setTimeout(function () {
        if (btn.isConnected && btn.getAttribute('data-sure') === 'true') {
          btn.removeAttribute('data-sure'); btn.firstChild.textContent = 'Don\'t send'; upMsg(li, '');
        }
      }, 6000);
      return;
    }
    btn.disabled = true;
    U.api(L6 + '/steps/' + encodeURIComponent(li.getAttribute('data-step')) + '/cancel', { method: 'POST' }).then(function () {
      li.querySelectorAll('.gcc-up-actions button').forEach(function (b) { b.disabled = true; });
      var box = li.querySelector('.gcc-up-editor'); box.hidden = true; box.innerHTML = '';
      li.classList.add('stopped');
      upMsg(li, 'Stopped. This step will not run.');
    }).catch(function (e) { btn.disabled = false; upMsg(li, e.message, true); });
  }
  document.addEventListener('click', function (e) {
    var t, li = e.target.closest('.gcc-up');
    if (!li) return;
    if ((t = e.target.closest('[data-step-edit]'))) openEditor(li, t);
    else if ((t = e.target.closest('[data-step-cancel]'))) cancelStep(li, t);
    else if (e.target.closest('[data-step-close]')) {
      var box = li.querySelector('.gcc-up-editor'); box.hidden = true; box.innerHTML = ''; upMsg(li, '');
      var eb = li.querySelector('[data-step-edit]'); if (eb) { eb.setAttribute('aria-expanded', 'false'); eb.focus(); }
    }
  });
  document.addEventListener('submit', function (e) {
    var form = e.target.closest('.gcc-up-form');
    if (!form) return;
    e.preventDefault();
    saveEditor(form.closest('.gcc-up'), form);
  });

  /* ── "Show the run order": the agent network, mounted on request ──────
     One graph (agent_network.js, the same one Agents -> How shows), moved into the cycle
     that asks for it and opened on that cycle's network. D3 and the scripts load once. */
  var graphReady = null, graphStarted = false;
  function loadScript(src) {
    return new Promise(function (res, rej) {
      var s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = rej;
      document.head.appendChild(s);
    });
  }
  function graphScripts() {
    if (!graphReady) {
      var chain = window.d3 ? Promise.resolve() : loadScript(A.d3);
      (A.graph || []).forEach(function (src) { chain = chain.then(function () { return loadScript(src); }); });
      graphReady = chain.catch(function (e) { graphReady = null; throw e; });
    }
    return graphReady;
  }
  var dagOpenFor = null;
  function closeDag() {
    if (!dagOpenFor) return;
    var b = document.querySelector('[data-dag="' + dagOpenFor + '"]');
    if (b) { b.setAttribute('aria-expanded', 'false'); b.textContent = 'Show the run order'; }
    document.getElementById('orchPark').appendChild(document.getElementById('runGraph'));
    dagOpenFor = null;
  }
  function toggleDag(btn) {
    var cid = btn.getAttribute('data-dag');
    if (dagOpenFor === cid) { closeDag(); return; }
    closeDag();
    var mount = document.getElementById('dag-' + cid);
    var old = mount.querySelector('.gcc-err');
    if (old) old.remove();
    mount.appendChild(document.getElementById('runGraph'));
    dagOpenFor = cid;
    btn.setAttribute('aria-expanded', 'true');
    btn.textContent = 'Hide the run order';
    graphScripts().then(function () {
      if (!graphStarted) {
        graphStarted = true;
        window.initAgentNetwork(window.GCC.simId, U.API + '/layer6', { cycleId: cid, view: 'network' });
      } else {
        window.agentNetworkShow(cid, 'network');
      }
    }).catch(function () {
      mount.insertAdjacentHTML('beforeend', '<p class="gcc-err">The agent network could not load. Please try again.</p>');
    });
  }

  /* ── Share (same endpoint and expiry as before) ─────────────────────── */
  function share(btn) {
    var cid = btn.getAttribute('data-share');
    var out = btn.closest('.gcc-cycle-body').querySelector('.gcc-share-out');
    btn.disabled = true;
    U.api(L6 + '/share', { method: 'POST', body: { cycle_id: cid } }).then(function (d) {
      var url = location.origin + U.ROOT + '/share/layer6/' + d.token;
      out.innerHTML = 'Share link' + (d.expires_at ? ' (expires ' + esc(String(d.expires_at).slice(0, 10)) + ')' : '') +
        ': <a href="' + esc(url) + '">' + esc(url) + '</a>';
      if (navigator.clipboard) navigator.clipboard.writeText(url).then(function () { out.insertAdjacentText('beforeend', ' · copied'); });
    }).catch(function (e) { out.textContent = 'Could not make a share link: ' + e.message; })
      .then(function () { btn.disabled = false; });
  }

  /* ── Watch replay: the run video storyboard when one exists ─────────── */
  function watch(btn) {
    var cid = btn.getAttribute('data-watch');
    var host = document.getElementById('rsb-' + cid);
    if (window.RunStoryboard && host) {
      window.RunStoryboard.mount(cid, host, U.API);
      host.scrollIntoView({ behavior: 'smooth', block: 'center' });
      host.setAttribute('tabindex', '-1');
      host.focus({ preventScroll: true });
    }
  }

  /* ── Load more (HTML rendered by the same partial) ──────────────────── */
  function loadMore(btn) {
    var row = btn.closest('[data-more-row]');
    btn.disabled = true; btn.textContent = 'Loading…';
    return fetch(A.cyclesUrl + '?page=' + encodeURIComponent(btn.getAttribute('data-more')), { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); })
      .then(function (html) {
        var first = null;
        var tmp = document.createElement('ul'); tmp.innerHTML = html;
        Array.prototype.slice.call(tmp.children).forEach(function (li) {
          if (!first && li.classList.contains('gcc-cycle')) first = li;
          row.parentNode.insertBefore(li, row);
        });
        row.remove();
        if (window.GCCRuns) window.GCCRuns.schedule();
        if (first) first.querySelector('.gcc-cycle-toggle').focus();
      }).catch(function () { btn.disabled = false; btn.textContent = 'Load more cycles'; });
  }

  /* Gather / Rank: server-rendered panels, shown and hidden in place */
  function reveal(btn) {
    var el = document.getElementById(btn.getAttribute('data-reveal'));
    if (!el) return;
    var open = btn.getAttribute('aria-expanded') !== 'true';
    el.hidden = !open;
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.textContent = btn.textContent.replace(open ? /^Show/ : /^Hide/, open ? 'Hide' : 'Show');
  }

  document.addEventListener('click', function (e) {
    var t;
    if ((t = e.target.closest('.gcc-cycle-toggle'))) {
      var li = t.closest('.gcc-cycle');
      setOpen(li, t.getAttribute('aria-expanded') !== 'true');
    } else if ((t = e.target.closest('[data-dag]'))) { toggleDag(t); }
    else if ((t = e.target.closest('[data-reveal]'))) { reveal(t); }
    else if ((t = e.target.closest('[data-share]'))) { share(t); }
    else if ((t = e.target.closest('[data-watch]'))) { watch(t); }
    else if ((t = e.target.closest('[data-more]'))) { loadMore(t); }
  });

  /* Load the details of whatever starts open */
  document.querySelectorAll('.gcc-cycle-toggle[aria-expanded="true"]').forEach(function (b) {
    loadDetail(b.closest('.gcc-cycle').getAttribute('data-cycle'));
  });

  /* ?cycle=<id> (from Run cycle now and the video-ready notice) opens that cycle,
     loading more pages if it is older than the first page. */
  (function openRequested(tries) {
    var cid = A.openCycle;
    if (!cid) return;
    var li = document.getElementById('cycle-' + cid);
    if (li) {
      setOpen(li, true);
      li.scrollIntoView({ block: 'start' });
      return;
    }
    var more = document.querySelector('[data-more]');
    if (more && tries < 20) loadMore(more).then(function () { openRequested(tries + 1); });
  })(0);

  /* ── Compare ────────────────────────────────────────────────────────── */
  var form = document.getElementById('compareForm');
  if (form) {
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var panel = document.getElementById('diffPanel'), body = document.getElementById('diffBody');
      var cur = document.getElementById('cmpCurrent').value, prior = document.getElementById('cmpPrior').value;
      panel.hidden = false;
      body.innerHTML = '<p class="gcc-small gcc-muted">Comparing…</p>';
      U.api(L6 + '/diff?current=' + encodeURIComponent(cur) + '&prior=' + encodeURIComponent(prior)).then(function (d) {
        body.innerHTML = renderDiff(d);
        panel.focus();
      }).catch(function (err) { body.innerHTML = '<p class="gcc-err">' + esc(err.message) + '</p>'; });
    });
    document.getElementById('diffClose').addEventListener('click', function () {
      document.getElementById('diffPanel').hidden = true;
      form.querySelector('button').focus();
    });
  }
  function signed(n, dollars) {
    var v = dollars ? '$' + Math.abs(n).toFixed(2) : Math.abs(n);
    return n > 0 ? 'up ' + v : n < 0 ? 'down ' + v : 'no change';
  }
  function renderDiff(d) {
    var h = '<ul class="gcc-diff-cards">';
    // The platform's AI usage cost ("Cycle Cost") is not shown to members (GCC_V2_PLAN O3)
    (d.summary_cards || []).filter(function (c) { return c.label !== 'Cycle Cost'; }).forEach(function (c) {
      var dollars = c.format === 'dollars';
      var label = c.label;
      var cur = dollars ? '$' + (c.current || 0).toFixed(2) : (c.current || 0);
      var pri = dollars ? '$' + (c.prior || 0).toFixed(2) : (c.prior || 0);
      h += '<li><span class="gcc-small gcc-muted">' + esc(label) + '</span><b>' + esc(cur) + '</b>' +
        '<span class="gcc-small">' + esc(signed(c.delta || 0, dollars)) + ' · was ' + esc(pri) + '</span></li>';
    });
    h += '</ul>';
    var agents = d.agents_dispatched || [];
    if (agents.length) {
      var BADGE = { 'new': 'New', rerun: 'Ran again', dropped: 'Dropped' };
      h += section('Agents', null, '<ul>' + agents.map(function (a) {
        return '<li><b>' + esc(BADGE[a.badge] || a.badge) + ':</b> ' + esc(words(a.action_type)) + '</li>';
      }).join('') + '</ul>');
    }
    var crm = d.crm_contacts || {};
    var crmRows = (crm.new_prospects || []).map(function (p) {
      return '<li>New: ' + esc(p.name || '—') + (p.company ? ' · ' + esc(p.company) : '') + '</li>';
    }).concat((crm.advanced || []).map(function (p) {
      return '<li>Moved on: ' + esc(p.name || '—') + (p.reason ? ' · ' + esc(p.reason) : '') + '</li>';
    }));
    if (crm.new_prospects_overflow > 0) crmRows.push('<li>and ' + esc(crm.new_prospects_overflow) + ' more new contacts</li>');
    h += section('Contacts', null, crmRows.length ? '<ul>' + crmRows.join('') + '</ul>' : '<p class="gcc-small gcc-muted">No contact changes.</p>');
    var scores = (d.bayesian_scores || []).slice(0, 10);
    if (scores.length) {
      h += section('Ranking changes', null, '<ul>' + scores.map(function (s) {
        return '<li>' + esc(words(s.action_type)) + ': ' + s.prior.toFixed(3) + ' → ' + s.current.toFixed(3) + '</li>';
      }).join('') + '</ul>');
    }
    var sigs = d.signals || [];
    if (sigs.length) {
      h += section('Signals', null, '<ul>' + sigs.map(function (s) {
        return '<li>' + (s.sentiment === 'positive' ? 'Good: ' : 'Watch: ') + esc(words(s.type)) + ' — ' + esc(s.detail) + '</li>';
      }).join('') + '</ul>');
    }
    var r = d.reasoning || {};
    h += section('Why, this cycle', null, '<p class="gcc-small">' + esc(r.current || 'No reasoning recorded.') + '</p>');
    h += section('Why, the other cycle', null, '<p class="gcc-small">' + esc(r.prior || 'No reasoning recorded.') + '</p>');
    return h;
  }

  /* ── Explore / focus switch (same PUT /layer6/phase) ────────────────── */
  var tog = document.getElementById('phaseToggle');
  if (tog) {
    tog.addEventListener('click', function () {
      var next = tog.getAttribute('data-phase') === 'explore' ? 'exploit' : 'explore';
      tog.disabled = true;
      U.api(L6 + '/phase', { method: 'PUT', body: { phase: next } }).then(function () {
        window.location.reload();
      }).catch(function (e) { tog.disabled = false; U.toast('Could not switch: ' + e.message); });
    });
  }
})();
