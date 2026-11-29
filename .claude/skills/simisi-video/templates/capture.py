"""Screenshot the seeded app at 1280x720 @1.5x (1920 px wide) and record element
boxes for the build (shots/<name>.png, boxes.json).

    python capture.py              # every shot
    python capture.py report join  # only these

Box keys, in boxes.json[shot]:
  h_<heading text>   every h1/h2/h3, first 28 chars, non-alphanumerics -> _
  b_<button text>    every button / a.btn / [role=button]
  <selector><i>      for each extra CSS selector listed in SHOTS
Coordinates are page pixels at 1.5x (x, y, w, h), so they match the PNG.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import seed as S  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

OUT = os.path.join(HERE, 'shots')
os.makedirs(OUT, exist_ok=True)

# Replace any $ amount on screen (videos never show prices).
MASK = r"""(lbl) => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) { if (/\$\s?\d/.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(/\$\s?[\d,]+(\.\d+)?(\s?\/\s?(hr|hour|mo|month))?/g, lbl); } }"""
BOX_JS = r'''(sel) => {
  const out = {}; const sx = window.scrollX, sy = window.scrollY;
  const add = (key, el) => { if (!el) return; const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return;
    if (out[key]) return;
    out[key] = [Math.round((r.left + sx) * 1.5), Math.round((r.top + sy) * 1.5), Math.round(r.width * 1.5), Math.round(r.height * 1.5)]; };
  document.querySelectorAll('h1,h2,h3').forEach(e => add('h_' + e.textContent.trim().slice(0, 28).replace(/[^A-Za-z0-9]+/g, '_'), e));
  document.querySelectorAll('button,a.btn,a.button,[role=button],input[type=submit]').forEach(e => {
    const t = e.textContent.trim().slice(0, 28).replace(/[^A-Za-z0-9]+/g, '_'); if (t) add('b_' + t, e); });
  (sel || []).forEach(s => document.querySelectorAll(s).forEach((e, i) => add(s.replace(/[^A-Za-z0-9]+/g, '_') + i, e)));
  return out; }'''

# (name, user id or None, path, full_page, actions, extra selectors)
# actions: ('mask', label) | ('js', 'script') | ('click', 'selector') | ('wait', ms)
SHOTS = [
    # ('page', None, '/some-page', True, [('mask', '•••')], ['.card']),
    # ('dash', S.DEMO.id, '/dashboard', False, [], []),
]


def run(only=None):
    boxes = {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, uid, path, full, actions, sels in SHOTS:
            if only and name not in only:
                continue
            S.login(uid)
            page = b.new_page(viewport={'width': 1280, 'height': 720}, device_scale_factor=1.5)
            page.route('**/*', S.serve)
            try:
                # 'load', never 'networkidle': pages with looping video never go idle
                page.goto('http://simisi.test' + path, wait_until='load', timeout=30000)
            except Exception as exc:
                print('goto', name, str(exc)[:100])
            page.wait_for_timeout(1000)
            for kind, arg in actions:
                try:
                    if kind == 'mask':
                        page.evaluate(MASK, arg)
                    elif kind == 'js':
                        page.evaluate(arg)
                    elif kind == 'click':
                        page.click(arg)
                    elif kind == 'wait':
                        page.wait_for_timeout(arg)
                except Exception as exc:
                    print('  action', name, kind, str(exc)[:100])
            page.wait_for_timeout(300)
            boxes[name] = page.evaluate(BOX_JS, sels)
            page.screenshot(path=os.path.join(OUT, name + '.png'), full_page=full)
            print('shot', name, page.url.replace('http://simisi.test', '')[:60])
            page.close()
        b.close()
    path = os.path.join(HERE, 'boxes.json')
    old = json.load(open(path)) if os.path.exists(path) else {}
    old.update(boxes)
    json.dump(old, open(path, 'w'), indent=1)


if __name__ == '__main__':
    run(set(sys.argv[1:]) or None)
