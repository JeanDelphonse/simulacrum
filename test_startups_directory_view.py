"""/startups Directory view (docs/startups-directory-claude-code.md, step 7).

Cards / Directory switch, Admin default view, featured row, selection,
search (every word, % and _ literal, never locked fields), the details panel
(public facts only, every label kept), access-aware buttons, fragments, the
page-view number, query counts and the Admin controls. In-memory SQLite;
network and email blocked.

    python test_startups_directory_view.py
"""
import os
import re
import sys
from datetime import date, datetime

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail and not condition else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


LOCKED = ('SECRETROUND', 'SECRETUSE', 'SECRETNOTE', 'SECRETPLAN', '7654321')


def main():
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))
    import tempfile
    from sqlalchemy import event
    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False,
                      UPLOAD_FOLDER=tempfile.mkdtemp(prefix='sdview_'), BASE_URL='https://simisi.io')
    from app.services import email_service
    email_service._send = lambda *a, **k: None

    with app.app_context():
        from app.models.founder import StartupPageMonth, StartupPageV2, StartupPageVisit  # noqa: F401  (tables)
        from app.models.platform_settings import PlatformSetting
        db.create_all()
        from flask import g
        from app.models.founder import StartupPage
        from app.models.user import User
        from app.services import founder_config, founder_feature, founder_ventures
        from app.services import startup_access_service as sas
        from app.services import startup_page_service as sps
        from app.services import startups_directory_service as sds
        now = datetime.utcnow()

        def user(email, admin=False, name=None):
            u = User(id=generate_id(), email=email, full_name=name or email.split('@')[0].title(), password_hash='x',
                     is_admin=admin, email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            db.session.commit()
            return u

        A_ID = user('admin@x.com', admin=True).id
        client = app.test_client()
        for verb in ('get', 'post'):
            orig = getattr(client, verb)
            setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

        def login(uid):
            with client.session_transaction() as s:
                if uid:
                    s['_user_id'], s['_fresh'] = uid, True
                else:
                    s.pop('_user_id', None)

        seq = [0]

        def page_for(name, stage, status='published', check_state='clear', listed=True, rung=1, owner_name=None,
                     **extra):
            seq[0] += 1
            owner = user('owner%d@x.com' % seq[0], name=owner_name or 'Owner%d Person' % seq[0])
            v = founder_ventures.create_venture(owner, name, 'One liner', stage)
            v.paid_at, v.rung = now, rung
            p = sps.ensure_page(v)
            p.status, p.name_check, p.show_in_directory, p.stage = status, check_state, listed, stage
            p.published_at = datetime(2026, 12, seq[0] % 28 + 1) if status == 'published' else None
            p.one_liner = extra.pop('one_liner', '%s does useful things for small businesses.' % name)
            for k, val in extra.items():
                setattr(p, k, val)
            db.session.commit()
            return v, p

        seed_v, seed = page_for('Dockwise', 'seed', rung=5,
                                traction=[{'label': 'Paying pilots', 'value': '3', 'as_of': 'Nov 2026', 'show': True,
                                           'note': 'SECRETNOTE investor only'}],
                                ask_round='SECRETROUND', ask_amount=7654321, use_of_funds='SECRETUSE hires',
                                problem='Port **schedulers** lose hours re-planning berths.',
                                solution='A berth planner that re-plans in seconds.',
                                founder_stated=['one_liner', 'problem'])
        idea_v, idea = page_for('Tinyledger', 'idea', problem='Bookkeeping 100% by hand for tiny_shops.',
                                owner_name='Marisol Quintero')
        pre_v, pre = page_for('Quietpre', 'pre-seed', problem='Clinics miss follow-ups.',
                              solution='Automated follow-up reminders.')
        bare_v, bare = page_for('Barebones', 'series-a', one_liner='Only a name, a stage and a headline.',
                                problem=None, solution=None)
        page_for('Draftly', 'seed', status='draft')
        page_for('Unpubco', 'seed', status='unpublished')
        page_for('Heldname', 'seed', check_state='held')
        page_for('Unlistedco', 'seed', listed=False)
        sdva_v, sdva_p = page_for('Simiowned', 'idea')
        sdva_p.origin = 'sdva'
        sdva_v.owner_user_id = None
        db.session.commit()

        founder_feature.set_mode('founder_track', 'on', A_ID)
        login(None)

        def get(url):
            r = client.get(url)
            return r, r.get_data(as_text=True)

        print('\n1. Views, default view, existing links')
        r, html = get('/startups')
        check('/startups opens in Cards by default', r.status_code == 200 and 'class="sd-grid"' in html
              and 'id="sdFilters"' not in html)
        check('the switch is two links, Cards marked current',
              re.search(r'<a href="/startups\?view=cards"[^>]*aria-current="page"', html) is not None
              and 'href="/startups?view=directory"' in html)
        check('Cards keeps the Founder Track line in the header', 'List yours with the Founder Track' in html)
        check('Cards keeps the stage anchors', 'id="sd-h-seed"' in html and 'id="sd-h-idea"' in html)
        r, html = get('/startups?stage=pre-seed')
        check('/startups?stage=pre-seed still works', r.status_code == 200 and 'Quietpre' in html
              and 'Dockwise' not in html)
        PlatformSetting.set(sds.DEFAULT_VIEW_KEY, 'directory', updated_by=A_ID)
        db.session.commit()
        r, html = get('/startups')
        check('the Admin default view is used', 'id="sdFilters"' in html and 'class="sd-grid"' not in html)
        check('the switch keeps its place and marks Directory',
              re.search(r'<a href="/startups\?view=directory"[^>]*aria-current="page"', html) is not None)
        check('Directory moves the Founder Track line to the end of the list',
              html.count('List yours with the Founder Track') == 1 and 'class="sd-list-cta"' in html)
        r, html = get('/startups?stage=pre-seed')
        check('with Directory as default, ?stage=pre-seed opens Directory on that stage',
              'id="sdFilters"' in html and 'Quietpre' in html and 'Dockwise' not in html)
        check('the Cards link keeps the stage', 'href="/startups?view=cards&amp;stage=pre-seed"' in html)
        r, html = get('/startups?view=cards&stage=pre-seed&q=clinic&startup=%s' % pre.slug)
        check('?view=cards wins over the default and ignores search and selection',
              'class="sd-grid"' in html and 'id="sdPanel"' not in html)
        PlatformSetting.set(sds.DEFAULT_VIEW_KEY, 'cards', updated_by=A_ID)
        db.session.commit()
        r, html = get('/startups?startup=%s' % idea.slug)
        check('?startup=<slug> with no view opens Directory and selects it',
              'id="sdFilters"' in html and 'data-slug="%s" aria-labelledby' % idea.slug in html)
        check('canonical stays /startups and the page is noindex',
              'href="https://simisi.io/startups"' in html and 'noindex, follow' in html)
        check('the selected row has aria-current="true"',
              re.search(r'class="ex-row" href="[^"]*startup=%s"[^>]*aria-current="true"' % idea.slug, html) is not None)

        print('\n2. Selection and the featured row')
        r, html = get('/startups?view=directory')
        first = re.search(r'id="sdPanel" data-slug="([^"]+)"', html)
        list_first = re.search(r'class="ex-row" href="[^"]*" data-slug="([^"]+)"', html)
        check('with nothing featured, the first startup in the list is selected',
              first and list_first and first.group(1) == list_first.group(1), (first and first.group(1)))
        check('with nothing featured, the top row is hidden', 'Featured startups' not in html)
        check('stages run Idea, Pre-seed, Seed, Series A',
              html.index('id="sd-h-idea"') < html.index('id="sd-h-pre-seed"') < html.index('id="sd-h-seed"')
              < html.index('id="sd-h-series-a"'))
        check('each stage heading carries its count', re.search(r'id="sd-h-seed">Seed <span class="sd-n">1</span>', html))
        pre.directory_featured, pre.directory_feature_order = True, 2
        seed.directory_featured, seed.directory_feature_order = True, 1
        db.session.commit()
        r, html = get('/startups?view=directory')
        check('featured startups get a top row with the note', 'Featured startups' in html
              and 'Being featured is not an endorsement or a recommendation to invest.' in html)
        check('the first featured startup (lowest order) is selected',
              'id="sdPanel" data-slug="%s"' % seed.slug in html)
        check('featured order is followed', html.index('data-slug="%s"' % seed.slug) < html.index('data-slug="%s"' % pre.slug))
        check('a featured startup does not also appear in the list',
              len(re.findall(r'class="ex-row" href="[^"]*" data-slug="%s"' % seed.slug, html)) == 0
              and len(re.findall(r'class="ex-pick" href="[^"]*" data-slug="%s"' % seed.slug, html)) == 1)
        check('an emptied stage heading is hidden in the list', 'id="sd-h-seed"' not in html
              and re.search(r'value="seed"[^>]*>Seed \(1\)', html))
        r, html = get('/startups?view=directory&stage=seed')
        check('only featured matches: "No other matches"', 'No other matches' in html)
        r, html = get('/startups?view=directory&startup=%s' % idea.slug)
        check('?startup= still wins over the featured default', 'id="sdPanel" data-slug="%s"' % idea.slug in html)
        r, html = get('/startups?view=directory&stage=pre-seed&startup=%s' % idea.slug)
        check('a startup filtered out falls back to the first result', 'id="sdPanel" data-slug="%s"' % pre.slug in html)
        check('Cards is unchanged by featuring', 'Featured startups' not in get('/startups?view=cards')[1])
        seed.directory_featured = pre.directory_featured = False
        db.session.commit()

        print('\n3. Hidden startups never leak')
        base = get('/startups?view=directory')[1]
        base_panel = re.search(r'id="sdPanel" data-slug="([^"]+)"', base).group(1)
        for label, slug in (('unknown', 'no-such-startup'), ('draft', 'draftly'), ('unpublished', 'unpubco'),
                            ('name-held', 'heldname'), ('unlisted', 'unlistedco'), ('SDVA', sdva_p.slug)):
            rr, h = get('/startups?view=directory&startup=%s' % slug)
            check('%s startup: 200 and the first result instead' % label,
                  rr.status_code == 200 and 'id="sdPanel" data-slug="%s"' % base_panel in h)
            same = h.replace(slug, '') == base.replace(slug, '') if slug else False
            check('... the response is the same as without it', same)
        everything = base + get('/startups?view=directory&q=a&fragment=results')[1]
        for nm in ('Draftly', 'Unpubco', 'Heldname', 'Unlistedco', 'Simiowned'):
            check('"%s" appears nowhere' % nm, nm not in everything and nm.lower() not in everything)
        check('SDVA ventures SimiSI owns never appear in either view',
              'Simiowned' not in get('/startups?view=cards')[1] and 'Simiowned' not in get('/startups?view=directory&q=simiowned')[1])

        print('\n4. Locked content stays locked (anonymous visitor)')
        v2row = StartupPageV2(startup_page_id=seed.id, sectors=['maritime'],
                              assumptions=[{'kind': 'other', 'text': 'SECRETPLAN growth'}])
        db.session.add(v2row)
        db.session.commit()
        pages = [get('/startups?view=directory&startup=%s' % seed.slug)[1],
                 get('/startups?view=directory&startup=%s&fragment=panel' % seed.slug)[1],
                 get('/startups?view=directory&startup=%s&fragment=results' % seed.slug)[1],
                 get('/startups?view=cards')[1]]
        founder_feature.set_mode('founder_startup_v2', 'on', A_ID)
        pages += [get('/startups?view=directory&startup=%s' % seed.slug)[1],
                  get('/startups?view=directory&startup=%s&fragment=panel' % seed.slug)[1]]
        blob = '\n'.join(pages)
        for word in LOCKED:
            check('"%s" appears nowhere (text, comments, attributes, JSON)' % word, word not in blob)
        check('"1,500,000"-style ask amount absent', '7,654,321' not in blob)
        for word in ('SECRETUSE', 'SECRETROUND', 'SECRETNOTE', 'SECRETPLAN'):
            h = get('/startups?view=directory&q=%s' % word.lower())[1]
            check('searching "%s" (locked) finds nothing' % word.lower(), 'No startups match' in h)
        h = get('/startups?view=directory&q=maritime')[1]
        check('redesigned page: its public sectors are searchable', 'data-slug="%s"' % seed.slug in h)
        founder_feature.set_mode('founder_startup_v2', 'off', A_ID)
        h = get('/startups?view=directory&q=maritime')[1]
        check('original page: sectors are not shown there, so not searched', 'No startups match' in h)

        print('\n5. Search')
        h = get('/startups?view=directory&q=berth+planner')[1]
        check('every word must match (two words in one startup)', 'data-slug="%s"' % seed.slug in h
              and 'data-slug="%s"' % idea.slug not in h)
        h = get('/startups?view=directory&q=berth+ledger')[1]
        check('... words split across startups match nothing', 'No startups match' in h)
        h = get('/startups?view=directory&q=100%25')[1]
        check('"%" is a plain character', 'data-slug="%s"' % idea.slug in h and 'data-slug="%s"' % seed.slug not in h)
        h = get('/startups?view=directory&q=tiny_')[1]
        check('"_" is a plain character', 'data-slug="%s"' % idea.slug in h and 'data-slug="%s"' % pre.slug not in h)
        h = get('/startups?view=directory&q=%25')[1]
        check('a lone "%" does not match everything', 'data-slug="%s"' % pre.slug not in h)
        h = get('/startups?view=directory&q=quintero')[1]
        check('team names are searchable', 'data-slug="%s"' % idea.slug in h)
        h = get('/startups?view=directory&q=SEED')[1]
        check('stage is searchable and case is ignored', 'data-slug="%s"' % seed.slug in h)
        h = get('/startups?view=directory&q=' + 'x' * 300)[1]
        check('q is capped at 100 characters', 'value="%s"' % ('x' * 100) in h and 'x' * 101 not in h)
        h = get('/startups?view=directory&q=berth')[1]
        check('stage counts are page totals, not search totals',
              re.search(r'All stages \(4\)', h) and re.search(r'>Idea \(1\)', h))
        check('the results announce politely', 'data-announce="1 startup matches"' in h and 'aria-live="polite"' in h)

        print('\n6. Empty states')
        h = get('/startups?view=directory&q=zzzz')[1]
        check('no results: heading, hint and Clear search', 'No startups match' in h
              and 'Try another word, or look at all stages.' in h and 'data-clear' in h and 'Clear search' in h)
        check('... and no panel', 'id="sdPanel"' not in h)

        print('\n7. The panel: public facts, labels, buttons')
        h = get('/startups?view=directory&startup=%s' % seed.slug)[1]
        check('logo or initial, name, headline, stage', 'id="sdName">Dockwise' in h and '<li>Seed</li>' in h)
        check('headline keeps its founder-stated label',
              re.search(r'class="ex-d-headline">[^<]*<span class="sd-tag">founder-stated</span>', h))
        check('evidence heading in words', 'Evidence: rung 5 of 5, paid' in h)
        check('the rung bar is decorative', 'class="sd-rungs" aria-hidden="true"' in h)
        check('the rung line is shown',
              'The rungs are claimed pain, confirmed pain, agreed proof of concept, shown benefit and paid.' in h)
        nums = re.search(r'<ul class="sd-nums">(.*?)</ul>', h, re.S)
        check('key numbers: value, description, date and source label',
              nums and '>3<' in nums.group(1) and 'Paying pilots' in nums.group(1) and 'as of Nov 2026' in nums.group(1)
              and 'founder-stated' in nums.group(1))
        check('every key number has a source label', nums and nums.group(1).count('<li>') == nums.group(1).count('sd-tag'))
        check('problem keeps its founder-stated label; Markdown is plain text',
              re.search(r'Problem<span class="sd-tag">founder-stated</span></h3><p>Port schedulers lose', h))
        check('solution has no label it does not have on the page', '<h3>Solution</h3>' in h)
        check('nothing is called verified', 'verified' not in re.search(r'id="sdPanel".*?</article>', h, re.S).group(0).lower()
              .replace('not verified', ''))
        check('team listed with role', 'id="sdTeamH">Team' in h and 'Founder' in h)
        check('View startup page and Request an introduction links',
              'href="/startup/%s">View startup page' % seed.slug in h
              and 'href="/startup/%s#contact">Request an introduction' % seed.slug in h)
        check('no unlock while investor connection is off', '/unlock' not in h)
        hb = get('/startups?view=directory&startup=%s' % bare.slug)[1]
        panel = re.search(r'id="sdPanel".*?</article>', hb, re.S).group(0)
        check('a bare listing renders with no empty sections',
              'Key numbers' not in panel and 'Problem' not in panel and 'Solution' not in panel
              and 'None' not in panel and '<h3></h3>' not in panel and '<p></p>' not in panel)
        founder_feature.set_mode('founder_startup_v2', 'on', A_ID)
        db.session.add(StartupPageMonth(startup_page_id=seed.id, month=date(2026, 10, 1), revenue_cents=420000,
                                        customers=7, is_projection=False))
        db.session.commit()
        h = get('/startups?view=directory&startup=%s' % seed.slug)[1]
        nums = re.search(r'<ul class="sd-nums">(.*?)</ul>', h, re.S)
        check('redesigned page: tiles keep "Actual (founder-reported)"',
              nums and 'Actual (founder-reported)' in nums.group(1))
        check('redesigned page: sectors shown', '<li>maritime</li>' in h)
        founder_feature.set_mode('founder_startup_v2', 'off', A_ID)

        print('\n8. Access, price and refund period')
        founder_config.set('fnd_counsel_signoff_at', '2026-11-01', A_ID)
        founder_feature.set_mode('founder_investor', 'on', A_ID)
        price = sas.price_cents()
        h = get('/startups?view=directory&startup=%s' % seed.slug)[1]
        check('unlock button shows the configured price',
              'href="/startup/%s/unlock">Unlock full details, $%d' % (seed.slug, price // 100) in h)
        founder_config.set('fnd_investor_access_cents', 7700, A_ID)
        founder_config.set('fnd_refund_window_days', 1, A_ID)
        for url in ('/startups?view=directory&startup=%s' % seed.slug, '/startups?view=cards'):
            h = get(url)[1]
            check('price follows the setting (%s)' % url.split('?')[1][:14], '$77' in h and '$%d' % (price // 100) not in h)
            check('refund period of one reads "1 day" (%s)' % url.split('?')[1][:14],
                  'within 1 day of' in h and '1 days' not in h)
        founder_config.set('fnd_refund_window_days', 14, A_ID)
        check('other refund periods are untouched', 'within 14 days' in get('/startups?view=directory')[1])
        sas.issue_link(seed, db.session.get(User, seed_v.owner_user_id), 'Ivy', investor_email='ivy@fund.vc')
        sas.grant_invited(seed, None, 'ivy@fund.vc')
        with client.session_transaction() as s:
            s[sas.SESSION_KEY] = ['ivy@fund.vc']
        h = get('/startups?view=directory&startup=%s' % seed.slug)[1]
        check('a visitor with access to A gets "Open full details" for A',
              'href="/startup/%s/investor">Open full details' % seed.slug in h and '/startup/%s/unlock' % seed.slug not in h)
        h = get('/startups?view=directory&startup=%s&fragment=panel' % idea.slug)[1]
        check('... and still the unlock button for B', 'href="/startup/%s/unlock">Unlock full details' % idea.slug in h)
        with client.session_transaction() as s:
            s.pop(sas.SESSION_KEY, None)
        r = client.get('/startups?view=directory&startup=%s&fragment=panel' % seed.slug)
        check('fragments are never cached publicly', r.headers.get('Cache-Control') == 'no-store'
              and r.headers.get('X-Robots-Tag') == 'noindex')
        check('the full Directory page is private', 'private' in (client.get('/startups?view=directory').headers.get('Cache-Control') or ''))
        check('the fragment and the full page share one panel template',
              'id="sdPanel" data-slug="%s"' % seed.slug in r.get_data(as_text=True))
        founder_feature.set_mode('founder_investor', 'off', A_ID)

        print('\n9. Page views')
        n0 = StartupPageVisit.query.filter_by(startup_page_id=seed.id).count()
        get('/startups?view=directory&startup=%s' % seed.slug)
        get('/startups?view=directory&startup=%s&fragment=panel' % seed.slug)
        check('opening a startup in the panel does not count a page view',
              StartupPageVisit.query.filter_by(startup_page_id=seed.id).count() == n0)
        client.get('/startup/%s' % seed.slug, headers={'User-Agent': 'Mozilla/5.0'})
        check('... while its startup page still counts one',
              StartupPageVisit.query.filter_by(startup_page_id=seed.id).count() == n0 + 1)

        print('\n10. Query count does not grow with the number of startups')
        stmts = []
        listener = lambda *a, **k: stmts.append(1)  # noqa: E731

        def count(url):
            db.session.expire_all()
            stmts.clear()
            event.listen(db.engine, 'before_cursor_execute', listener)
            try:
                client.get(url)
            finally:
                event.remove(db.engine, 'before_cursor_execute', listener)
            return len(stmts)

        for v2mode in ('off', 'allowlist', 'on'):
            founder_feature.set_mode('founder_startup_v2', v2mode, A_ID)
            a = count('/startups?view=directory&startup=%s' % idea.slug)
            fa = count('/startups?view=directory&q=a&startup=%s&fragment=results' % idea.slug)
            for i in range(6):
                page_for('Bulkco%d' % i, ('idea', 'seed', 'pre-seed')[i % 3], problem='Bulk problem %d.' % i)
            b = count('/startups?view=directory&startup=%s' % idea.slug)
            fb = count('/startups?view=directory&q=a&startup=%s&fragment=results' % idea.slug)
            check('full page, v2 %s: %d queries before and %d after adding 6 startups' % (v2mode, a, b), a == b)
            check('results fragment, v2 %s: %d and %d' % (v2mode, fa, fb), fa == fb)
        founder_feature.set_mode('founder_startup_v2', 'off', A_ID)

        print('\n11. Admin')
        login(A_ID)
        html = client.get('/admin').get_data(as_text=True)
        check('Admin home has "Default view for /startups"', 'Default view for /startups' in html
              and 'startups_default_view' in html)
        html = client.get('/admin/founder?tab=ventures').get_data(as_text=True)
        check('Ventures tab has the Featured checkbox, order and legal note',
              'Featured on /startups' in html and 'data-feature-order' in html
              and 'Investors see featured startups first. Do not feature a startup in exchange for payment without legal advice.' in html)
        r = client.post('/api/admin/founder/startup-feature/%s' % idea.id, json={'featured': True, 'order': 3})
        db.session.refresh(idea)
        check('the API features a startup', r.status_code == 200 and idea.directory_featured and idea.directory_feature_order == 3)
        r = client.post('/api/admin/founder/startup-feature/%s' % idea.id, json={'featured': 'yes', 'order': 3})
        check('the API refuses a non-boolean', r.status_code == 400)
        r = client.post('/api/admin/founder/startup-feature/%s' % idea.id, json={'featured': True, 'order': -1})
        check('the API refuses a negative order', r.status_code == 400)
        login(None)
        r = client.post('/api/admin/founder/startup-feature/%s' % idea.id, json={'featured': False, 'order': 0})
        check('visitors cannot use the API', r.status_code in (302, 401, 403))
        db.session.refresh(idea)
        check('... and nothing changed', idea.directory_featured)

        print('\n12. No startups at all')
        for p in StartupPage.query.all():
            p.show_in_directory = False
        db.session.commit()
        h = get('/startups?view=directory')[1]
        check('the search row and browser are hidden', 'id="sdFilters"' not in h and 'class="ex-browse"' not in h)
        check('"No startups are listed yet." with the Founder Track link',
              'No startups are listed yet.' in h and 'href="/founder"' in h)
        check('migration sql/095 exists with its undo line',
              'DROP COLUMN directory_featured' in open(os.path.join(ROOT, 'sql', '095_startup_featured.sql')).read())

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print('  FAILED: ' + f)
        sys.exit(1)


if __name__ == '__main__':
    main()
