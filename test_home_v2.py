"""Home page v2 (HOME_V2_PLAN.md): the checks the rebuild adds on top of
test_home_rewrite.py and test_site_pricing.py.

  1. Menu bar, sub-menu bar and footer are unchanged (pre-change snapshots in
     test_fixtures/home_v2/); the footer differs only by "People on SimiSI".
  2. One <h1>; every in-page anchor has a target.
  3. Compliance lines.
  4. Prices from Admin: regular, launch special on/off, Admin label, paywall off,
     pricing unavailable. Partner share from the setting.
  5. Settings drive the minutes figures.
  6. Every CTA and Who it's for card resolves; Founder card follows the gate.
  7. Members' links.
  8. The mascot under the white page: decorative, never clickable, still under reduced motion.

    python test_home_v2.py
"""
import os
import re
import sys
from datetime import datetime, timedelta

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app                                    # noqa: E402
from app.extensions import db                                 # noqa: E402
from utils.id_gen import generate_id                          # noqa: E402

PASS, FAIL = [], []
ROOT = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(ROOT, 'test_fixtures', 'home_v2')


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)[:400]) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def text_of(html):
    html = re.sub(r'(?is)<(style|script)\b.*?</\1>', ' ', html)
    return (re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', html)).replace('&#39;', "'").replace('&amp;', '&')
            .replace('&#34;', '"').replace('&quot;', '"'))


def norm(s):
    return s.replace('\r\n', '\n').strip()


def blocks(page):
    """Same extraction as the fixture capture: menu (+ drawer), sub-menu, footer."""
    nav = page[page.index('<nav class="ss-nav'):page.index('</nav>', page.index('id="ssDrawer"')) + 6]
    i = page.index('<nav class="ss-subnav"')
    sub = page[i:page.index('</nav>', i) + 6]
    foot = page[page.index('<footer class="pf">'):page.index('</footer>') + 9]
    return {'menu': nav, 'subnav': sub, 'footer': foot}


def fixture(name):
    return norm(open(os.path.join(FIX, name + '.html'), encoding='utf-8').read())


def full_card(page):
    i = page.find('hm-tier--full')
    return page[i:page.find('</section>', i)]


