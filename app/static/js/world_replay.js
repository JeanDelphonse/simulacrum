/*
 * Run Videos: World replay (SIM-PRD-RUNVIDEO-001 Phase 4).
 *
 * Plays a cycle's storyboard on the live Wealth Engine World: each scene's
 * caption in a bar above the canvas, and the agents it talks about lit while
 * the others dim. Silent; no video, no voices, nothing saved.
 *
 * Data: the owner-only storyboard API (the same script the cycle card and the
 * video use). Opened from the cycle card ("Replay on World") or with
 * ?tab=agents&view=map&replay=<cycle_id> (the old ?tab=network&replay= redirects there).
 */
(function () {
  'use strict';

  var W = function () { return window.WealthWorldReplay; };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function Replay(cycleId, data) {
    this.cycleId = cycleId;
    this.scenes = data.scenes || [];
    this.n = data.cycle_number;
    this.i = 0;
    this.timer = null;
    var dispatch = this.scenes.filter(function (s) { return s.kind === 'dispatch'; })[0];
    // the storyboard's dispatch scene lists the agents in its own agents field
    this.dispatched = (dispatch && dispatch.agents) || this.scenes
      .filter(function (s) { return s.kind === 'agent' && s.agent; }).map(function (s) { return s.agent; });
    this.mount();
  }

  Replay.prototype.mount = function () {
    var root = document.getElementById('wewRoot');
    var old = document.getElementById('wrpBar');
    if (old) old.remove();
    var bar = document.createElement('div');
    bar.id = 'wrpBar';
    bar.className = 'wrp';
    bar.setAttribute('role', 'region');
    bar.setAttribute('aria-label', 'Cycle ' + this.n + ' replay');
    bar.innerHTML =
      '<div class="wrp-top"><b>Cycle ' + esc(this.n) + ' replay</b>' +
      '<span class="wrp-count" aria-hidden="true"></span>' +
      '<span class="wrp-sp"></span>' +
      '<button type="button" class="wew-btn ghost" data-w="prev" aria-label="Previous scene">◀</button>' +
      '<button type="button" class="wew-btn gold" data-w="play">Play</button>' +
      '<button type="button" class="wew-btn ghost" data-w="next" aria-label="Next scene">▶</button>' +
      '<button type="button" class="wew-btn ghost" data-w="close">Close replay</button></div>' +
      '<div class="wrp-cap" aria-live="polite"><span class="wrp-who"></span><span class="wrp-txt"></span></div>' +
      '<div class="wrp-extra"></div>';
    var anchor = root && root.querySelector('.wew-bar');
    if (anchor && anchor.nextSibling) root.insertBefore(bar, anchor.nextSibling);
    else if (root) root.insertBefore(bar, root.firstChild);
    this.bar = bar;
    var self = this;
    bar.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-w]');
      if (!b) return;
      var w = b.dataset.w;
      if (w === 'prev') { self.stop(); self.go(self.i - 1); }
      else if (w === 'next') { self.stop(); self.go(self.i + 1); }
      else if (w === 'play') { self.timer ? self.stop() : self.play(); }
      else if (w === 'close') self.close();
    });
    W().stopAuto();
    W().show(this.dispatched.concat(this.scenes.filter(function (s) { return s.agent; })
      .map(function (s) { return s.agent; })));
    if (root && root.scrollIntoView) root.scrollIntoView({ block: 'start' });
    this.go(0);
    if (!W().reduced()) this.play();
  };

  Replay.prototype.go = function (i) {
    var n = this.scenes.length;
    if (!n) return;
    this.i = Math.max(0, Math.min(n - 1, i));
    var s = this.scenes[this.i], api = W();
    var who = s.text ? (s.speaker || '') : '';
    var txt = s.text || s.hud || s.caption || (s.lines || []).join(' · ');
    this.bar.querySelector('.wrp-who').textContent = who ? who + ': ' : '';
    this.bar.querySelector('.wrp-txt').textContent = txt || '';
    this.bar.querySelector('.wrp-count').textContent = (this.i + 1) + ' / ' + n;
    var extra = '';
    if (s.kind === 'end') {
      extra = '<ul class="wrp-stats">' + (s.stats || []).map(function (x) {
        return '<li><b>' + esc(x.value) + '</b> ' + esc(x.label) + '</li>';
      }).join('') + '</ul><div class="wrp-notes">' + (s.notes || []).map(esc).join(' ') + '</div>';
    } else if (s.note) {
      extra = '<div class="wrp-notes">' + esc(s.note) + '</div>';
    }
    this.bar.querySelector('.wrp-extra').innerHTML = extra;

    // What the World shows for this scene
    if (s.kind === 'title' || s.kind === 'end') {
      api.focus(null, false);
    } else if (s.kind === 'orchestrator' && !s.agent) {
      api.focus([], true);
    } else if (s.kind === 'dispatch') {
      var lit = api.show(this.dispatched);
      api.focus(lit, true);
      lit.forEach(function (at, k) { setTimeout(function () { api.pulse(at); }, k * 140); });
    } else if (s.agent) {
      var one = api.show([s.agent]);
      api.focus(one, s.kind === 'orchestrator');
      one.forEach(function (at) { api.pulse(at); });
    } else {
      api.focus(api.show(this.dispatched), false);
    }
  };

  Replay.prototype.play = function () {
    var self = this;
    if (this.i >= this.scenes.length - 1) this.go(0);
    this.bar.querySelector('[data-w="play"]').textContent = 'Pause';
    var step = function () {
      var s = self.scenes[self.i];
      self.timer = setTimeout(function () {
        if (self.i >= self.scenes.length - 1) { self.stop(); return; }
        self.go(self.i + 1);
        step();
      }, Math.max(1, +s.dur || 3) * 1000);
    };
    step();
  };

  Replay.prototype.stop = function () {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    var b = this.bar && this.bar.querySelector('[data-w="play"]');
    if (b) b.textContent = 'Play';
  };

  Replay.prototype.close = function () {
    this.stop();
    W().focus(null, false);
    if (this.bar) this.bar.remove();
    var url = new URL(window.location);
    url.searchParams.delete('replay');
    history.replaceState(null, '', url);
    current = null;
  };

  var current = null;

  // onEmpty (optional): called with the response when there is nothing to play
  // (before_launch, settling, quiet, ...), so the page can say why.
  function start(cycleId, apiBase, onEmpty) {
    if (current) current.close();
    var tries = 0;
    (function wait() {
      // The World loads on first sight of the network tab; wait for it.
      if (!(W() && W().ready() && document.getElementById('wewRoot'))) {
        if (++tries < 60) setTimeout(wait, 250);
        return;
      }
      fetch(apiBase + '/cycles/' + encodeURIComponent(cycleId) + '/run-video', { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d || !d.scenes || !d.scenes.length) { if (onEmpty) onEmpty(d || {}); return; }
          current = new Replay(cycleId, d);
        })
        .catch(function () { if (onEmpty) onEmpty({}); });
    })();
  }

  window.WorldReplay = { start: start };
})();
