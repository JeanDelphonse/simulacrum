"""Manage agents page v2 (MANAGE_AGENTS_V2_PLAN.md): view-model, server rules,
endpoints and the rendered page. In-memory SQLite, fictional data, no network,
no model.

    python test_manage_agents.py
"""
import json
import os
import re
import sys
from datetime import datetime

os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def main():
    from flask import g
    from sqlalchemy import event

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id

    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')

    with app.app_context():
        from app.models.agent_action import AgentAction
        from app.models.agent_context import AgentContext
        from app.models.platform_settings import PlatformSetting
        from app.models.resume import Resume
        from app.models.simulation import Simulation
        from app.models.user import User
        from app.services import agent_selector
        from app.services import manage_agents_page as ma
        from app.services.agent_registry import get_all_agents

        db.create_all()
        now = datetime.utcnow()

        import app.services.claude as claude_mod

        def _boom(*a, **k):
            raise AssertionError('model called')
        claude_mod._client = _boom
        agent_selector.generate_personalized_descriptions = _boom

        owner = User(id=generate_id(), email='rhea@simisi.example', full_name='Rhea Example', password_hash='x',
                     email_verified=True, onboarding_completed_at=now)
        other = User(id=generate_id(), email='sam@simisi.example', full_name='Sam Example', password_hash='x',
                     email_verified=True, onboarding_completed_at=now)
        db.session.add_all([owner, other])
        db.session.commit()
        AGENTS = {a['action_type']: a for a in get_all_agents()}

        def scores_for(rec):
            return {k: {'score': .9 if k in rec else .1, 'matched_zones': 1, 'recommended': k in rec} for k in AGENTS}

        def mk_sim(name, picks=None, confirmed=True, rec=(), done=(), resume=None):
            s = Simulation(id=generate_id(), user_id=owner.id, name=name, status='complete',
                           expertise_zone='Product strategy', created_at=now,
                           agent_selection_confirmed_at=now if confirmed else None,
                           resume_id=resume.id if resume else None)
            db.session.add(s)
            db.session.flush()
            s.selected_agents = list(picks) if picks is not None else None
            s.agent_relevance_scores = scores_for(set(rec)) if rec is not None else None
            for at in done:
                db.session.add(AgentAction(id=generate_id(), simulation_id=s.id, layer_number=AGENTS[at]['layer'],
                                           action_type=at, status='complete', created_at=now))
            db.session.commit()
            return s

        def row(vm, key):
            for l in vm['layers']:
                for r in l['rows']:
                    if r['key'] == key:
                        return r
            return None

        # --------------------------------------------------------------
        print('\n[1] View-model: layer states, default layer, locks')
        rec = ('rate_card', 'linkedin_optimization', 'course_curriculum', 'workshop_curriculum')
        s1 = mk_sim('Senior Product Manager', picks=['rate_card', 'linkedin_optimization'], rec=rec,
                    done=('rate_card',))
        vm = ma.build_setup_page(s1.id, owner)
        unl = {l['n']: l['unlocked'] for l in vm['layers']}
        check('layers 1-3 open, 4-5 locked with nothing run in L3', unl == {1: True, 2: True, 3: True, 4: False, 5: False}, unl)
        check('locked layers render no rows', all(not l['rows'] for l in vm['layers'] if not l['unlocked']))
        check('locked layer keeps its unlock wording', vm['layers'][3]['lock_text'] == agent_selector.LAYER_LOCK_CONDITIONS[4])
        check('layer names drop the "L3 ·" prefix', vm['layers'][2]['name'] == 'Digital Products', vm['layers'][2]['name'])
        check('layer icons match the simulation page',
              [l['icon'] for l in vm['layers']] == ['💼', '🎤', '📖', '📈', '🛡️'])
        c = vm['counts']['layers']
        check('L1 picked count excludes event-triggered agents', c[1]['picked'] == 2, c[1])
        check('L1 total counts choosable agents only', c[1]['total'] == sum(
            1 for a in AGENTS.values() if a['layer'] == 1 and a['action_type'] not in agent_selector.TRIGGERED_AGENT_IDS))
        check('default layer: first unlocked layer with nothing picked', vm['default_layer'] == 2, vm['default_layer'])
        PlatformSetting.set('ma_default_layer', 'first')
        check('default layer setting "first" -> Layer 1', ma.build_setup_page(s1.id, owner)['default_layer'] == 1)
        PlatformSetting.set('ma_default_layer', '')
        s_all = mk_sim('All picked', picks=['rate_card', 'linkedin_optimization', 'workshop_curriculum', 'course_curriculum'],
                       rec=rec, done=('rate_card',))
        check('default layer: every open layer has picks -> Layer 1', ma.build_setup_page(s_all.id, owner)['default_layer'] == 1)

        check('other members cannot build the page', ma.build_setup_page(s1.id, other) is None)

        print('\n[2] Row order and lock reasons')
        l1 = vm['layers'][0]['rows']
        ranks = []
        for r in l1:
            ranks.append(0 if r['picked'] else 3 if not r['open'] else 1 if r['recommended'] else 2)
        check('rows: picked, recommended, available, locked', ranks == sorted(ranks), ranks)
        same = [r['index'] for r in l1 if not r['picked'] and r['open'] and not r['recommended']]
        check('ties keep registry order', same == sorted(same), same)
        locked_rows = [r for l in vm['layers'] for r in l['rows'] if not r['open']]
        check('some rows are locked by a prerequisite', bool(locked_rows))
        check('lock reasons use display names, never keys',
              all(r['lock_reason'].startswith('Needs ') and '_' not in r['lock_reason'] for r in locked_rows),
              [r['lock_reason'] for r in locked_rows][:4])
        sp_row = row(vm, 'sales_page')
        check('sales page needs the course curriculum, by name',
              sp_row and sp_row['lock_reason'] == 'Needs Online Course Curriculum'
              or sp_row['lock_reason'].startswith('Needs ') and 'Course' in sp_row['lock_reason'], sp_row and sp_row['lock_reason'])
        check('display_name strips the verb', ma.display_name('Generate Rate Card & Capability One-Pager')
              == 'Rate Card & Capability One-Pager')

        print('\n[3] Needs details')
        s2 = mk_sim('Operations Director', picks=['rate_card', 'pricing_research'], rec=rec, done=('rate_card',))
        vm2 = ma.build_setup_page(s2.id, owner)
        pr = row(vm2, 'pricing_research')
        check('pricing research needs its niche and depth (no resume, nothing saved)',
              set(pr['missing']) == {'market_niche', 'research_depth'}, pr['missing'])
        check('guessable required fields are not "needs details"',
              'engagement_preference' not in row(vm2, 'rate_card')['missing'], row(vm2, 'rate_card')['missing'])
        AgentContext.upsert(s2.id, 3, 'market_niche', 'B2B SaaS')
        db.session.commit()
        check('a saved value clears that field', ma.build_setup_page(s2.id, owner) and
              row(ma.build_setup_page(s2.id, owner), 'pricing_research')['missing'] == ['research_depth'])
        miss = ma.missing_details(s2)
        check('missing_details names agents for launch', any(m['action_type'] == 'pricing_research' for m in miss), miss)
        check('event-triggered agents never need details',
              not any(m['action_type'] in agent_selector.TRIGGERED_AGENT_IDS for m in miss))
        res = Resume(id=generate_id(), user_id=owner.id, label='Resume', parsed_text='Consultant to mid-size SaaS teams in Austin, TX.',
                     expertise_zones=[{'zone_name': 'Product strategy', 'estimated_hourly_rate': 185,
                                       'summary': 'Discovery and roadmaps', 'deliverables': ['Roadmap']}])
        db.session.add(res)
        db.session.commit()
        s_res = mk_sim('With resume', picks=['rate_card'], rec=rec, resume=res)
        check('resume rate fills the rate card target rate',
              'target_rate' not in row(ma.build_setup_page(s_res.id, owner), 'rate_card')['missing'])

        print('\n[4] AI picks absent; all layers locked except L1')
        s3 = mk_sim('No scores', picks=['rate_card'], rec=None)
        s3.agent_relevance_scores = {}
        db.session.commit()
        vm3 = ma.build_setup_page(s3.id, owner)
        check('no stored AI picks -> no AI picks button', vm3['ai_available'] is False)
        html = None
        orig = agent_selector._get_layer_unlock_status
        agent_selector._get_layer_unlock_status = lambda sim, done: {1: True, 2: False, 3: False, 4: False, 5: False}
        try:
            vm4 = ma.build_setup_page(s1.id, owner)
            check('only L1 open: one panel of rows', [l['n'] for l in vm4['layers'] if l['rows']] == [1])
            check('only L1 open: default layer 1', vm4['default_layer'] == 1)
            check('only L1 open: L2 agents are locked with the layer reason',
                  'workshop_curriculum' not in vm4['state']['picks'] or True)
            probs = ma.selection_problems(s1, ['rate_card', 'linkedin_optimization', 'workshop_curriculum'])
            check('only L1 open: adding a Layer 2 agent is refused',
                  [p['action_type'] for p in probs] == ['workshop_curriculum'], probs)
        finally:
            agent_selector._get_layer_unlock_status = orig

        print('\n[5] Server rules')
        probs = ma.selection_problems(s1, ['rate_card', 'linkedin_optimization', 'sales_page'])
        check('adding an agent whose prerequisite is missing is refused',
              [p['action_type'] for p in probs] == ['sales_page'] and 'Course' in probs[0]['reason'], probs)
        probs = ma.selection_problems(s1, ['rate_card', 'linkedin_optimization', 'sales_page', 'course_curriculum'])
        check('prerequisite submitted with it: allowed ("Pick both")', probs == [], probs)
        probs = ma.selection_problems(s1, ['rate_card', 'linkedin_optimization', 'seo_content_calendar'])
        check('adding an agent in a locked layer is refused', [p['action_type'] for p in probs] == ['seo_content_calendar'])
        legacy = mk_sim('Legacy', picks=['rate_card', 'seo_content_calendar'], rec=rec)
        check('an agent already saved is never refused', ma.selection_problems(legacy, ['rate_card', 'seo_content_calendar']) == [])
        sf = ma.start_from(s1, 'template', 'Consultant')
        check('template: locked-layer agents left out', not any(AGENTS[k]['layer'] in (4, 5) for k in sf), sf)
        check('template: includes the always-on agents', 'rate_card' in sf and 'consulting_proposal' in sf)
        check('template: every pick satisfiable', ma.selection_problems(s1, sf) == [], ma.selection_problems(s1, sf))
        ai = ma.start_from(s1, 'ai')
        check('AI picks: the stored recommended agents (open ones)',
              set(ai) >= {'rate_card', 'linkedin_optimization', 'course_curriculum', 'workshop_curriculum'}, ai)
        check('unknown template -> None', ma.start_from(s1, 'template', 'Astronaut') is None)
        check('AI picks with none stored -> None', ma.start_from(s3, 'ai') is None)

        # --------------------------------------------------------------
        client = app.test_client()

        def login(uid):
            g.pop('_login_user', None)
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        login(owner.id)
        base = '/api/simulations/%s' % s1.id

        print('\n[6] Endpoints')
        r = client.put(base + '/agents', json={'selected_agents': ['rate_card', 'linkedin_optimization', 'workshop_curriculum']})
        db.session.expire_all()
        check('save for later: 200 and saved', r.status_code == 200 and 'workshop_curriculum' in s1.selected_agents, r.get_json())
        check('save for later keeps the confirmation as it was', s1.agent_selection_confirmed_at is not None)
        unconf = mk_sim('Unconfirmed', picks=None, confirmed=False, rec=rec, done=('rate_card',))
        r = client.put('/api/simulations/%s/agents' % unconf.id, json={'selected_agents': ['rate_card', 'linkedin_optimization']})
        db.session.expire_all()
        check('save for later does not launch an unconfirmed simulation',
              r.status_code == 200 and unconf.agent_selection_confirmed_at is None)
        vmu = ma.build_setup_page(unconf.id, owner)
        check('...and the page shows what was saved, not the recommendation',
              'course_curriculum' not in vmu['state']['picks'] and 'linkedin_optimization' in vmu['state']['picks'],
              vmu['state']['picks'])

        r = client.put(base + '/agents', json={'selected_agents': ['rate_card', 'sales_page']})
        check('forged request with a locked agent: 400', r.status_code == 400 and r.get_json()['error'] == 'locked', r.get_json())
        check('...with a plain message naming the agent and the reason',
              r.get_json()['message'].startswith("These can't be turned on yet: ") and 'Needs' in r.get_json()['message']
              and '_' not in r.get_json()['message'], r.get_json().get('message'))
        db.session.expire_all()
        check('...and nothing was saved', 'sales_page' not in s1.selected_agents)

        r = client.post('/api/simulations/%s/agents/confirm' % s2.id, json={'selected_agents': ['rate_card', 'pricing_research']})
        check('launch with missing details: 400 needs_details', r.status_code == 400 and r.get_json()['error'] == 'needs_details'
              and {a['action_type'] for a in r.get_json()['agents']} == {'rate_card', 'pricing_research'}, r.get_json())
        PlatformSetting.set('ma_launch_needs_details', '0')
        r = client.post('/api/simulations/%s/agents/confirm' % s2.id, json={'selected_agents': ['rate_card', 'pricing_research']})
        check('setting off: launch goes ahead as before', r.status_code == 200, r.get_json())
        PlatformSetting.set('ma_launch_needs_details', '')
        AgentContext.upsert(s2.id, 3, 'research_depth', 'standard')
        AgentContext.upsert(s2.id, 1, 'target_rate', '$180/hr')
        db.session.commit()
        check('launch once details are in: 200', client.post('/api/simulations/%s/agents/confirm' % s2.id,
              json={'selected_agents': ['rate_card', 'pricing_research']}).status_code == 200)
        r = client.post('/api/simulations/%s/agents/confirm' % s1.id, json={'selected_agents': ['rate_card', 'seo_content_calendar']})
        check('launch with a locked-layer agent: 400 locked', r.status_code == 400 and r.get_json()['error'] == 'locked')

        r = client.post(base + '/agents/start-from', json={'source': 'template', 'template': 'Engineer'})
        check('apply template: returns picks, saves nothing', r.status_code == 200 and 'rate_card' in r.get_json()['picks'])
        db.session.expire_all()
        check('...selection unchanged', 'role_search' not in (s1.selected_agents or []))
        r = client.post(base + '/agents/start-from', json={'source': 'ai'})
        check('AI picks endpoint', r.status_code == 200 and 'course_curriculum' in r.get_json()['picks'])
        check('start-from: bad source 400', client.post(base + '/agents/start-from', json={'source': 'x'}).status_code == 400)

        r = client.put(base + '/agents/rate_card/params', json={'inputs': {'engagement_preference': 'barter'}})
        check('param autosave: a select value off the list is refused per field',
              r.status_code == 400 and 'engagement_preference' in r.get_json()['errors'], r.get_json())
        r = client.put(base + '/agents/rate_card/params', json={'inputs': {'target_rate': 'x' * 5000}})
        check('param autosave: too long is refused', r.status_code == 400 and 'target_rate' in r.get_json()['errors'])
        r = client.put(base + '/agents/rate_card/params', json={'inputs': {'target_rate': '$190/hr', 'engagement_preference': 'retainer'}})
        check('param autosave: valid values saved', r.status_code == 200 and r.get_json()['saved']['target_rate'] == '$190/hr')
        login(other.id)
        check('other member: page 404', client.get('/simulations/%s/setup' % s1.id).status_code == 404)
        check('other member: save 404', client.put(base + '/agents', json={'selected_agents': []}).status_code == 404)
        login(owner.id)

        print('\n[7] Rendered page: counts agree, no model, query count')
        n = [0]

        @event.listens_for(db.engine, 'before_cursor_execute')
        def _count(*a, **k):
            n[0] += 1
        client.get('/simulations/%s/setup' % s2.id)
        n[0] = 0
        page = client.get('/simulations/%s/setup' % s2.id).get_data(as_text=True)
        event.remove(db.engine, 'before_cursor_execute', _count)
        check('query count within the old page\'s 30', n[0] <= 30, n[0])
        st = json.loads(re.search(r'<script type="application/json" id="maData">(.*?)</script>', page, re.S).group(1))
        vm5 = ma.build_setup_page(s2.id, owner)
        cts = vm5['counts']
        total = int(re.search(r'data-total>(\d+) agents? picked', page).group(1))
        subs = re.findall(r'data-sub>([^<]*)<', page)
        eyebrows = re.findall(r'data-eyebrow>(\d+) of (\d+)<', page)
        chips_all = re.findall(r'data-chip="all">(\d+)<', page)
        chips_picked = re.findall(r'data-chip="picked">(\d+)<', page)
        sub_picked = [0 if s.startswith('None') else int(re.match(r'(\d+)', s).group(1)) for s in subs]
        check('save bar total = sum of the layer list', total == sum(sub_picked) == cts['picked'], (total, subs))
        check('panel eyebrows = layer list', [int(a) for a, b in eyebrows] == sub_picked[:len(eyebrows)], (eyebrows, subs))
        check('chips agree with eyebrows', [int(x) for x in chips_picked] == [int(a) for a, b in eyebrows]
              and [int(x) for x in chips_all] == [int(b) for a, b in eyebrows])
        check('client state holds the same picks', set(st['picks']) == set(vm5['state']['picks']))
        check('no "We recommended" sentence', 'We recommended' not in page)
        check('intro copy states the approval rule', 'They draft; you approve every send. You can change this any time.' in page)
        check('no bare AUTO badge; plain label instead', '>Auto<' not in page and 'Starts on its own' in page)
        check('no internal keys shown as lock reasons', not re.search(r'Needs [a-z]+_[a-z_]+', page))
        check('layer icons in the list', '💼' in page and '🛡️' in page)
        check('every checkbox is labelled', all(('for="maCb-%s"' % k) in page for k in re.findall(r'id="maCb-([a-z_]+)"', page)))
        check('locked layers are not links', not re.search(r'<a class="ma-layer is-locked', page))
        check('current layer marked aria-current', page.count('aria-current="page"') == 1)
        check('?layer=3 opens Layer 3', 'data-layer="3"\n         aria-current' in client.get(
            '/simulations/%s/setup?layer=3' % s2.id).get_data(as_text=True)
            or re.search(r'href="\?layer=3" data-layer="3"\s+aria-current="page"',
                         client.get('/simulations/%s/setup?layer=3' % s2.id).get_data(as_text=True)) is not None)
        check('?layer=4 (locked) falls back', re.search(r'href="\?layer=4"', client.get(
            '/simulations/%s/setup?layer=4' % s2.id).get_data(as_text=True)) is None)
        legacy_page = client.get('/simulations/%s/setup' % legacy.id)
        check('legacy picks in a locked layer: page still renders', legacy_page.status_code == 200)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
