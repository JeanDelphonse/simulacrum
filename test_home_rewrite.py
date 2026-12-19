"""Homepage rewrite (Dec 2026): the page a first-time visitor sees.

Checks the section order and copy, that the removed blocks are gone, that the
price and the partner share come from Admin (never hardcoded), that every
button and link resolves, that the testimonial slot follows approved feedback,
the honesty rules for agent copy, /methodology, and the one line on /partners.

    python test_home_rewrite.py
"""
import os
import re
import sys
from datetime import datetime

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app                                    # noqa: E402
from app.extensions import db                                 # noqa: E402
from utils.id_gen import generate_id                          # noqa: E402

PASS, FAIL = [], []
ROOT = os.path.dirname(os.path.abspath(__file__))


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def text_of(html):
    html = re.sub(r'(?is)<(style|script)\b.*?</\1>', ' ', html)
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', html)).replace('&#39;', "'").replace('&amp;', '&')


def section(html, sid):
    i = html.find('id="%s"' % sid)
    return html[i:html.find('</section>', i)] if i >= 0 else ''


def main():
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', PLAYBOOK_URL='https://www.amazon.com/dp/EXAMPLE')
    with app.app_context():
        db.create_all()
        from app.blueprints.pages import routes as pages_routes
        from app.models.feedback import UserFeedback
        from app.models.platform_settings import PlatformSetting
        from app.models.user import User
        from app.services import legal_text

        def fresh():
            pages_routes._landing_cache['data'] = None
            return client.get('/').get_data(as_text=True)

        client = app.test_client()
        from flask import g
        _get = client.get
        client.get = lambda *a, **k: (g.pop('_login_user', None), _get(*a, **k))[1]   # no cached login between requests
        PlatformSetting.set('simulation_price', '16700')
        db.session.commit()

        print('\n1. Page order and copy')
        r = client.get('/')
        page = r.get_data(as_text=True)
        text = text_of(page)
        check('the home page renders', r.status_code == 200, r.status_code)
        order = ['id="top"', 'id="problem"', 'id="how"', 'id="plan"', 'id="trust"', 'id="pricing"', 'id="faq"',
                 'id="begin"', 'id="alsoH"']
        pos = [page.find(x) for x in order]
        check('sections in order: hero, problem, how it works, what you get, trust, pricing, FAQ, final CTA, Also for',
              all(p > 0 for p in pos) and pos == sorted(pos), pos)
        footer_at = page.find('<footer class="pf"')
        check('the "Also for" strip sits right above the existing footer', 0 < pos[-1] < footer_at)
        for s in ('For professionals after a layoff, or planning to go independent',
                  'Your next 24 months, mapped out before you live them.',
                  'Upload your resume. SimiSI shows what you could realistically earn from consulting, speaking, '
                  'courses and more, and which step to take first. Then AI helps you take it.',
                  'Free to start. No credit card. Takes about 3 minutes.',
                  "You have years of experience. You don't have a plan.",
                  'What am I actually worth on my own?', 'Where do I even start?',
                  "I don't have time to build all of it.",
                  'From resume to first paying client, in three steps',
                  'Your plan includes', '24-month income plan', 'Your first 5 steps', 'Free professional bio page',
                  'Skills map', 'Sample plan: senior program manager, 15 years, laid off in 2026',
                  'You stay in charge', 'Every action is logged.', 'Your money never moves.', 'Honest numbers.',
                  'Built by JD Delphonse', 'Start free. Pay once if you want the full plan.',
                  'Who is this for?', 'Is this financial advice?', 'Do I need a business already?',
                  'What do the AI assistants actually do?', 'Is it a subscription?',
                  'See where your experience can take you.', 'Employers and HR', 'Coaches and advisors'):
            check('copy: "%s"' % s[:60], s in text)
        hero = page[page.find('id="top"'):page.find('id="problem"')]
        check('hero visual is a plan card labelled Example, with a First step item (no chart)',
              'class="hp-card"' in hero and '>Example<' in hero and 'Months 1–6' in hero and 'First step' in hero
              and '<svg id="svg"' not in page and 'id="legend"' not in page)
        check('the faint mascot background stays in the hero', '<header class="hero has-mascot-bg" id="top">' in page
              and 'class="mascot-bg"' in hero)
        how = section(page, 'how')
        check('the onboarding video stays: 60s loop beside How it works, full walkthrough in a dialog',
              'id="heroVideo"' in how and 'simisi_onboarding_60s.mp4' in how and 'id="fullVideoModal"' in page
              and 'simisi_onboarding_full.mp4' in page and 'id="fullVideoBtn"' in hero)
        sample = page[page.find('class="hp-sample"'):page.find('</details>', page.find('class="hp-sample"'))]
        check('the sample plan is a closed expander marked Example, three columns',
              '<details class="hp-sample">' in page and '>Example<' in sample and sample.count('class="hp-when"') == 3)

        print('\n2. Removed from the home page')
        main_part = page[page.find('class="ss-subnav"'):page.find('<footer class="pf"')]   # not the menus or footer
        for gone, needle in (('five-layer hero chart', 'class="strata'), ('"49 AI agents" language', ' agents that act'),
                             ('agent count headline', '49 AI agents'), ('SME Console block', 'SME Console'),
                             ('case studies', 'id="sims"'), ('use-case links', '/samples/'), ('startup track examples', 'Startups on SimiSI'),
                             ('book promo banner', 'Playbook is out'), ('book promo block', 'id="playbook"'),
                             ('stat line', 'simulations run so far'), ('ratings line', 'average rating'),
                             ('People strip', 'People on SimiSI'), ('Enterprise tier', 'Bulk seat licensing')):
            check('gone: %s' % gone, needle.lower() not in main_part.lower())
        check('the section bar follows the new page', re.findall(r'class="ss-subnav".*?</nav>', page, re.S) and
              re.findall(r'href="#([\w-]+)"', re.findall(r'class="ss-subnav".*?</nav>', page, re.S)[0])
              == ['how', 'plan', 'pricing', 'faq'])

        print('\n3. Buttons and links')
        plan_hrefs = re.findall(r'<a class="btn[^"]*" href="([^"]+)">See my plan</a>', page)
        check('every "See my plan" goes to sign-up (the simulation start flow) for visitors',
              len(plan_hrefs) >= 4 and set(plan_hrefs) == {'/register'}, plan_hrefs)
        bio = re.findall(r'href="([^"]+)">\s*Start with a free bio page', page)
        check('"Start with a free bio page" goes to the bio page sign-up', bio and set(bio) == {'/register'}, bio)
        check('"Or start with a free bio page" under the final CTA',
              'Or <a class="link" href="/register">start with a free bio page</a>' in page)
        local = sorted({h.split('#')[0] for h in re.findall(r'href="(/[^"]*)"', page)} - {''})
        bad = []
        for h in local:
            code = client.get(h).status_code
            if code not in (200, 301, 302):
                bad.append((h, code))
        check('every local link on the page resolves (no 404/500)', not bad and len(local) > 10, bad or local)
        also = page[page.find('id="alsoH"'):page.find('</aside>')]
        check('"Also for" links: Transition Package, /partners, the Playbook',
              all(x in also for x in ('href="/transition-package"', 'href="/partners"',
                                      'href="https://www.amazon.com/dp/EXAMPLE"')))
        check('...Founders is hidden while the Founder Track is off (no 404 link)', 'href="/founder"' not in also)
        from app.services import founder_feature
        admin = User(id=generate_id(), email='admin@example.com', full_name='Ada Admin', password_hash='x',
                     is_admin=True, email_verified=True)
        db.session.add(admin)
        db.session.commit()
        founder_feature.set_mode('founder_track', 'on', admin.id)
        on = fresh()
        also_on = on[on.find('id="alsoH"'):on.find('</aside>')]
        check('...and links /founder once the track is on', 'href="/founder"' in also_on
              and client.get('/founder').status_code == 200)
        check('the methodology link resolves', 'href="/methodology"' in page and client.get('/methodology').status_code == 200)

        print('\n4. Numbers come from Admin')
        tier = page[page.find('class="tier feature"'):page.find('class="price-note"')]
        check('the full plan shows the Admin price ($167)', '<div class="amt">$167</div>' in tier, tier[:300])
        PlatformSetting.set('simulation_price', '9900')
        db.session.commit()
        page = fresh()
        tier = page[page.find('class="tier feature"'):page.find('class="price-note"')]
        check('...and follows a change in Admin -> Pricing ($99)', '<div class="amt">$99</div>' in tier and '$167' not in page)
        check('the FAQ quotes the same price', 'one-time payment of $99' in text_of(page))
        src = open(os.path.join(ROOT, 'app', 'templates', 'landing.html'), encoding='utf-8').read()
        body_src = re.sub(r'(?is)<(style|script)\b.*?</\1>', ' ', src)
        prices = [m.group(0) for m in re.finditer(r'\$\d[\d,]*(?:\.\d+)?', body_src)
                  if not body_src[m.end():m.end() + 1] == 'K']
        check('no price literal in landing.html (only the $xK example ranges)', not prices, prices)
        check('the partner share comes from the setting (default 20%)', 'earn 20% when they use it' in text_of(page))
        PlatformSetting.set('partner_commission_rate', '0.35')
        db.session.commit()
        check('...35% when Admin sets 0.35', 'earn 35% when they use it' in text_of(fresh()))
        PlatformSetting.set('partner_commission_rate', '0.125')
        db.session.commit()
        check('...and 12.5% stays exact', 'earn 12.5% when they use it' in text_of(fresh()))

        print('\n5. Trust, testimonial and disclaimers')
        page = fresh()
        check('no testimonial slot while there are no approved testimonials', 'class="hp-voice"' not in page)
        u = User(id=generate_id(), email='quote@example.com', full_name='Dana Rivers', password_hash='x',
                 email_verified=True, onboarding_completed_at=datetime.utcnow())
        db.session.add(u)
        db.session.add(UserFeedback(user_id=u.id, star_rating=5, outcome_text='Signed two clients',
                                    quote_text='I had my first paid client within a month.', status='approved',
                                    approved_at=datetime.utcnow(), is_featured=True,
                                    expertise_zone_snapshot='Program management'))
        db.session.commit()
        page = fresh()
        voice = section(page, 'trust')
        check('an approved testimonial fills the slot (name, area, one sentence) with the earnings disclaimer',
              'class="hp-voice"' in voice and 'I had my first paid client within a month.' in voice
              and 'Program management' in voice and legal_text.get('typical_results') in voice)
        text = text_of(page)
        check('examples carry the illustrative and estimate labels',
              legal_text.get('illustrative_label') in text and legal_text.get('estimate_label') in text)
        check('agents never trade or move money (same meaning as before)', legal_text.get('l5_note_short') in text
              and "SimiSI doesn't trade, invest or transfer funds." in text)
        check('not financial advice; ranges, not guarantees',
              "No. It's a planning tool. Plans show estimated ranges, not a guarantee." in text)

        print('\n6. Copy honesty (owner decision 2026-10-29)')
        for claim in ('nothing goes out without your', 'approve everything', 'You approve every draft',
                      'You approve before anything is sent', 'from your own account', 'never ours'):
            check('does not claim "%s"' % claim, claim.lower() not in text.lower())
        check('says what is true: channels you switch on, a switched-off channel waits for your okay',
              'send only on the channels you switch on' in text and 'waits for your okay' in text)

        print('\n7. Signed in')
        with client.session_transaction() as s:
            s['_user_id'], s['_fresh'] = u.id, True
        page = client.get('/').get_data(as_text=True)
        plan_hrefs = re.findall(r'<a class="btn[^"]*" href="([^"]+)">See my plan</a>', page)
        check('members without a resume: "See my plan" goes to /resumes to upload one',
              plan_hrefs and set(plan_hrefs) == {'/resumes'}, plan_hrefs)
        from app.models.resume import Resume
        from datetime import timedelta
        old_r = Resume(user_id=u.id, label='Old resume', source='upload', created_at=datetime.utcnow() - timedelta(days=9))
        new_r = Resume(user_id=u.id, label='New resume', source='upload', created_at=datetime.utcnow())
        other = User(id=generate_id(), email='other@example.com', full_name='Other Person', password_hash='x',
                     email_verified=True)
        db.session.add_all([old_r, new_r, other])
        db.session.flush()
        db.session.add(Resume(user_id=other.id, label='Someone else', source='upload',
                              created_at=datetime.utcnow() + timedelta(days=1)))
        db.session.commit()
        page = client.get('/').get_data(as_text=True)
        plan_hrefs = re.findall(r'<a class="btn[^"]*" href="([^"]+)">See my plan</a>', page)
        check('members with resumes: every "See my plan" goes to their most recent one (/resumes/<id>)',
              plan_hrefs and set(plan_hrefs) == {'/resumes/%s' % new_r.id}, plan_hrefs)
        check('...the section bar button too', 'href="/resumes/%s">See my plan' % new_r.id in
              re.findall(r'class="ss-subnav".*?</nav>', page, re.S)[0])
        check('...and the link opens their resume page', client.get('/resumes/%s' % new_r.id).status_code == 200)
        mp = client.get('/methodology').get_data(as_text=True)
        mhrefs = re.findall(r'<a class="btn[^"]*" href="([^"]+)">See my plan</a>', mp)
        check('/methodology: members\' "See my plan" (bar and page) goes to the latest resume too',
              len(mhrefs) == 2 and set(mhrefs) == {'/resumes/%s' % new_r.id}, mhrefs)
        check('members: no sign-up link; the dashboard instead', 'Start with a free bio page' not in page
              and 'Go to your dashboard' in page)
        with client.session_transaction() as s:
            s.pop('_user_id', None)

        print('\n8. /methodology, /partners, sitemap')
        m = client.get('/methodology').get_data(as_text=True)
        check('/methodology shows the five layers from agents.json', 'The SimiSI five-layer model' in m
              and m.count('<details class="layer"') == 5 and 'Why the layers run in order' in m)
        check('/methodology carries the five-layer chart (the old home hero), labelled illustrative',
              'id="chart"' in m and '<svg id="svg"' in m and 'id="legend"' in m and 'js/layer_chart.js' in m
              and 'Illustrative. In your simulation every figure is a range' in m)
        names = re.search(r'window.LAYER_NAMES = (\[.*?\]);', m)
        check('...with the layer names from agents.json', names is not None and 'Active Income' in names.group(1)
              and names.group(1).count('"') == 10, names.group(1) if names else None)
        bar = re.findall(r'class="ss-subnav".*?</nav>', m, re.S)
        check('/methodology has the section bar: Sample simulation, The layers, Agents at work, Why in order, Ranges, not promises',
              bar and re.findall(r'href="#([\w-]+)"', bar[0]) == ['chart', 'model', 'agents', 'order', 'ranges']
              and all('id="%s"' % a in m for a in ('chart', 'model', 'agents', 'order', 'ranges'))
              and 'href="/register">See my plan' in bar[0] and 'class="ss-has-subnav"' in m)
        vids = re.findall(r'data-av-src="([^"]+)"', m)
        stems = ('ALL_Five_Layers', 'L1_Active', 'L2_Leveraged', 'L3_Productized', 'L4_Automated', 'L5_Wealth')
        check('/methodology: Agents at work shows only the all-layers video; each layer video is in its own layer, once',
              len(vids) == 6 and all(sum(s in x for x in vids) == 1 for s in stems)
              and 'simisi_agents_ALL_Five_Layers.mp4' in m and m.count('class="av-tile') == 1, vids)
        check('...every video and poster it points at exists in app/static/media',
              all(os.path.exists(os.path.join('app', 'static', 'media', 'simisi_agents_%s.%s' % (s, e))) for s in stems for e in ('mp4', 'jpg')))
        check('...with the AI-generated characters note and one shared player dialog',
              'Characters are fictional and AI-generated' in m and m.count('<dialog class="av-modal"') == 1)
        check('the chart script is on /methodology only, not the home page',
              'layer_chart.js' not in client.get('/').get_data(as_text=True))
        p = text_of(client.get('/partners').get_data(as_text=True))
        check('/partners: the one line under the headline',
              "SimiSI turns a client's resume into a 24-month income plan they can act on." in p)
        check('the sitemap lists /methodology', 'https://simisi.io/methodology' in client.get('/sitemap.xml').get_data(as_text=True))

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    for label in FAIL:
        print('FAILED: ' + label)
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
