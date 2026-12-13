"""Audience nav in a real browser (NAV_AUDIENCE_PLAN.md, quality checks).

No server: Playwright requests http://simisi.test/... and every request is
answered in-process by the Flask test client (page.route). Other hosts (fonts)
are aborted, so the run is offline.

Run: python test_site_nav_browser.py [--shots]
     --shots saves 1440 px (each panel open) and 390 px (drawer open)
     screenshots to docs/screenshots/nav-audience/.
Skips (exit 0) when Playwright isn't installed.
"""
import os
import re
import sys
import warnings
from urllib.parse import urlsplit

warnings.filterwarnings('ignore')
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    print('playwright not installed; skipped')
    sys.exit(0)

ORIGIN = 'http://simisi.test'
SHOTS = '--shots' in sys.argv
SHOT_DIR = os.path.join('docs', 'screenshots', 'nav-audience')
PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    print('  %s %s%s' % ('ok  ' if condition else 'FAIL', label, ('  -- %s' % (detail,)) if detail and not condition else ''))


def main():
    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False)
    ctx = app.app_context()
    ctx.push()
    from app import models as _models  # noqa: F401
    from app.models import user_event as _ue  # noqa: F401
    db.create_all()
    from app.models.platform_settings import PlatformSetting
    PlatformSetting.set('blog_nav_min_posts', '0')
    # Founder Track on, so visitors get two dropdowns (For professionals, Founder Track).
    from app.models.user import User as _U
    from app.services import founder_feature
    db.session.add(_U(id='NAVADMIN9', email='nav-admin9@t.local', full_name='Nav Admin', password_hash='x',
                      is_admin=True, email_verified=True))
    db.session.commit()
    founder_feature.set_mode('founder_track', 'on', 'NAVADMIN9')
    client = app.test_client()
    events = []

    def serve(route, request, c=None):
        c = c or client                      # each request gets its own app context (and login state)
        parts = urlsplit(request.url)
        if parts.netloc != 'simisi.test':
            return route.abort()
        path = parts.path + ('?' + parts.query if parts.query else '')
        if parts.path == '/api/nav-event':
            events.append(request.post_data)
        r = c.open(path, method=request.method, data=request.post_data_buffer,
                        headers={'Content-Type': request.headers.get('content-type', '')})
        headers = {k: v for k, v in r.headers.items() if k.lower() not in ('content-length', 'transfer-encoding')}
        return route.fulfill(status=r.status_code, headers=headers, body=r.get_data())

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(width, height=900, c=None):
            pg = browser.new_page(viewport={'width': width, 'height': height})
            errors = []
            pg.on('pageerror', lambda e: errors.append(str(e)))
            pg.on('console', lambda m: m.type == 'error' and not (
                m.text.startswith('Failed to load resource') and 'simisi.test' not in (m.location or {}).get('url', ''))
                and errors.append(m.text))
            pg.route('**/*', (lambda route, req: serve(route, req, c)) if c else serve)
            pg.errors = errors
            return pg

        def state(pg):
            return pg.evaluate("""() => {
              const t = id => document.getElementById(id);
              const vis = el => !!el && !el.hidden && getComputedStyle(el).display !== 'none';
              return {
                pro: vis(t('ssPanel-professionals')), emp: vis(t('ssPanel-founders')), scrim: vis(t('ssScrim')),
                proExp: t('ssTrig-professionals').getAttribute('aria-expanded'),
                empExp: t('ssTrig-founders').getAttribute('aria-expanded'),
                active: document.activeElement && (document.activeElement.id || document.activeElement.getAttribute('data-nav-item')),
              };
            }""")

        for path in ('/', '/transition-package'):
            print('\n1440 px  %s' % path)
            pg = page(1440)
            pg.goto(ORIGIN + path, wait_until='load')
            pg.wait_for_timeout(200)
            kind = pg.evaluate("() => [document.getElementById('ssTrig-professionals').tagName, document.getElementById('ssTrig-founders').tagName]")
            check('triggers are real buttons with aria-controls', kind == ['BUTTON', 'BUTTON'] and pg.evaluate(
                "() => document.getElementById('ssTrig-founders').getAttribute('aria-controls') === 'ssPanel-founders'"))
            top = pg.evaluate("() => [...document.querySelectorAll('#ssNav .ss-nav-links > li > a, #ssNav .ss-nav-links > li > button')].map(e => e.textContent.trim())")
            check('bar: For professionals, Founder Track, For employers (a link), Playbook, Pricing',
                  top == ['For professionals', 'Founder Track', 'For employers', 'Playbook', 'Pricing'], top)
            hero_before = pg.evaluate("() => { const m = document.querySelector('main').firstElementChild; return m.getBoundingClientRect().top; }")
            pg.click('#ssTrig-professionals')
            s = state(pg)
            check('click opens For professionals, with the scrim', s['pro'] and not s['emp'] and s['scrim'] and s['proExp'] == 'true', s)
            hero_after = pg.evaluate("() => { const m = document.querySelector('main').firstElementChild; return m.getBoundingClientRect().top; }")
            check('no layout shift: the menu overlays the page', hero_before == hero_after, (hero_before, hero_after))
            look = pg.evaluate("""() => {
              const t = document.getElementById('ssTrig-professionals');
              const tr = t.getBoundingClientRect();
              const p = document.querySelector('#ssPanel-professionals .ss-drop-inner').getBoundingClientRect();
              const n = document.getElementById('ssNav').getBoundingClientRect();
              return {line: getComputedStyle(t, '::after').opacity, chev: getComputedStyle(t.querySelector('.ss-chev')).transform,
                      color: getComputedStyle(t).color, dx: Math.round(p.left - tr.left), below: Math.round(p.top - n.bottom),
                      items: [...document.querySelectorAll('#ssPanel-professionals .ss-mi-title')].map(e => e.textContent)};
            }""")
            check('open trigger: navy, gold underline, chevron turned', look['line'] == '1' and look['chev'] != 'none'
                  and look['color'] == 'rgb(13, 27, 62)', look)
            check('a short list under its trigger: Dashboard, Run a simulation, People on SimiSI, The Journal',
                  -20 <= look['dx'] <= 0 and 0 <= look['below'] <= 12
                  and look['items'] == ['Dashboard', 'Run a simulation', 'People on SimiSI', 'The Journal'], look)
            pg.click('#ssTrig-founders')
            s = state(pg)
            check('opening Founder Track closes For professionals (one at a time)', s['emp'] and not s['pro']
                  and s['proExp'] == 'false' and s['empExp'] == 'true', s)
            fitems = pg.evaluate("() => [...document.querySelectorAll('#ssPanel-founders .ss-mi-title')].map(e => e.textContent)")
            check('Founder Track: Founder Track, Explore startups', fitems == ['Founder Track', 'Explore startups'], fitems)
            pg.click('#ssTrig-founders')
            s = state(pg)
            check('clicking the open trigger closes it', not s['emp'] and not s['scrim'] and s['empExp'] == 'false', s)
            pg.click('#ssTrig-founders')
            pg.keyboard.press('Escape')
            s = state(pg)
            check('Escape closes and returns focus to the trigger', not s['emp'] and s['active'] == 'ssTrig-founders', s)
            pg.click('#ssTrig-professionals')
            pg.mouse.click(700, 860)
            s = state(pg)
            check('a click outside (on the scrim) closes', not s['pro'] and not s['scrim'], s)

            # Keyboard only.
            pg.goto(ORIGIN + path, wait_until='load')
            for _ in range(12):
                pg.keyboard.press('Tab')
                if state(pg)['active'] == 'ssTrig-professionals':
                    break
            check('Tab reaches For professionals', state(pg)['active'] == 'ssTrig-professionals')
            pg.keyboard.press('Enter')
            check('Enter opens it', state(pg)['pro'])
            order = pg.evaluate("() => [...document.querySelectorAll('#ssPanel-professionals [data-nav-item]')].map(e => e.getAttribute('data-nav-item'))")
            seen = []
            for _ in order:
                pg.keyboard.press('Tab')
                seen.append(state(pg)['active'])
            check('Tab walks the menu in reading order', seen == order, (seen, order))
            ring = pg.evaluate("() => getComputedStyle(document.activeElement).outlineStyle")
            check('menu items show a focus ring', ring not in ('none', ''), ring)
            pg.keyboard.press('Tab')
            check('then on to Founder Track', state(pg)['active'] == 'ssTrig-founders', state(pg)['active'])
            pg.keyboard.press(' ')
            s = state(pg)
            check('Space opens Founder Track and closes the other', s['emp'] and not s['pro'], s)
            ring = pg.evaluate("() => getComputedStyle(document.activeElement).outlineStyle")
            check('the focused trigger shows a focus ring', ring not in ('none', ''), ring)
            pg.keyboard.press('Tab')
            check('Tab moves into the Founder Track menu', state(pg)['active'] == 'fnd_intro', state(pg)['active'])
            pg.keyboard.press('Escape')
            check('Escape from inside the menu returns focus to its trigger', state(pg)['active'] == 'ssTrig-founders')

            if SHOTS and path == '/':
                os.makedirs(SHOT_DIR, exist_ok=True)
                for g in ('professionals', 'founders'):
                    pg.click('#ssTrig-' + g)
                    pg.wait_for_timeout(250)
                    pg.screenshot(path=os.path.join(SHOT_DIR, '1440-%s-open.png' % g), clip={'x': 0, 'y': 0, 'width': 1440, 'height': 560})
                    pg.keyboard.press('Escape')

            pg.click('#ssTrig-professionals')
            pg.set_viewport_size({'width': 390, 'height': 800})
            pg.wait_for_timeout(150)
            check('resizing to phone width closes the menu', not state(pg)['pro'] and not state(pg)['scrim'])
            pg.set_viewport_size({'width': 1440, 'height': 900})

            n0 = len(events)
            pg.click('#ssTrig-founders')
            with pg.expect_navigation():
                pg.click('#ssPanel-founders [data-nav-item="fnd_directory"]')
            pg.wait_for_timeout(300)
            got = ''.join(x or '' for x in events[n0:])
            check('nav_open and nav_click reach /api/nav-event', '"nav_open"' in got and '"founders"' in got
                  and '"nav_click"' in got and '"fnd_directory"' in got, got)
            check('choosing a link navigates to it', pg.url.endswith('/startups'), pg.url)
            check('no console errors', not pg.errors, pg.errors)
            pg.close()

        print('\n390 px')
        for path in ('/', '/transition-package'):
            pg = page(390, 800)
            pg.goto(ORIGIN + path, wait_until='load')
            pg.wait_for_timeout(150)
            bar = pg.evaluate("""() => { const v = s => { const e = document.querySelector(s); return !!e && getComputedStyle(e).display !== 'none'; };
              return {links: v('#ssNav .ss-nav-links'), login: v('#ssNav .ss-nav-login'), cta: v('#ssNav .btn.primary'), menu: v('#ssMenuBtn')}; }""")
            check('%s bar shows the logo and Menu only' % path, bar == {'links': False, 'login': False, 'cta': False, 'menu': True}, bar)
            pg.click('#ssMenuBtn')
            pg.wait_for_timeout(150)
            d = pg.evaluate("""() => { const dr = document.getElementById('ssDrawer'), mb = document.getElementById('ssMenuBtn');
              return {open: dr.classList.contains('open') && getComputedStyle(dr).visibility === 'visible',
                      exp: mb.getAttribute('aria-expanded'), label: mb.textContent.trim(),
                      focusIn: dr.contains(document.activeElement), lock: getComputedStyle(document.documentElement).overflow,
                      top: Math.round(dr.getBoundingClientRect().top), navBottom: Math.round(document.getElementById('ssNav').getBoundingClientRect().bottom),
                      order: [...dr.querySelectorAll('.ss-dsec-btn, .ss-dlink, .ss-dctas a')].map(e => e.textContent.trim()),
                      desc: dr.querySelectorAll('.ss-mi-desc').length,
                      hscroll: document.documentElement.scrollWidth - innerWidth}; }""")
            if SHOTS and path == '/':
                os.makedirs(SHOT_DIR, exist_ok=True)
                pg.wait_for_timeout(250)
                pg.screenshot(path=os.path.join(SHOT_DIR, '390-drawer-open.png'))
            check('Menu opens the drawer, label Close, aria-expanded', d['open'] and d['exp'] == 'true' and d['label'] == 'Close', d)
            check('focus moves into the drawer', d['focusIn'])
            check('drawer starts right under the bar', d['top'] == d['navBottom'], (d['top'], d['navBottom']))
            check('drawer order: two sections, For employers, Playbook, Pricing, Get started free, Log in',
                  d['order'] == ['For professionals', 'Founder Track', 'For employers', 'Playbook', 'Pricing',
                                 'Get started free', 'Log in'], d['order'])
            check('titles only, no descriptions', d['desc'] == 0)
            check('no horizontal scroll', d['hscroll'] <= 0, d['hscroll'])
            y0 = pg.evaluate('scrollY')
            pg.mouse.wheel(0, 900)
            pg.wait_for_timeout(200)
            check('the page does not scroll behind the drawer', d['lock'] == 'hidden' and pg.evaluate('scrollY') == y0)
            sec = lambda g: pg.evaluate("""g => { const b = document.querySelector('[aria-controls="ssDsec-' + g + '"]');
              return [b.getAttribute('aria-expanded'), !document.getElementById('ssDsec-' + g).hidden]; }""", g)
            check('For professionals starts open, Founder Track closed', sec('professionals') == ['true', True]
                  and sec('founders') == ['false', False])
            pg.click('[aria-controls="ssDsec-founders"]')
            pg.click('[aria-controls="ssDsec-professionals"]')
            check('sections expand and collapse', sec('founders') == ['true', True] and sec('professionals') == ['false', False])
            pg.keyboard.press('Enter')   # focus is on the professionals header after the click
            check('a section header works from the keyboard', sec('professionals') == ['true', True])
            pg.keyboard.press('Escape')
            end = pg.evaluate("""() => ({open: document.getElementById('ssDrawer').classList.contains('open'),
              focus: document.activeElement && document.activeElement.id, label: document.getElementById('ssMenuBtn').textContent.trim(),
              lock: document.documentElement.classList.contains('ss-lock')})""")
            check('Escape closes the drawer, unlocks the page, focus back on Menu',
                  end == {'open': False, 'focus': 'ssMenuBtn', 'label': 'Menu', 'lock': False}, end)
            pg.click('#ssMenuBtn')
            pg.wait_for_timeout(100)
            with pg.expect_navigation():
                pg.click('#ssDrawer [data-nav-item="people"]')
            check('a drawer link navigates', pg.url.endswith('/explore'), pg.url)
            check('no console errors', not pg.errors, pg.errors)
            pg.close()

        print('\nMember nav (signed in)')
        from datetime import datetime as _dt
        from app.models.user import User
        from app.models.profile import UserProfile
        m = User(id='NAVMEMB01', email='member@t.local', full_name='Morgan Member', password_hash='x',
                 email_verified=True, onboarding_completed_at=_dt.utcnow(), is_admin=True)
        db.session.add(m)
        db.session.add(UserProfile(user_id='NAVMEMB01', username='morgan'))
        db.session.commit()
        mc = app.test_client()
        with mc.session_transaction() as sess:
            sess['_user_id'] = 'NAVMEMB01'
            sess['_fresh'] = True
        mstate = lambda pg: pg.evaluate("""() => {
          const vis = id => { const e = document.getElementById(id); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; };
          const a = document.activeElement;
          return {work: vis('ssPanel-my_work'), comm: vis('ssPanel-community'), acct: vis('ssPanel-account'),
                  active: a && (a.id || a.getAttribute('data-nav-item'))}; }""")
        for path in ('/dashboard', '/careers'):
            pg = page(1440, c=mc)
            pg.goto(ORIGIN + path, wait_until='load')
            pg.wait_for_timeout(200)
            top = pg.evaluate("() => [...document.querySelectorAll('#ssNav .ss-nav-links > li > a, #ssNav .ss-nav-links > li > button')].map(e => e.textContent.trim())")
            check('%s bar: Dashboard, My work, Community, For professionals, Founder Track, For employers, Admin' % path,
                  top == ['Dashboard', 'My work', 'Community', 'For professionals', 'Founder Track', 'For employers',
                          'Admin'], top)
            pg.click('#ssTrig-my_work')
            geo = pg.evaluate("""() => { const t = document.getElementById('ssTrig-my_work').getBoundingClientRect();
              const p = document.querySelector('#ssPanel-my_work .ss-drop-inner').getBoundingClientRect();
              const n = document.getElementById('ssNav').getBoundingClientRect();
              return {dx: Math.round(p.left - t.left), below: Math.round(p.top - n.bottom), w: Math.round(p.width)}; }""")
            check('My work opens under its trigger, below the bar', mstate(pg)['work'] and -20 <= geo['dx'] <= 0
                  and 0 <= geo['below'] <= 12, geo)
            pg.click('#ssTrig-community')
            st = mstate(pg)
            check('Community replaces it (one at a time)', st['comm'] and not st['work'], st)
            pg.click('#ssTrig-account')
            box = pg.evaluate("""() => { const p = document.querySelector('#ssPanel-account .ss-drop-inner').getBoundingClientRect();
              const r = document.querySelector('#ssNav .ss-nav-right').getBoundingClientRect();
              return {right: Math.round(p.right - r.right), inView: p.right <= innerWidth}; }""")
            check('the account menu opens right-aligned, inside the window', mstate(pg)['acct'] and abs(box['right']) <= 1
                  and box['inView'], box)
            labels = pg.evaluate("() => [...document.querySelectorAll('#ssPanel-account .ss-mi-title')].map(e => e.textContent)")
            check('account menu: Settings, Integrations, Notifications, Watch the demo, About Simi, Sign out',
                  labels == ['Settings', 'Integrations', 'Notifications', 'Watch the demo', 'About Simi', 'Sign out'], labels)
            pg.keyboard.press('Escape')
            st = mstate(pg)
            check('Escape closes it and returns focus to the name', not st['acct'] and st['active'] == 'ssTrig-account', st)
            pg.click('#ssTrig-my_work')
            pg.mouse.click(700, 860)
            check('a click outside closes', not mstate(pg)['work'])
            pg.focus('#ssTrig-community')
            pg.keyboard.press('Enter')
            pg.keyboard.press('Tab')
            check('keyboard: Enter opens, Tab moves into the panel', mstate(pg)['comm'] and mstate(pg)['active'] == 'm_feed',
                  mstate(pg))
            pg.keyboard.press('Escape')
            pg.click('#ssTrig-professionals')
            pro = pg.evaluate("""() => ({vis: !document.getElementById('ssPanel-professionals').hidden,
              items: [...document.querySelectorAll('#ssPanel-professionals .ss-mi-title')].map(e => e.textContent)})""")
            check('members: For professionals opens a short list (Dashboard, People on SimiSI, The Journal)',
                  pro['vis'] and pro['items'] == ['Dashboard', 'People on SimiSI', 'The Journal'], pro)
            st = mstate(pg)
            check('opening it closes the other menus', not (st['work'] or st['comm'] or st['acct']), st)
            pg.keyboard.press('Escape')
            check('Escape returns focus to For professionals', mstate(pg)['active'] == 'ssTrig-professionals', mstate(pg))
            if SHOTS and path == '/dashboard':
                d = os.path.join('docs', 'screenshots', 'nav-member')
                os.makedirs(d, exist_ok=True)
                for gid in ('my_work', 'community', 'professionals', 'founders', 'account'):
                    pg.click('#ssTrig-' + gid)
                    pg.wait_for_timeout(250)
                    pg.screenshot(path=os.path.join(d, '1440-%s-open.png' % gid),
                                  clip={'x': 0, 'y': 0, 'width': 1440, 'height': 520})
                    pg.keyboard.press('Escape')
            check('no console errors', not pg.errors, pg.errors)
            pg.click('#ssTrig-my_work')
            with pg.expect_navigation():
                pg.click('#ssPanel-my_work [data-nav-item="m_resumes"]')
            check('a My work item navigates (Resumes)', '/resumes' in pg.url, pg.url)
            pg.close()

        # Widest bar: every role link. It must fit, without overlap, from the breakpoint up.
        m.is_partner = True
        db.session.commit()
        from app.models.sme import SimiSME
        try:
            db.session.add(SimiSME(auth_user_id='NAVMEMB01', status=SimiSME.STATUS_ACTIVE, first_name='Morgan', last_name='Member',
                                   email='member@t.local'))
            db.session.commit()
        except Exception as exc:  # pragma: no cover - model fields differ
            db.session.rollback()
            print('  (SME row not created: %s)' % exc)
        for width in (1181, 1280, 1440):
            pg = page(width, c=mc)
            pg.goto(ORIGIN + '/careers', wait_until='load')
            wide = pg.evaluate("""() => { const links = document.querySelector('#ssNav .ss-nav-links').getBoundingClientRect();
              const right = document.querySelector('#ssNav .ss-nav-right').getBoundingClientRect();
              const logo = document.querySelector('#ssNav .ss-logo').getBoundingClientRect();
              return {shown: getComputedStyle(document.querySelector('#ssNav .ss-nav-links')).display !== 'none',
                      items: document.querySelectorAll('#ssNav .ss-nav-links > li').length,
                      gapRight: Math.round(right.left - links.right), gapLeft: Math.round(links.left - logo.right),
                      over: document.documentElement.scrollWidth - innerWidth}; }""")
            check('%d px: the widest member bar (all roles) fits' % width, wide['shown'] and wide['gapRight'] >= 16
                  and wide['gapLeft'] >= 16 and wide['over'] <= 0, wide)
            pg.close()
        m.is_partner = False
        SimiSME.query.filter_by(auth_user_id='NAVMEMB01').delete()
        db.session.commit()

        pg = page(390, 800, c=mc)
        pg.goto(ORIGIN + '/careers', wait_until='load')
        pg.wait_for_timeout(150)
        pg.click('#ssMenuBtn')
        pg.wait_for_timeout(200)
        if SHOTS:
            d = os.path.join('docs', 'screenshots', 'nav-member')
            os.makedirs(d, exist_ok=True)
            pg.screenshot(path=os.path.join(d, '390-drawer-open.png'))
        dd = pg.evaluate("""() => { const dr = document.getElementById('ssDrawer');
          return {open: dr.classList.contains('open') && getComputedStyle(dr).visibility === 'visible',
                  focusIn: dr.contains(document.activeElement), lock: getComputedStyle(document.documentElement).overflow,
                  order: [...dr.querySelectorAll('.ss-dlink, .ss-dsec-btn, .ss-dctas button')].map(e => e.textContent.trim()),
                  over: document.documentElement.scrollWidth - innerWidth}; }""")
        check('390 px: Menu opens the member drawer, focus inside, page locked', dd['open'] and dd['focusIn']
              and dd['lock'] == 'hidden' and dd['over'] <= 0, dd)
        check('drawer: Dashboard, My work, Community, For professionals, Founder Track, For employers, Admin, Account, Sign out',
              dd['order'] == ['Dashboard', 'My work', 'Community', 'For professionals', 'Founder Track', 'For employers',
                              'Admin', 'Account', 'Sign out'], dd['order'])
        pg.click('[aria-controls="ssDsec-professionals"]')
        xs = pg.evaluate("() => [...document.querySelectorAll('#ssDsec-professionals a')].map(e => e.textContent.trim())")
        check('the For professionals section lists its items, titles only',
              xs == ['Dashboard', 'People on SimiSI', 'The Journal'], xs)
        pg.click('[aria-controls="ssDsec-professionals"]')
        pg.click('[aria-controls="ssDsec-account"]')
        acct = pg.evaluate("() => [...document.querySelectorAll('#ssDsec-account a, #ssDsec-account button')].map(e => e.textContent.trim())")
        check('the Account section expands: Settings, Integrations, Notifications, Watch the demo, About Simi',
              acct == ['Settings', 'Integrations', 'Notifications', 'Watch the demo', 'About Simi'], acct)
        pg.keyboard.press('Escape')
        check('Escape closes the drawer and returns focus to Menu', pg.evaluate(
            "() => !document.getElementById('ssDrawer').classList.contains('open') && document.activeElement.id === 'ssMenuBtn'"))
        check('no console errors', not pg.errors, pg.errors)
        pg.close()

        print('\nEvery nav link resolves')
        pg = page(1440)
        pg.goto(ORIGIN + '/', wait_until='load')
        hrefs = pg.evaluate("() => [...new Set([...document.querySelectorAll('#ssNav a[href], #ssDrawer a[href]')].map(a => a.getAttribute('href')))]")
        pg.close()
        bad = []
        for href in hrefs:
            if href.startswith('http'):
                if href != app.config['PLAYBOOK_URL']:
                    bad.append((href, 'unexpected external link'))
                continue
            path, _, anchor = href.partition('#')
            r = client.get(path or '/')
            if path == '/dashboard' and r.status_code == 302 and '/login' in r.headers.get('Location', ''):
                continue                     # visitors: Dashboard asks them to log in
            if r.status_code != 200:
                bad.append((href, r.status_code))
            elif anchor and ('id="%s"' % anchor) not in r.get_data(as_text=True):
                bad.append((href, 'no #%s on the page' % anchor))
        check('%d links: every page returns 200 and every #anchor exists' % len(hrefs), not bad, bad)

        print('\nWithout JavaScript')
        nojs = browser.new_context(java_script_enabled=False, viewport={'width': 1440, 'height': 900}).new_page()
        nojs.route('**/*', serve)
        nojs.goto(ORIGIN + '/', wait_until='load')
        links = nojs.evaluate("() => ['professionals', 'founders'].map(g => { const t = document.getElementById('ssTrig-' + g); return [t.tagName, t.getAttribute('href')]; })")
        check('the triggers are links to /#how and /founder', links == [['A', '/#how'], ['A', '/founder']], links)
        browser.close()

    ctx.pop()
    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    for label in FAIL:
        print('  FAILED: ' + label)
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
