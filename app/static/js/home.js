/* Home page behaviour (landing.html, v2): the 60-second overview video, the
   walkthrough dialog (any [data-walkthrough] button) and the launch-price countdown. */
(function () {
  'use strict';
  var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* 60-second overview: muted loop below the fold; plays while on screen. */
  var v = document.getElementById('heroVideo'), snd = document.getElementById('heroSound');
  if (v) {
    if (still) { v.controls = true; }
    else if ('IntersectionObserver' in window) {
      new IntersectionObserver(function (es) {
        es.forEach(function (e) { if (e.isIntersecting) { v.play().catch(function () { v.controls = true; }); } else { v.pause(); } });
      }, {threshold: 0.35}).observe(v);
    } else { v.play().catch(function () { v.controls = true; }); }
    if (snd) snd.addEventListener('click', function () {
      v.muted = !v.muted;
      if (!v.muted) { v.currentTime = 0; v.play().catch(function () {}); }
      snd.setAttribute('aria-pressed', String(!v.muted));
      snd.querySelector('span').textContent = v.muted ? 'Sound on' : 'Sound off';
    });
  }

  /* Walkthrough: the full video in a dialog. */
  var dlg = document.getElementById('fullVideoModal'), fv = document.getElementById('fullVideo');
  var opens = document.querySelectorAll('[data-walkthrough]');
  if (dlg && fv && typeof dlg.showModal === 'function') {
    var close = function () { fv.pause(); if (dlg.open) dlg.close(); };
    opens.forEach(function (b) {
      b.addEventListener('click', function () {
        if (v) v.pause();
        dlg.showModal(); fv.currentTime = 0; fv.play().catch(function () {});
      });
    });
    document.getElementById('fullVideoClose').addEventListener('click', close);
    dlg.addEventListener('click', function (e) { if (e.target === dlg) close(); });
    dlg.addEventListener('cancel', function () { fv.pause(); });
  } else if (fv) {
    opens.forEach(function (b) {
      b.addEventListener('click', function () { window.open(fv.querySelector('source').src, '_blank'); });
    });
  }

  /* Launch-price countdown: shown in the last 72 hours of a timed discount. */
  var cd = document.getElementById('priceCountdown');
  if (cd && cd.dataset.expires) {
    var expires = new Date(cd.dataset.expires + (cd.dataset.expires.slice(-1) === 'Z' ? '' : 'Z'));
    var tick = function () {
      var diff = Math.max(0, Math.floor((expires - Date.now()) / 1000));
      if (diff <= 0) { cd.textContent = 'Offer ended'; return; }
      if (diff > 72 * 3600) { cd.style.display = 'none'; return; }
      var d = Math.floor(diff / 86400), h = Math.floor((diff % 86400) / 3600), m = Math.floor((diff % 3600) / 60);
      cd.textContent = 'Ends in ' + (d ? d + 'd ' : '') + h + 'h ' + m + 'm';
    };
    tick(); setInterval(tick, 60000);
  }
})();
