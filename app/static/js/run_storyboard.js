/* Run Videos, Phase 1: the silent storyboard on a cycle card (SIM-PRD-RUNVIDEO-001).
 *
 * RunStoryboard.mount(cycleId, hostEl, apiBase) fetches
 *   GET {apiBase}/cycles/<cycleId>/run-video
 * and draws one still per scene with its caption, a filmstrip, and a silent
 * play button that steps through the scenes at their scripted lengths.
 * Everything shown comes from the script the server built from the cycle's
 * records; this file adds no wording of its own beyond control labels.
 */
(function () {
  'use strict';

  var KIND_ICON = { title: '◆', member: '●', orchestrator: '◎', dispatch: '⇉', agent: '▣', more: '+',
                    gate: '✓', results: '↩', booking: '□', waiting: '⧖', end: '■' };
  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function avatar(member) {
    if (member && member.photo_url) {
      return '<img class="rsb-av" src="' + esc(encodeURI(member.photo_url)) + '" alt="">';
    }
    return '<span class="rsb-av rsb-av-init" aria-hidden="true">' + esc((member && member.initials) || '?') + '</span>';
  }

  function stage(s, data) {
    var h = '';
    if (s.kind === 'title') {
      h += '<div class="rsb-title">';
      (s.lines || []).forEach(function (l, i) { h += '<div class="rsb-tl rsb-tl-' + i + '">' + esc(l) + '</div>'; });
      h += '</div>';
    } else if (s.kind === 'end') {
      h += '<div class="rsb-end"><div class="rsb-stats">';
      (s.stats || []).forEach(function (x) {
        h += '<div class="rsb-statc"><div class="rsb-sv">' + esc(x.value) + '</div><div class="rsb-sl">' + esc(x.label) + '</div></div>';
      });
      h += '</div><div class="rsb-notes">';
      (s.notes || []).forEach(function (n) { h += '<div>' + esc(n) + '</div>'; });
      h += '</div></div>';
    } else {
      var who = s.speaker ? '<div class="rsb-who">' + (s.kind === 'member' || (s.kind === 'gate' && s.text) ? avatar(data.member) : '<span class="rsb-ico">' + esc(KIND_ICON[s.kind] || '◆') + '</span>') +
        '<span>' + esc(s.speaker) + '</span></div>' : '<div class="rsb-who"><span class="rsb-ico">' + esc(KIND_ICON[s.kind] || '◆') + '</span></div>';
      h += who;
      if (s.text) h += '<div class="rsb-line">“' + esc(s.text) + '”</div>';
      if (s.hud) h += '<div class="rsb-hud">' + esc(s.hud) + '</div>';
      if (s.note) h += '<div class="rsb-note">' + esc(s.note) + '</div>';
    }
    return h;
  }

  function Player(host, data) {
    this.host = host; this.data = data; this.i = 0; this.timer = null;
    this.render();
  }
  Player.prototype.render = function () {
    var d = this.data, self = this;
    var strip = d.scenes.map(function (s, i) {
      return '<button type="button" class="rsb-thumb" data-i="' + i + '" aria-label="Scene ' + (i + 1) + '">' +
        '<span>' + esc(KIND_ICON[s.kind] || '◆') + '</span></button>';
    }).join('');
    this.host.innerHTML =
      '<div class="rsb-head"><span class="rsb-lbl">Cycle replay</span>' +
      '<span class="rsb-meta">Storyboard · about ' + Math.round(d.duration_s || 0) + ' s · silent</span></div>' +
      '<div class="rsb-stage" aria-live="polite"><div class="rsb-frame"></div><div class="rsb-cap"></div></div>' +
      '<div class="rsb-ctrl">' +
        '<button type="button" class="rsb-b" data-a="prev" aria-label="Previous scene">‹</button>' +
        '<button type="button" class="rsb-b rsb-play" data-a="play">Play</button>' +
        '<button type="button" class="rsb-b" data-a="next" aria-label="Next scene">›</button>' +
        '<span class="rsb-count"></span>' +
      '</div>' +
      '<div class="rsb-strip">' + strip + '</div>';
    this.host.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b || !self.host.contains(b)) return;
      e.stopPropagation();
      if (b.dataset.i != null) { self.stop(); self.go(+b.dataset.i); }
      else if (b.dataset.a === 'prev') { self.stop(); self.go(self.i - 1); }
      else if (b.dataset.a === 'next') { self.stop(); self.go(self.i + 1); }
      else if (b.dataset.a === 'play') { self.timer ? self.stop() : self.play(); }
    });
    this.go(0);
  };
  Player.prototype.go = function (i) {
    var n = this.data.scenes.length;
    this.i = Math.max(0, Math.min(n - 1, i));
    var s = this.data.scenes[this.i];
    var frame = this.host.querySelector('.rsb-frame');
    frame.className = 'rsb-frame rsb-k-' + s.kind + (reduced ? '' : ' rsb-in');
    frame.innerHTML = stage(s, this.data);
    var cap = s.kind === 'title' || s.kind === 'end' ? '' : (s.caption || s.hud || '');
    this.host.querySelector('.rsb-cap').textContent = cap;
    this.host.querySelector('.rsb-cap').style.display = cap && cap !== s.hud && cap !== s.text ? '' : 'none';
    this.host.querySelector('.rsb-count').textContent = (this.i + 1) + ' / ' + n;
    this.host.querySelectorAll('.rsb-thumb').forEach(function (t, k) {
      t.classList.toggle('on', k === this.i);
      if (k === this.i) t.setAttribute('aria-current', 'true'); else t.removeAttribute('aria-current');
    }, this);
  };
  Player.prototype.play = function () {
    var self = this;
    if (this.i >= this.data.scenes.length - 1) this.go(0);
    this.host.querySelector('.rsb-play').textContent = 'Pause';
    var step = function () {
      var s = self.data.scenes[self.i];
      self.timer = setTimeout(function () {
        if (self.i >= self.data.scenes.length - 1) { self.stop(); return; }
        self.go(self.i + 1); step();
      }, Math.max(1, +s.dur || 3) * 1000);
    };
    step();
  };
  Player.prototype.stop = function () {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    var b = this.host.querySelector('.rsb-play');
    if (b) b.textContent = 'Play';
  };

  function mount(cycleId, host, apiBase) {
    if (!host || host.dataset.rsbMounted) return;
    host.dataset.rsbMounted = '1';
    fetch(apiBase + '/cycles/' + encodeURIComponent(cycleId) + '/run-video', { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        if (d.state === 'quiet') {
          host.innerHTML = '<div class="rsb-quiet">' + esc(d.message) + '</div>';
        } else if (d.state === 'settling') {
          host.innerHTML = '<div class="rsb-quiet">The replay for this cycle appears once its agents finish.</div>';
        } else if (d.state === 'before_launch') {
          host.innerHTML = '<div class="rsb-quiet">Cycle replays start with cycles that finish after replays were turned on. Your next cycle will have one.</div>';
        } else if (d.state === 'unavailable') {
          host.innerHTML = '<div class="rsb-quiet">A replay could not be made for this cycle.</div>';
        } else if (d.scenes && d.scenes.length) {
          host.classList.add('rsb');
          new Player(host, d);
        }
      })
      .catch(function () { /* the storyboard is optional; the cycle card works without it */ });
  }

  window.RunStoryboard = { mount: mount };
})();