def main():
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')
    with app.app_context():
        db.create_all()
        from flask import g
        from app.blueprints.pages import routes as pages_routes
        from app.models.discount import SimulationDiscount
        from app.models.feedback import UserFeedback
        from app.models.platform_settings import PlatformSetting
        from app.models.user import User
        from app.services import founder_feature, legal_text, sim_page_config

        client = app.test_client()
        _get = client.get
        client.get = lambda *a, **k: (g.pop('_login_user', None), _get(*a, **k))[1]

        def fresh():
            pages_routes._landing_cache['data'] = None
            return client.get('/').get_data(as_text=True)

        admin = User(id=generate_id(), email='admin@example.com', full_name='Ada Admin', password_hash='x',
                     is_admin=True, email_verified=True)
        db.session.add(admin)
        db.session.commit()

        print('\n1. Menu bar, sub-menu bar and footer unchanged')
        r = client.get('/')
        page = r.get_data(as_text=True)
        check('the home page renders', r.status_code == 200, r.status_code)
        b = blocks(page)
        check('menu bar (and drawer) is byte-for-byte the pre-change snapshot', norm(b['menu']) == fixture('menu'))
        check('sub-menu bar is byte-for-byte the pre-change snapshot', norm(b['subnav']) == fixture('subnav'))
        people = '<li><a href="/explore">People on SimiSI</a></li>'
        check('footer: "People on SimiSI" added to Company', people in b['footer'])
        check('...and otherwise identical to the pre-change snapshot (colours and links included)',
              re.sub(r'\s*' + re.escape(people), '', norm(b['footer'])) == fixture('footer'))
        company = b['footer'][b['footer'].find('>Company<'):]
        company = company[:company.find('</ul>')]
        check('...placed in the Company column', people in company)
        check('the people directory it points at resolves', client.get('/explore').status_code == 200)

        print('\n2. Structure')
        check('exactly one <h1>', len(re.findall(r'<h1[\s>]', page)) == 1)
        from app.services import home_page
        h1 = re.search(r'<h1([^>]*)>(.*?)</h1>', page, re.S)
        check('the H1 text content equals the stored headline (words wrapped for the mascot ride)',
              h1 and text_of(h1.group(2)).strip() == home_page.HEADLINE
              and 'aria-label="%s"' % home_page.HEADLINE in h1.group(1)
              and h1.group(2).count('class="warp"') == len(home_page.HEADLINE.split()), h1.group(0)[:300] if h1 else None)
        check('...each word carries its --k / --d from the map (e.g. "before" 1 / 1, "Your" 0.1 / -1)',
              '<span class="warp" style="--k:1;--d:1">before</span>' in page
              and '<span class="warp" style="--k:0.1;--d:-1">Your</span>' in page)
        check('...a changed headline still renders word for word (unknown words get the default)',
              [w['word'] for w in home_page.headline_words('A brand new line.')] == ['A', 'brand', 'new', 'line.']
              and home_page.headline_words('Zebra')[0]['k'] == home_page.WARP_DEFAULT[0])
        check('the subheadline rides too (warp, --k .3, --d 1), text unchanged',
              '<p class="hm-lede warp" style="--k:.3;--d:1">Upload your resume. SimiSI shows what you could realistically earn' in page)
        ids = set(re.findall(r'\sid="([^"]+)"', page))
        anchors = set(re.findall(r'href="#([\w-]+)"', page))
        check('every in-page anchor has a target', anchors and anchors <= ids, sorted(anchors - ids))
        for a in ('how', 'plan', 'pricing', 'faq', 'model', 'top'):
            check('#%s exists' % a, a in ids)
        check('the sub-menu anchors are how / plan / pricing / faq',
              re.findall(r'href="#([\w-]+)"', b['subnav']) == ['how', 'plan', 'pricing', 'faq'])
        check('id="pricing" is on the price cards inside id="plan"',
              page.find('id="plan"') < page.find('id="pricing"') < page.find('</section>', page.find('id="plan"')))
        check('the FAQ has six questions as <details>, the first open',
              page[page.find('id="faq"'):].count('<details') == 6 and '<details open><summary>Who is this for?' in page)
        check('SEO: title and OG/Twitter follow the new H1, description kept',
              '<title>SimiSI: your next 21 days, mapped out before you live them</title>' in page
              and page.count('your next 21 days, mapped out before you live them') >= 3
              and re.search(r'<meta name="description" content="[^"]*after a layoff', page))
        check('no new third-party scripts', not re.findall(r'<script[^>]+src="https?://', page),
              re.findall(r'<script[^>]+src="(https?://[^"]+)"', page))
        check('no emoji icons', not re.search('[\U0001F300-\U0001FAFF☀-➿]', text_of(page)))

        print('\n3. Compliance lines')
        PlatformSetting.set('simulation_price', '16700')
        u = User(id=generate_id(), email='quote@example.com', full_name='Dana Rivers', password_hash='x',
                 email_verified=True, onboarding_completed_at=datetime.utcnow())
        db.session.add(u)
        db.session.add(UserFeedback(user_id=u.id, star_rating=5, outcome_text='Signed two clients',
                                    quote_text='Fictional test quote for the layout.', status='approved',
                                    approved_at=datetime.utcnow(), is_featured=True,
                                    expertise_zone_snapshot='Program management'))
        db.session.commit()
        page = fresh()
        text = text_of(page)
        hero = page[page.find('id="top"'):page.find('class="hm-aud"')]
        check('"Example figures" on the sample plan card', 'Example figures' in hero
              and legal_text.get('estimate_label') in text_of(hero))
        check('the composite-example line on the case study', legal_text.get('illustrative_label') in text)
        check('the testimonial carries the unpaid / most-members-earn-less line',
              'Fictional test quote' in text and legal_text.get('typical_results') in text
              and 'most members earn less' in text)
        check('"Not financial, legal or tax advice"', 'Not financial, legal or tax advice' in text)
        check('"Prices in US dollars, confirmed at checkout"', 'Prices in US dollars, confirmed at checkout' in text)
        check('the email-permission FAQ answer, verbatim',
              'Only on channels you allow. Outreach runs on your plan\'s email channel, which is on by default so '
              'your campaign can start; switch it off and every message waits for your okay.' in text)
        check('FAQ "Is this financial advice?" keeps the L5 note', legal_text.get('l5_note_short') in text)

        print('\n4. Prices and the partner share come from Admin')
        card = full_card(page)
        check('regular price: the Admin price only, no pill, no strikethrough',
              '<div class="hm-amt">$167</div>' in card and 'hm-pill-gold' not in card and '<s' not in card)
        check('"One-time payment" under the price', 'One-time payment' in card)
        free = page[page.find('<div class="hm-tier">'):page.find('hm-tier--full')]
        bullets = [text_of(x).strip() for x in re.findall(r'<li>(.*?)</li>', free)]
        check('the Free (bio page) card keeps all seven bullets, verbatim and in order (owner, 2026-12-30)',
              bullets == ['Professional page from your resume', 'Visitor assistant that answers questions for you',
                          'Lead capture', 'Listing in the SimiSI professionals directory',
                          'Free Founder Track preview of your startup idea',
                          'Eligibility to apply as a partner and earn commission', 'No credit card required'], bullets)
        db.session.add(SimulationDiscount(id=generate_id(), discount_percentage=50,
                                          start_at=datetime.utcnow() - timedelta(hours=1),
                                          end_at=datetime.utcnow() + timedelta(days=2), label=None,
                                          created_by=admin.id))
        db.session.commit()
        page = fresh()
        card = full_card(page)
        check('launch special on: "Launch special" pill, current price, original struck through',
              'class="hm-pill-gold">Launch special<' in card and '$83.50' in card
              and '<s class="hm-was"><span class="sr">Regular price </span>$167</s>' in card)
        check('...with the countdown hook carrying the end time', 'id="priceCountdown" data-expires="' in card)
        check('...and the FAQ quotes both from the same source', 'normally $167, now $83.50' in text_of(page))
        SimulationDiscount.query.update({'label': 'Founding members'})
        db.session.commit()
        check('an Admin label replaces "Launch special"',
              'class="hm-pill-gold">Founding members<' in full_card(fresh()))
        SimulationDiscount.query.delete()
        db.session.commit()
        card = full_card(fresh())
        check('launch special off: back to the regular price only', '<div class="hm-amt">$167</div>' in card
              and 'hm-pill-gold' not in card and '$83.50' not in card)
        from app.services import paywall
        real_on = paywall.members_on
        paywall.members_on = lambda: False
        card = full_card(fresh())
        paywall.members_on = real_on
        check('paywall off: the card says Free, no made-up price', '<div class="hm-amt">Free</div>' in card
              and '$167' not in card)
        import app.services.pricing_service as ps
        real = ps.get_current_price
        ps.get_current_price = lambda: (_ for _ in ()).throw(RuntimeError('db down'))
        card = full_card(fresh())
        ps.get_current_price = real
        check('pricing unavailable: "See price at checkout", no number', 'See price at checkout' in card
              and '$' not in text_of(card))
        for rate, shown in (('0.20', '20'), ('0.35', '35'), ('0.125', '12.5')):
            PlatformSetting.set('partner_commission_rate', rate)
            db.session.commit()
            check('partner card shows %s%% when the setting is %s' % (shown, rate),
                  'Partner program · %s%%' % shown in text_of(fresh()))
        src = ''.join(open(os.path.join(ROOT, 'app', 'templates', 'home', f), encoding='utf-8').read()
                      for f in os.listdir(os.path.join(ROOT, 'app', 'templates', 'home')))
        src = re.sub(r'style="[^"]*"', '', src)          # CSS geometry, not business values
        check('no price, commission or minutes literal in the home partials',
              not re.search(r'\$\d|\d+\s*%|about \d+ minutes|\d+-minute', src),
              re.findall(r'\$\d[\d,.]*|\d+\s*%|about \d+ minutes|\d+-minute', src))

        print('\n5. Settings drive the minutes')
        page = fresh()
        check('default: about 3 minutes, a 3-minute walkthrough',
              'about 3 minutes' in text_of(page) and 'Watch the 3-minute walkthrough' in text_of(page))
        sim_page_config.set('home_setup_minutes', 5, admin.id)
        sim_page_config.set('home_walkthrough_minutes', 4, admin.id)
        text = text_of(fresh())
        check('Admin values replace both (hero, closing)', text.count('about 5 minutes') >= 2
              and 'Watch the 4-minute walkthrough' in text and 'about 3 minutes' not in text)
        sim_page_config.set('home_setup_minutes', 3, admin.id)
        sim_page_config.set('home_walkthrough_minutes', 3, admin.id)
        check('both settings are on the Admin settings page',
              all(k in [r_['key'] for r_ in sim_page_config.rows()] for k in ('home_setup_minutes', 'home_walkthrough_minutes')))

        print('\n6. Links')
        page = fresh()
        aud = page[page.find('class="hm-aud"'):page.find('</nav>', page.find('class="hm-aud"'))]
        cards = re.findall(r'<a class="hm-aud-card([^"]*)" href="([^"]+)">', aud)
        check('Who it\'s for: professional (selected) -> #how, HR -> Transition Package, coach -> /partners',
              [c[1] for c in cards] == ['#how', '/transition-package', '/partners'] and 'is-selected' in cards[0][0]
              and sum('is-selected' in c[0] for c in cards) == 1, cards)
        founder_feature.set_mode('founder_track', 'on', admin.id)
        db.session.commit()
        page = fresh()
        aud = page[page.find('class="hm-aud"'):page.find('</nav>', page.find('class="hm-aud"'))]
        cards = re.findall(r'href="([^"]+)"', aud)
        check('Founder Track on: a fourth card "Founder Track · Own a venture" -> /founder, second',
              cards == ['#how', '/founder', '/transition-package', '/partners']
              and 'Founder Track · Own a venture' in text_of(aud), cards)
        local = sorted({h.split('#')[0] for h in re.findall(r'href="(/[^"]*)"', page)} - {''})
        bad = [(h, c) for h, c in ((h, client.get(h).status_code) for h in local) if c not in (200, 301, 302)]
        check('every local link resolves', not bad, bad)
        founder_feature.set_mode('founder_track', 'off', admin.id)
        db.session.commit()
        page = fresh()
        check('every "See my plan" (hero, how, pricing, closing, sub-menu) goes to sign-up for visitors',
              page.count('>See my plan</a>') >= 5 and set(re.findall(r'href="([^"]+)">See my plan</a>', page)) == {'/register'})
        check('every "Start with a free bio page" goes to sign-up',
              set(re.findall(r'href="([^"]+)">Start with a free bio page</a>', page)) == {'/register'})
        check('walkthrough buttons open the dialog (one dialog, buttons in hero and closing)',
              page.count('data-walkthrough') >= 2 and page.count('<dialog') == 1)
        how = page[page.find('id="how"'):page.find('</section>', page.find('id="how"'))]
        ill = how[how.find('hm-ill-bars'):how.find('</div>', how.find('hm-ill-bars'))]
        check('the step 2 illustration shows five bars, one per layer', ill.count('<span') == 5, ill)
        check('the methodology link is on the case study', 'href="/methodology"' in page[page.find('id="model"'):])

        print('\n7. Members')
        with client.session_transaction() as s:
            s['_user_id'], s['_fresh'] = u.id, True
        page = client.get('/').get_data(as_text=True)
        check('members: "See my plan" goes to /resumes, no sign-up button, a dashboard button',
              set(re.findall(r'href="([^"]+)">See my plan</a>', page)) == {'/resumes'}
              and 'Start with a free bio page' not in page and 'href="/dashboard">Go to your dashboard' in page)
        check('...menu still renders for members', '<nav class="ss-nav' in page and '<footer class="pf">' in page)
        with client.session_transaction() as s:
            s.pop('_user_id', None)

        print('\n8. The mascot under the white page')
        page = fresh()
        hero = page[page.find('id="top"'):page.find('class="hm-aud"')]
        stage = hero[hero.find('<div class="mascot-stage"'):hero.find('<div class="hm-wrap hm-hero-grid">')]
        check('sheet, mascot and veil in one aria-hidden stage, before the hero content',
              stage.startswith('<div class="mascot-stage" aria-hidden="true">')
              and stage.find('class="mascot-sheet"') < stage.find('class="mascot-bg"') < stage.find('class="mascot-veil"')
              and stage.count('<svg') == 1)
        css = open(os.path.join(ROOT, 'app', 'static', 'css', 'mascot_bg.css'), encoding='utf-8').read()
        v2 = open(os.path.join(ROOT, 'app', 'static', 'css', 'home_v2.css'), encoding='utf-8').read()
        check('pointer-events:none on the stage and every layer',
              re.search(r'\.mascot-stage\s*\{[^}]*pointer-events:\s*none', css)
              and re.search(r'\.mascot-stage > \*\s*\{[^}]*pointer-events:\s*none', css))
        check('layers at z-index 0, the hero content above at z-index 1',
              re.search(r'\.mascot-stage\s*\{[^}]*z-index:\s*0', css)
              and re.search(r'\.hm-hero-grid\s*\{[^}]*position: relative; z-index: 1;', v2))
        check('one shared 5 s loop for emerge, sheet, veil and warp',
              '--ml-loop: 5s;' in css and all('animation: ml-%s var(--ml-loop)' % k in css for k in ('emerge', 'sheet', 'veil', 'warp')))
        check('peak at 78%: mascot .68, veil .55, sheet 1',
              re.search(r'ml-emerge[^@]*78%\s*\{[^}]*opacity: \.68', css) and re.search(r'ml-veil[^@]*78%\s*\{ opacity: \.55', css)
              and re.search(r'ml-sheet[^@]*78%\s*\{[^}]*opacity: 1;', css))
        check('the mascot is whitened', 'filter: grayscale(1) contrast(.14) brightness(1.85)' in css)
        check('reduced motion stops every layer and the words',
              '@media (prefers-reduced-motion: reduce) {\n  .mascot-bg, .mascot-sheet, .mascot-veil, .has-mascot-bg .warp { animation: none; }' in css)
        check('under 900px every --k is halved', re.search(r'max-width: 900px\)\s*\{[^}]*--ml-ks: \.5', css))
        check('the page loads mascot_bg.css and home_v2.css', 'css/mascot_bg.css' in page and 'css/home_v2.css' in page)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    for label in FAIL:
        print('FAILED: ' + label)
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
