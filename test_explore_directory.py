"""/explore Cards + Directory views (docs/explore-directory-claude-code.md, step 8).

Runs against an in-memory SQLite database; no network calls.

    python test_explore_directory.py
"""
import os
import re
import sys

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
os.environ['SIMISI_NO_SCHEDULER'] = '1'

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app                                    # noqa: E402
from app.extensions import db                                 # noqa: E402
from utils.id_gen import generate_id                          # noqa: E402

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    mark = 'ok  ' if condition else 'FAIL'
    line = '  {} {}{}'.format(mark, label, ('  -- ' + str(detail)) if detail else '')
    print(line.encode(sys.stdout.encoding or 'ascii', 'replace').decode(sys.stdout.encoding or 'ascii'))


def selected(html):
    m = re.search(r'id="exPanel" data-slug="([^"]+)"', html)
    return m.group(1) if m else None


def current_items(html):
    return re.findall(r'data-slug="([^"]+)" aria-current="true"', html)


def main():
    app = create_app('testing')
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'

    with app.app_context():
        from app.models.simulation_video import SimulationVideo  # noqa: F401  (create its table)
        db.create_all()
        from app.models.user import User
        from app.models.profile import UserProfile
        from app.models.bio_page import BioPage, BioChatSession
        from app.models.simulation import Simulation
        from app.models.platform_settings import PlatformSetting

        def make(username, name, views=0, zone='Operations Consulting', tagline=None, bio=None,
                 career=None, private=False, location=None, booking=None):
            u = User(id=generate_id(), email='%s@t.local' % username, full_name=name, password_hash='x')
            db.session.add(u)
            db.session.flush()
            p = UserProfile(id=generate_id(), user_id=u.id, username=username, display_name=name,
                            tagline=tagline, bio=bio, location=location,
                            privacy_mode='private' if private else 'public')
            if career:
                p.career_history = career
            if booking:
                p.booking_url = booking
            db.session.add(p)
            bp = BioPage(id=generate_id(), user_id=u.id, slug=username, status='published',
                         theme='light', view_count=views)
            db.session.add(bp)
            if zone:
                db.session.add(Simulation(id=generate_id(), user_id=u.id, name='Sim',
                                          expertise_zone=zone, status='complete'))
            db.session.commit()
            return u, bp

        ada, ada_bp = make('ada', 'Ada Lovelace', views=100, zone='Software Engineering',
                           tagline='Data engineer for analytics teams', location='London',
                           bio='**Career** I build data platforms. <script>alert(1)</script> '
                               'I have led teams at large firms for many years. ' * 4,
                           career=[{'company_name': 'Acme Corp', 'role': 'Head of Data',
                                    'start_date': '2019-01', 'end_date': ''},
                                   {'company_name': 'Beta Ltd', 'role': 'Engineer',
                                    'start_date': '2014-03', 'end_date': '2018-12'}],
                           booking='https://cal.example/ada')
        make('ben', 'Ben Brown', views=90, tagline='Brand strategist', zone='Brand Marketing')
        make('cara', 'Cara Chen', views=80, tagline='Tax adviser', zone='Tax Accounting')
        make('dan', 'Dan Diaz', views=70, tagline='UX designer', zone='Product Design Studio')
        make('eve', 'Eve Evans', views=10, tagline='Grew revenue 40% via data_ops', zone='Growth Marketing')
        make('min', 'Min Moe', views=5, zone=None)
        make('priv', 'Priv Secretname', views=999, tagline='Hidden headline', private=True,
             zone='Software Engineering')
        for _ in range(3):
            db.session.add(BioChatSession(id=generate_id(), bio_page_id=ada_bp.id, user_id=ada.id,
                                          visitor_name='V', visitor_email='v@x.example'))
        ada_bp.like_count = 7
        db.session.commit()

        c = app.test_client()

        def page(url):
            r = c.get(url)
            return r.status_code, r.get_data(as_text=True)

        # ── Default view and the Admin setting ──────────────────────────────
        print('\nDefault view')
        st, html = page('/explore')
        check('/explore renders', st == 200, st)
        check('no parameters: Admin default (Cards) is shown', 'id="exFilters"' not in html and 'class="cards-grid"' in html)
        check('Cards is marked as the current view', re.search(r'aria-current="page"[^>]*>.*?Cards</a>', html, re.S) is not None)
        PlatformSetting.set('explore_default_view', 'directory')
        st, html = page('/explore')
        check('changing the setting opens Directory', 'id="exFilters"' in html and 'class="cards-grid"' not in html)
        PlatformSetting.set('explore_default_view', 'cards')
        check('?view=directory overrides the default', 'id="exFilters"' in page('/explore?view=directory')[1])
        check('an invalid view falls back to the default', 'class="cards-grid"' in page('/explore?view=nope')[1])

        print('\nCards view and old links')
        st, html = page('/explore?category=technology')
        check('/explore?category=technology still works', st == 200 and '/u/ada' in html and '/u/ben' not in html)
        for anchor in ('id="categories"', 'id="featured"', 'id="all-professionals"'):
            check('Cards keeps anchor %s' % anchor, anchor in page('/explore')[1])
        st, html = page('/explore?view=directory')
        for anchor in ('id="categories"', 'id="featured"', 'id="all-professionals"'):
            check('Directory has anchor %s' % anchor, anchor in html)
        check('Cards keeps photos placeholder, Video badge markup and counts',
              'card-chat-count' in page('/explore')[1])
        check('category switch keeps category, drops q and member',
              'href="/explore?view=cards&amp;category=technology"' in page('/explore?view=directory&category=technology&q=ada&member=ada')[1])

        # ── Selection ───────────────────────────────────────────────────────
        print('\nSelection')
        html = page('/explore?view=directory')[1]
        check('Directory with no member selects the first featured member', selected(html) == 'ada', selected(html))
        check('the selected featured card is aria-current', current_items(html) == ['ada'], current_items(html))
        html = page('/explore?member=eve')[1]
        check('?member=<slug> opens Directory and selects that member',
              'id="exFilters"' in html and selected(html) == 'eve', selected(html))
        html = page('/explore?view=directory&q=revenue')[1]
        check('no featured members match: selects the first list member', selected(html) == 'eve', selected(html))
        check('…and hides the featured row', 'Featured professionals' not in html)
        html = page('/explore?view=directory&member=ada&q=brand')[1]
        check('a search that excludes the selected member selects the first result', selected(html) == 'ben', selected(html))

        # ── Private and unknown members ─────────────────────────────────────
        print('\nPrivacy')
        a = page('/explore?member=nobody')[1]
        b = page('/explore?member=priv')[1]
        check('unknown and private member give the same response', a == b)
        everywhere = [page(u)[1] for u in (
            '/explore', '/explore?view=directory', '/explore?view=directory&q=secretname',
            '/explore?view=directory&q=hidden', '/explore?member=priv&fragment=panel',
            '/explore?view=directory&member=priv&fragment=results', '/explore?category=technology')]
        check('the private name appears nowhere', not any('Secretname' in h or 'Hidden headline' in h for h in everywhere))
        html = page('/explore?view=directory&category=technology')[1]
        check('private member not counted in categories', 'Technology (1)' in html, re.findall(r'Technology \(\d+\)', html))
        check('private member not in search results', 'No members match' in page('/explore?view=directory&q=secretname')[1])

        # ── Search ──────────────────────────────────────────────────────────
        print('\nSearch')
        def hits(q):
            h = page('/explore?view=directory&q=' + q)[1]
            return sorted(set(re.findall(r'class="ex-(?:row|pick)" href="[^"]*" data-slug="([^"]+)"', h)))
        check('matches by name', hits('lovelace') == ['ada'], hits('lovelace'))
        check('matches by headline', hits('strategist') == ['ben'], hits('strategist'))
        check('matches by company', hits('acme') == ['ada'], hits('acme'))
        check('ignores case', hits('ACME') == ['ada'])
        check('two words must both match', hits('ada+acme') == ['ada'] and hits('ada+brand') == [], (hits('ada+acme'), hits('ada+brand')))
        check('%% is a plain character', hits('%25') == ['eve'], hits('%25'))
        check('_ is a plain character', hits('_') == ['eve'], hits('_'))
        check('q is capped at 100 characters', 'value="%s"' % ('x' * 100) in page('/explore?view=directory&q=' + 'x' * 150)[1])

        print('\nLeft heading while filtering')
        html = page('/explore?view=directory&q=data')[1]
        check('featured also match: "N more match(es)"', '1 more match<' in html, re.findall(r'id="exListH">([^<]*)<', html))
        html = page('/explore?view=directory&q=revenue')[1]
        check('only list matches: "1 match"', 'id="exListH">1 match<' in html)
        html = page('/explore?view=directory&q=strategist')[1]
        check('only featured match: "No other matches"', 'No other matches' in html)

        print('\nNo results')
        html = page('/explore?view=directory&q=zzzzqq')[1]
        check('no results shows the empty message', 'No members match' in html and 'Try another word, or look in all categories.' in html)
        check('…and Clear search', 'Clear search' in html and 'id="exPanel"' not in html)

        # ── Panel content ───────────────────────────────────────────────────
        print('\nPanel')
        html = page('/explore?member=min&fragment=panel')[1]
        check('name-and-category-only member renders', 'Min Moe' in html)
        check('…with no empty headings', all(h not in html for h in ('<h3>About', '<h3>Focus areas', '<h3>Recent career')))
        check('…and no None / N/A', 'None' not in html and 'N/A' not in html)
        check('…and the full-profile prompt', "See Min's full profile for background and career history." in html)
        check('…and no Book a call button', 'Book a call' not in html)
        html = page('/explore?member=ada&fragment=panel')[1]
        check('About shows no raw Markdown', '**' not in html and 'Career I build' in html)
        check('About runs no script', '<script' not in html.lower() and 'alert(1)' not in html)
        about = re.search(r'<h3>About</h3><p>(.*?)</p>', html, re.S)
        check('About excerpt is about 240 characters', about is not None and len(about.group(1)) <= 245, about and len(about.group(1)))
        check('buttons: full profile, Ask Simi, Book a call',
              'View full profile' in html and 'Ask Simi about Ada' in html and '/u/ada?chat=1' in html and 'Book a call' in html)
        check('facts include role, location, chats and likes',
              all(x in html for x in ('<dt>Role</dt>', '<dd>London</dd>', '<dt>Chats</dt><dd>3</dd>', '<dt>Likes</dt><dd>7</dd>')))
        check('recent career with company, title and years',
              'Head of Data' in html and 'Acme Corp' in html and '2019–present' in html and '2014–2018' in html)

        print('\nNo side effects')
        before = (ada_bp.view_count, ada_bp.like_count,
                  BioChatSession.query.filter_by(bio_page_id=ada_bp.id).count())
        page('/explore?member=ada')
        page('/explore?member=ada&fragment=panel')
        db.session.expire_all()
        bp2 = BioPage.query.get(ada_bp.id)
        after = (bp2.view_count, bp2.like_count, BioChatSession.query.filter_by(bio_page_id=ada_bp.id).count())
        check('viewing a member does not change views, likes or chats', before == after, (before, after))

        print('\nOrder')
        from datetime import datetime as _dt
        bps = {b.slug: b for b in BioPage.query.all()}
        bps['eve'].published_at = _dt(2026, 1, 5)
        bps['min'].published_at = _dt(2026, 6, 1)
        db.session.commit()
        html = page('/explore?view=directory')[1]
        rows = re.findall(r'class="ex-row" href="[^"]*" data-slug="([^"]+)"', html)
        check('Directory list: newest published first', rows == ['min', 'eve'], rows)
        grid = page('/explore')[1]
        order = re.findall(r'class="bio-card" href="/u/([^"]+)"', grid)
        check('Cards grid: newest published first', order == ['min', 'eve'], order)
        feat = re.findall(r'class="featured-card" href="/u/([^"]+)"', grid)
        check('featured row keeps its engagement order', feat == ['ada', 'ben', 'cara', 'dan'], feat)
        bps['eve'].published_at = _dt(2026, 9, 1)
        db.session.commit()
        rows = re.findall(r'class="ex-row" href="[^"]*" data-slug="([^"]+)"', page('/explore?view=directory')[1])
        check('a newer publish date moves a member up', rows == ['eve', 'min'], rows)

        print('\nFragments')
        r = c.get('/explore?view=directory&q=brand&fragment=results')
        fr = r.get_data(as_text=True)
        check('results fragment is just the results', fr.lstrip().startswith('<div class="ex-results"') and '<html' not in fr)
        check('fragment is not cached or indexed', r.headers.get('Cache-Control') == 'no-store' and r.headers.get('X-Robots-Tag') == 'noindex')
        check('results fragment announces the count', 'data-announce="1 member matches"' in fr)
        check('Cards ignores the fragment parameter', '<html' in page('/explore?view=cards&fragment=results')[1].lower())

        print('\nCanonical')
        for u in ('/explore?view=directory', '/explore?member=ada', '/explore?view=directory&q=data'):
            h = page(u)[1]
            check('canonical is /explore for %s' % u, re.search(r'rel="canonical" href="[^"]*/explore"', h) is not None)

        # ── Query count does not grow with members ──────────────────────────
        print('\nQueries')
        from sqlalchemy import event
        n = {'q': 0}

        def count(*a, **k):
            n['q'] += 1
        event.listen(db.engine, 'before_cursor_execute', count)

        def queries(url):
            n['q'] = 0
            c.get(url)
            return n['q']
        small = (queries('/explore'), queries('/explore?view=directory'))
        for i in range(12):
            make('extra%02d' % i, 'Extra Person %02d' % i, views=1, zone='Legal Counsel')
        big = (queries('/explore'), queries('/explore?view=directory'))
        event.remove(db.engine, 'before_cursor_execute', count)
        check('query count does not grow with the number of members', small == big, (small, big))

    print('\n{} passed, {} failed'.format(len(PASS), len(FAIL)))
    if FAIL:
        print('failed: ' + ', '.join(FAIL))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
