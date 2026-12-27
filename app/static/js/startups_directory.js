/* /startups Directory view: no-reload startup selection and search.
 *
 * Same pattern as /explore (explore_directory.js). The page works fully without
 * this script (startups are links, the search is a GET form). This only fetches
 * parts of the same page (?fragment=panel|results, rendered from the same
 * templates) and swaps them in. Any failed request loads the full page. */
(function () {
  'use strict';
  var dir = document.querySelector('.sd-dir');
  var form = document.getElementById('sdFilters');
  if (!dir || !form || !window.fetch || !window.history || !history.pushState) return;
  var qIn = document.getElementById('sdQ');
  var selects = ['sdStage', 'sdOrigin', 'sdMarket'].map(function (id) { return document.getElementById(id); })
    .filter(Boolean);
  var live = document.getElementById('sdLive');
  var ITEMS = '.ex-row, .ex-pick';
  var seq = 0, timer = null;
  var narrow = window.matchMedia('(max-width: 860px)');
  var still = window.matchMedia('(prefers-reduced-motion: reduce)');

  function plain(e) { return !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button > 0); }
  function fragUrl(href, frag) {
    var u = new URL(href, location.href);
    u.searchParams.set('fragment', frag);
    return u.toString();
  }
  function get(href, frag) {
    var id = ++seq;
    return fetch(fragUrl(href, frag), {credentials: 'same-origin', headers: {'Accept': 'text/html'}})
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { return id === seq ? html : null; });   // a newer request wins
  }
  function mark(slug) {
    dir.querySelectorAll(ITEMS).forEach(function (a) {
      if (a.getAttribute('data-slug') === slug) a.setAttribute('aria-current', 'true');
      else a.removeAttribute('aria-current');
    });
  }
  function swap(sel, html) {
    var old = document.getElementById(sel);
    if (!old) return null;
    var box = document.createElement('div');
    box.innerHTML = html;
    var fresh = box.querySelector('#' + sel) || box.firstElementChild;
    if (!fresh) return null;
    old.parentNode.replaceChild(fresh, old);
    return fresh;
  }

  // ── Selecting a startup: only the panel changes; history gets a new entry ──
  function select(a) {
    var href = a.getAttribute('href'), slug = a.getAttribute('data-slug');
    mark(slug);
    get(href, 'panel').then(function (html) {
      if (html === null) return;
      var wrap = document.getElementById('sdPanelWrap');
      if (!wrap) { location.href = href; return; }
      wrap.innerHTML = html;
      history.pushState({sd: 1}, '', href);
      a.focus();
      if (narrow.matches) {
        wrap.scrollIntoView({behavior: still.matches ? 'auto' : 'smooth', block: 'start'});
      }
    }).catch(function () { location.href = href; });
  }
  dir.addEventListener('click', function (e) {
    var a = e.target.closest(ITEMS);
    if (a && plain(e)) {
      e.preventDefault();
      select(a);
      return;
    }
    var clear = e.target.closest('[data-clear]');
    if (clear && plain(e)) {               // resets the search and the stage
      e.preventDefault();
      qIn.value = '';
      var st = document.getElementById('sdStage');
      if (st) st.value = '';
      search(true);
      qIn.focus();
    }
  });

  // ── Searching: results replace the current history entry ──
  function searchUrl() {
    var u = new URL(form.getAttribute('action'), location.href);
    u.searchParams.set('view', 'directory');
    selects.forEach(function (s) { if (s.value) u.searchParams.set(s.name, s.value); });
    var q = qIn.value.replace(/\s+/g, ' ').trim().slice(0, 100);
    if (q) u.searchParams.set('q', q);
    var cur = new URL(location.href).searchParams.get('startup');
    if (cur) u.searchParams.set('startup', cur);
    return u;
  }
  function loadResults(href, push) {
    var res = document.getElementById('sdResults');
    if (res) res.classList.add('ex-busy');
    return get(href, 'results').then(function (html) {
      if (html === null) return;
      var fresh = swap('sdResults', html);
      if (!fresh) { location.href = href; return; }
      var u = new URL(href, location.href), panel = document.getElementById('sdPanel');
      if (panel) u.searchParams.set('startup', panel.getAttribute('data-slug'));
      else u.searchParams.delete('startup');
      history[push ? 'pushState' : 'replaceState']({sd: 1}, '', u.pathname + u.search);
      live.textContent = fresh.getAttribute('data-announce') || '';
    }).catch(function () { location.href = href; });
  }
  function search(now) {
    clearTimeout(timer);
    if (now) loadResults(searchUrl().toString(), false);
    else timer = setTimeout(function () { loadResults(searchUrl().toString(), false); }, 250);
  }
  qIn.addEventListener('input', function () { search(false); });
  selects.forEach(function (s) { s.addEventListener('change', function () { search(true); }); });
  form.addEventListener('submit', function (e) { e.preventDefault(); search(true); });

  // ── Back and forward: restore the startup, search and filters (or the Cards view) ──
  window.addEventListener('popstate', function () {
    var p = new URL(location.href).searchParams;
    var view = p.get('view');
    if (view && view !== 'directory') { location.reload(); return; }
    qIn.value = p.get('q') || '';
    selects.forEach(function (s) {
      s.value = p.get(s.name) || '';
      if (s.selectedIndex < 0) s.value = '';
    });
    clearTimeout(timer);
    var id = ++seq;
    fetch(fragUrl(location.href, 'results'), {credentials: 'same-origin'})
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { if (id === seq && !swap('sdResults', html)) location.reload(); })
      .catch(function () { location.reload(); });
  });
  history.replaceState({sd: 1}, '', location.href);

  // The selected list row starts in view without moving the page.
  var list = dir.querySelector('.ex-list'), cur = list && list.querySelector('.ex-row[aria-current="true"]');
  if (cur && cur.offsetTop > list.clientHeight) list.scrollTop = cur.offsetTop - 40;
})();
