/* GCC Today: Needs-you actions on the existing endpoints, the "See all" disclosure and
   "Not now" on the suggested step. Approving records a decision; nothing is sent from here. */
(function () {
  'use strict';
  var U = window.GCCUtil;
  var T = window.GCC_TODAY || {};

  /* Counts link to their list inside "See all": open it first. */
  function openAll() { var d = document.getElementById('needsAll'); if (d) d.open = true; }
  document.querySelectorAll('[data-open-all]').forEach(function (a) { a.addEventListener('click', openAll); });
  if (/^#needs-(drafts|decisions|expert)$/.test(location.hash)) {
    openAll();
    var t = document.querySelector(location.hash); if (t) t.scrollIntoView();
  }

  // Counts on this page (the three tiles, the summary line, the Today tab badge) drop the
  // moment a decision is made, once per item even though it can appear twice on the page.
  var done = {};
  function decrement(bucket) {
    var tile = document.querySelector('.gcc-count[data-count="' + bucket + '"]');
    if (!tile) return;
    var b = tile.querySelector('b'), n = Math.max(0, (parseInt(b.textContent, 10) || 0) - 1);
    b.textContent = n;
    if (!n) tile.classList.remove('has');
    var total = 0;
    document.querySelectorAll('.gcc-count[data-count] b').forEach(function (x) { total += parseInt(x.textContent, 10) || 0; });
    var line = document.getElementById('needsLine');
    if (line && total) line.textContent = total + (total === 1 ? ' thing' : ' things') + ' waiting for you.';
    document.querySelectorAll('.gcc-badge').forEach(function (badge) {
      if (total) { badge.textContent = total; badge.setAttribute('aria-label', total + ' waiting for you'); }
      else badge.remove();
    });
  }
  function resolved(li, text) {
    var key = li.getAttribute('data-key');
    if (!done[key]) {
      done[key] = true;
      var bucket = li.getAttribute('data-bucket');
      if (bucket && bucket !== 'update') decrement(bucket);
    }
    document.querySelectorAll('.gcc-item[data-key="' + key + '"]').forEach(function (el) {
      el.querySelectorAll('button').forEach(function (b) { b.disabled = true; });
      var m = el.querySelector('.gcc-item-msg'); if (m) m.textContent = text;
      setTimeout(function () { el.remove(); recount(); }, 1400);
    });
  }
  function recount() {
    var left = document.querySelectorAll('#needs-you > .gcc-items .gcc-item').length +
      document.querySelectorAll('#needsAll .gcc-item').length;
    if (!left) {
      var line = document.getElementById('needsLine');
      if (line) line.textContent = 'Nothing waiting right now.';
    }
  }
  function fail(li, e) {
    var m = li.querySelector('.gcc-item-msg');
    if (m) m.classList.add('gcc-err');
    // Already decided elsewhere (another tab, or a cycle that ran since this page loaded):
    // say what happened and reload, rather than leave stale buttons.
    if (e && (e.status === 409 || e.status === 404)) {
      if (m) m.textContent = (e.data && e.data.message) || 'This was already handled. The list will refresh.';
      setTimeout(function () { window.location.reload(); }, 1800);
      return;
    }
    li.querySelectorAll('button').forEach(function (b) { b.disabled = false; });
    if (m) m.textContent = e.message || 'That did not work. Please try again.';
  }

  function act(btn) {
    var li = btn.closest('.gcc-item');
    var id = li.getAttribute('data-id');
    var kind = btn.getAttribute('data-act');
    var dec = btn.getAttribute('data-decision');
    li.querySelectorAll('button').forEach(function (b) { b.disabled = true; });
    var p;
    if (kind === 'step') {
      p = U.api('/api/plan-steps/' + id + '/decision', { method: 'POST', body: { decision: dec } })
        .then(function () { resolved(li, dec === 'approve' ? 'Approved. Nothing is sent until the step runs.' : 'Rejected.'); });
    } else if (kind === 'esc') {
      p = U.api(U.API + '/layer6/escalations/' + id + '/' + dec, { method: 'POST' })
        .then(function () { resolved(li, dec === 'approve' ? 'Approved.' : 'Rejected.'); });
    } else if (kind === 'social') {
      var q = btn.getAttribute('data-queue');
      p = U.api('/api/integrations/social-queue/' + q + '/' + dec, { method: 'POST' }).then(function (d) {
        if (dec === 'reject') { resolved(li, 'Rejected.'); return; }
        // SimiSI never posts on LinkedIn for a member (COMPLIANCE_PLAN C6): copy and post it yourself.
        var box = li.querySelector('.gcc-item-actions');
        var m = li.querySelector('.gcc-item-msg');
        m.textContent = 'Ready to post. ' + (d.note || '');
        box.innerHTML = '';
        var copy = document.createElement('button');
        copy.type = 'button'; copy.className = 'gcc-btn sm'; copy.textContent = 'Copy text';
        copy.addEventListener('click', function () {
          navigator.clipboard.writeText(d.text || '').then(function () { copy.textContent = 'Copied'; });
        });
        var open = document.createElement('a');
        open.className = 'gcc-btn sm navy'; open.href = d.open_url; open.target = '_blank'; open.rel = 'noopener';
        open.textContent = 'Open LinkedIn';
        box.append(copy, open);
      });
    } else if (kind === 'dismiss') {
      p = U.api(U.API + '/action-items/' + id + '/dismiss', { method: 'POST' }).then(function () { resolved(li, 'Dismissed.'); });
    } else if (kind === 'rec') {
      p = U.api('/api/sme-advisor/recommendations/' + id + '/' + dec, { method: 'POST', body: {} })
        .then(function () { resolved(li, dec === 'apply' ? 'Applied. It takes effect next cycle.' : 'Dismissed.'); });
    }
    if (p) p.catch(function (e) { fail(li, e); });
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest('.gcc-item [data-act]');
    if (b) act(b);
  });

  /* Not now: recorded server-side so the same suggestion stays away for a while. */
  var notNow = document.getElementById('sugNotNow');
  if (notNow) {
    notNow.addEventListener('click', function () {
      var card = document.getElementById('gccSuggestion');
      notNow.disabled = true;
      U.api(T.dismissUrl, { method: 'POST', body: { action_type: card.getAttribute('data-action-type') } })
        .then(function () { card.remove(); })
        .catch(function (e) { notNow.disabled = false; U.toast(e.message); });
    });
  }

  /* Your steps for this cycle: ticks kept on this device per cycle, as the old Journey tab did */
  (function () {
    var box = document.querySelector('[data-steps-cycle]');
    if (!box) return;
    var key = 'gcc_steps_' + box.getAttribute('data-steps-cycle');
    var boxes = Array.prototype.slice.call(box.querySelectorAll('input[data-step]'));
    var ticked = [];
    try { ticked = JSON.parse(localStorage.getItem(key) || '[]'); } catch (e) { ticked = []; }
    var prog = document.getElementById('myStepsProgress');
    function show() {
      var n = boxes.filter(function (b) { return b.checked; }).length;
      if (prog) prog.textContent = n === boxes.length ? 'All done' : n + ' of ' + boxes.length + ' done';
    }
    boxes.forEach(function (b) {
      b.checked = ticked.indexOf(+b.getAttribute('data-step')) !== -1;
      b.addEventListener('change', function () {
        var on = boxes.filter(function (x) { return x.checked; }).map(function (x) { return +x.getAttribute('data-step'); });
        try { localStorage.setItem(key, JSON.stringify(on)); } catch (e) { /* private mode: ticks last this visit */ }
        show();
      });
    });
    show();
  })();
})();
