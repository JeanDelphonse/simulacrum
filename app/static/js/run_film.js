/* Run Videos film renderer (Phase 2). Used only by the render worker.
 *
 * window.renderFrame(t) draws the board at time t (seconds). It reads no
 * clock: the same t always gives the same frame, so the worker can step it.
 * window.FILM = { duration, ready }.
 */
(function () {
  'use strict';
  var D = JSON.parse(document.getElementById('filmData').textContent);
  var $ = function (id) { return document.getElementById(id); };
  var scenes = D.scenes;
  var stage = $('stage');

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function clamp(x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
  function ease(x) { x = clamp(x); return x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2; }
  function fade(lt, dur, f) { f = f || 0.35; return clamp(Math.min(lt / f, (dur - lt) / f)); }

  // Fixed words in the video's language (Admin language packs; English default).
  var U = D.ui || {};
  function ui(key, fallback, vals) {
    var t = U[key] || fallback;
    return t.replace(/\{(\w+)\}/g, function (m, k) { return vals && vals[k] != null ? vals[k] : ''; });
  }

  // ---- static board ---------------------------------------------------------
  $('hdr').textContent = D.header;
  $('foot').textContent = D.footer || '';
  $('mname').textContent = D.member.first_name || '';
  $('av').innerHTML = D.member.photo ? '<img alt="" src="' + D.member.photo + '">' : esc(D.member.initials);
  $('crowdl').textContent = D.industry
    ? ui('ui_prospects', '{industry} prospects', { industry: D.industry.charAt(0).toUpperCase() + D.industry.slice(1) })
    : ui('ui_prospects_any', 'Prospects');
  var crowdPos = [[20, 10], [70, 0], [120, 14], [170, 4], [45, 60], [95, 52], [145, 64], [195, 56]];
  $('crowd').innerHTML = crowdPos.map(function (p) { return '<i style="left:' + p[0] + 'px;top:' + p[1] + 'px"></i>'; }).join('');
  var mascot = document.getElementById('mascot').innerHTML;

  // Agents in the order of the dispatch scene; tiles in two rows of four.
  var dispatch = scenes.filter(function (s) { return s.kind === 'dispatch'; })[0] || { agents: [] };
  var agentScenes = scenes.filter(function (s) { return s.kind === 'agent'; });
  var labelOf = {}, layerOf = {};
  (dispatch.agent_meta || []).forEach(function (m) { labelOf[m.key] = m.label; layerOf[m.key] = m.layer; });
  agentScenes.forEach(function (s) { labelOf[s.agent] = s.label; layerOf[s.agent] = s.layer; });
  var shown = (dispatch.agents || []).slice(0, 8);
  var more = (dispatch.agents || []).length - shown.length;
  if (more > 0) shown = shown.slice(0, 7);
  var tiles = {}, html = '';
  // Agent grid x 280..853, clear of the approval gate at x 905 (its badge starts at 873).
  var GX = 280, GS = 145;
  var ORCH = { x: 482, y: 82, w: 170, h: 104 };
  html += '<div class="tile orch" id="t_orch" style="left:' + ORCH.x + 'px;top:' + ORCH.y + 'px">' + mascot + '<div class="tl">' + esc(ui('ui_orchestrator', 'Orchestrator')) + '</div></div>';
  shown.forEach(function (a, i) {
    var col = i % 4, row = Math.floor(i / 4);
    var x = GX + col * GS, y = 232 + row * 140;
    tiles[a] = { x: x, y: y, w: 138, h: 118 };
    html += '<div class="tile" id="t_' + i + '" style="left:' + x + 'px;top:' + y + 'px">' +
      (layerOf[a] ? '<span class="ly">L' + layerOf[a] + '</span>' : '') + mascot +
      '<div class="tl">' + esc(labelOf[a] || a.replace(/_/g, ' ')) + '</div></div>';
  });
  if (more > 0) {
    var x7 = GX + 3 * GS, y7 = 232 + 140;
    html += '<div class="tile" style="left:' + x7 + 'px;top:' + y7 + 'px"><div class="tl" style="margin-top:34px;font-size:22px;font-weight:700">+' + (more + 1) + '</div></div>';
  }
  var sug = scenes.filter(function (s) { return s.id === 'suggest'; })[0];
  if (sug) {
    html += '<div class="tile next" id="t_next" style="left:672px;top:82px;width:138px;height:104px">' +
      '<div class="tl" style="margin-top:18px;color:#e2c27a;font-weight:700">' + esc(ui('ui_next', 'Next: {label}', { label: sug.label || '' })) + '</div></div>';
  }
  $('tiles').innerHTML = html;
  var tileEls = {};
  shown.forEach(function (a, i) { tileEls[a] = $('t_' + i); });

  function center(r) { return [r.x + r.w / 2, r.y + r.h / 2]; }
  var P = {
    orch: center(ORCH), member: [145, 254], gate: [911, 330], crowd: [1105, 200],
    crm: [1105, 346], cal: [1105, 456],
  };
  function tileCenter(a) { return tiles[a] ? center(tiles[a]) : P.orch; }

  // Dispatch lines
  var svg = $('lines');
  svg.innerHTML = shown.map(function (a, i) {
    var c = tileCenter(a);
    return '<line id="ln_' + i + '" x1="' + P.orch[0] + '" y1="' + (ORCH.y + ORCH.h) + '" x2="' + c[0] + '" y2="' + (tiles[a].y) +
      '" stroke="#C9952A" stroke-width="2" stroke-opacity=".55" stroke-dasharray="400" stroke-dashoffset="400"/>';
  }).join('');

  // ---- particles: precomputed from the scenes ---------------------------------
  var parts = [];
  function flight(cls, from, to, t0, t1, n, label) {
    for (var k = 0; k < n; k++) parts.push({ cls: cls, from: from, to: to, t0: t0 + k * 0.18, t1: t1 + k * 0.18, label: label });
  }
  var crmSteps = [], calAt = null, calWhen = '';
  scenes.forEach(function (s) {
    var a = s.start, b = s.start + s.dur;
    if (s.kind === 'agent') {
      var from = tileCenter(s.agent);
      if (s.line_kind === 'contacts') {
        var n = parseInt((s.text || '').match(/\d+/) || [0], 10);
        flight('p', P.crowd, P.crm, a + 0.4, a + 1.6, Math.min(n, 6));
        crmSteps.push({ t0: a + 0.4, t1: a + 2.6, n: n });
      } else if (s.line_kind === 'emails') {
        flight('p mail', from, P.gate, a + 0.3, a + 1.1, 3);
        flight('p mail', P.gate, P.crowd, a + 1.1, a + 2.0, 3);
      } else if (s.line_kind === 'review' || s.line_kind === 'escalated') {
        flight('p tok', from, P.member, a + 0.5, a + 1.9, 1, ui('tok_review', 'Review'));
      }
    } else if (s.kind === 'results') {
      flight('p sig', P.crowd, P.gate, a + 0.2, a + 1.2, 3);
    } else if (s.kind === 'booking' || (s.id === 'back' && /book/i.test(s.text || ''))) {
      flight('p tok', P.crowd, P.cal, a + 0.3, a + 1.6, 1, ui('tok_call', 'Call'));
      calAt = a + 1.6;
      var m = (s.text || '').match(/for ([A-Z][a-z]{2} \d{1,2})/);
      calWhen = m ? m[1] : '';
    } else if (s.kind === 'waiting') {
      flight('p tok', P.orch, P.member, a + 0.3, a + 1.6, 1, ui('tok_waiting', 'Waiting'));
    } else if (s.kind === 'suggest' || s.id === 'suggest') {
      flight('p tok', P.orch, [814, 134], a + 0.4, a + 1.5, 1, ui('tok_next', 'Next'));
    }
  });
  $('parts').innerHTML = parts.map(function (p, i) {
    return '<div class="' + p.cls + '" id="p_' + i + '">' + (p.label ? esc(p.label) : '') + '</div>';
  }).join('');
  var partEls = parts.map(function (p, i) { return $('p_' + i); });

  // ---- overlays ---------------------------------------------------------------
  var titleS = scenes[0], endS = scenes[scenes.length - 1];
  var tl = titleS.lines || [];
  $('title').innerHTML = '<div class="t0">' + esc(tl[0]) + '</div><div class="t1">' + esc(tl[1]) + '</div><div class="t2">' + esc(tl[2]) + '</div>';
  $('end').innerHTML = '<div class="stats">' + (endS.stats || []).map(function (x) {
    return '<div class="st"><b>' + esc(x.value) + '</b><span>' + esc(x.label) + '</span></div>';
  }).join('') + '</div><div class="notes">' + (endS.notes || []).map(esc).join('<br>') + '</div>';

  function sceneAt(t) {
    for (var i = scenes.length - 1; i >= 0; i--) if (t >= scenes[i].start) return scenes[i];
    return scenes[0];
  }

  // ---- the frame ----------------------------------------------------------------
  window.renderFrame = function (t) {
    var s = sceneAt(t), lt = t - s.start;
    $('title').style.opacity = s === titleS ? clamp((s.dur - lt) / 0.5) : 0;
    $('end').style.opacity = s === endS ? clamp(lt / 0.6) : 0;

    // speaker highlight
    var orchOn = s.speaker === 'orchestrator' || s.kind === 'dispatch';
    $('t_orch').style.boxShadow = orchOn ? '0 0 ' + (16 + 8 * Math.sin(t * 5)) + 'px rgba(226,194,122,.55)' : 'none';
    shown.forEach(function (a) {
      var on = s.kind === 'agent' && s.agent === a;
      var lit = t >= dispatch.start + 0.3 + shown.indexOf(a) * 0.25;
      var el = tileEls[a];
      el.style.opacity = lit ? 1 : 0.35;
      el.style.borderColor = on ? '#e2c27a' : 'rgba(255,255,255,.12)';
      el.style.transform = on ? 'scale(' + (1.04 + 0.02 * Math.sin(t * 6)) + ')' : 'none';
      el.style.boxShadow = on ? '0 0 22px rgba(226,194,122,.45)' : 'none';
    });
    shown.forEach(function (a, i) {
      var ln = document.getElementById('ln_' + i);
      var p = clamp((t - dispatch.start - i * 0.25) / 0.6);
      ln.setAttribute('stroke-dashoffset', String(400 * (1 - ease(p))));
    });
    var memberOn = s.speaker === 'member';
    $('ring').style.opacity = memberOn ? 0.6 + 0.4 * Math.sin(t * 5) : 0;

    // gate
    var gateOn = s.kind === 'gate';
    $('gate').style.background = gateOn ? '#0F7B72' : 'rgba(255,255,255,.08)';
    $('gatec').style.opacity = gateOn ? clamp(lt / 0.4) : 0;
    if (gateOn) {
      var m = (s.hud || s.text || '').match(/\d+/);
      $('gatec').textContent = m ? m[0] : '✓';
    }

    // next agent tile
    var nx = document.getElementById('t_next');
    if (nx) nx.style.opacity = sug && t >= sug.start + 1.4 ? 1 : 0;

    // particles
    parts.forEach(function (p, i) {
      var el = partEls[i];
      var q = (t - p.t0) / (p.t1 - p.t0);
      if (q < 0 || q > 1.15) { el.style.opacity = 0; return; }
      var e = ease(q);
      var x = p.from[0] + (p.to[0] - p.from[0]) * e, y = p.from[1] + (p.to[1] - p.from[1]) * e - Math.sin(Math.PI * clamp(q)) * 40;
      el.style.opacity = q > 1 ? clamp((1.15 - q) / 0.15) : 1;
      el.style.transform = 'translate(' + (x - 8) + 'px,' + (y - 8) + 'px)';
    });

    // CRM and calendar counters
    var crm = 0;
    crmSteps.forEach(function (c) { crm += Math.round(c.n * ease((t - c.t0) / (c.t1 - c.t0))); });
    $('crmv').textContent = String(crm);
    $('calv').textContent = calAt !== null && t >= calAt ? '1' : '–';
    $('cals').textContent = calAt !== null && t >= calAt ? (ui('ui_call_booked', 'call booked') + (calWhen ? ' · ' + calWhen : '')) : ui('ui_no_calls', 'no calls yet');

    // HUD, note, captions
    var hud = s.kind !== 'title' && s.kind !== 'end' ? (s.hud || '') : '';
    $('hud').textContent = hud;
    $('hud').style.opacity = hud ? fade(lt, s.dur) : 0;
    $('note').textContent = s.note || '';
    $('note').style.opacity = s.note ? fade(lt, s.dur) : 0;
    var cap = s.text || (s.kind === 'gate' ? s.caption : '');
    $('who').textContent = s.text ? (s.speaker_label || '') : '';
    $('txt').textContent = cap || '';
    $('cap').style.opacity = cap && s.kind !== 'end' && s.kind !== 'title' ? 1 : 0;
  };

  // speaker labels for the caption bar
  scenes.forEach(function (s) {
    if (s.speaker === 'orchestrator') s.speaker_label = ui('ui_orchestrator', 'Orchestrator');
    else if (s.speaker === 'member') s.speaker_label = ui('ui_ai_voice', '{first_name} · AI voice', { first_name: D.member.first_name || ui('ui_you', 'You') });
    else if (s.speaker && s.speaker.indexOf('agent:') === 0) s.speaker_label = s.label || '';
  });

  window.FILM = { duration: D.duration, ready: true };
  window.renderFrame(0);
})();
