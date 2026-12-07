"""Startup page redesign (docs/startup-page-redesign-prompt.md, sql/089).

Switch off = the page renders exactly as before; sections hide when their data
is missing (no zeros, no placeholders); actual versus projected rendering; the
public versus investor view rule for the plan and projected tiles; the
consistency checks block publishing until fixed or confirmed; a projection
needs at least the configured number of assumptions; charts carry a text
alternative. In-memory SQLite; network blocked.

    python test_startup_page_v2.py
"""
import io
import os
import re
import sys
from datetime import datetime

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []
NEW_PY = ('app/services/startup_page_v2_service.py', 'app/services/startup_charts.py')


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail and not condition else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


FULL = {
    'why_now_line': 'EV sales doubled while renters lack chargers.', 'sectors': 'Climate, Mobility',
    'highlights': [{'source': 'ladder'}, {'source': 'founder', 'text': '3 landlord pilots'}],
    'bm_line': 'Landlords pay a monthly fee per charger.',
    'bm_metrics': {'price': {'value': '120', 'unit': 'month'}, 'gross_margin': {'value': '62'},
                   'ltv_cac': {'value': '4.2', 'is_projection': True}},
    'how_steps': [{'title': 'Install', 'line': 'We install chargers.'}, {'title': 'Charge', 'line': 'Renters plug in.'},
                  {'title': 'Earn', 'line': 'Landlords earn a share.'}],
    'actual_months': [{'month': '2026-%02d' % m, 'revenue': str(1000 * m), 'customers': str(m * 2)} for m in range(6, 12)],
    'projected_months': [{'month': '2026-12', 'revenue': '12000', 'customers': '24'},
                         {'month': '2027-06', 'revenue': '30000', 'customers': '60'}],
    'market': {'tam': {'customers': '2000000', 'price': '1440'}, 'sam': {'customers': '300000', 'price': '1440'},
               'som': {'customers': '6000', 'price': '1440'}},
    'comparison': {'criteria': ['Cost', 'Setup time', 'Renters can use'],
                   'alternatives': [{'name': 'Public stations', 'values': ['$$$', 'None', 'Yes']},
                                    {'name': 'Manual work today', 'values': ['$$', 'Months', 'Sometimes']}],
                   'startup': ['$', 'Days', 'Yes'], 'advantage': 'Exclusive landlord contracts.'},
    'assumptions': [{'kind': 'price', 'text': 'Fee per charger', 'price': '120', 'price_unit': 'month'},
                    {'kind': 'sales', 'text': 'Two sales reps from month 4'}],
    'milestone': {'month': '2027-03', 'text': 'Partner channel opens'},
}


