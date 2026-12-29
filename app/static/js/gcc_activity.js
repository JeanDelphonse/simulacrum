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
      if (proc.length || up.length) {
        var lines = proc.map(function (s) {
          return '<li>' + esc(s.agent_label || words(s.action_type)) + (s.step_type ? ' → ' + esc(words(s.step_type)) : '') + ': ' +
            (s.status === 'executed' ? 'done' : esc(s.skip_reason || 'skipped')) + '</li>';
        }).concat(up.map(function (s) {
          return '<li>' + esc(s.agent_label || words(s.action_type)) + (s.step_type ? ' → ' + esc(words(s.step_type)) : '') +
            ': scheduled ' + esc(s.suggested_date || '') + (s.countdown ? ' (' + esc(s.countdown) + ')' : '') + '</li>';
        }));
        h += section('Action steps', proc.length + ' done or skipped · ' + up.length + ' coming up', '<ul>' + lines.join('') + '</ul>');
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
          return '<li>' + esc(words(a.action_type)) + ' — will retry next cycle</li>';
        }).join('') + '</ul>');
      }
      el.innerHTML = h;
      el.setAttribute('data-loaded', 'true');
    }).catch(function () {
      el.innerHTML = '<p class="gcc-small gcc-muted">Could not load this cycle\'s details.</p>';
      el.setAttribute('data-loaded', 'false');
    });
  }

  /* ── The run-order DAG, mounted on request ───────────────────────────── */
  var diagramReady = null;
  function loadScript(src) {
    return new Promise(function (res, rej) {
      var s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = rej;
      document.head.appendChild(s);
    });
  }
  function diagram() {
    if (!diagramReady) {
      diagramReady = (window.d3 ? Promise.resolve() : loadScript(A.d3).catch(function () { /* list fallback */ }))
        .then(function () { return window.OrchDiagram ? null : loadScript(A.diagram); });
    }
    return diagramReady;
  }
  var dagOpenFor = null;
  function closeDag() {
    if (!dagOpenFor) return;
    var b = document.querySelector('[data-dag="' + dagOpenFor + '"]');
    if (b) { b.setAttribute('aria-expanded', 'false'); b.textContent = 'Show the run order'; }
    document.getElementById('orchPark').appendChild(document.getElementById('panel-schedule'));
    dagOpenFor = null;
  }
  function toggleDag(btn) {
    var cid = btn.getAttribute('data-dag');
    if (dagOpenFor === cid) { closeDag(); return; }
    closeDag();
    var mount = document.getElementById('dag-' + cid);
    var panel = document.getElementById('panel-schedule');
    mount.appendChild(panel);
    dagOpenFor = cid;
    btn.setAttribute('aria-expanded', 'true');
    btn.textContent = 'Hide the run order';
    diagram().then(function () { return window.OrchDiagram.load(cid); }).catch(function (e) {
      mount.insertAdjacentHTML('beforeend', '<p class="gcc-small gcc-muted">Could not draw the run order: ' + esc(e.message || '') + '</p>');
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
