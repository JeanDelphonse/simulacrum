/* GCC Results: leading-signals autosave (debounced, per field, to the existing
   POST /layer6/momentum, which validates) and Log income (POST /layer6/outcomes). */
(function () {
  'use strict';
  var U = window.GCCUtil;
  var form = document.getElementById('sigForm');
  var saved = document.getElementById('sigSaved');

  if (form) {
    var wait = parseInt(form.getAttribute('data-autosave-ms'), 10) || 800;
    var pending = {}, timer = null, inflight = false;

    function errFor(key) { return document.getElementById('err-' + key); }
    function flush() {
      timer = null;
      var body = pending; pending = {};
      if (!Object.keys(body).length) return;
      inflight = true;
      saved.textContent = 'Saving…';
      U.api(U.API + '/layer6/momentum', { method: 'POST', body: body }).then(function () {
        Object.keys(body).forEach(function (k) {
          var key = k === 'funnel_opt_in_pct' ? 'funnel_opt_in_rate' : k;
          var e = errFor(key); if (e) e.textContent = '';
          var input = form.querySelector('[data-field="' + key + '"]'); if (input) input.removeAttribute('aria-invalid');
        });
        var d = new Date();
        saved.textContent = 'Saved · ' + d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
      }).catch(function (e) {
        var errors = (e.data && e.data.errors) || {};
        var any = false;
        Object.keys(errors).forEach(function (k) {
          any = true;
          var el = errFor(k); if (el) el.textContent = errors[k];
          var input = form.querySelector('[data-field="' + k + '"]'); if (input) input.setAttribute('aria-invalid', 'true');
        });
        saved.textContent = any ? 'Not saved · check the highlighted field' : 'Not saved · ' + e.message;
      }).then(function () {
        inflight = false;
        if (Object.keys(pending).length) schedule();
      });
    }
    function schedule() {
      clearTimeout(timer);
      timer = setTimeout(function () { if (!inflight) flush(); else schedule(); }, wait);
    }
    form.addEventListener('input', function (e) {
      var input = e.target.closest('input[name]');
      if (!input) return;
      pending[input.name] = input.value;
      saved.textContent = 'Editing…';
      schedule();
    });
    form.addEventListener('change', function (e) {
      if (e.target.closest('input[name]') && timer) { clearTimeout(timer); flush(); }
    });
  }

  /* Log income */
  var btn = document.getElementById('logIncomeBtn');
  var inc = document.getElementById('incomeForm');
  if (btn && inc) {
    btn.addEventListener('click', function () {
      var open = inc.hidden;
      inc.hidden = !open;
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) inc.querySelector('input[name="actual_income"]').focus();
    });
    if (/[?&]log=1/.test(location.search)) btn.click();
    inc.addEventListener('submit', function (e) {
      e.preventDefault();
      var err = document.getElementById('incomeErr');
      err.textContent = '';
      var amount = parseFloat(inc.actual_income.value);
      if (!(amount >= 0)) { err.textContent = 'Enter the amount you received, 0 or more.'; return; }
      var sub = inc.querySelector('button[type="submit"]');
      sub.disabled = true;
      U.api(U.API + '/layer6/outcomes', { method: 'POST', body: {
        layer_number: parseInt(inc.layer_number.value, 10),
        reporting_month: inc.reporting_month.value,
        actual_income: amount
      } }).then(function () {
        window.location.reload();
      }).catch(function (e2) { err.textContent = e2.message; sub.disabled = false; });
    });
  }
})();
