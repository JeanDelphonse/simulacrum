"""Simulation Page v2, Phase 2 (SIMULATION_PAGE_V2_PLAN.md): settings, the
analysis_bullets column, layer summaries, the view-model, the admin settings
page and the backfill. In-memory SQLite, fictional data, no network, no model.

    python test_simulation_page.py
"""
import os
import sys
from datetime import datetime
from types import SimpleNamespace as NS

os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def pure_helpers():
    from app.services import simulation_page as sp

    print('\n[1] Pure helpers')
    check('channels split on , ; / and or', sp.split_channels('LinkedIn, Email and Webinars / Podcasts; or Slack')
          == ['LinkedIn', 'Email', 'Webinars', 'Podcasts', 'Slack'], sp.split_channels('LinkedIn, Email and Webinars / Podcasts; or Slack'))
    check('channels dedupe and blank', sp.split_channels('') == [] and sp.split_channels('X, x') == ['X'])
    check('round up', sp.round_up(5500, 1000) == 6000 and sp.round_up(6000, 1000) == 6000 and sp.round_up(1, 1000) == 1000)

    streams = [NS(name='b', est_monthly_low=1000, est_monthly_high=2000),
               NS(name='none', est_monthly_low=None, est_monthly_high=None),
               NS(name='a', est_monthly_low=3000, est_monthly_high=5500),
               NS(name='c', est_monthly_low=1500, est_monthly_high=2000)]
    order = [s.name for s in sp.sort_opportunities(streams)]
    check('opportunities: highest first, ties by name, no figure last', order == ['a', 'b', 'c', 'none'], order)
    check('scale automatic, rounded up', sp.opportunity_scale(streams, 0, 1000) == 6000)
    check('scale fixed by admin', sp.opportunity_scale(streams, 10000, 1000) == 10000)
    check('scale with no figures is 0', sp.opportunity_scale([streams[1]], 0, 1000) == 0)
    check('bar pct', sp.pct(5500, 6000) == 91.7 and sp.pct(None, 6000) == 0.0 and sp.pct(10, 0) == 0.0)
    check('bar pct capped at 100', sp.pct(9000, 6000) == 100.0)

    agents = [{'action_type': 'booking_page', 'label': 'Create Booking Page Configuration',
               'expertise_relevance': {'consulting': 0.9}},
              {'action_type': 'cold_email_campaign', 'label': 'Execute Cold Email Campaign',
               'expertise_relevance': {'sales': 0.7}},
              {'action_type': 'rate_card', 'label': 'Generate Rate Card', 'expertise_relevance': {}}]
    m = sp.match_agents('Fractional consulting booked through a booking page', agents, 0.25, 3)
    check('match: label + keyword scores booking_page first', m[:1] == ['booking_page'], m)
    check('match: unrelated agent left out', 'rate_card' not in m, m)
    check('match: limit respected', len(sp.match_agents('booking consulting email campaign sales', agents, 0.0, 1)) == 1)
    check('match: empty text matches nothing', sp.match_agents('', agents, 0.0, 3) == [])

    unlocked = {1: True, 2: True, 3: True, 4: False, 5: False}
    st = {1: {'on': 3, 'done_on': 1, 'done': 1}, 2: {'on': 0, 'done_on': 0, 'done': 0},
          3: {'on': 0, 'done_on': 0, 'done': 0}, 4: {'on': 0, 'done_on': 0, 'done': 0},
          5: {'on': 0, 'done_on': 0, 'done': 0}}
    b = sp.layer_badges(st, unlocked, 'all_on_done')
    check('badges: start on L1, next on L2', b[1] == 'start' and b[2] == 'next' and b[3] is None, b)
    check('badges: locked layers never badged', b[4] is None and b[5] is None)
    st[1] = {'on': 3, 'done_on': 3, 'done': 3}
    b = sp.layer_badges(st, unlocked, 'all_on_done')
    check('badges: finished L1 moves start to L2', b[1] == 'finished' and b[2] == 'start' and b[3] == 'next', b)
    st[1] = {'on': 3, 'done_on': 1, 'done': 1}
    b = sp.layer_badges(st, unlocked, 'any_done')
    check('badges: any_done rule', b[1] == 'finished' and b[2] == 'start', b)
    b = sp.layer_badges({n: {'on': 1, 'done_on': 1, 'done': 1} for n in sp.LAYERS}, unlocked, 'all_on_done')
    check('badges: everything finished -> no start', 'start' not in b.values(), b)

    badges = {1: 'start', 2: 'next', 3: None, 4: None, 5: None}
    avail = {1, 2, 3}
    check('default layer: ?layer wins', sp.default_layer('2', badges, unlocked, avail, 'start') == 2)
    check('default layer: ungenerated ?layer ignored', sp.default_layer('4', badges, unlocked, avail, 'start') == 1)
    check('default layer: junk ?layer ignored', sp.default_layer('x', badges, unlocked, avail, 'next') == 2)
    check('default layer: first', sp.default_layer(None, {2: 'start', 3: 'next'}, unlocked, avail, 'first') == 1)
    check('default layer: next falls back to start', sp.default_layer(None, {3: 'start'}, unlocked, avail, 'next') == 3)

    base = dict(generating=False, pending_approvals=0, review_url='/r', has_numbers=False, rate_card_done=False,
                ready_by_layer={}, on_by_layer={1: 1}, unlocked=unlocked, gcc_url='/g')
    step = lambda **kw: sp.choose_next_step(**dict(base, **kw))   # noqa: E731
    check('next: generating first', step(generating=True, pending_approvals=3)['kind'] == 'generating')
    check('next: drafts before rate card', step(pending_approvals=2)['kind'] == 'review'
          and step(pending_approvals=2)['n'] == 2 and step(pending_approvals=2)['url'] == '/r')
    check('next: rate card when no numbers', step()['kind'] == 'rate_card')
    check('next: numbers present skips rate card', step(has_numbers=True)['kind'] != 'rate_card')
    s = step(rate_card_done=True, ready_by_layer={2: 2, 3: 1}, on_by_layer={1: 1, 2: 2, 3: 1})
    check('next: lowest layer with ready agents', s['kind'] == 'run' and s['layer'] == 2 and s['n'] == 2, s)
    s = step(rate_card_done=True, ready_by_layer={}, on_by_layer={1: 2, 2: 0, 3: 1})
    check('next: layer with nothing on', s['kind'] == 'turn_on' and s['layer'] == 2, s)
    s = step(rate_card_done=True, on_by_layer={1: 1, 2: 1, 3: 1})
    check('next: locked layers never asked to turn on; else GCC', s['kind'] == 'working' and s['url'] == '/g', s)


