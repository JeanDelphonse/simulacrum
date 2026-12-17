/* The five-layer income chart (was the home page hero until the Dec 2026
   rewrite; now on /methodology). Illustrative monthly income ($k) by layer,
   month 0 to 24; the page labels it so. Layer names come from agents.json via
   window.LAYER_NAMES; colours from the --l1..--l5 tokens in css/system.css. */
(function () {
  'use strict';
  var NAMES = (window.LAYER_NAMES && window.LAYER_NAMES.length === 5) ? window.LAYER_NAMES : ['Active income', 'Leveraged income', 'Productized income', 'Recurring income', 'Wealth deployment'];
  var COLORS = ['var(--l1)', 'var(--l2)', 'var(--l3)', 'var(--l4)', 'var(--l5)'];
  var root = getComputedStyle(document.documentElement);
  var fill = function (i) { return root.getPropertyValue('--l' + (i + 1)).trim(); };
  var $ = function (id) { return document.getElementById(id); };

  /* ── hero chart: illustrative monthly income ($k) by layer ── */
  var M = 25;
  var ss = function (t) { return t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t); };
  var ramp = function (start, end, peak) { return function (m) { return peak * ss((m - start) / (end - start)); }; };
  var SER = [function (m) { return 9 + 3.4 * ss(m / 20); }, ramp(3, 16, 3.6), ramp(7, 22, 2.8), ramp(11, 24, 2.1), ramp(14, 24, 1.5)];
  var DATA = SER.map(function (f) { var a = []; for (var m = 0; m < M; m++) a.push(+f(m).toFixed(2)); return a; });
  var on = [true, true, true, true, true];
  var YMAX = 24, W = 1000, H = 400;
  var svg = $('svg'), labels = $('labels'), yax = $('yax'), legend = $('legend');

  if (svg && labels && yax && legend) {
    legend.innerHTML = NAMES.map(function (n, i) {
      return '<button type="button" aria-pressed="true" data-i="' + i + '" style="--c:' + COLORS[i] + '"><i></i>' + n + '</button>';
    }).join('');
    yax.innerHTML = [0, 6, 12, 18, 24].map(function (v) {
      return '<span style="top:' + (100 - v / YMAX * 100) + '%">' + (v ? '$' + v + 'k' : '$0') + '</span>';
    }).join('');
    var x = function (m) { return m / (M - 1) * W; }, y = function (v) { return H - v / YMAX * H; };
    var stacks = function () {
      var base = []; for (var m = 0; m < M; m++) base.push(0);
      return DATA.map(function (d, i) {
        var lo = base.slice();
        if (on[i]) d.forEach(function (v, m) { base[m] += v; });
        return {lo: lo, hi: base.slice()};
      });
    };
    var spread = function () { /* keep end labels from colliding */
      var els = [].slice.call(labels.children).filter(function (e, i) { return on[i]; });
      var h = labels.clientHeight || 300, minGap = 40;
      var pos = els.map(function (e) { return {p: parseFloat(e.style.top) / 100 * h, e: e}; }).sort(function (a, b) { return b.p - a.p; });
      for (var i = 1; i < pos.length; i++) if (pos[i - 1].p - pos[i].p < minGap) pos[i].p = pos[i - 1].p - minGap;
      pos.forEach(function (o) { o.e.style.top = o.p + 'px'; });
    };
    var draw = function (first) {
      var S = stacks();
      var g = '<g class="grid">' + [6, 12, 18].map(function (v) { return '<line x1="0" x2="' + W + '" y1="' + y(v) + '" y2="' + y(v) + '"/>'; }).join('') +
        '<line x1="0" x2="' + W + '" y1="' + H + '" y2="' + H + '" style="stroke:var(--ink-2)"/></g>';
      S.forEach(function (s, i) {
        var top = s.hi.map(function (v, m) { return (m ? 'L' : 'M') + x(m).toFixed(1) + ' ' + y(v).toFixed(1); }).join(' ');
        var bot = s.lo.map(function (v, m) { return [m, v]; }).reverse().map(function (p) { return 'L' + x(p[0]).toFixed(1) + ' ' + y(p[1]).toFixed(1); }).join(' ');
        g += '<path class="band" d="' + top + ' ' + bot + ' Z" fill="' + fill(i) + '" style="animation-delay:' + (first ? i * .14 : 0) + 's;' +
          (first ? '' : 'animation:none;') + 'opacity:' + (on[i] ? 1 : 0) + '"/>';
      });
      svg.innerHTML = g;
      labels.innerHTML = S.map(function (s, i) {
        var mid = (s.lo[M - 1] + s.hi[M - 1]) / 2, v = DATA[i][M - 1];
        /* animation:none on redraw: the fade-in keyframes (fill: both) would hold
           opacity at 1 and override the hidden state of a deselected layer */
        return '<div style="top:' + (100 - mid / YMAX * 100) + '%;opacity:' + (on[i] ? 1 : 0) + ';' +
          (on[i] ? '' : 'visibility:hidden;') + (first ? 'animation-delay:' + (.9 + i * .12) + 's' : 'animation:none') + '"><b>' +
          NAMES[i] + '</b><span>$' + v.toFixed(1) + 'k a month</span></div>';
      }).join('');
      spread();
    };
    draw(true);
    addEventListener('resize', function () { draw(false); });
    legend.addEventListener('click', function (e) {
      var b = e.target.closest('button'); if (!b) return;
      var i = +b.dataset.i; on[i] = !on[i];
      if (!on.some(Boolean)) { on[i] = true; return; }
      b.setAttribute('aria-pressed', on[i]); draw(false);
    });

    var plot = $('plot'), cur = $('cursor'), tip = $('tip'), mi = M - 1;
    var show = function (m) {
      mi = Math.max(0, Math.min(M - 1, m));
      var pct = mi / (M - 1) * 100; cur.style.left = pct + '%';
      var rows = NAMES.map(function (n, i) {
        return on[i] ? '<div class="row"><span><i style="--c:' + COLORS[i] + '"></i>' + n + '</span><b>$' + DATA[i][mi].toFixed(1) + 'k</b></div>' : '';
      }).reverse().join('');
      var tot = DATA.reduce(function (a, d, i) { return a + (on[i] ? d[mi] : 0); }, 0);
      tip.innerHTML = '<h4>' + (mi === 0 ? 'Now' : 'Month ' + mi) + '</h4>' + rows + '<div class="row tot"><span>Total a month</span><span>$' + tot.toFixed(1) + 'k</span></div>';
      var w = plot.clientWidth, tw = tip.offsetWidth || 220, px = pct / 100 * w;
      tip.style.left = (px + 16 + tw > w ? px - 16 - tw : px + 16) + 'px';
      plot.classList.add('on');
    };
    plot.addEventListener('pointermove', function (e) { var r = plot.getBoundingClientRect(); show(Math.round((e.clientX - r.left) / r.width * (M - 1))); });
    plot.addEventListener('pointerleave', function () { plot.classList.remove('on'); });
    plot.addEventListener('focus', function () { show(mi); });
    plot.addEventListener('blur', function () { plot.classList.remove('on'); });
    plot.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight') { show(mi + 1); e.preventDefault(); }
      if (e.key === 'ArrowLeft') { show(mi - 1); e.preventDefault(); }
      if (e.key === 'Home') show(0);
      if (e.key === 'End') show(M - 1);
    });
  }
})();
