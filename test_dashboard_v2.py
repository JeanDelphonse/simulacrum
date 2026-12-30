"""Dashboard v2 (DASHBOARD_V2_PLAN.md): view-model and page.

- Pick-up choice: latest cycle, no cycles, ties, nothing complete (hidden), latest_created rule.
- Pick-up line: first cycle today, "ran yesterday", drafts / decisions waiting, ready to start.
- Name trimming, monogram + stable colour, layer-bar segments, Open / Start / pending.
- Filter counts, Show all cap (setting), Founder start vs continue, sources card one vs several.
- Page: bio link, nav aria-current, Use for my bio, last source cannot be deleted, links.
Fictional data only. Run: python test_dashboard_v2.py
"""
import os
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('FLASK_ENV', 'testing')

PASS, FAIL = [], []


def check(label, cond, detail=''):
    (PASS if cond else FAIL).append(label)
    print(('  ok   ' if cond else '  FAIL ') + label + ('' if cond else '  -- %s' % (detail,)))


RESUME_OK = (
    'Pat Example\npat@simisi.example\n\nExperience\n'
    'Senior Build Engineer, Northwind Example Ltd, Jan 2019 - Present\n'
    'Leads the build and release platform for a fictional product group, maintaining build rules, '
    'CI pipelines and Linux build hosts across several example teams.\n'
    'Release Engineer, Contoso Example Inc, Mar 2015 - Dec 2018\n'
    'Owned the release train for a fictional desktop product: branching, packaging, signing and '
    'rollout checklists across Linux and Unix targets.\n'
    'Systems Administrator, Fabrikam Example LLC, Jun 2011 - Feb 2015\n'
    'Ran Unix and Linux servers, shell automation and on-call rotations for a fictional web service.\n\n'
    'Education\nBSc Computer Science, Example State University, 2007 - 2011\n')


