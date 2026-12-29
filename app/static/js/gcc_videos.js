/* GCC Videos: the video overview flow, unchanged in substance (VOICE-001): write a script
   (POST generate-script, on click only), the member reads and edits it, then records
   (POST create-video). History: play, download, share, embed on bio, delete. */
(function () {
  'use strict';
  var U = window.GCCUtil;
  var VOICE = U.ROOT + '/api/voice';
  var current = null;
  function $(id) { return document.getElementById(id); }
  function err(t) { var e = $('videoErr'); if (e) e.textContent = t || ''; }

  function sections() {
    return Array.prototype.map.call(document.querySelectorAll('[name="section"]:checked'), function (el) { return el.value; });
  }
  function format() { var r = document.querySelector('[name="videoFormat"]:checked'); return r ? r.value : 'square'; }

  var gen = $('genScriptBtn');
  if (gen) gen.addEventListener('click', function () {
    err(''); gen.disabled = true; gen.textContent = 'Writing…';
    U.api(VOICE + '/simulations/' + window.GCC.simId + '/generate-script', { method: 'POST', body: { sections: sections(), format: format() } })
      .then(function (d) {
        $('videoScript').value = d.script || '';
        $('scriptArea').hidden = false;
        $('videoScript').focus();
        gen.textContent = 'Write it again';
      }).catch(function (e) { err('Could not write the script: ' + e.message); gen.textContent = 'Write the script'; })
      .then(function () { gen.disabled = false; });
  });

  var create = $('createVideoBtn');
  if (create) create.addEventListener('click', function () {
    var script = $('videoScript').value.trim();
    if (!script) { err('The script is empty.'); return; }
    err(''); create.disabled = true; $('videoProgress').hidden = false;
    U.api(VOICE + '/simulations/' + window.GCC.simId + '/create-video', { method: 'POST', body: { script: script, format: format() } })
      .then(function (d) {
        show(d.id, d.stream_url, d.duration_label, !!d.embedded_on_bio);
        U.toast('Your video is ready.');
        setTimeout(function () { window.location.reload(); }, 1500);
      }).catch(function (e) { err('Could not create the video: ' + e.message); })
      .then(function () { create.disabled = false; $('videoProgress').hidden = true; });
  });

  function show(id, url, dur, embedded) {
    current = id;
    var sec = $('videoPlayerSection');
    if (!sec) return;
    var v = $('latestVideoPlayer');
    v.src = url; v.load();
    $('latestVideoDur').textContent = dur || '';
    $('downloadBtn').href = url;
    $('embedToggle').checked = !!embedded;
    sec.hidden = false;
    sec.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  document.addEventListener('click', function (e) {
    var b;
    if ((b = e.target.closest('[data-play]'))) {
      var row = b.closest('[data-video]');
      if ($('videoPlayerSection')) {
        show(row.getAttribute('data-video'), row.getAttribute('data-stream'), row.getAttribute('data-dur'),
          row.getAttribute('data-embedded') === 'true');
      } else {
        window.open(row.getAttribute('data-stream'), '_blank', 'noopener');
      }
    } else if ((b = e.target.closest('[data-delete]'))) {
      var id = b.getAttribute('data-delete');
      if (!window.confirm('Delete this video? This cannot be undone.')) return;
      U.api(VOICE + '/videos/' + id, { method: 'DELETE' }).then(function () {
        var r = $('vhrow-' + id); if (r) r.remove();
        if (current === id && $('videoPlayerSection')) { $('videoPlayerSection').hidden = true; current = null; }
      }).catch(function (e2) { U.toast('Delete failed: ' + e2.message); });
    }
  });

  var embed = $('embedToggle');
  if (embed) embed.addEventListener('change', function () {
    if (!current) return;
    U.api(VOICE + '/videos/' + current + '/embed', { method: 'PATCH', body: { embed: embed.checked } })
      .catch(function (e) { embed.checked = !embed.checked; U.toast(e.message); });
  });

  var share = $('linkedinShareBtn');
  if (share) share.addEventListener('click', function () {
    if (!current) return;
    var target = 'https://www.linkedin.com/sharing/share-offsite/?url=' + encodeURIComponent(location.origin);
    U.api(VOICE + '/videos/' + current + '/share-caption').then(function (d) {
      if (navigator.clipboard && d.caption) navigator.clipboard.writeText(d.caption).catch(function () {});
      U.toast('Caption copied. Paste it into your LinkedIn post.');
    }).catch(function () { /* share without a caption */ }).then(function () {
      window.open(target, '_blank', 'noopener,width=600,height=500');
    });
  });
})();
