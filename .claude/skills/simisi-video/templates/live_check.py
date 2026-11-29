"""After deploy: check the videos on the live page in a real browser.

    python live_check.py <slug> <page path>      e.g. python live_check.py founder founder

Prints the hero video state, each media file's HTTP status and size (compare
with app/static/media), then opens the full video and reports that it plays
and where the dialog and close button sit. Screenshots go next to this file.
Assumes the embed snippet's ids (svVideo / svFullBtn / svFull / svFullModal /
svFullClose); pass --ids hero,btn,full,modal,close to override.
"""
import argparse
import os
import urllib.request

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = 'https://simisi.io'

ap = argparse.ArgumentParser()
ap.add_argument('slug')
ap.add_argument('path')
ap.add_argument('--ids', default='svVideo,svFullBtn,svFull,svFullModal,svFullClose')
a = ap.parse_args()
# Git Bash rewrites a leading-slash argument into a Windows path; accept 'founder' or '/founder'.
a.path = '/' + a.path.lstrip('/')
hero, btn, full, modal, close = a.ids.split(',')

for suffix in ('60s.mp4', 'full.mp4', '60s.jpg', 'full.jpg'):
    url = '%s/static/media/simisi_%s_%s' % (SITE, a.slug, suffix)
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=20)
        local = os.path.join(HERE, '..', '..', 'app', 'static', 'media', 'simisi_%s_%s' % (a.slug, suffix))
        same = os.path.exists(local) and os.path.getsize(local) == int(r.headers.get('Content-Length', -1))
        print(suffix, r.status, r.headers.get('Content-Length'), 'matches local' if same else 'DIFFERS FROM LOCAL')
    except Exception as exc:
        print(suffix, 'ERROR', exc)

STATE = """id => { const v = document.getElementById(id); if (!v) return null;
  return {src: v.currentSrc.split('/').pop(), ready: v.readyState, paused: v.paused,
          t: Math.round(v.currentTime * 10) / 10, dur: Math.round(v.duration * 10) / 10, err: v.error && v.error.code}; }"""
with sync_playwright() as p:
    b = p.chromium.launch(channel='chrome')        # Chrome plays H.264; bundled Chromium may not
    page = b.new_page(viewport={'width': 1440, 'height': 900})
    r = page.goto(SITE + a.path, wait_until='load', timeout=60000)
    print('page', r.status)
    page.wait_for_timeout(4000)
    print('hero', page.evaluate(STATE, hero))
    page.screenshot(path=os.path.join(HERE, 'live_%s.png' % a.slug))
    page.click('#' + btn)
    page.wait_for_timeout(8000)
    st = page.evaluate(STATE, full)
    geo = page.evaluate("""([m, c]) => { const d = document.getElementById(m).getBoundingClientRect(),
        x = document.getElementById(c).getBoundingClientRect();
        return {open: document.getElementById(m).open, dialog: [Math.round(d.left), Math.round(d.top)],
                close: [Math.round(x.left), Math.round(x.top)], closeVisible: x.top >= 0 && x.right <= innerWidth}; }""",
                        [modal, close])
    print('full', st, geo)
    page.screenshot(path=os.path.join(HERE, 'live_%s_full.png' % a.slug))
    b.close()
