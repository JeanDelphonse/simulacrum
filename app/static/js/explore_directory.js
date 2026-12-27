/* /explore Directory view: no-reload member selection and search.
 *
 * The page works fully without this script (members are links, the search is a
 * GET form). This only fetches parts of the same page (?fragment=panel|results,
 * rendered from the same templates) and swaps them in. Any failed request falls
 * back to loading the full page. */
(function () {
  'use strict';
  var dir = document.querySelector('.ex-dir');
  var form = document.getElementById('exFilters');
  if (!dir || !form || !window.fetch || !window.history || !history.pushState) return;
  var qIn = document.getElementById('exQ'), cat = document.getElementById('exCat');
  var live = document.getElementById('exLive');
  var ITEMS = '.ex-row, .ex-pick';
  var seq = 0, timer = null;
  var narrow = window.matchMedia('(max-width: 860px)');
  var still = window.matchMedia('(prefers-reduced-motion: reduce)');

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

  // ── Selecting a member: only the panel changes; history gets a new entry ──
  function select(a) {
    var href = a.getAttribute('href'), slug = a.getAttribute('data-slug');
    mark(slug);
    get(href, 'panel').then(function (html) {
      if (html === null) return;
      var wrap = document.getElementById('exPanelWrap');
      if (!wrap) { location.href = href; return; }
      wrap.innerHTML = html;
      history.pushState({ex: 1}, '', href);
      a.focus();
      if (narrow.matches) {
        wrap.scrollIntoView({behavior: still.matches ? 'auto' : 'smooth', block: 'start'});
      }
    }).catch(function () { location.href = href; });
  }
  dir.addEventListener('click', function (e) {
    var a = e.target.closest(ITEMS);
    if (a && !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button > 0)) {
      e.preventDefault();
      select(a);
      return;
    }
    var clear = e.target.closest('[data-clear]');
    if (clear && !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button > 0)) {
      e.preventDefault();
      qIn.value = '';
      cat.value = 'all';
      search(true);
      qIn.focus();
    }
  });

  // ── Searching: results replace the current history entry ──
  function searchUrl() {
    var u = new URL(form.getAttribute('action'), location.href);
    u.searchParams.set('view', 'directory');
    if (cat.value && cat.value !== 'all') u.searchParams.set('category', cat.value);
    var q = qIn.value.replace(/\s+/g, ' ').trim().slice(0, 100);
    if (q) u.searchParams.set('q', q);
    var cur = new URL(location.href).searchParams.get('member');
    if (cur) u.searchParams.set('member', cur);
    return u;
  }
  function loadResults(href, push) {
    var res = document.getElementById('exResults');
    if (res) res.classList.add('ex-busy');
    return get(href, 'results').then(function (html) {
      if (html === null) return;
      var fresh = swap('exResults', html);
      if (!fresh) { location.href = href; return; }
      var u = new URL(href, location.href), panel = document.getElementById('exPanel');
      if (panel) u.searchParams.set('member', panel.getAttribute('data-slug'));
      else u.searchParams.delete('member');
      history[push ? 'pushState' : 'replaceState']({ex: 1}, '', u.pathname + u.search);
      live.textContent = fresh.getAttribute('data-announce') || '';
    }).catch(function () { location.href = href; });
  }
  function search(now) {
    clearTimeout(timer);
    if (now) loadResults(searchUrl().toString(), false);
    else timer = setTimeout(function () { loadResults(searchUrl().toString(), false); }, 250);
  }
  qIn.addEventListener('input', function () { search(false); });
  cat.addEventListener('change', function () { search(true); });
  form.addEventListener('submit', function (e) { e.preventDefault(); search(true); });

  // ── Back and forward: restore member, search and category (or the Cards view) ──
  window.addEventListener('popstate', function () {
    var p = new URL(location.href).searchParams;
    var view = p.get('view');
    if (view && view !== 'directory') { location.reload(); return; }
    qIn.value = p.get('q') || '';
    cat.value = p.get('category') || 'all';
    if (cat.selectedIndex < 0) cat.value = 'all';
    clearTimeout(timer);
    var id = ++seq;
    fetch(fragUrl(location.href, 'results'), {credentials: 'same-origin'})
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { if (id === seq && !swap('exResults', html)) location.reload(); })
      .catch(function () { location.reload(); });
  });
  history.replaceState({ex: 1}, '', location.href);

  // The selected list row starts in view without moving the page.
  var list = dir.querySelector('.ex-list'), cur = list && list.querySelector('.ex-row[aria-current="true"]');
  if (cur && cur.offsetTop > list.clientHeight) list.scrollTop = cur.offsetTop - 40;
})();
