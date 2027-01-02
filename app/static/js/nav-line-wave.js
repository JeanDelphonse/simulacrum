/* SimiSI nav line wave
 * Finds the line under the site menu, rolls a teal and gold wave across it,
 * then hands back to the page's own line. Pages without a menu line are left alone.
 *
 * Save as: static/js/nav-line-wave.js
 * Load with: <script src="{{ url_for('static', filename='js/nav-line-wave.js') }}" defer></script>
 *
 * If a page picks the wrong line, add data-nav-line to the element that has the bottom border.
 */
(function () {
  "use strict";

  var ONCE_PER_VISIT = true;                      // false = play on every page load
  var ROLL = 1500, CALM = 1700, FADE = 600;       // milliseconds
  var HEIGHT = 8;                                 // wave height in pixels
  // Each strand: color, wavelength (px), speed, starting offset, relative height, thickness
  var STRANDS = [
    ["#2E7D8C", 260, 4.2, 0,   1,   2],
    ["#C9952A", 210, 5.0, 2.1, .8,  2],
    ["#f3c765", 320, 3.4, 4.0, .55, 1]
  ];
  var KEY = "navLineSeen", BOX = 41, MID = 20;

  function clamp(v) { return Math.min(Math.max(v, 0), 1); }
  function ease(t) { return t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; }

  // The menu line: a visible, near full-width bottom border on or inside the header
  function findMenu() {
    var marked = document.querySelector("[data-nav-line]");
    if (marked) return marked;
    var best = null, lowest = -1, page = document.documentElement.clientWidth;
    document.querySelectorAll("header, header *, nav, nav *").forEach(function (el) {
      var css = getComputedStyle(el), box = el.getBoundingClientRect();
      var bottom = box.bottom + window.pageYOffset;
      if (parseFloat(css.borderBottomWidth) > 0 && css.borderBottomStyle !== "none" &&
          css.visibility !== "hidden" && box.height > 0 &&
          box.width >= page * .9 && bottom < 260 && bottom > lowest) {
        best = el; lowest = bottom;
      }
    });
    return best;
  }

  function layer(el) {                            // sit just above the menu
    for (var z = 0; el && el !== document.body; el = el.parentElement) {
      z = Math.max(z, parseInt(getComputedStyle(el).zIndex, 10) || 0);
    }
    return z + 1;
  }

  function play(menu) {
    var css = getComputedStyle(menu);
    var color = css.borderBottomColor, thick = parseFloat(css.borderBottomWidth);
    var canvas = document.createElement("canvas"), g = canvas.getContext("2d");
    var box = menu.getBoundingClientRect(), W = box.width;
    var dpr = window.devicePixelRatio || 1, start = null, done = false;
    if (!g || !W) return;

    canvas.width = Math.round(W * dpr); canvas.height = BOX * dpr;
    canvas.setAttribute("aria-hidden", "true");
    canvas.style.cssText = "position:fixed;pointer-events:none;margin:0;max-width:none;width:" +
      W + "px;height:" + BOX + "px;z-index:" + layer(menu);

    var oldColor = menu.style.getPropertyValue("border-bottom-color");
    var oldPriority = menu.style.getPropertyPriority("border-bottom-color");
    var oldTransition = menu.style.transition;
    menu.style.transition = "none";
    menu.style.setProperty("border-bottom-color", "transparent", "important");
    document.body.appendChild(canvas);

    function finish() {
      if (done) return;
      done = true;
      canvas.remove();
      menu.style.removeProperty("border-bottom-color");
      if (oldColor) menu.style.setProperty("border-bottom-color", oldColor, oldPriority);
      menu.style.transition = oldTransition;
      window.removeEventListener("resize", resized);
    }
    function resized() {                          // ignore mobile address-bar resizes
      if (Math.abs(menu.getBoundingClientRect().width - W) > 1) finish();
    }
    window.addEventListener("resize", resized);

    function frame(now) {
      if (done) return;
      if (start === null) start = now;
      var t = now - start;
      var front = ease(clamp(t / ROLL)) * (W + 160);
      var calm = 1 - ease(clamp((t - ROLL) / CALM));
      var fade = clamp((t - ROLL - CALM + 250) / FADE);
      if (fade === 1) { finish(); return; }

      var at = menu.getBoundingClientRect();      // follow the menu if the page scrolls
      canvas.style.left = at.left + "px";
      canvas.style.top = (at.bottom - thick - MID) + "px";

      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, W, BOX);
      g.globalAlpha = fade;
      g.fillStyle = color;
      g.fillRect(0, MID, W, thick);

      g.globalAlpha = 1 - fade;
      g.lineJoin = "round";
      STRANDS.forEach(function (s) {
        g.strokeStyle = s[0]; g.lineWidth = s[5];
        g.beginPath();
        for (var x = 0; x <= Math.min(front, W + 3); x += 3) {
          var lead = ease(clamp((front - x) / 160));
          var y = Math.sin(x / s[1] * 2 * Math.PI - t / 1000 * s[2] + s[3]);
          g.lineTo(x, MID + thick / 2 + y * HEIGHT * s[4] * calm * lead);
        }
        g.stroke();
      });
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  function init() {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (ONCE_PER_VISIT) {
      try { if (sessionStorage.getItem(KEY) === "1") return; } catch (e) {}
    }
    var menu = findMenu();
    if (!menu) return;
    try { sessionStorage.setItem(KEY, "1"); } catch (e) {}
    play(menu);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