def main():
    pure_helpers()

    from sqlalchemy import event
    from flask import g

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id

    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')

    with app.app_context():
        from app.models.agent_action import AgentAction
        from app.models.agent_plan import AgentPlan, PlanStep
        from app.models.artifact_exec import ArtifactUnit
        from app.models.calibration import CalibrationRun
        from app.models.collaboration import Collaboration
        from app.models.layer6 import Layer6ActionQueue, Layer6Cycle
        from app.models.platform_settings import PlatformSetting
        from app.models.simulation import IncomeStream, Simulation, SimulationLayer
        from app.models.user import User
        from app.services import agent_selector, layer_summary, legal_text
        from app.services import sim_page_config as spc
        from app.services import simulation_page as sp

        db.create_all()
        now = datetime.utcnow()

        # No model may be called anywhere below.
        import app.services.claude as claude_mod
        def _boom(*a, **k):
            raise AssertionError('model called')
        claude_mod._client = _boom
        agent_selector.generate_personalized_descriptions = _boom

        def mk_user(email, name, admin=False):
            u = User(id=generate_id(), email=email, full_name=name, password_hash='x', is_admin=admin,
                     email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            return u

        owner = mk_user('rhea@example.test', 'Rhea Example')
        collab = mk_user('col@example.test', 'Col Example')
        admin = mk_user('admin@example.test', 'Admin Example', admin=True)
        db.session.flush()

        # --------------------------------------------------------------
        print('\n[2] Settings')
        check('defaults', spc.get('sp_recommended_n') == 3 and spc.get('sp_default_layer') == 'start'
              and spc.get('sp_next_step_enabled') is True and spc.get('sp_agent_match_min') == 0.25)
        check('taglines default L2', spc.get('sp_layer_taglines')['2'] == 'One to Many')
        for key, bad in (('sp_recommended_n', 0), ('sp_recommended_n', 'x'), ('sp_default_layer', 'last'),
                         ('sp_agent_match_min', 2), ('sp_layer_taglines', {'6': 'x'}),
                         ('sp_layer_taglines', {'1': 'y' * 81}), ('sp_layer_taglines', '[1]'), ('sp_nope', 1)):
            try:
                spc.set(key, bad, admin.id)
                check('rejects %s=%r' % (key, bad), False)
            except (spc.SimPageConfigError, KeyError):
                check('rejects %s=%r' % (key, bad), True)
        try:
            spc.set('sp_layer_taglines', {'1': 'Guaranteed income, effortlessly'}, admin.id)
            check('rejects banned phrase in tagline', False)
        except spc.SimPageConfigError:
            check('rejects banned phrase in tagline', True)
        spc.set('sp_layer_taglines', {'3': 'Made once'}, admin.id)
        t = spc.get('sp_layer_taglines')
        check('tagline override merges with defaults', t['3'] == 'Made once' and t['1'] == '1:1 Time-for-Money')
        PlatformSetting.set('sp_recommended_n', 'garbage')
        check('bad stored value reads the default', spc.get('sp_recommended_n') == 3)
        PlatformSetting.set('sp_recommended_n', '')
        check('all_settings has every key', set(spc.all_settings()) == set(spc._SPEC))

        # --------------------------------------------------------------
        print('\n[3] Layer summary + model column')
        long = 'Your consulting work maps cleanly to paid advisory. ' \
               'Clients already ask you for this. You have shipped three platforms. A fourth line.'
        s = layer_summary.from_narrative(long, 3)
        check('narrative fallback: first 3 sentences', s['bullets'] == [
            'Your consulting work maps cleanly to paid advisory.', 'Clients already ask you for this.',
            'You have shipped three platforms.'] and s['source'] == 'narrative', s)
        check('narrative fallback: empty -> None', layer_summary.from_narrative('', 3) is None)
        check('titles and initials are not sentence ends', layer_summary.sentences(
            'Dr. Julissa has 20 years. Jean M. Delphonse built two platforms, e.g. SimiSI. Layer 5 too.') == [
            'Dr. Julissa has 20 years.', 'Jean M. Delphonse built two platforms, e.g. SimiSI.', 'Layer 5 too.'],
            layer_summary.sentences('Dr. Julissa has 20 years. Jean M. Delphonse built two platforms, e.g. SimiSI. Layer 5 too.'))
        check('a sentence ending in a capital-letter word still splits', layer_summary.sentences(
            'He worked at IBM. Then he left.') == ['He worked at IBM.', 'Then he left.'])
        s = layer_summary.from_narrative('This is a guaranteed income stream. Real reason here.', 3)
        check('banned phrase line dropped', s['bullets'] == ['Real reason here.'], s)
        m = layer_summary.from_model({'analysis_headline': 'Advisory fits you',
                                      'analysis_bullets': ['One.', 'Two.', 'Three.', 'Four.', 7]}, 3)
        check('model summary capped at count', m['bullets'] == ['One.', 'Two.', 'Three.'] and m['headline']
              == 'Advisory fits you' and m['source'] == 'model', m)
        check('model summary absent -> None', layer_summary.from_model({'x': 1}, 3) is None
              and layer_summary.from_model({'analysis_bullets': 'str'}, 3) is None)
        check('bullet clipped', len(layer_summary.from_model({'analysis_bullets': ['w ' * 300]}, 3)['bullets'][0])
              <= layer_summary.BULLET_MAX + 1)
        pf = layer_summary.prompt_fields(3)
        check('prompt asks for both keys', '"analysis_headline"' in pf and '"analysis_bullets"' in pf and '3 short' in pf)
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'app', 'services', 'claude.py'),
                   encoding='utf-8').read()
        check('generation prompt includes the fields before income_streams',
              src.index('{summary_fields}') < src.index('"income_streams"', src.index('{summary_fields}') - 2000)
              if '{summary_fields}' in src else False)

        sim = Simulation(id=generate_id(), user_id=owner.id, name='Rhea sim', status='complete',
                         expertise_zone='Consulting', created_at=now)
        db.session.add(sim)
        db.session.flush()
        l1 = SimulationLayer(id=generate_id(), simulation_id=sim.id, layer_number=1, layer_name='Active Income',
                             ai_narrative='Narrative one. Second.', priority_score=0.8)
        l1.analysis = {'headline': 'Advisory suits your record', 'bullets': ['A.', 'B.'], 'source': 'model'}
        l2 = SimulationLayer(id=generate_id(), simulation_id=sim.id, layer_number=2, layer_name='Leveraged',
                             ai_narrative=long, priority_score=0.5)
        l3 = SimulationLayer(id=generate_id(), simulation_id=sim.id, layer_number=3, layer_name='Products',
                             ai_narrative='', priority_score=0.3)
        db.session.add_all([l1, l2, l3])
        db.session.flush()
        for name, lo, hi, plat, auto, wk in (
                ('Small retainer', 1000, 2000, 'Email', 'medium', 4),
                ('Fractional consulting booked through a booking page', 3000, 5500,
                 'LinkedIn, Email and Webinars', 'high', 6),
                ('Unpriced idea', None, None, None, None, None)):
            db.session.add(IncomeStream(id=generate_id(), layer_id=l1.id, name=name, description='', platform=plat,
                                        est_monthly_low=lo, est_monthly_high=hi, ai_reasoning='Because.',
                                        automation_level=auto, launch_timeline_weeks=wk))
        db.session.commit()
        check('analysis round-trips', SimulationLayer.query.get(l1.id).analysis['bullets'] == ['A.', 'B.'])
        check('empty analysis reads {}', SimulationLayer.query.get(l2.id).analysis == {})
        l2.analysis = None
        check('setting None stores NULL', l2._analysis_bullets is None)
        d = SimulationLayer.query.get(l1.id).to_dict()
        check('to_dict exposes headline + bullets (refine keeps the structure)',
              d.get('analysis_headline') == 'Advisory suits your record' and d.get('analysis_bullets') == ['A.', 'B.'])

        # Relevance: recommended agents in L1/L2, chosen selection confirmed.
        scores = {}
        for at, sc in (('linkedin_optimization', 0.9), ('role_search', 0.8), ('cold_email_campaign', 0.7),
                       ('referral_network', 0.95), ('workshop_curriculum', 0.85), ('group_coaching', 0.8),
                       ('roi_calculator', 0.6), ('alumni_reactivation', 0.5), ('speaking_proposals', 0.99)):
            scores[at] = {'score': sc, 'matched_zones': [], 'recommended': True}
        sim.agent_relevance_scores = scores
        sim.selected_agents = ['rate_card', 'booking_page']
        sim.agent_selection_confirmed_at = now
        db.session.commit()

        # --------------------------------------------------------------
        print('\n[4] View-model: fresh simulation')
        counter = {'n': 0}

        @event.listens_for(db.engine, 'before_cursor_execute')
        def _count(*a, **k):
            counter['n'] += 1

        counter['n'] = 0
        vm = sp.build_simulation_page(sim, owner)
        q_fresh = counter['n']
        check('query budget (<= 93 baseline)', q_fresh <= 93, q_fresh)
        print('      queries for one build: %d' % q_fresh)
        nums = vm['numbers']
        check('no calibration -> no data', nums['has_data'] is False and nums['confidence'] is None)
        check('empty cards say "Not enough data yet"', all(not c['has_data'] and
              c['empty_text'].startswith('Not enough data yet') for c in nums['cards']))
        check('never $0 on empty numbers', '$0' not in repr(nums))
        check('header note is the estimate label', nums['header_note'] == 'Estimates, not promises')
        ns = vm['next_step']
        check('next step: run your Rate Card', ns['kind'] == 'rate_card' and ns['button'] == 'Run your Rate Card', ns)
        check('owner flags', vm['is_owner'] and vm['can_edit'])

        tabs = {t['layer']: t for t in vm['tabs']}
        check('tab badges: L1 start, L2 next', tabs[1]['badge'] == 'start' and tabs[2]['badge'] == 'next')
        check('L4/L5 locked with condition, no badge', tabs[4]['locked'] and tabs[4]['badge'] is None
              and tabs[4]['lock_text'] == agent_selector.LAYER_LOCK_CONDITIONS[4])
        check('default layer = start (L1)', vm['active_layer'] == 1 and tabs[1]['active'])
        check('tab eyebrow uses admin tagline', tabs[3]['tagline'] == 'Made once')
        check('layer icons kept on tabs + panels', [t['icon'] for t in vm['tabs']] ==
              ['💼', '🎤', '📖', '📈', '🛡️'] and vm['layers'][0]['icon'] == '💼')
        check('tab short name', tabs[1]['short_name'] == 'Active Income', tabs[1]['short_name'])

        panels = {p['layer']: p for p in vm['layers']}
        p1, p2, p3, p4 = panels[1], panels[2], panels[3], panels[4]
        check('stored bullets + headline used', p1['bullets'] == ['A.', 'B.'] and
              p1['headline'] == 'Advisory suits your record' and p1['bullets_source'] == 'model')
        check('no stored bullets -> narrative fallback, headline = short name',
              p2['bullets_source'] == 'narrative' and len(p2['bullets']) == 3 and p2['headline'] == 'Leveraged Delivery',
              (p2['bullets'], p2['headline']))
        check('empty narrative -> no bullets, no crash', p3['bullets'] == [] and p3['opportunities'] == [])
        check('ungenerated layer -> empty panel', p4['generated'] is False and 'sidebar' in p4)
        check('priority high/medium', p1['priority'] == 'high' and p2['priority'] == 'medium')

        opps = p1['opportunities']
        check('opportunities sorted high first, unpriced last', [o['name'][:5] for o in opps] ==
              ['Fract', 'Small', 'Unpri'], [o['name'] for o in opps])
        check('opp scale auto 6000', p1['opp_scale'] == 6000 and opps[0]['bar']['high'] == 91.7, p1['opp_scale'])
        check('opp note renders scale', '$6,000' in p1['opp_note'] and 'estimates, not promises' in p1['opp_note'])
        check('channels split', opps[0]['channels'] == ['LinkedIn', 'Email', 'Webinars'])
        check('format line', opps[0]['format'] == 'High · Launch in 6 weeks', opps[0]['format'])
        check('unpriced opp format empty', opps[2]['format'] == '' and opps[2]['bar']['high'] == 0.0)
        check('build-this agents: keyword match', 'booking_page' in opps[0]['agents'] and opps[0]['agents_matched'],
              opps[0]['agents'])

        sb1 = p1['sidebar']
        by = {a['action_type']: a for a in sb1['agents']}
        check('root agent always on', by['rate_card']['always_on'] and by['rate_card']['is_on'])
        check('triggered agents always on', by['consulting_proposal']['always_on'] and by['consulting_proposal']['is_on'])
        check('booking_page on, waiting on Rate Card', by['booking_page']['is_on'] and
              by['booking_page']['run_state'] == 'needs_prereq')
        check('rate card ready', by['rate_card']['run_state'] == 'ready')
        check('referral_network locked (LinkedIn not on)', by['referral_network']['locked'] and
              'Optimize LinkedIn' in by['referral_network']['lock_text'] and
              by['referral_network']['lock_text'].startswith('Unlocks after'), by['referral_network']['lock_text'])
        check('locked agents never recommended', not by['referral_network']['recommended'])
        check('L1 recommended: unlocked, not on, by score, capped at 3',
              sb1['recommended_ids'] == ['linkedin_optimization', 'role_search', 'cold_email_campaign'],
              sb1['recommended_ids'])
        groups = [('rec' if a['recommended'] else 'on' if a['is_on'] else 'locked' if a['locked'] else 'open')
                  for a in sb1['agents']]
        rank = {'rec': 0, 'on': 1, 'open': 2, 'locked': 3}
        check('sidebar order: recommended, on, available, locked', [rank[g] for g in groups] ==
              sorted(rank[g] for g in groups), groups)
        check('sidebar counts', sb1['on'] == sum(1 for a in sb1['agents'] if a['is_on']) and sb1['total'] == len(by))
        check('approval sentence', sb1['approval_note'] == 'Turning one on lets it draft; you approve every send.')
        check('bulk confirm renders n', 'recommended agents (3)' in sb1['bulk_confirm'], sb1['bulk_confirm'])
        sb2 = p2['sidebar']
        b2 = {a['action_type']: a for a in sb2['agents']}
        check('L2: speaking_proposals locked despite top score', b2['speaking_proposals']['locked'] and
              'speaking_proposals' not in sb2['recommended_ids'])
        check('L2 recommended top 3', sb2['recommended_ids'] == ['workshop_curriculum', 'group_coaching',
                                                                 'roi_calculator'], sb2['recommended_ids'])
        sb4 = panels[4]['sidebar']
        check('L4 agents locked by the layer', all(a['locked'] and a['lock_text'] ==
              agent_selector.LAYER_LOCK_CONDITIONS[4] for a in sb4['agents'] if not a['is_on']))
        check('L4 nothing recommended', sb4['recommended_ids'] == [])

        spc.set('sp_recommended_n', 1, admin.id)
        spc.set('sp_opp_scale_max_usd', 10000, admin.id)
        spc.set('sp_default_layer', 'next', admin.id)
        vm = sp.build_simulation_page(sim, owner)
        panels = {p['layer']: p for p in vm['layers']}
        check('setting: recommended N=1', panels[1]['sidebar']['recommended_ids'] == ['linkedin_optimization'])
        check('setting: fixed opp scale', panels[1]['opp_scale'] == 10000 and '$10,000' in panels[1]['opp_note'])
        check('setting: default layer next', vm['active_layer'] == 2)
        check('?layer=3 wins', sp.build_simulation_page(sim, owner, requested_layer='3')['active_layer'] == 3)
        spc.set('sp_next_step_enabled', False, admin.id)
        check('setting: next step off', sp.build_simulation_page(sim, owner)['next_step'] is None)
        for k in ('sp_recommended_n', 'sp_opp_scale_max_usd', 'sp_default_layer', 'sp_next_step_enabled'):
            PlatformSetting.set(k, '')

        # --------------------------------------------------------------
        print('\n[5] View-model: work in progress')
        rc = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='rate_card',
                         status='complete', created_at=now)
        db.session.add(rc)
        db.session.commit()
        vm = sp.build_simulation_page(sim, owner)
        ns = vm['next_step']
        check('rate card done, no calibration -> run ready L1 agents (triggered not counted)',
              ns['kind'] == 'run' and ns['layer'] == 1 and ns['n'] == 1, ns)
        check('run text', ns['text'] == 'Agents ready to run in Layer 1: 1.' and ns['button'] == 'Go to Layer 1',
              ns)
        by = {a['action_type']: a for a in vm['layers'][0]['sidebar']['agents']}
        check('done agent has artifact link', by['rate_card']['state'] == 'done' and by['rate_card']['artifact_id'] == rc.id)

        for field, label, unit, lo, mid, hi, tier in (
                ('billable_hourly_rate', 'Your billable hourly rate', 'usd_hour', 150, 175, 210, 'moderate'),
                ('projected_annual_income', 'Projected annual income', 'usd_year', 300000, 372000, 410000,
                 'directional')):
            db.session.add(CalibrationRun(id=generate_id(), simulation_id=sim.id, action_id=rc.id,
                                          agent_key='rate_card', output_field=field, field_label=label, unit=unit,
                                          raw_value=mid, cal_low=lo, cal_mid=mid, cal_high=hi,
                                          confidence_tier=tier))
        db.session.commit()
        vm = sp.build_simulation_page(sim, owner)
        nums = vm['numbers']
        rate, inc = nums['cards']
        check('numbers present', nums['has_data'] and rate['has_data'] and inc['has_data'])
        check('rate formatted', rate['mid'] == '$175/hr' and rate['low'] == '$150/hr' and rate['high'] == '$210/hr',
              (rate['low'], rate['mid'], rate['high']))
        check('income formatted', inc['mid'] == '$372k', inc['mid'])
        check('bar padded by 25%', rate['bar']['high'] == 80.0, rate['bar'])
        check('confidence shows the weakest tier', nums['confidence']['tier'] == 'directional' and
              nums['confidence']['label'] == 'Directional only', nums['confidence'])
        check('see sources link', nums['confidence']['sources_url'] == '/simulations/%s/artifacts/%s' % (sim.id, rc.id))
        PlatformSetting.set('calibration_enabled', 'false')
        check('calibration off -> no numbers', sp.build_simulation_page(sim, owner)['numbers']['has_data'] is False)
        PlatformSetting.set('calibration_enabled', 'true')
        bp = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='booking_page',
                         status='complete', created_at=now)
        db.session.add(bp)
        db.session.commit()
        tb = {t['layer']: t['badge'] for t in sp.build_simulation_page(sim, owner)['tabs']}
        check('triggered agents waiting do not keep a layer unfinished', tb[1] == 'finished' and tb[2] == 'start'
              and tb[3] == 'next', tb)
        db.session.delete(bp)
        db.session.commit()

        # Approvals: an escalated queue item -> GCC escalations
        cyc = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=1, cycle_started_at=now)
        db.session.add(cyc)
        db.session.flush()
        qi = Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=cyc.id, source_layer=1,
                               action_type='booking_page', status='escalated')
        db.session.add(qi)
        db.session.commit()
        ns = sp.build_simulation_page(sim, owner)['next_step']
        check('escalation -> review in GCC', ns['kind'] == 'review' and ns['n'] == 1 and
              ns['url'] == '/simulations/%s/gcc?tab=today#needs-you' % sim.id and ns['button'] == 'Review drafts (1)', ns)
        plan = AgentPlan(id=generate_id(), agent_key='booking_page', simulation_id=sim.id, status='proposed')
        old = AgentPlan(id=generate_id(), agent_key='booking_page', simulation_id=sim.id, status='superseded')
        db.session.add_all([plan, old])
        db.session.flush()
        db.session.add(PlanStep(id=generate_id(), plan_id=plan.id, method='send', approval_status='pending'))
        db.session.add(PlanStep(id=generate_id(), plan_id=old.id, method='send', approval_status='pending'))
        db.session.commit()
        check('pending plan step counted, superseded plan not',
              sp.build_simulation_page(sim, owner)['next_step']['n'] == 2)
        db.session.delete(qi)
        PlanStep.query.delete()
        db.session.add_all([ArtifactUnit(id=generate_id(), artifact_id=rc.id, kind='variant', status='draft'),
                            ArtifactUnit(id=generate_id(), artifact_id=rc.id, kind='variant', status='draft'),
                            ArtifactUnit(id=generate_id(), artifact_id=rc.id, kind='variant', status='sent')])
        db.session.commit()
        ns = sp.build_simulation_page(sim, owner)['next_step']
        check('drafts all on one artifact -> artifact page', ns['kind'] == 'review' and ns['n'] == 2 and
              ns['url'] == '/simulations/%s/artifacts/%s' % (sim.id, rc.id), ns)
        sim.status = 'processing'
        db.session.commit()
        vm = sp.build_simulation_page(sim, owner)
        check('generating wins', vm['next_step']['kind'] == 'generating' and vm['sim']['generating'])
        sim.status = 'complete'
        db.session.commit()

        db.session.add(Collaboration(id=generate_id(), simulation_id=sim.id, created_by=owner.id,
                                     invitee_email=collab.email, permission_level='viewer', accepted_at=now,
                                     expires_at=now.replace(year=now.year + 1)))
        db.session.commit()
        vm = sp.build_simulation_page(sim, collab)
        check('collaborator: read-only, no next-step card', not vm['is_owner'] and not vm['can_edit']
              and vm['next_step'] is None)

        counter['n'] = 0
        sp.build_simulation_page(sim, owner)
        check('query budget with work in progress (<= 93)', counter['n'] <= 93, counter['n'])
        print('      queries for one build: %d' % counter['n'])
        event.remove(db.engine, 'before_cursor_execute', _count)

        # --------------------------------------------------------------
        print('\n[6] Legal text batch read')
        counter2 = {'n': 0}

        @event.listens_for(db.engine, 'before_cursor_execute')
        def _c2(*a, **k):
            counter2['n'] += 1
        b = legal_text.bodies(sp.TEXT_KEYS)
        event.remove(db.engine, 'before_cursor_execute', _c2)
        check('bodies: one query for all keys', counter2['n'] == 1, counter2['n'])
        check('bodies: every key', set(b) == set(sp.TEXT_KEYS))
        check('render fills values', legal_text.render('Review {n} drafts', n=4) == 'Review 4 drafts')
        check('render leaves unknown blank', legal_text.render('A {x} B') in ('A  B', 'A {x} B'))

        # --------------------------------------------------------------
        print('\n[7] Admin settings page')
        client = app.test_client()

        def login(uid):
            g.pop('_login_user', None)
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        login(owner.id)
        check('member: page 403', client.get('/admin/simulation-page').status_code == 403)
        check('member: api 403', client.get('/api/admin/simulation-page/settings').status_code == 403)
        login(admin.id)
        r = client.get('/admin/simulation-page')
        html = r.get_data(as_text=True)
        check('admin: page 200', r.status_code == 200, r.status_code)
        check('page lists settings + subnav', 'sp_recommended_n' in html and 'Simulation Page' in html
              and 'sp_layer_taglines' in html)
        check('no-store', 'no-store' in r.headers.get('Cache-Control', ''))
        r = client.put('/api/admin/simulation-page/settings', json={'settings': {'sp_recommended_n': '5'}})
        check('admin: save ok', r.status_code == 200 and spc.get('sp_recommended_n') == 5, r.status_code)
        r = client.put('/api/admin/simulation-page/settings', json={'settings': {'sp_recommended_n': '99'}})
        check('admin: out of range -> 400', r.status_code == 400 and 'between' in r.get_json()['error'])
        r = client.put('/api/admin/simulation-page/settings', json={'settings': {}})
        check('admin: empty -> 400', r.status_code == 400)
        from app.models.audit_log import AuditLog
        check('admin save audited', AuditLog.query.filter_by(action='sim_page_setting').count() >= 1)
        PlatformSetting.set('sp_recommended_n', '')

        # --------------------------------------------------------------
        print('\n[7b] The page')
        import json as _json
        import re as _re
        stranger = mk_user('str@example.test', 'Str Example')
        db.session.commit()
        login(owner.id)
        cnt = {'n': 0}

        def _cq(*a, **k):
            cnt['n'] += 1
        event.listen(db.engine, 'before_cursor_execute', _cq)
        r = client.get('/simulations/%s' % sim.id)
        event.remove(db.engine, 'before_cursor_execute', _cq)
        html = r.get_data(as_text=True)
        check('owner: 200', r.status_code == 200, r.status_code)
        check('page query count <= 93 (old page + its two API calls)', cnt['n'] <= 93, cnt['n'])
        print('      queries for the page: %d' % cnt['n'])
        check('one H1 with the name', html.count('<h1') == 1 and 'Rhea sim' in html)
        check('tablist with five tabs', 'role="tablist"' in html and html.count('role="tab"') == 5)
        check('five panels, one shown', html.count('role="tabpanel"') == 5)
        sel = _re.findall(r'id="sp-tab-(\d)"[^>]*aria-selected="true"', html)
        check('default tab is the Start here layer (L1)', sel == ['1'], sel)
        check('layer icons kept', all(i in html for i in ('💼', '🎤', '📖', '📈', '🛡️')))
        check('approval sentence shown', 'Turning one on lets it draft; you approve every send.' in html)
        check('numbers header note', 'Estimates, not promises' in html)
        check('opportunity header carries the estimate wording once per section',
              html.count('Monthly income ranges are estimates, not promises') == 1
              and html.count('>Estimate, not a promise</p>') == 2,   # L2, L3: no figures, plain label
              (html.count('Monthly income ranges'), html.count('Estimate, not a promise')))
        check('ranges through the estimate component, basis one click away',
              html.count('class="est"') == 2 and html.count('How we estimated this') == 2)
        check('no per-card estimate label on this page', 'class="est-label"' not in html)
        check('switches are real switches', 'role="switch"' in html and 'aria-checked="true"' in html)
        check('opportunity rows are buttons with aria-expanded', html.count('class="sp-opp-btn" aria-expanded="true"') == 1
              and 'class="sp-opp-btn" aria-expanded="false"' in html)
        check('More menu holds Export PDF and Manage Agents', 'id="spMoreMenu"' in html and 'Export PDF' in html
              and 'Manage Agents' in html)
        check('GCC link goes straight to gcc', '/simulations/%s/gcc' % sim.id in html)
        check('refine form present for owner', 'data-refine="1"' in html)
        check('Share your results kept', 'Share your results' in html)
        data = _json.loads(_re.search(r'<script type="application/json" id="spData">(.*?)</script>', html, _re.S).group(1))
        check('page data for the scripts', data['sim_id'] == sim.id and 'rate_card' in data['agents']
              and data['agents']['rate_card']['state'] == 'done' and 'rate_card' in data['selection'])
        check('no calibration-summary fetch any more', '/calibration' not in html and '/pyramid' not in html)
        check('the retired /pyramid endpoint is gone', client.get('/api/simulations/%s/pyramid' % sim.id).status_code == 404)
        r = client.get('/simulations/%s?layer=2' % sim.id).get_data(as_text=True)
        check('?layer=2 opens Layer 2', _re.findall(r'id="sp-tab-(\d)"[^>]*aria-selected="true"', r) == ['2'])
        r = client.get('/simulations/%s?tier_upgraded=2&run_agent=role_search&run_layer=3' % sim.id).get_data(as_text=True)
        check('Stripe return opens the run layer', _re.findall(r'id="sp-tab-(\d)"[^>]*aria-selected="true"', r) == ['3'])
        check('ungenerated layer panel has a placeholder', 'Layer 4 has not been generated' in html)

        st = client.get('/simulations/%s/page-state?layer=2' % sim.id)
        sj = st.get_json()
        check('page-state: 200 with fragments', st.status_code == 200 and 'numbers_html' in sj and
              'tabs_html' in sj and set(sj['sidebars']) == {'1', '2', '3'}, (st.status_code, list(sj or {})))
        check('page-state keeps the selected tab', 'id="sp-tab-2"' in sj['tabs_html'] and
              _re.findall(r'id="sp-tab-(\d)"[^>]*aria-selected="true"', sj['tabs_html']) == ['2'])
        check('page-state no-store', 'no-store' in st.headers.get('Cache-Control', ''))
        # A switch saves through the Manage Agents endpoint; page-state reflects it.
        new_sel = list(sj['selection']) + ['linkedin_optimization']
        pr = client.put('/api/simulations/%s/agents' % sim.id, json={'selected_agents': new_sel})
        sj2 = client.get('/simulations/%s/page-state?layer=1' % sim.id).get_json()
        check('switch on -> agent on in page-state', pr.status_code == 200 and 'linkedin_optimization' in sj2['selection']
              and 'data-agent="linkedin_optimization"' in sj2['sidebars']['1'])
        check('referral_network unlocked once LinkedIn is on',
              _re.search(r'data-agent="referral_network".{0,200}', sj2['sidebars']['1'], _re.S) and
              'is-locked' not in _re.search(r'<li class="([^"]*)" data-agent="referral_network"', sj2['sidebars']['1']).group(1))

        login(collab.id)
        r = client.get('/simulations/%s' % sim.id)
        ch = r.get_data(as_text=True)
        check('collaborator: 200, read-only', r.status_code == 200 and 'role="switch"' not in ch and 'sp-btn-gold sp-bulk' not in ch
              and 'id="spNext"' not in ch and 'data-refine' not in ch and 'id="spMoreMenu"' not in ch, r.status_code)
        check('collaborator page-state ok', client.get('/simulations/%s/page-state' % sim.id).status_code == 200)
        login(stranger.id)
        check('stranger: 403', client.get('/simulations/%s' % sim.id).status_code == 403)
        check('stranger page-state: 403', client.get('/simulations/%s/page-state' % sim.id).status_code == 403)

        fresh = Simulation(id=generate_id(), user_id=owner.id, name='Unconfirmed', status='complete', created_at=now)
        db.session.add(fresh)
        db.session.commit()
        login(owner.id)
        r = client.get('/simulations/%s' % fresh.id)
        check('unconfirmed owner still sent to /setup', r.status_code == 302 and '/setup' in r.headers['Location'])
        gen = Simulation(id=generate_id(), user_id=owner.id, name='Writing', status='processing', created_at=now,
                         agent_selection_confirmed_at=now)
        db.session.add(gen)
        db.session.commit()
        gh = client.get('/simulations/%s' % gen.id).get_data(as_text=True)
        check('generating: banner + placeholders', 'id="spGenerating"' in gh and 'Layer 1 is being written' in gh)

        # --------------------------------------------------------------
        print('\n[8] Backfill (no model)')
        import app as app_pkg
        import backfill_analysis_bullets as bf
        real_create = app_pkg.create_app
        app_pkg.create_app = lambda *a, **k: app
        try:
            l2 = SimulationLayer.query.get(l2.id)
            l2.analysis = None
            db.session.commit()
            bf.main([])
            check('dry run writes nothing', SimulationLayer.query.get(l2.id)._analysis_bullets is None)
            bf.main(['--apply'])
            db.session.expire_all()   # the script commits in its own app-context session
            got = SimulationLayer.query.get(l2.id).analysis
            check('apply writes narrative bullets', got.get('source') == 'narrative' and len(got['bullets']) == 3, got)
            check('existing model bullets untouched', SimulationLayer.query.get(l1.id).analysis['source'] == 'model')
            check('empty narrative skipped', SimulationLayer.query.get(l3.id)._analysis_bullets is None)
        finally:
            app_pkg.create_app = real_create

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED: ' + '; '.join(FAIL))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
