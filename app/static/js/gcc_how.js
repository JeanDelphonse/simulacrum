/* GCC Agents → How Simi runs: the "Show the full system graph" disclosure. The existing
   agent_network.js and swimlane.js (and D3) load only when the member opens it; the graph
   keeps its tier filters, zoom, reset and Diff, restyled light by gcc.css. */
(function () {
  'use strict';
  var U = window.GCCUtil;
  var H = window.GCC_HOW || {};
  var btn = document.getElementById('graphToggle');
  var mount = document.getElementById('graphMount');
  if (!btn || !mount) return;
  var started = false;

  function loadScript(src) {
    return new Promise(function (res, rej) {
      var s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = rej;
      document.head.appendChild(s);
    });
  }
  function start() {
    if (started) return;
    started = true;
    var chain = window.d3 ? Promise.resolve() : loadScript(H.d3);
    (H.scripts || []).forEach(function (src) { chain = chain.then(function () { return loadScript(src); }); });
    chain.then(function () {
      var modal = document.getElementById('anv-modal');
      if (modal) modal.classList.add('open');
      window.initAgentNetwork(window.GCC.simId, U.API + '/layer6', {});
    }).catch(function () {
      started = false;
      mount.insertAdjacentHTML('afterbegin', '<p class="gcc-err">The graph could not load. Please try again.</p>');
    });
  }
  btn.addEventListener('click', function () {
    var open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.querySelector('span').textContent = (open ? 'Hide' : 'Show') + btn.querySelector('span').textContent.replace(/^(Show|Hide)/, '');
    mount.hidden = !open;
    if (open) start();
  });
})();