def main():
    from app import create_app
    from app.extensions import db
    from flask import g
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False,
                      PROPAGATE_EXCEPTIONS=True, SERVER_NAME='simisi.test')
    with app.app_context():
        db.create_all()
        db.engine.dispose = lambda *a, **k: None
        from app.services import dashboard_page as dp
        from app.services import legal_text
        now = datetime(2026, 12, 30, 15, 0, 0)
        text = {k: legal_text.DEFAULTS[k][1] for k in dp.TEXT_KEYS}

        print('\n[1] Small helpers')
        check('suffix trimmed', dp.trim_name('Release Engineering Wealth Simulation', ' Wealth Simulation') == 'Release Engineering')
        check('suffix trim is case-insensitive', dp.trim_name('Ops wealth simulation', ' Wealth Simulation') == 'Ops')
        check('name without suffix kept', dp.trim_name('Data Advisory', ' Wealth Simulation') == 'Data Advisory')
        check('name equal to suffix not emptied', dp.trim_name('Wealth Simulation', 'Wealth Simulation') == 'Wealth Simulation')
        check('blank name gets a placeholder', dp.trim_name('', ' Wealth Simulation') == 'Untitled simulation')
        check('monogram two initials', dp.monogram('Systems Infrastructure & DevOps (Unix)') == 'SI')
        check('monogram one word', dp.monogram('security') == 'S')
        check('monogram of nothing', dp.monogram('') == '?')
        check('colour stable for an id', dp.mono_colour('abc123XYZ') == dp.mono_colour('abc123XYZ'))
        check('colour in range', all(0 <= dp.mono_colour('id%d' % i) < dp.MONO_COLOURS for i in range(50)))
        check('colours spread', len({dp.mono_colour('id%d' % i) for i in range(50)}) == dp.MONO_COLOURS)
        check('money thousands, no cents', dp.money(208500) == '$2,085')
        check('when today', dp.when_words(now - timedelta(hours=1), now) == 'today')
        check('when yesterday', dp.when_words(now - timedelta(days=1), now) == 'yesterday')
        check('when days ago', dp.when_words(now - timedelta(days=3), now) == '3 days ago')
        check('when a date', dp.when_words(now - timedelta(days=20), now) == 'on Dec 10')
        check('breaks after underscores', dp.break_after_underscores('A_B_c.pdf') == ['A_', 'B_', 'c.pdf'])
        check('first name', dp.first_name(NS(full_name='Rhea Example', email='x@y')) == 'Rhea')
        check('first name from email', dp.first_name(NS(full_name='', email='sam@simisi.example')) == 'sam')

        print('\n[2] Pick-up choice')
        def S(i, status='complete', days=10):
            return NS(id=i, status=status, created_at=now - timedelta(days=days))
        a, b, c = S('A', days=30), S('B', days=20), S('C', days=1)
        facts = {'A': {'last_at': now - timedelta(days=1)}, 'B': {'last_at': now - timedelta(days=5)}}
        check('latest cycle wins over newer simulation', dp.pick_up_sim([a, b, c], facts).id == 'A')
        check('no cycles: newest complete', dp.pick_up_sim([a, b, c], {}).id == 'C')
        tie = {'A': {'last_at': now}, 'B': {'last_at': now}}
        check('tie: newest created of the tied', dp.pick_up_sim([a, b, c], tie).id == 'B')
        check('pending ignored', dp.pick_up_sim([S('P', 'streaming', 0), a], {}).id == 'A')
        check('nothing complete: none', dp.pick_up_sim([S('P', 'streaming'), S('E', 'error')], {}) is None)
        check('no simulations: none', dp.pick_up_sim([], {}) is None)
        check('latest_created rule', dp.pick_up_sim([a, b, c], facts, 'latest_created').id == 'C')

        print('\n[3] Pick-up line')
        with app.test_request_context():
            f1 = {'count': 1, 'last_number': 1, 'last_at': now - timedelta(hours=1)}
            check('first cycle today', dp.pickup_line(f1, {}, text, now) == 'Your first cycle ran today.')
            f10 = {'count': 10, 'last_number': 10, 'last_at': now - timedelta(days=1)}
            check('cycle 10 yesterday', dp.pickup_line(f10, {}, text, now) == 'Cycle 10 ran yesterday.')
            two = {'counts': {'drafts': 2, 'decisions': 0, 'expert': 0}, 'total': 2}
            check('two drafts waiting', dp.pickup_line(f10, two, text, now)
                  == 'Cycle 10 ran yesterday. 2 drafts are waiting for your approval.')
            one = {'counts': {'drafts': 1}, 'total': 1}
            check('one draft waiting', dp.pickup_line(f10, one, text, now).endswith('1 draft is waiting for your approval.'))
            dec = {'counts': {'drafts': 0, 'decisions': 2}, 'total': 2}
            check('decisions waiting', dp.pickup_line(f10, dec, text, now).endswith('2 items need your decision.'))
            check('ready to start', dp.pickup_line(None, {}, text, now).startswith('Ready to start'))
            check('zero cycles: ready', dp.pickup_line({'count': 0}, {}, text, now).startswith('Ready to start'))

        print('\n[4] Rows, founder and sources (pure)')
        with app.test_request_context():
            sim = NS(id='SIMROW001', name='Platform Coaching Wealth Simulation', status='complete',
                     created_at=now - timedelta(days=3))
            r = dp.build_row(sim, {}, set(), 0, text)
            check('complete without cycles: Start', r['action']['kind'] == 'start' and r['action']['href'].endswith('/setup'))
            check('ready text inputs', r['cycles'] == 0 and r['group'] == 'complete')
            r = dp.build_row(sim, {'count': 3, 'last_at': now}, {1, 3}, 0, text)
            check('with cycles: Open', r['action']['kind'] == 'open' and r['action']['href'].endswith('/simulations/SIMROW001'))
            check('layer segments', [l['done'] for l in r['layers']] == [True, False, True, False, False])
            check('layers done count', r['layers_done'] == 2)
            check('row name trimmed', r['name'] == 'Platform Coaching' and r['mono'] == 'PC')
            pend = NS(id='SIMPEND01', name='Data Wealth Simulation', status='streaming', created_at=now)
            r = dp.build_row(pend, {}, None, 2, text)
            check('pending: progress', r['action']['kind'] == 'progress' and r['progress']['done'] == 2
                  and r['progress']['pct'] == 40 and r['progress']['eta'] is None)
            check('pending: live + remove', r['live'] and r['remove_href'].endswith('/delete'))
            err = NS(id='SIMERR001', name='X', status='error', created_at=now)
            r = dp.build_row(err, {}, None, 0, text)
            check('failed: not live', not r['live'] and r['status_word'] == 'Failed')

            check('founder hidden when off', dp.build_founder(None, False, [], text) is None)
            f = dp.build_founder(None, True, [], text)
            check('founder start', f['venture'] is None and f['button'] == 'Start the Founder Track')
            ven = NS(name='Buildline Example', stage='pre-seed', status='active', rung=2)
            f = dp.build_founder(None, True, [ven], text)
            check('founder continue', f['button'] == 'Continue' and f['venture']['stage'] == 'Pre-seed'
                  and f['venture']['rung'] == 2)
            f = dp.build_founder(None, True, [NS(name='Old', stage='idea', status='archived', rung=1)], text)
            check('archived venture: start', f['venture'] is None)

            r1 = NS(id='RES000001', label='Pat_Example_CV.pdf', source='upload', file_type='pdf', created_at=now)
            r2 = NS(id='RES000002', label='LinkedIn export', source='linkedin', file_type=None, created_at=now)
            one = dp.build_sources([r1], {'source': None, 'kind': None, 'ok': {}}, text)
            check('one source', one['count'] == 1 and one['rows'][0]['tile'] == 'PDF')
            sev = dp.build_sources([r2, r1], {'source': {'id': 'RES000001', 'label': 'x', 'chosen': False},
                                               'kind': 'resume', 'ok': {'RES000001': True}}, text)
            check('bio source first', [x['id'] for x in sev['rows']] == ['RES000001', 'RES000002'])
            check('bio source flagged', sev['rows'][0]['used'] and not sev['rows'][1]['used'])
            check('linkedin tile + verb', sev['rows'][1]['tile'] == 'IN' and sev['rows'][1]['verb'] == 'Imported')

        print('\n[5] Page')
        from app.models.user import User
        from app.models.resume import Resume
        from app.models.simulation import Simulation, SimulationLayer
        from app.models.layer6 import Layer6Config, Layer6Cycle, Layer6ActionQueue
        from app.models.profile import UserProfile
        from app.models.bio_page import BioPage
        from app.services import sim_page_config
        import app.services.claude as claude_mod
        claude_mod._client = lambda *a, **k: (_ for _ in ()).throw(AssertionError('model called'))
        real = datetime.utcnow().replace(microsecond=0)
        u = User(id='DASHUSER1', email='pat@simisi.example', full_name='Pat Example', email_verified=True,
                 password_hash='x', onboarding_completed_at=real, total_spend=139000, simulation_count=2)
        db.session.add(u)
        r_ok = Resume(id='RESDASH01', user_id=u.id, label='Pat_Example_Resume_final.pdf', source='upload',
                      file_type='pdf', parsed_text=RESUME_OK, created_at=real - timedelta(days=20))
        db.session.add(r_ok)
        db.session.add(UserProfile(id=generate_id(), user_id=u.id, username='pat-example'))
        db.session.add(BioPage(id=generate_id(), user_id=u.id, slug='pat-example', status='draft'))
        sims = []
        for i in range(7):
            s = Simulation(id='DSIM0000%d' % i, user_id=u.id, name='Track %d Wealth Simulation' % i,
                           status='complete', expertise_zone='Ops', created_at=real - timedelta(days=30 - i))
            db.session.add(s); sims.append(s)
        db.session.add(Simulation(id='DSIMPEND1', user_id=u.id, name='Growing Wealth Simulation', status='processing',
                                  expertise_zone='Ops', created_at=real))
        db.session.add(SimulationLayer(id=generate_id(), simulation_id='DSIMPEND1', layer_number=1, layer_name='L1',
                                       ai_narrative='Fictional.', priority_score=0.5))
        db.session.add(Layer6Config(simulation_id='DSIM00000', cadence='daily', is_active=True, active_cycle_limit=30))
        cyc = Layer6Cycle(id='DCYC00001', simulation_id='DSIM00000', cycle_number=4, phase='explore', actions_scored=1,
                          actions_dispatched=1, cycle_started_at=real - timedelta(days=1),
                          cycle_completed_at=real - timedelta(days=1) + timedelta(minutes=5))
        db.session.add(cyc); db.session.flush()
        db.session.add(Layer6ActionQueue(simulation_id='DSIM00000', cycle_id=cyc.id, source_layer=2,
                                         action_type='booking_page', priority_score=0.5, status='complete'))
        for _ in range(2):
            db.session.add(Layer6ActionQueue(simulation_id='DSIM00000', cycle_id=cyc.id, source_layer=1,
                                             action_type='consulting_outreach', priority_score=0.5,
                                             status='escalated', escalation_reason='Sends email'))
        db.session.commit()

        client = app.test_client()

        def login(uid):
            g.pop('_login_user', None)
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        login(u.id)
        r = client.get('/dashboard')
        html = r.get_data(as_text=True)
        check('dashboard 200', r.status_code == 200, r.status_code)
        check('greeting', 'Welcome back, Pat' in html)
        check('invested wording kept', '2 simulations generated · $1,390 invested' in html)
        check('new simulation link', 'href="/resumes"' in html and '+ New simulation' in html, '')
        check('bio link to /u/<username>', 'href="/u/pat-example"' in html and 'Your bio page' in html)
        check('bio link notes not published', 'not published' in html)
        check('pick-up = simulation with the cycle', 'id="dashPickH">Track 0</h2>' in html)
        check('pick-up line counts decisions', 'Cycle 4 ran yesterday. 2 items need your decision.' in html)
        check('gold button to Needs you', '/simulations/DSIM00000/gcc?tab=today#needs-you' in html)
        check('view simulation link', 'href="/simulations/DSIM00000"' in html)
        check('chip counts', 'Complete 7' in html and 'Pending 1' in html and 'aria-pressed="true"' in html)
        cap = sim_page_config.get('dash_show_all_after')
        check('rows beyond the cap hidden', html.count('data-extra hidden') == 8 - cap, html.count('data-extra hidden'))
        check('show all N', 'Show all 8' in html)
        check('watch live for generating', 'Watch live' in html and '1 of 5 layers' in html)
        check('start for no-cycle simulation', '/simulations/DSIM00006/setup' in html)
        check('layer bar label', '1 of 5 layers have a completed cycle action' in html)
        check('nav aria-current on Dashboard', 'aria-current="page"' in html and 'data-nav-item="m_simulations" aria-current="page"' in html)
        check('sources: writes your bio', 'Writes your bio' in html)
        check('sources: last-source rule', 'You need at least one career source' in html and 'data-del-source="' not in html)
        check('no Founder card when off', 'dashFounderH' not in html)
        check('no Own a venture card while /ventures is off', 'dashVentureH' not in html)
        r = client.get('/dashboard?all=1')
        check('?all=1 shows every row', 'data-extra hidden' not in r.get_data(as_text=True))

        sim_page_config.set('dash_show_all_after', 3, None)
        html = client.get('/dashboard').get_data(as_text=True)
        check('Show all cap is the setting', html.count('data-extra hidden') == 5)
        sim_page_config.set('dash_pickup_rule', 'latest_created', None)
        html = client.get('/dashboard').get_data(as_text=True)
        check('pick-up rule setting', 'id="dashPickH">Track 6</h2>' in html and 'Ready to start' in html)
        sim_page_config.set('dash_pickup_rule', 'latest_cycle', None)

        print('\n[6] Endpoints the card uses')
        r = client.delete('/api/resumes/RESDASH01')
        check('last source cannot be deleted (409)', r.status_code == 409, r.status_code)
        r2 = Resume(id='RESDASH02', user_id=u.id, label='LinkedIn export', source='linkedin',
                    parsed_text=RESUME_OK, created_at=real - timedelta(days=2))
        db.session.add(r2); db.session.commit()
        html = client.get('/dashboard').get_data(as_text=True)
        check('two sources: delete shown', html.count('data-del-source=') == 2)
        check('two sources: Use for my bio on the other', 'data-bio-src="RESDASH01"' in html
              and 'data-bio-src="RESDASH02"' not in html, '')
        r = client.post('/api/resumes/bio-source', json={'resume_id': 'RESDASH01'})
        check('Use for my bio accepted', r.status_code == 200, r.get_data(as_text=True)[:200])
        html = client.get('/dashboard').get_data(as_text=True)
        check('chosen source shows Go back to automatic', 'Go back to automatic' in html and 'You chose it' in html)
        check('chosen source is the bio row', html.index('Pat_Example_') < html.index('LinkedIn export'))
        check('source open link', 'href="/resumes/RESDASH02"' in html)

        print('\n[7] Founder card when enabled')
        from app.models.mail_crm import FeatureFlag, UserFeatureOverride
        from app.models.founder import FounderVenture
        db.session.add(FeatureFlag(id=generate_id(), feature_key='founder_track', mode='allowlist'))
        db.session.add(UserFeatureOverride(id=generate_id(), user_id=u.id, feature_key='founder_track', state='allowed'))
        db.session.commit()
        html = client.get('/dashboard').get_data(as_text=True)
        check('founder start', 'Start the Founder Track' in html and 'href="/founder"' in html)
        check('Own a venture card when /ventures is on', 'dashVentureH' in html and 'href="/ventures"' in html
              and 'See the ventures' in html)
        check('Own a venture card sits below the Founder card', html.index('dashFounderH') < html.index('dashVentureH')
              < html.index('dashSrcH'))
        check('no price on the Own a venture card', '$' not in html.split('id="dashVentureH"')[1].split('</section>')[0])
        db.session.add(FounderVenture(id=generate_id(), owner_user_id=u.id, name='Buildline Example', stage='seed',
                                      status='active', rung=3))
        db.session.commit()
        html = client.get('/dashboard').get_data(as_text=True)
        check('founder continue', '>Continue<' in html and 'Seed · Evidence ladder: rung 3 of 5' in html)

        print('\n[8] Nothing complete and no simulations')
        e = User(id='DASHUSER2', email='sam@simisi.example', full_name='Sam Example', email_verified=True,
                 password_hash='x', onboarding_completed_at=real)
        db.session.add(e); db.session.commit()
        login(e.id)
        html = client.get('/dashboard').get_data(as_text=True)
        check('no pick-up card', 'dashPickH' not in html)
        check('empty hint row', 'Simulations that are still generating show up here' in html)
        check('no bio link without a username', 'Your bio page' not in html)
        check('sources empty state', 'No sources yet.' in html)
        r = client.get('/resumes')
        check('/resumes still renders', r.status_code == 200)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED:\n  ' + '\n  '.join(FAIL))
        sys.exit(1)


if __name__ == '__main__':
    main()
