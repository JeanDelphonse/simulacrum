/* Home page behaviour (landing.html). The hero video and walkthrough dialog are
   inline in the template; this file keeps the launch-price countdown. */
(function () {
  'use strict';
  var cd = document.getElementById('priceCountdown');
  if (!cd || !cd.dataset.expires) return;
  /* shown in the last 72 hours of a timed discount */
  var expires = new Date(cd.dataset.expires + (cd.dataset.expires.slice(-1) === 'Z' ? '' : 'Z'));
  var tick = function () {
    var diff = Math.max(0, Math.floor((expires - Date.now()) / 1000));
    if (diff <= 0) { cd.textContent = 'Offer ended'; return; }
    if (diff > 72 * 3600) { cd.style.display = 'none'; return; }
    var d = Math.floor(diff / 86400), h = Math.floor((diff % 86400) / 3600), m = Math.floor((diff % 3600) / 60);
    cd.textContent = 'Ends in ' + (d ? d + 'd ' : '') + h + 'h ' + m + 'm';
  };
  tick(); setInterval(tick, 60000);
})();