def main():
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))

    print('\n1. New files are Python 3.9 safe')
    missing = [f for f in NEW_PY
               if 'from __future__ import annotations' not in io.open(os.path.join(ROOT, f), encoding='utf-8').read()]
    check('new services have "from __future__ import annotations"', not missing, missing)

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False)
    from app.services import email_service
    email_service._send = lambda *a, **k: None

    with app.app_context():
        db.create_all()
        from flask import g, render_template
        from app.models.founder import StartupPageV2, StartupPageMonth
        from app.models.user import User
        from app.services import founder_config, founder_feature, founder_ventures
        from app.services import startup_page_service as sps
        from app.services import startup_page_v2_service as v2s
        from app.blueprints.startup.routes import render_page
        now = datetime.utcnow()

        def user(email, admin=False):
            u = User(id=generate_id(), email=email, full_name=email.split('@')[0].title(), password_hash='x',
                     is_admin=admin, email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            db.session.commit()
            return u

        admin, owner, other = user('admin@x.com', True), user('owner@x.com'), user('other@x.com')
        A_ID, O_ID, X_ID = admin.id, owner.id, other.id
        founder_feature.set_mode('founder_track', 'on', A_ID)
        v = founder_ventures.create_venture(db.session.get(User, O_ID), 'PZE Charging', 'Curbside EV charging', 'seed')
        v.paid_at, v.rung = now, 3
        page = sps.ensure_page(v)
        page.status, page.name_check, page.published_at = 'published', 'clear', now
        page.problem = 'Renters cannot charge at home. They wait at stations.'
        page.solution = 'Curbside chargers leased to landlords.'
        db.session.commit()
        V, SLUG = v.id, page.slug
        client = app.test_client()
        for verb in ('get', 'post', 'put'):
            orig = getattr(client, verb)
            setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

        def login(uid):
            with client.session_transaction() as s:
                s.clear()
                if uid:
                    s['_user_id'], s['_fresh'] = uid, True

        def public():
            login(None)
            return client.get('/startup/%s' % SLUG).get_data(as_text=True)

        print('\n2. Switch off: the page renders exactly as before')
        check('the switch defaults to off', founder_feature.mode('founder_startup_v2') == 'off')
        html = public()
        with app.test_request_context('/startup/%s' % SLUG):
            g.pop('_login_user', None)
            from app.services import bio_seo
            ctx = sps.public_context(page)
            seo = {'title': '%s - %s | SimiSI startup page' % (ctx['name'], ctx['one_liner']),
                   'description': (ctx['one_liner'])[:160], 'canonical': '%s/startup/%s' % (bio_seo.canonical_origin('http://localhost/'), SLUG),
                   'image': None, 'indexable': True}
            direct = render_template('startup/page.html', p=ctx, seo=seo, preview=False, is_live=True,
                                     investor_view=False, investor_gate=False)
        strip = lambda h: re.sub(r'\s+', ' ', h)  # noqa: E731
        check('switch off: the public page is the original template, unchanged', strip(html) == strip(direct)
              and 'v2-main' not in html)
        check('switch off: no redesign rows are created or read', StartupPageV2.query.count() == 0)
        login(O_ID)
        check('switch off: the editor shows no new sections', 'id="pv2"' not in
              client.get('/founder/v/%s/page' % V).get_data(as_text=True))
        login(O_ID)
        check('switch off: the save endpoint is not there', client.post('/api/founder/v/%s/page/v2' % V, json={}).status_code == 404)

        print('\n3. Allowlist is page-level')
        founder_feature.set_mode('founder_startup_v2', 'allowlist', A_ID)
        check('allowlist, no member allowed: the old page', not founder_feature.page_v2(page) and 'v2-main' not in public())
        from app.models.mail_crm import UserFeatureOverride
        db.session.add(UserFeatureOverride(user_id=O_ID, feature_key='founder_startup_v2', state='allowed'))
        db.session.commit()
        check('a founder allowlisted: every visitor sees the new layout', founder_feature.page_v2(page) and 'v2-main' in public())

        print('\n4. Empty data: sections are hidden, never shown as zero')
        html = public()
        check('the overview shows name, pitch, stage and the rung badge',
              'PZE Charging' in html and 'Curbside EV charging' in html and 'Evidence rung 3 of 5' in html)
        check('both overview buttons are present (links)', 'href="#contact"' in html and 'onepager.pdf' in html)
        for marker, name in (('v2-kpis', 'KPI strip'), ('id="traction"', 'traction'), ('id="market"', 'market'),
                             ('id="competition"', 'competition'), ('id="plan"', 'plan'), ('v2-badges', 'highlights')):
            check('no data: %s hidden' % name, marker not in html)
        check('no zero tiles or placeholders', '$0' not in html and 'Not provided' not in html)
        check('problem and solution use the existing story (first sentence)',
              'Renters cannot charge at home.' in html and 'They wait at stations' not in html)

        print('\n5. Full data, public view')
        v2s.save(page, FULL)
        html = public()
        check('highlights: the ladder badge is verified, the founder badge is not',
              re.search(r'v2-badge verified">\s*<svg[^>]*>.*?</svg>\s*<span>Evidence rung 3 of 5', html, re.S) is not None
              and re.search(r'<li class="v2-badge">\s*<span>3 landlord pilots', html) is not None)
        check('KPI tiles: revenue, growth, customers, SAM with their sources',
              all(s in html for s in ('$11k', 'Average monthly growth', 'Paying customers', '$432M', 'Bottom-up',
                                      'Actual (founder-reported)')))
        check('business model: actual tiles show; the projected tile is hidden in public view',
              '$120 a month' in html and '62%' in html and 'LTV to CAC' not in html)
        check('how it works: three numbered steps', html.count('class="v2-step"') == 3)
        check('traction: the headline states the growth', 'Revenue has grown' in html and 'for 5 months' in html)
        check('market: TAM, SAM, SOM with the bottom-up math', '2,000,000' in html and '× $1,440' in html and '= $8.6M' in html)
        check('competition: the startup column and the hard-to-copy line', 'class="me"' in html and 'Exclusive landlord contracts' in html)
        check('the plan is hidden from the public by default', 'id="plan"' not in html and 'Founder projection' not in html)
        check('the reconciliation (a projection) is hidden from the public too', 'of the SOM' not in html)
        svgs = re.findall(r'<svg class="v2-chart[^"]*"[^>]*>', html)
        check('every chart is role="img" with an aria-label', svgs and all('role="img"' in s and 'aria-label="' in s for s in svgs), len(svgs))
        check('traction also lists its numbers in a hidden table', '<caption>Monthly revenue</caption>' in html)

        print('\n6. Investor view')
        founder_config.set('fnd_counsel_signoff_at', '2026-11-01', A_ID)
        founder_feature.set_mode('founder_investor', 'on', A_ID)
        login(O_ID)
        url = client.post('/api/founder/v/%s/investor-links' % V, json={'label': 'Fund A'}).get_json()['link']['url']
        path = url[url.index('/startup/'):]

        def investor():
            login(None)
            return client.get(path, follow_redirects=True).get_data(as_text=True)
        html = investor()
        check('the investor view uses the new layout and keeps the ask', 'v2-main' in html and 'id="ask"' in html)
        check('the plan shows, labelled as a founder projection', 'id="plan"' in html and '-month plan:' in html
              and 'Founder projection' in html)
        check('the projected tile shows with its dashed style and label',
              re.search(r'v2-tile proj"><span class="v">4.2 : 1</span>', html) is not None)
        check('projected line is dashed gold; actual is solid navy',
              'stroke-dasharray="8 6"' in html and 'stroke="#1A3557" stroke-width="3"' in html)
        check('the assumptions and the projection note are shown',
              'Two sales reps from month 4' in html and 'not a prediction of returns' in html)
        check('no investor returns are shown', not re.search(r'\b(?:ROI|IRR|return on investment|\d+x return)\b', html, re.I))
        founder_config.set('fnd_spv2_plan_visibility', 'public', A_ID)
        check('Admin "public": the plan shows on the public page', 'id="plan"' in public())
        founder_config.set('fnd_spv2_plan_visibility', 'investor', A_ID)

        print('\n7. A projection needs enough assumptions')
        v2s.save(page, {'assumptions': [{'kind': 'price', 'text': 'Fee per charger', 'price': '120', 'price_unit': 'month'}]})
        check('one assumption: the plan is hidden even for investors', 'id="plan"' not in investor())
        check('... and publishing is blocked', any('at least 2 assumptions' in p for p in v2s.publish_problems(page)))
        founder_config.set('fnd_spv2_min_assumptions', 1, A_ID)
        check('Admin lowers the minimum to 1: allowed', not any('assumptions' in p for p in v2s.publish_problems(page)))
        founder_config.set('fnd_spv2_min_assumptions', 2, A_ID)
        v2s.save(page, {'assumptions': FULL['assumptions']})

        print('\n8. Consistency checks block publishing until fixed or confirmed')
        check('consistent data: no checks', v2s.checks(page) == [], v2s.checks(page))
        v2s.save(page, {'market': dict(FULL['market'], som={'customers': '50', 'price': '1200'}),
                        'projected_months': [{'month': '2027-02', 'revenue': '15000', 'customers': '60'}]})
        keys = sorted(c['key'] for c in v2s.checks(page))
        check('price, SOM and plan-start mismatches are all found', keys == ['price', 'som', 'start'], keys)
        page.status = 'draft'
        db.session.commit()
        try:
            sps.publish(page, db.session.get(User, O_ID))
            blocked = False
        except sps.PageError as exc:
            blocked = 'Prices do not match' in str(exc)
        check('publishing is refused while they are open', blocked)
        login(O_ID)
        html = client.get('/founder/v/%s/page' % V).get_data(as_text=True)
        check('the editor lists them with Fix and "It is correct"', 'Before you can publish' in html
              and html.count('data-confirm=') == 3)
        login(O_ID)
        r = client.post('/api/founder/v/%s/page/v2/confirm' % V, json={'key': 'price'})
        check('the founder confirms one', r.status_code == 200 and
              next(c for c in v2s.checks(page) if c['key'] == 'price')['confirmed'])
        v2s.save(page, {'market': dict(FULL['market'], som={'customers': '50', 'price': '1300'})})
        check('a changed value reopens the confirmed check', not next(c for c in v2s.checks(page) if c['key'] == 'price')['confirmed'])
        v2s.save(page, {'market': FULL['market'], 'projected_months': FULL['projected_months']})
        check('fixing the data clears every check', v2s.checks(page) == [])
        sps.publish(page, db.session.get(User, O_ID))
        check('... and publishing works', page.status == 'published')

        print('\n9. Editor and validation')
        login(O_ID)
        html = client.get('/founder/v/%s/page' % V).get_data(as_text=True)
        check('the editor shows the new sections', 'id="pv2"' in html and 'Save investor page sections' in html)
        login(O_ID)
        r = client.post('/api/founder/v/%s/page/v2' % V, json={'actual_months': [{'month': 'July', 'revenue': '10'}]})
        check('a bad month is refused with a clear message', r.status_code == 400 and 'YYYY-MM' in r.get_json()['error'])
        login(O_ID)
        r = client.post('/api/founder/v/%s/page/v2' % V, json={'bm_metrics': {'price': {'value': 'lots'}}})
        check('a bad amount is refused', r.status_code == 400 and 'not an amount' in r.get_json()['error'])
        login(O_ID)
        r = client.post('/api/founder/v/%s/page/v2' % V, json={'why_now_line': 'Investors get a guaranteed 10x return.'})
        check('return claims are refused on the page', r.status_code == 400, r.get_json())
        login(X_ID)
        r = client.post('/api/founder/v/%s/page/v2' % V, json={'why_now_line': 'x'})
        check('a non-member cannot save', r.status_code in (403, 404), r.status_code)
        check('months are stored in cents with is_projection',
              StartupPageMonth.query.filter_by(startup_page_id=page.id, is_projection=True).count() == 2
              and StartupPageMonth.query.filter_by(startup_page_id=page.id, is_projection=False).first().revenue_cents == 600000)

        print('\n10. Traction needs enough actual months')
        v2s.save(page, {'actual_months': FULL['actual_months'][:2]})
        check('two actual months: traction hidden', 'id="traction"' not in public())
        founder_config.set('fnd_spv2_traction_min_months', 2, A_ID)
        check('Admin lowers it to 2: shown', 'id="traction"' in public())
        founder_config.set('fnd_spv2_traction_min_months', 3, A_ID)
        v2s.save(page, {'actual_months': FULL['actual_months']})

        print('\n11. Admin')
        login(A_ID)
        html = client.get('/admin/founder?tab=startup').get_data(as_text=True)
        check('the Startup page tab lists the settings', 'id="tab-startup"' in html and 'data-key="fnd_spv2_plan_visibility"' in html)
        check('the switch is on the overview', 'data-switch="founder_startup_v2"' in html)
        login(A_ID)
        r = client.put('/api/admin/founder/settings', json={'settings': {'fnd_spv2_pitch_max': 60}})
        check('the admin sets the pitch cap', r.status_code == 200 and founder_config.get('fnd_spv2_pitch_max') == 60)
        page.one_liner = 'Curbside EV charging for apartment renters in dense cities, installed at no cost to landlords'
        db.session.commit()
        html = public()
        check('... and the page shortens the pitch to it',
              re.search(r'<p class="v2-pitch">([^<]+)</p>', html) and len(re.search(r'<p class="v2-pitch">([^<]+)</p>', html).group(1)) <= 60)

        print('\n12. Switching off restores the original page')
        founder_feature.set_mode('founder_startup_v2', 'off', A_ID)
        check('off again: the original layout', 'v2-main' not in public() and 'st-hero' in public())
        check('... and the investor view too', 'v2-main' not in investor())

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
