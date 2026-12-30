"""Growth Command Center v2 (GCC_V2_PLAN.md): view models, redirects, endpoints and the
rendered tabs. In-memory SQLite, fictional data (every person, company and figure is
invented), no network, no model.

    python test_gcc_v2.py
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta

os.environ.setdefault('SECRET_KEY', 'test-only')
os.environ['SIMISI_NO_SCHEDULER'] = '1'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def visible(html):
    """Page text without scripts, styles or tags."""
    html = re.sub(r'(?is)<(script|style)\b.*?</\1>', ' ', html)
    import html as _h
    return re.sub(r'\s+', ' ', _h.unescape(re.sub(r'(?s)<[^>]+>', ' ', html)))


def main():
    from urllib.parse import parse_qs, urlparse

    from flask import g

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id

    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')

    with app.app_context():
        from app.models import simulation_video as _sv  # noqa: F401  (not loaded by the factory)
        from app.models.agent_action import AgentAction
        from app.models.agent_plan import AgentPlan, PlanStep
        from app.models.artifact import ArtifactVersion
        from app.models.audit_log import AuditLog
        from app.models.layer6 import (ActionItem, Layer6ActionQueue, Layer6Config, Layer6Cycle, Layer6Momentum,
                                       Layer6Outcome)
        from app.models.profile import UserProfile
        from app.models.simulation import IncomeStream, Simulation, SimulationLayer
        from app.models.simulation_video import SimulationVideo
        from app.models.sme import SimiSME, SmeRecommendation
        from app.models.user import User
        from app.services import gcc_codes, gcc_page, world_service

        db.create_all()
        now = datetime.utcnow().replace(microsecond=0)

        import app.services.claude as claude_mod
        calls = []

        def _no_model(*a, **k):
            calls.append(1)
            raise AssertionError('model called')
        claude_mod._client = _no_model

        owner = User(id=generate_id(), email='rhea@simisi.example', full_name='Rhea Example', password_hash='x',
                     email_verified=True, onboarding_completed_at=now)
        other = User(id=generate_id(), email='sam@simisi.example', full_name='Sam Example', password_hash='x',
                     email_verified=True, onboarding_completed_at=now)
        sme = SimiSME(id=generate_id(), first_name='Tomas', last_name='Okafor', email='tomas@simisi.example',
                      phone='+1 555 0100', bio_url='https://simisi.example/u/tomas', zones=['product strategy'])
        db.session.add_all([owner, other, sme])
        db.session.add(UserProfile(user_id=owner.id, username='rhea-example', display_name='Rhea Example',
                                   sme_id=sme.id))
        db.session.commit()

        names = {1: 'Active Income', 2: 'Leveraged Delivery', 3: 'Digital Products', 4: 'Automation & IP',
                 5: 'Wealth Deployment'}

        def make_sim(name, selected, done=(), cycles=0, gap_after=None, escalated=0, plan_pending=0, items=(),
                     income=(), momentum=False, rec=False, videos=0, config=True, active=True, confirmed=True):
            s = Simulation(id=generate_id(), user_id=owner.id, name=name, status='complete',
                           expertise_zone='Product strategy', created_at=now - timedelta(days=90),
                           agent_selection_confirmed_at=(now - timedelta(days=89)) if confirmed else None)
            db.session.add(s)
            db.session.flush()
            s.selected_agents = list(selected)
            for n in range(1, 6):
                layer = SimulationLayer(id=generate_id(), simulation_id=s.id, layer_number=n, layer_name=names[n],
                                        ai_narrative='A fictional narrative.', priority_score=0.5)
                db.session.add(layer)
                db.session.flush()
                if n <= 2:
                    db.session.add(IncomeStream(id=generate_id(), layer_id=layer.id, name='Stream %d' % n,
                                                est_monthly_low=1000 * n, est_monthly_high=4000 * n,
                                                ai_reasoning='Fictional.'))
            if config:
                db.session.add(Layer6Config(simulation_id=s.id, cadence='daily', is_active=active,
                                            active_cycle_limit=30))
            actions = {}
            for at, ln in done:
                a = AgentAction(id=generate_id(), simulation_id=s.id, layer_number=ln, action_type=at,
                                status='complete', created_at=now - timedelta(days=2),
                                completed_at=now - timedelta(days=2), artifact='Fictional output.')
                db.session.add(a)
                db.session.flush()
                db.session.add(ArtifactVersion(action_id=a.id, simulation_id=s.id, layer_number=ln, action_type=at,
                                               version_number=1, content='Fictional.', is_current=True))
                actions[at] = a
            cyc = []
            for i in range(cycles):
                n = i + 1
                days_ago = (cycles - n) + (49 if gap_after and n <= gap_after else 0)
                st = now - timedelta(days=days_ago, hours=3)
                c = Layer6Cycle(id=generate_id(), simulation_id=s.id, cycle_number=n, phase='explore',
                                actions_scored=6, actions_dispatched=2,
                                orchestrator_reasoning='Cycle %d: the rate card and booking page score highest.' % n,
                                user_insight='Your booking page is live; outreach is next.' if n == cycles else None,
                                cycle_started_at=st, cycle_completed_at=st + timedelta(minutes=20))
                db.session.add(c)
                db.session.flush()
                for at, ln in list(done)[:2]:
                    db.session.add(Layer6ActionQueue(simulation_id=s.id, cycle_id=c.id, source_layer=ln,
                                                     action_type=at, priority_score=0.8, status='complete',
                                                     agent_action_id=actions[at].id, dispatched_at=st,
                                                     completed_at=st + timedelta(minutes=10)))
                cyc.append(c)
            for _ in range(escalated):
                db.session.add(Layer6ActionQueue(simulation_id=s.id, cycle_id=cyc[-1].id, source_layer=1,
                                                 action_type='consulting_outreach', priority_score=0.5,
                                                 status='escalated',
                                                 escalation_reason='Sending to 12 new contacts needs your approval.'))
            for _ in range(plan_pending):
                p = AgentPlan(agent_key='cold_email_campaign', simulation_id=s.id, user_id=owner.id,
                              action_id=next(iter(actions.values())).id if actions else None, goal='Book two calls')
                db.session.add(p)
                db.session.flush()
                db.session.add(PlanStep(plan_id=p.id, seq_index=0, tool_key='send_email', method='send',
                                        expected='Send the first email to 5 contacts', required_reason='blast',
                                        approval_status='pending'))
            for t, tier, title in items:
                db.session.add(ActionItem(simulation_id=s.id, user_id=owner.id, item_type=t, urgency_tier=tier,
                                          title=title, action_label='Open', action_url='/settings/profile',
                                          layer_number=1))
            for ln, month, amt in income:
                db.session.add(Layer6Outcome(simulation_id=s.id, layer_number=ln, reporting_month=month,
                                             actual_income=amt, reported_by='user'))
            if momentum:
                db.session.add(Layer6Momentum(simulation_id=s.id, snapshot_date=(now - timedelta(days=3)).date(),
                                              email_list_size=120, linkedin_connections=640))
            if rec:
                db.session.add(SmeRecommendation(sme_id=sme.id, user_id=owner.id, simulation_id=s.id,
                                                 type='add_agent', payload='{"action_type": "speaking_proposals"}',
                                                 rationale='Your workshop record suits paid talks.'))
            for k in range(videos):
                db.session.add(SimulationVideo(id=generate_id(), simulation_id=s.id, user_id=owner.id,
                                               format='square', duration_seconds=[74, 140][k % 2], status='complete',
                                               video_path='voice/fake%d.mp4' % k, created_at=now - timedelta(days=k)))
            db.session.commit()
            return s

        sel = ['rate_card', 'booking_page', 'linkedin_optimization', 'cold_email_campaign', 'consulting_outreach',
               'speaker_fee_rider', 'workshop_curriculum']
        month = now.strftime('%Y-%m')
        busy = make_sim('Senior Product Manager', sel,
                        done=[('rate_card', 1), ('booking_page', 1), ('linkedin_optimization', 1)],
                        cycles=10, gap_after=7, escalated=2, plan_pending=1,
                        items=[('postal_address_required', 1, 'Add a postal address before outreach can send'),
                               ('agent_complete', 3, 'Your booking page is ready')],
                        income=[(1, month, 1200), (1, (now - timedelta(days=40)).strftime('%Y-%m'), 800)],
                        momentum=True, rec=True, videos=2)
        quiet = make_sim('Data Platform Engineer', ['rate_card'], done=[('rate_card', 1)], cycles=1)
        empty = make_sim('Operations Director', ['rate_card'], config=False)
        paused = make_sim('Paused Analyst', ['rate_card'], cycles=1, active=False)
        unconf = make_sim('Unconfirmed Designer', ['rate_card'], confirmed=False, cycles=1)
        theirs = make_sim('Someone Else', ['rate_card'])
        theirs.user_id = other.id
        db.session.commit()

        client = app.test_client()
        rctx = app.test_request_context('/')
        rctx.push()   # url_for for direct view-model calls

        def login(uid):
            g.pop('_login_user', None)
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        login(owner.id)

        def gcc(sim, qs=''):
            return '/simulations/%s/gcc%s' % (sim.id, qs)

        def page(sim, qs):
            g.pop('_gcc_ctx', None)
            r = client.get(gcc(sim, qs))
            return r, r.get_data(as_text=True)

        # ------------------------------------------------------------------
        print('\n[1] Redirects from the eight-tab GCC (302, other parameters kept)')
        first, last = (Layer6Cycle.query.filter_by(simulation_id=busy.id).order_by(Layer6Cycle.cycle_number).first(),
                       Layer6Cycle.query.filter_by(simulation_id=busy.id).order_by(
                           Layer6Cycle.cycle_number.desc()).first())
        rows = [
            ('', {'tab': 'today'}, ''),
            ('?tab=journey', {'tab': 'today'}, ''),
            ('?tab=queue', {'tab': 'today'}, 'needs-you'),
            ('?tab=escalations', {'tab': 'today'}, 'needs-you'),
            ('?tab=escalations&view=list', {'tab': 'today'}, 'needs-you'),
            ('?tab=income', {'tab': 'results'}, ''),
            ('?tab=momentum', {'tab': 'results'}, 'signals'),
            ('?tab=cycle', {'tab': 'activity'}, ''),
            ('?tab=visuals', {'tab': 'activity'}, ''),
            ('?tab=network', {'tab': 'agents', 'view': 'map'}, ''),
            ('?tab=network&view=world', {'tab': 'agents', 'view': 'map'}, ''),
            ('?tab=network&view=list', {'tab': 'agents', 'view': 'how'}, ''),
            ('?tab=network&replay=%s' % first.id, {'tab': 'agents', 'view': 'map', 'replay': first.id}, ''),
            ('?tab=network&replay=%s' % last.id, {'tab': 'agents', 'view': 'map', 'replay': last.id}, ''),
            ('?tab=cycle&cycle=%s' % last.id, {'tab': 'activity', 'cycle': last.id}, ''),
            ('?tab=network&peers=1', {'tab': 'agents', 'view': 'map', 'peers': '1'}, ''),
            ('?tab=nonsense&x=1', {'tab': 'today', 'x': '1'}, ''),
        ]
        for qs, want, frag in rows:
            r = client.get(gcc(busy, qs))
            loc = r.headers.get('Location', '')
            u = urlparse(loc)
            got = {k: v[0] for k, v in parse_qs(u.query).items()}
            check('redirect %-34s -> %s%s' % (qs or '(no tab)', want, '#' + frag if frag else ''),
                  r.status_code == 302 and got == want and u.fragment == frag and u.path.endswith(gcc(busy)),
                  (r.status_code, loc))
        for t in gcc_page.TABS:
            check('no redirect for tab=%s' % t, client.get(gcc(busy, '?tab=' + t)).status_code == 200)
        check('agents with unknown view renders the Table (no redirect)',
              client.get(gcc(busy, '?tab=agents&view=bogus')).status_code == 200)
        check('another member\'s GCC is 403', client.get(gcc(theirs, '?tab=today')).status_code == 403)

        # replay deep links for the first and the last cycle (replay needs World + Run Videos, as before)
        from app.models.platform_settings import PlatformSetting
        from app.services import run_video_config as rvc
        PlatformSetting.set('world_enabled', 'true')
        rvc.set('rv_enabled', True, None)
        for label, c in (('first', first), ('last', last)):
            r, html = page(busy, '?tab=agents&view=map&replay=%s' % c.id)
            check('replay deep link, %s cycle: Map renders with the replay engine' % label,
                  r.status_code == 200 and 'world_replay.js' in html and 'id="wewRoot"' in html
                  and 'class="wew-bar"' in html, r.status_code)
            r = client.get('/api/simulations/%s/cycles/%s/run-video' % (busy.id, c.id))
            check('replay data for the %s cycle comes from the stored storyboard endpoint' % label,
                  r.status_code == 200 and isinstance(r.get_json(), dict), r.status_code)

        rvc.set('rv_enabled', False, None)
        r, html = page(busy, '?tab=agents&view=map')
        check('Run Videos off: no replay on the Map', 'world_replay.js' not in html and 'id="mapReplay"' not in html)
        r, html = page(busy, '?tab=activity')
        check('Run Videos off: no replay links in Activity', 'replay=' not in html)
        rvc.set('rv_enabled', True, None)
        r, html = page(busy, '?tab=activity')
        check('Run Videos on: Activity links each cycle to its Map replay', 'replay=%s' % last.id in html)
        PlatformSetting.set('world_enabled', 'false')
        r, html = page(busy, '?tab=agents&view=map')
        check('World off: the Map view is not offered and map links open the Table',
              r.status_code == 200 and '<table class="gcc-table">' in html and 'view=map' not in html
              and 'id="wewRoot"' not in html and 'world_replay.js' not in html)
        r, html = page(busy, '?tab=activity')
        check('World off: no Map replay links', 'view=map' not in html)
        PlatformSetting.set('world_enabled', 'true')

        # ------------------------------------------------------------------
        print('\n[2] Needs you and the shared counts')
        ctx = gcc_page.context(busy, owner)
        needs = gcc_page.needs_you(ctx)
        check('drafts: the pending plan step', needs['counts']['drafts'] == 1, needs['counts'])
        check('decisions: 2 escalations + 1 critical action item', needs['counts']['decisions'] == 3, needs['counts'])
        check('expert suggestions: 1 pending recommendation', needs['counts']['expert'] == 1, needs['counts'])
        check('informational item is an update, not counted', len(needs['updates']) == 1 and needs['total'] == 5)
        r, html = page(busy, '?tab=today')
        check('header badge shows the same total', re.search(r'gcc-badge[^>]*>\s*5\s*<', html) is not None)
        check('Today: id="needs-you" present', 'id="needs-you"' in html)
        check('Today: the three counts', all(x in html for x in ('Drafts to approve', 'Decisions', 'Expert suggestions')))
        check('Today: footer wording', "Nothing is sent without your approval." in html)
        check('Today: an informational item is labelled Update, not Decision',
              re.search(r'gcc-item-kind">\s*Update\s*<', html) is not None)
        kinds = re.findall(r'gcc-item-kind">\s*([^<]*?)\s*<', html)
        check('Today: escalations are labelled Decision, only the informational item says Update',
              kinds.count('Update') == 1 and kinds.count('Decision') >= 3, kinds)
        check('Today: every item carries its bucket, matching the counts',
              len(set(re.findall(r'data-key="([^"]+)"[^>]*data-bucket="decisions"', html))) == 3
              and len(set(re.findall(r'data-key="([^"]+)"[^>]*data-bucket="drafts"', html))) == 1, html.count('data-bucket'))
        check('Today: the three count tiles are addressable for live updates',
              all('data-count="%s"' % b in html for b in ('drafts', 'decisions', 'expert')))
        check('Today: the explore line uses the engine switch point (cycle 20)',
              'From cycle 20 it focuses on what worked.' in visible(html))
        check('expert card: role from the expert zone', 'Product strategy expert' in visible(html))
        r, qhtml = page(quiet, '?tab=today')
        check('nothing waiting: "Nothing waiting. Your agents are working."',
              'Nothing waiting. Your agents are working.' in qhtml)
        check('no badge when nothing waits', 'class="gcc-badge"' not in qhtml)

        counts = gcc_page.engine_counts(ctx)
        today = gcc_page.build_gcc_today(ctx)
        g.pop('_gcc_ctx', None)
        agents = gcc_page.build_gcc_agents(gcc_page.context(busy, owner), 'map')
        same = all(t['on'] == c['on'] and t['done'] == c['done'] for t, c in zip(today['layers'], counts['layers']))
        check('Today layer rows use engine_counts', same)
        lane_on = {l['layer']: l['on'] for l in agents['lanes']}
        check('Map lanes use the same counts', all(lane_on[c['layer']] == c['on'] for c in counts['layers']))
        per_layer = {}
        for row in agents['rows']:
            per_layer[row['layer']] = per_layer.get(row['layer'], 0) + 1
        check('Table rows per layer = counts per layer',
              all(per_layer.get(c['layer'], 0) == c['on'] for c in counts['layers']), (per_layer, lane_on))
        r, thtml = page(busy, '?tab=agents&view=table')
        check('Table title "Your N active agents" matches', 'Your %d active agent' % counts['on'] in thtml)
        check('Today never shows "0 of 0 agents"', '0 of 0' not in visible(html))

        # ------------------------------------------------------------------
        print('\n[3] Suggested next step')
        world = world_service.build_world(busy, use_cache=False)
        nodes = {n['action_type']: n for n in world['nodes']}
        sug = gcc_page.suggested_step(ctx)
        check('a suggestion exists for the busy simulation', sug is not None)
        check('suggestion is not already on', sug and not nodes[sug['action_type']]['active'])
        check('suggestion is not already complete', sug and nodes[sug['action_type']]['status'] != 'complete')
        # Mark the suggested agent complete (but off): it must never be suggested again.
        a = AgentAction(id=generate_id(), simulation_id=busy.id, layer_number=sug['layer'],
                        action_type=sug['action_type'], status='complete', created_at=now, completed_at=now)
        db.session.add(a)
        db.session.commit()
        world_service.invalidate(busy.id)
        g.pop('_gcc_ctx', None)
        sug2 = gcc_page.suggested_step(gcc_page.context(busy, owner))
        check('a completed agent is never suggested', sug2 is None or sug2['action_type'] != sug['action_type'],
              (sug['action_type'], sug2 and sug2['action_type']))
        db.session.delete(a)
        db.session.commit()
        world_service.invalidate(busy.id)
        # Not now
        r = client.post('/simulations/%s/gcc/suggestion/dismiss' % busy.id, json={'action_type': sug['action_type']})
        check('Not now: 200', r.status_code == 200, r.status_code)
        check('Not now: recorded as an audit row',
              AuditLog.query.filter_by(action='gcc_suggestion_dismissed', resource_id=busy.id).count() == 1)
        g.pop('_gcc_ctx', None)
        sug3 = gcc_page.suggested_step(gcc_page.context(busy, owner))
        check('Not now hides that suggestion', sug3 is None or sug3['action_type'] != sug['action_type'])
        check('Not now: unknown agent 400', client.post('/simulations/%s/gcc/suggestion/dismiss' % busy.id,
                                                       json={'action_type': 'nope'}).status_code == 400)
        check('Not now: another member\'s simulation 404',
              client.post('/simulations/%s/gcc/suggestion/dismiss' % theirs.id,
                          json={'action_type': 'rate_card'}).status_code == 404)
        AuditLog.query.filter_by(action='gcc_suggestion_dismissed').delete()
        db.session.commit()
        # Everything on: the card is hidden
        everything = [n['action_type'] for n in world['nodes'] if not n['layer_locked']]
        allon = make_sim('Everything On', everything)
        g.pop('_gcc_ctx', None)
        check('nothing qualifies: no suggestion', gcc_page.suggested_step(gcc_page.context(allon, owner)) is None)
        r, ahtml = page(allon, '?tab=today')
        check('nothing qualifies: card hidden', 'id="gccSuggestion"' not in ahtml)

        # Turn it on (the Manage Agents endpoints)
        g.pop('_gcc_ctx', None)
        sel_state = gcc_page.selection_state(gcc_page.context(busy, owner))
        r = client.put('/api/simulations/%s/agents' % busy.id,
                       json={'selected_agents': sel_state['picks'] + [sug['action_type']]})
        check('Turn it on (confirmed): PUT /agents 200', r.status_code == 200, r.status_code)
        g.pop('_gcc_ctx', None)
        w2 = world_service.build_world(db.session.get(Simulation, busy.id))
        check('Turn it on: the agent is now on', any(n['action_type'] == sug['action_type'] and n['active']
                                                     for n in w2['nodes']))
        g.pop('_gcc_ctx', None)
        sug4 = gcc_page.suggested_step(gcc_page.context(busy, owner))
        check('Turn it on: it is no longer suggested', sug4 is None or sug4['action_type'] != sug['action_type'])
        r = client.put('/api/simulations/%s/agents' % busy.id, json={'selected_agents': sel_state['picks']})
        check('Turn off: PUT /agents 200', r.status_code == 200)
        uc = gcc_page.selection_state(gcc_page.context(unconf, owner))
        check('unconfirmed selection is flagged so the client confirms', uc['confirmed'] is False)
        r = client.post('/api/simulations/%s/agents/confirm' % unconf.id,
                        json={'selected_agents': uc['picks'] + ['linkedin_optimization']})
        check('Turn it on (unconfirmed): details rule still applies (needs_details 400)',
              r.status_code == 400 and (r.get_json() or {}).get('error') == 'needs_details', r.get_json())
        from app.models.platform_settings import PlatformSetting
        PlatformSetting.set('ma_launch_needs_details', '0')
        r = client.post('/api/simulations/%s/agents/confirm' % unconf.id,
                        json={'selected_agents': uc['picks'] + ['linkedin_optimization']})
        PlatformSetting.set('ma_launch_needs_details', '')
        check('Turn it on (unconfirmed): POST /agents/confirm 200', r.status_code == 200, r.get_json())
        check('confirm records the selection', db.session.get(Simulation, unconf.id).agent_selection_confirmed_at is not None)
        toggle_js = open('app/static/js/gcc_agents_toggle.js', encoding='utf-8').read()
        check('Turn it on uses PUT /agents or POST /agents/confirm only',
              "'/agents' + (sel.confirmed ? '' : '/confirm')" in toggle_js and "'PUT' : 'POST'" in toggle_js)

        # ------------------------------------------------------------------
        print('\n[4] Activity: gaps, paging, cycle detail')
        check('gap divider over the setting', gcc_page.gap_divider(datetime(2026, 12, 28), datetime(2026, 11, 9), 7)
              == 'No cycles for 7 weeks · Nov 9 to Dec 28')
        check('no divider at the setting', gcc_page.gap_divider(datetime(2026, 12, 8), datetime(2026, 12, 1), 7) is None)
        check('short gaps in days', gcc_page.gap_divider(datetime(2026, 12, 11), datetime(2026, 12, 1), 7)
              == 'No cycles for 10 days · Dec 1 to Dec 11')
        r, html = page(busy, '?tab=activity')
        check('Activity: one divider for the 7-week break', len(re.findall(r'No cycles for 7 weeks', html)) == 1)
        check('Activity: latest cycle expanded, others collapsed',
              html.count('aria-expanded="true" aria-controls="cycBody-') == 1
              and 'aria-expanded="true" aria-controls="cycBody-%s"' % last.id in html)
        check('Activity: next phase as the engine decides it, with the switch',
              'Next cycle: exploring' in visible(html) and 'id="phaseToggle" data-phase="explore"' in html
              and 'Switch to focusing now' in html)
        check('Activity: four plain steps', all(w in html for w in ('1 Gather', '2 Rank', '3 Run', '4 Report')))
        check('Activity: "Show the run order" mounts the agent network', 'data-dag="%s"' % last.id in html
              and 'id="runGraph"' in html and 'id="anv-canvas"' in html and 'id="dagSvg"' not in html)
        check('Activity: produced links Open + PDF', '/artifacts/' in html and 'PDF' in html)
        check('Activity: Watch replay links to the Map replay',
              'view=map&amp;replay=%s' % last.id in html or 'replay=%s&amp;view=map' % last.id in html
              or ('replay=%s' % last.id in html and 'view=map' in html))
        r, html = page(busy, '?tab=activity&cycle=%s' % first.id)
        check('?cycle= is passed to the page to open that cycle', '"%s"' % first.id in html)
        g.pop('_gcc_ctx', None)
        from app.services import sim_page_config
        r, html = page(busy, '?tab=activity')
        size = int(sim_page_config.all_settings()['gcc_cycles_page_size'])
        check('page size comes from the Admin setting', len(re.findall(r'class="gcc-cycle(?: is-latest)?"', html)) == min(size, 10), size)
        check('cycle numbers: colour-coded by phase, only the newest marked Latest',
              html.count('class="gcc-cycle is-latest"') == 1 and html.count('>Latest</span>') == 1
              and re.search(r'class="gcc-num ph-explore latest"[^>]*>\s*10\s*<', html) is not None
              and re.search(r'class="gcc-num ph-explore"[^>]*>\s*9\s*<', html) is not None)
        r = client.get('/simulations/%s/gcc/cycles?page=1' % busy.id)
        frag = r.get_data(as_text=True)
        check('Load more returns the next cycles as HTML', r.status_code == 200 and
              frag.count('class="gcc-cycle"') == min(size, max(0, 10 - size)), frag.count('class="gcc-cycle"'))
        check('Load more for another member is 403',
              client.get('/simulations/%s/gcc/cycles?page=1' % theirs.id).status_code == 403)
        PlatformSetting.set('gcc_cycles_page_size', '4')
        g.pop('_gcc_ctx', None)
        r2 = client.get('/simulations/%s/gcc/cycles?page=1' % busy.id).get_data(as_text=True)
        PlatformSetting.set('gcc_cycles_page_size', str(size)); g.pop('_gcc_ctx', None)
        check('cycle numbers: an older page is colour-coded with no Latest marker',
              'is-latest' not in r2 and r2.count('gcc-num ph-explore"') == 4, r2.count('gcc-num'))

        # ------------------------------------------------------------------
        print('\n[4b] Explore / focus switch is honoured by the engine')
        from app.services import layer6 as l6
        cfg = Layer6Config.query.filter_by(simulation_id=busy.id).first()
        check('no choice made (default 3): the schedule applies',
              cfg.explore_phase_end_month == 3 and l6.determine_phase(busy.id, 10, cfg) == 'explore'
              and l6.determine_phase(busy.id, l6.EXPLORE_CYCLES + 1, cfg) == 'transition')
        r = client.put('/api/simulations/%s/layer6/phase' % busy.id, json={'phase': 'exploit'})
        db.session.refresh(cfg)
        check('Switch to focusing: the engine focuses from the next cycle',
              r.status_code == 200 and l6.determine_phase(busy.id, 11, cfg) == 'exploit'
              and l6.determine_phase(busy.id, 11) == 'exploit')
        r, html = page(busy, '?tab=activity')
        check('Activity after the switch: next cycle focusing, offers going back',
              'Next cycle: focusing' in visible(html) and 'Go back to exploring' in html)
        r, html = page(busy, '?tab=today')
        check('Today after the switch: the focusing line',
              'Simi is focusing on the approaches that worked best' in visible(html)
              and 'From cycle 20' not in visible(html))
        r = client.put('/api/simulations/%s/layer6/phase' % busy.id, json={'phase': 'explore'})
        db.session.refresh(cfg)
        check('Go back to exploring: the engine explores even past the schedule',
              r.status_code == 200 and l6.determine_phase(busy.id, 40, cfg) == 'explore')
        r, html = page(busy, '?tab=today')
        check('Today after going back: keeps exploring until you switch',
              'Simi keeps trying different approaches until you switch to focusing.' in visible(html))
        check('the Run cycle path passes the config through', "determine_phase(simulation_id, cycle_number, config)"
              in open('app/services/layer6.py', encoding='utf-8').read())
        cfg.explore_phase_end_month = 3
        db.session.commit()

        print('\n[4c] Gather and Rank panels, and no AI cost for members')
        from app.models.integration import UserIntegration
        db.session.add_all([
            UserIntegration(user_id=owner.id, provider='stripe', access_token_enc='x', connected_at=now,
                            last_api_success_at=now - timedelta(days=1)),
            UserIntegration(user_id=owner.id, provider='cal', access_token_enc='x', connected_at=now,
                            token_expires_at=now - timedelta(days=2)),
        ])
        db.session.commit()
        r, html = page(busy, '?tab=activity')
        gather = re.search(r'(?s)<section class="gcc-reveal" id="gather-%s".*?</section>' % last.id, html)
        gtext = visible(gather.group(0)) if gather else ''
        check('Gather: a "Show the sources" control per cycle', 'data-reveal="gather-%s"' % last.id in html)
        check('Gather: built-in services say Built in', 'Outreach email Built in' in gtext)
        check('Gather: a connected account says Connected, with when it last worked',
              re.search(r'Payments Connected \w{3} \d', gtext) is not None, gtext[:300])
        check('Gather: an expired account says Needs attention', re.search(r'Calendar Needs attention', gtext) is not None)
        check('Gather: LinkedIn not connected says so', re.search(r'LinkedIn\S* Not connected', gtext) is not None)
        check('Gather: advanced integrations appear only once connected', 'ConvertKit' not in gtext
              and 'Alpaca' not in gtext)
        check('Gather: no invented "Live" status', ' Live' not in gtext)
        check('Gather: says the states are today\'s', 'Their state today, not at the time of this cycle.' in gtext)
        rank = re.search(r'(?s)<section class="gcc-reveal" id="rank-%s".*?</section>' % last.id, html)
        rtext = visible(rank.group(0)) if rank else ''
        check('Rank: a "Show the ranking" control', 'data-reveal="rank-%s"' % last.id in html)
        check('Rank: real scores 0-100 from the queue', 'Rate Card' in rtext and ' 80 ' in rtext, rtext[:300])
        check('Rank: change since the previous cycle', ' Same ' in rtext)
        rank1 = re.search(r'(?s)<section class="gcc-reveal" id="rank-%s".*?</section>' % first.id,
                          page(busy, '?tab=activity&cycle=%s' % first.id)[1])
        check('Rank: the first cycle has no earlier one, so "New"', rank1 is None or ' New ' in visible(rank1.group(0)))
        check('Rank: every layer range is labelled Simulated', rtext.count('Simulated $') >= 1
              and 'an estimate, not earnings or a promise' in rtext)
        check('Rank: no fixed dollar ranges in the diagram script', 'LAYER_RANGES[layer]' not in
              open('app/static/js/gcc_activity.js', encoding='utf-8').read())
        cyc_ids = [c.id for c in Layer6Cycle.query.filter_by(simulation_id=busy.id).order_by(
            Layer6Cycle.cycle_number.desc()).limit(2).all()]
        d = client.get('/api/simulations/%s/layer6/diff?current=%s&prior=%s' % (busy.id, cyc_ids[0], cyc_ids[1])).get_json()
        labels = [c['label'] for c in d.get('summary_cards', [])]
        check('Compare: the member gets no AI usage cost', 'Cycle Cost' not in labels and len(labels) >= 1, labels)
        check('Compare: the page never shows it either', "c.label !== 'Cycle Cost'" in
              open('app/static/js/gcc_activity.js', encoding='utf-8').read())

        # ------------------------------------------------------------------
        print('\n[5] Results: confirmed vs simulated, leading signals')
        g.pop('_gcc_ctx', None)
        res = gcc_page.build_gcc_results(gcc_page.context(busy, owner))
        check('confirmed total = logged income only', res['confirmed']['total'] == 2000.0, res['confirmed']['total'])
        check('confirmed this month', res['confirmed']['month'] == 1200.0)
        check('simulated figure carries its label and note',
              res['simulated_month'] and res['simulated_month']['label'] == 'Simulated'
              and 'an estimate, not earnings or a promise' == res['simulated_month']['note'])
        r, html = page(busy, '?tab=results')
        check('Results: id="signals"', 'id="signals"' in html)
        check('Results: signals in fieldsets with legends', html.count('<fieldset>') >= 4 and '<legend>' in html)
        check('Results: "Organic search visits" (renamed)', 'Organic search visits' in html
              and 'Organic sessions' not in html)
        check('Results: no Save Indicators button (autosave)', 'Save Indicators' not in html)
        check('Results: "Last updated" shown', 'Last updated' in html)
        check('Results: Fill these in automatically', 'Fill these in automatically' in html)

        mom = '/api/simulations/%s/layer6/momentum' % busy.id
        r = client.post(mom, json={'email_list_size': -1})
        check('autosave: negative is 400 with a field error', r.status_code == 400
              and 'email_list_size' in (r.get_json() or {}).get('errors', {}))
        r = client.post(mom, json={'funnel_opt_in_pct': 150})
        check('autosave: rate over 100 % is 400', r.status_code == 400)
        r = client.post(mom, json={'linkedin_connections': '1.5'})
        check('autosave: whole numbers only', r.status_code == 400)
        r = client.post(mom, json={'linkedin_connections': 'abc'})
        check('autosave: not a number is 400', r.status_code == 400)
        r = client.post(mom, json={'funnel_opt_in_pct': 12.5})
        snap = Layer6Momentum.query.filter_by(simulation_id=busy.id).order_by(Layer6Momentum.snapshot_date.desc()).first()
        check('autosave: percent stored as a fraction', r.status_code == 200 and abs(float(snap.funnel_opt_in_rate) - 0.125) < 1e-9)
        check('autosave: one field does not zero the others', snap.email_list_size == 120 and snap.linkedin_connections == 640,
              (snap.email_list_size, snap.linkedin_connections))
        r = client.post(mom, json={'funnel_opt_in_rate': 0.2})
        db.session.refresh(snap)
        check('old callers sending a fraction still work', r.status_code == 200 and abs(float(snap.funnel_opt_in_rate) - 0.2) < 1e-9)
        check('autosave: unknown fields ignored', client.post(mom, json={'bogus': 5}).status_code == 200)
        r = client.post('/api/simulations/%s/layer6/outcomes' % busy.id,
                        json={'layer_number': 2, 'reporting_month': month, 'actual_income': 300})
        check('Log income uses the existing outcomes endpoint', r.status_code == 201)
        g.pop('_gcc_ctx', None)
        check('logged income counts as confirmed',
              gcc_page.build_gcc_results(gcc_page.context(busy, owner))['confirmed']['total'] == 2300.0)

        # ------------------------------------------------------------------
        print('\n[6] Money labels in the rendered pages')
        world_service.invalidate(busy.id)
        world = world_service.build_world(db.session.get(Simulation, busy.id), use_cache=False)
        sim_figs = set()
        for n in world['nodes']:
            if n.get('role') == 'flow' and (n.get('value') or 0) > 0:
                sim_figs.add(gcc_page.money(n['value']))
        sim_figs.add(gcc_page.money(world['totals'].get('monthly_income', 0)))
        for rng in gcc_page.layer_ranges(busy.id).values():     # the Rank panel's layer ranges
            sim_figs |= set(re.findall(r'\$[\d,]+', rng))
        lane_tot = {}
        for n in world['nodes']:
            if n.get('active') and n.get('role') == 'flow':
                lane_tot[n['layer']] = lane_tot.get(n['layer'], 0) + (n.get('value') or 0)
        sim_figs |= {gcc_page.money(v) for v in lane_tot.values()}
        sim_figs.discard('$0')
        sim_figs -= {'$2,300', '$2,000', '$1,500', '$800', '$1,200', '$300'}     # confirmed figures in this world
        check('the busy world has simulated figures to check', len(sim_figs) >= 2, sorted(sim_figs))
        pages = {}
        for qs in ('?tab=today', '?tab=activity', '?tab=results', '?tab=videos', '?tab=agents&view=table',
                   '?tab=agents&view=map', '?tab=agents&view=how'):
            r, html = page(busy, qs)
            pages[qs] = html
            text = visible(html)
            bad = []
            for fig in sim_figs:
                for m in re.finditer(re.escape(fig) + r'(?![\d,])', text):
                    near = text[max(0, m.start() - 160): m.end() + 160].lower()
                    if 'simulated' not in near and 'estimate' not in near:
                        bad.append(text[max(0, m.start() - 60): m.end() + 40])
            check('%-24s every simulated figure is labelled' % qs, not bad, bad[:2])
            head = re.search(r'(?s)<header class="gcc-head">.*?</header>', html).group(0)
            check('%-24s header shows no money and no "confirmed"' % qs,
                  '$' not in visible(head) and 'confirmed' not in visible(head).lower())
            check('%-24s exactly one Run cycle button' % qs,
                  html.count('id="gccRun"') == 1 and 'diagRunNow' not in html and 'wewRun' not in html)
        check('Results shows the simulated monthly figure with its note',
              'an estimate, not earnings or a promise' in visible(pages['?tab=results']))
        check('Map legend: layer totals are simulated', 'Layer totals are simulated, not earned.' in pages['?tab=agents&view=map'])
        check('Table footnote kept', "It is not money you have earned." in pages['?tab=agents&view=table'])

        # ------------------------------------------------------------------
        print('\n[7] Agents views')
        html = pages['?tab=agents&view=map']
        check('view switch is a nav of links with aria-current', '<nav class="gcc-switch"' in html
              and html.count('aria-current="page"') >= 2)
        check('Map: L5 lane above L1', html.index('data-layer="5"') < html.index('data-layer="1"'))
        check('Map: My N / All toggle', 'data-scope="mine"' in html and 'data-scope="all"' in html)
        check('Map: Compare with peers', 'Compare with peers' in html)
        check('Map: Replay cycle N for the latest cycle', 'Replay cycle %d' % last.cycle_number in html)
        check('Map: no stat boxes', 'Wealth (cum.)' not in html and 'Monthly income' not in visible(html))
        check('Map: suggested card is dashed gold with Turn it on', 'is-suggested' in html and 'Turn it on' in html)
        check('Map: legend items', all(w in html for w in ('>Done<', '>Queued<', '>Waiting<', '>Suggested<')))
        check('Map: shared detail panel', 'id="agentPanel"' in html)
        html = pages['?tab=agents&view=table']
        check('Table: a real table with a row header per agent', '<table class="gcc-table">' in html
              and '<th scope="row">' in html)
        check('Table: Simulated value column', 'Simulated value' in html)
        html = pages['?tab=agents&view=how']
        check('How: four steps', all('· %s' % w in html for w in ('Gather', 'Rank', 'Run', 'Report')))
        check('How: plain labels with code chips', 'Ranking' in html and '<span class="gcc-code">BAY</span>' in html)
        check('How: loop line', "What it learns feeds the next cycle's ranking." in html)
        check('How: system graph mounts only on open', 'id="graphToggle"' in html and 'agent_network.js' not in
              re.sub(r'(?s)window\.GCC_HOW = \{.*?\};', '', html))
        check('How: graph keeps tier filter, zoom, reset and Diff', all(x in html for x in
              ('anv-tier-filter', 'anv-zoom-in', 'anv-reset-layout', 'anv-diff-btn')))
        r = client.get('/api/simulations/%s/layer6/network' % busy.id)
        node_ids = {n['id'] for n in (r.get_json() or {}).get('nodes', [])}
        labels = gcc_codes.labels()
        missing = sorted(i for i in node_ids if i not in labels)
        check('code map covers every code in the graph data', r.status_code == 200 and node_ids and not missing,
              missing[:8])
        step_codes = {c for _k, _t, cs in gcc_codes.STEPS for c in cs} | {c for v in gcc_codes.GROUPS.values()
                                                                          for c in v[2]}
        check('code map covers every How Simi runs code', all(c in labels for c in step_codes))
        check('spec guesses checked: CON is ConvertKit, CAL is Cal.com, BAY is Ranking',
              'ConvertKit' in labels['CON'] and 'Cal.com' in labels['CAL'] and labels['BAY'] == 'Ranking')

        # ------------------------------------------------------------------
        print('\n[8] Today sidebar, Videos, header')
        html = pages['?tab=today']
        text = visible(html)
        check('expert card: name and role', 'Tomas Okafor' in text)
        check('expert card: no phone', '555 0100' not in html)
        check('expert card: email not shown as text (Message uses it)', 'tomas@simisi.example' not in text
              and 'mailto:tomas@simisi.example' in html)
        check('expert card: Change expert link', 'Change expert' in text)
        check('confirmed income card with its explanation', 'Confirmed income' in text and 'Nothing simulated is counted' in text)
        check('explore bar: "Cycle 10 of 30"', 'Cycle 10 of 30' in text)
        check('header pill "Cycle 10 of 30 · Exploring"', 'Cycle 10 of 30 · Exploring' in text)
        check('header: no "Explore"/"Active" badges', 'gcc-status-badge' not in html)
        html = pages['?tab=videos']
        check('Videos: untrained voice shows the training gate, not the builder',
              'Train your voice' in html and 'id="genScriptBtn"' not in html)
        owner.elevenlabs_voice_id = 'fake-voice'
        db.session.commit()
        r, html = page(busy, '?tab=videos')
        text = visible(html)
        check('Videos: overview history with format names', 'LinkedIn post' in text)
        check('Videos: 140 s overview flagged outside the target', 'Outside 60–90 s' in text)
        check('Videos: the 74 s overview is not flagged', text.count('Outside 60–90 s') == 1)
        check('Videos: three formats with shapes', all(w in text for w in ('Square 1080×1080', 'Landscape 1920×1080',
                                                                           'Vertical 1080×1920')))
        check('Videos: Opening and Call to action fixed', html.count('disabled>') >= 2 and 'always on' in text)
        check('Videos: Write the script + next note', 'Write the script' in text and "Next you'll read and edit it" in text)

        # ------------------------------------------------------------------
        print('\n[9] Run cycle keeps its rules')
        r = client.post('/api/simulations/%s/layer6/run' % paused.id)
        check('paused schedule: 400', r.status_code == 400, r.status_code)
        r = client.post('/api/simulations/%s/layer6/run' % empty.id)
        check('no schedule: 404', r.status_code == 404, r.status_code)
        r, html = page(paused, '?tab=today')
        check('paused: header Run button disabled with a reason', re.search(r'id="gccRun"\s+disabled', html) is not None
              and 'Resume your schedule' in html)
        r, html = page(empty, '?tab=today')
        check('not set up: Run button disabled, settings prompt', re.search(r'id="gccRun"\s+disabled', html) is not None
              and 'Set up your schedule' in html)
        shell = open('app/static/js/gcc_shell.js', encoding='utf-8').read()
        check('header button posts to the existing run endpoint', "'/layer6/run'" in shell)
        check('settings suggestions are never fetched on load', "loadSuggestions(" in shell
              and re.search(r"setTimeout\(function \(\) \{\s*openSettings\(\);", shell) is not None
              and "_loadL6Suggestions" not in shell)

        # ------------------------------------------------------------------
        print('\n[10] No model calls, other sims render')
        for s in (busy, quiet, empty, paused, unconf, allon):
            for qs in ('?tab=today', '?tab=activity', '?tab=results', '?tab=videos', '?tab=agents&view=table',
                       '?tab=agents&view=map', '?tab=agents&view=how'):
                r, _ = page(s, qs)
                if r.status_code != 200:
                    check('%s %s renders' % (s.name, qs), False, r.status_code)
        check('every tab renders for every simulation', True)
        check('no model call on any page load', not calls, len(calls))

        # ------------------------------------------------------------------
        print('\n[11] Settings and wording')
        from app.services import legal_text
        spec = sim_page_config.all_settings()
        for key in ('gcc_needs_inline', 'gcc_cycle_gap_days', 'gcc_cycles_page_size', 'gcc_suggest_snooze_days',
                    'gcc_overview_min_seconds', 'gcc_overview_max_seconds', 'gcc_autosave_ms', 'gcc_last_cycle_items'):
            check('Admin setting %s exists' % key, key in spec)
        bodies = legal_text.bodies(['gcc_simulated_label', 'gcc_simulated_note', 'gcc_needs_footer'])
        check('wording comes from legal_text', bodies['gcc_simulated_label'] == 'Simulated')

        # ------------------------------------------------------------------
        print('\n[12] A decision already handled says so, and the page refreshes')
        import threading as _th
        _real_thread = _th.Thread

        class _NoThread:
            def __init__(self, *a, **k): pass
            def start(self): pass
        _th.Thread = _NoThread   # the approve endpoint starts the send in a thread; not under test here
        try:
            esc = Layer6ActionQueue.query.filter_by(simulation_id=busy.id, status='escalated').first()
            base = '/api/simulations/%s/layer6/escalations/%s/' % (busy.id, esc.id)
            r1 = client.post(base + 'approve')
            check('first Approve succeeds', r1.status_code == 200, r1.status_code)
            r2 = client.post(base + 'approve')
            d2 = r2.get_json() or {}
            check('second Approve: 409 already_handled, not "not found"',
                  r2.status_code == 409 and d2.get('error') == 'already_handled' and d2.get('status') == 'dispatched',
                  (r2.status_code, d2))
            check('it says what happened in plain words', 'already approved' in (d2.get('message') or ''), d2)
            r3 = client.post(base + 'reject')
            check('Reject after Approve: also 409', r3.status_code == 409, r3.status_code)
            r4 = client.post('/api/simulations/%s/layer6/escalations/nope/approve' % busy.id)
            check('a missing item is still 404', r4.status_code == 404, r4.status_code)
        finally:
            _th.Thread = _real_thread
        today_js = open('app/static/js/gcc_today.js', encoding='utf-8').read()
        check('Today: a decision lowers the tile, the summary line and the tab badge at once',
              'function decrement(bucket)' in today_js and "'.gcc-badge'" in today_js and 'done[key]' in today_js)
        check('Today: a stale decision shows the message in error style and reloads',
              'e.status === 409' in today_js and "classList.add('gcc-err')" in today_js
              and 'window.location.reload()' in today_js)
        run_js = shell[shell.index("'/layer6/run'"):shell.index('function saveSettings')]
        check('Run cycle reloads this page on success, skip and error (no jump to Activity)',
              run_js.count('window.location.reload()') == 3 and "tabUrl('activity'" not in run_js)

        # ------------------------------------------------------------------
        print('\n[13] Agent runs: status, Stop / Retry, filters, live refresh, your steps')
        runs = make_sim('Run Tester', ['rate_card', 'booking_page', 'cold_email_campaign', 'consulting_outreach',
                                       'linkedin_optimization'], done=[('rate_card', 1)], cycles=1)
        rcyc = Layer6Cycle.query.filter_by(simulation_id=runs.id).first()
        rcyc.cycle_steps = json.dumps(['Reply to the two warm leads from Tuesday', 'Add your postal address'])
        mk = {}
        for at, ln, st in (('cold_email_campaign', 1, 'failed'), ('consulting_outreach', 1, 'in_progress'),
                           ('booking_page', 1, 'cancelled')):
            a = AgentAction(id=generate_id(), simulation_id=runs.id, layer_number=ln, action_type=at, status=st,
                            created_at=now - timedelta(minutes=5))
            db.session.add(a)
            db.session.flush()
            mk[at] = a
            db.session.add(Layer6ActionQueue(simulation_id=runs.id, cycle_id=rcyc.id, source_layer=ln,
                                             action_type=at, priority_score=0.6, status='dispatched',
                                             agent_action_id=a.id))
        waiting_q = Layer6ActionQueue(simulation_id=runs.id, cycle_id=rcyc.id, source_layer=1,
                                      action_type='linkedin_optimization', priority_score=0.4, status='dispatched')
        db.session.add(waiting_q)
        db.session.commit()

        r, html = page(runs, '?tab=agents&view=table')
        vis = visible(html)
        check('Table: a Latest run column', '>Latest run<' in html)
        check('Table: failed run says Failed with Retry',
              re.search(r'gcc-runst failed">Failed<', html) is not None
              and 'data-run-act="restart" data-action="%s">Retry' % mk['cold_email_campaign'].id in html)
        check('Table: running run has Stop and Restart',
              'data-run-act="stop" data-action="%s">Stop' % mk['consulting_outreach'].id in html
              and 'data-run-act="restart" data-action="%s">Restart' % mk['consulting_outreach'].id in html)
        check('Table: stopped run says Stopped with Retry', 'gcc-runst cancelled">Stopped<' in html)
        check('Table: finished run links its result', re.search(r'gcc-runst complete">Finished<\s*</span>\s*<a class="gcc-btn sm" href="[^"]*/artifacts?/', html) is not None
              or ('gcc-runst complete">Finished<' in html and 'PDF<span class="gcc-sr"> of' in html))
        check('Table: an agent sent to run but not started says Waiting its turn, as Activity does',
              re.search(r'data-run-key="t:linkedin_optimization"[^>]*>\s*<span class="gcc-runst waiting">Waiting its turn<', html) is not None)
        check('Table: filters with counts', all(x in vis for x in ('All 5', 'Running or waiting 2', 'Finished 1',
                                                                  'Failed or stopped 2', 'Not run yet 0')), vis[:400])
        r, qh = page(busy, '?tab=agents&view=table')
        check('Table: an agent that never ran says Not run yet, with no buttons',
              re.search(r'gcc-runst none">Not run yet</span>\s*</div>', qh) is not None)
        check('Table: rows carry their filter group', html.count('data-run-row="failed"') == 2)

        r, ahtml = page(runs, '?tab=activity')
        check('Activity: "Agents in this cycle" lists every run', 'Agents in this cycle' in ahtml
              and 'data-run-key="q:%s"' % waiting_q.id in ahtml)
        check('Activity: a dispatched entry with no run yet is "Waiting its turn", no buttons',
              re.search(r'data-run-key="q:%s"[^>]*>\s*<span class="gcc-runst waiting">Waiting its turn</span>\s*</div>'
                        % waiting_q.id, ahtml) is not None)
        check('Activity: Retry on the failed run in the cycle',
              'data-run-act="restart" data-action="%s">Retry' % mk['cold_email_campaign'].id in ahtml)

        keys = 't:consulting_outreach,q:%s,t:rate_card' % waiting_q.id
        rr = client.get('/simulations/%s/gcc/runs?keys=%s' % (runs.id, keys))
        d = rr.get_json() or {}
        check('runs endpoint: a cell per key, active while something runs',
              rr.status_code == 200 and set(d.get('cells', {})) == set(keys.split(',')) and d.get('active') is True, d)
        check('runs endpoint: cell carries its filter group',
              d['cells']['t:rate_card']['group'] == 'finished' and 'Finished' in d['cells']['t:rate_card']['html'])
        rr = client.get('/simulations/%s/gcc/runs?keys=t:rate_card' % theirs.id)
        check('runs endpoint: someone else\'s simulation is 403', rr.status_code == 403, rr.status_code)
        rs = client.post('/api/simulations/%s/agents/%s/stop' % (runs.id, mk['consulting_outreach'].id))
        check('Stop goes through the existing endpoint', rs.status_code == 200, rs.status_code)
        g.pop('_gcc_ctx', None)
        d = client.get('/simulations/%s/gcc/runs?keys=t:consulting_outreach' % runs.id).get_json()
        cell = d['cells']['t:consulting_outreach']
        check('after Stop: the cell says Stopped and offers Retry',
              'Stopped' in cell['html'] and '>Retry' in cell['html'] and cell['group'] == 'failed', cell)

        r, thtml = page(runs, '?tab=today')
        check('Today: your steps for this cycle, as checkboxes',
              'Your steps for this cycle' in thtml and thtml.count('data-step=') == 2
              and 'Reply to the two warm leads from Tuesday' in thtml)
        check('Today: failed runs point to Retry in Activity', 'Retry in Activity' in thtml)
        js = open('app/static/js/gcc_runs.js', encoding='utf-8').read()
        check('gcc_runs.js: polls only while a run is active, at the admin interval',
              'anyActive()' in js and 'G.runPollMs' in js and 'setTimeout(refresh, POLL)' in js)
        check('poll interval is an admin setting', 'gcc_run_poll_seconds' in sim_page_config.all_settings())
        check('no model call for runs', not calls, len(calls))

        # ------------------------------------------------------------------
        print('\n[14] Upcoming steps: recipient, edit the email, change the time, stop it')
        from app.models.action_step import ActionStep
        from app.models.contact import Contact
        from app.services import action_step_service
        sc = Contact(id=generate_id(), user_id=owner.id, first_name='Dana', last_name='Reyes',
                     email='dana@acme.example', company_name='Acme Example')
        db.session.add(sc)
        last = Layer6Cycle.query.filter_by(simulation_id=busy.id).order_by(Layer6Cycle.cycle_number.desc()).first()
        pa = AgentAction(id=generate_id(), simulation_id=busy.id, layer_number=1, action_type='cold_email_campaign',
                         status='complete', created_at=now - timedelta(hours=1), artifact='{}')
        db.session.add(pa)
        db.session.flush()
        pq = Layer6ActionQueue(simulation_id=busy.id, cycle_id=last.id, source_layer=1, agent_action_id=pa.id,
                               action_type='cold_email_campaign', priority_score=0.7, status='complete')
        db.session.add(pq)
        db.session.flush()
        st = ActionStep(id=generate_id(), agent_action_id=pa.id, parent_action_id=pq.id, simulation_id=busy.id, step_number=2,
                        total_steps=3, action_type='cold_email_campaign', step_type='email_followup',
                        subject='Following up on the rate card',
                        scheduled_for=now + timedelta(days=3), condition_type='no_reply', condition_ref=sc.id)
        st.payload = {'contact_id': sc.id, 'first_name': 'Dana', 'last_name': 'Reyes',
                      'subject': 'Following up on the rate card',
                      'html_body': '<p>Hi {{first_name}},</p><p>Did the <a href="https://simisi.example/r">rate card</a> help?</p>'}
        drip = ActionStep(id=generate_id(), agent_action_id=pa.id, parent_action_id=pq.id, simulation_id=busy.id, step_number=1,
                          total_steps=1, action_type='cold_email_campaign', step_type='drip_release',
                          scheduled_for=now + timedelta(days=5))
        db.session.add_all([st, drip])
        db.session.commit()

        d = client.get('/api/simulations/%s/layer6/cycles/%s/activity' % (busy.id, last.id)).get_json()
        up = {r['id']: r for r in d['steps_upcoming']}
        r0 = up.get(st.id, {})
        check('Activity: upcoming email names its recipient and company',
              r0.get('to_name') == 'Dana Reyes' and r0.get('to_company') == 'Acme Example', r0)
        check('Activity: subject, step 2 of 3, and the condition in words',
              r0.get('subject') == 'Following up on the rate card' and r0.get('step_of') == '2 of 3'
              and r0.get('condition') == "Sends only if they haven't replied" and r0.get('editable') is True, r0)
        check('Activity: a non-email step is listed but not editable as an email',
              up.get(drip.id, {}).get('is_email') is False and up.get(drip.id, {}).get('editable') is True)

        base = '/api/simulations/%s/layer6/steps/%s' % (busy.id, st.id)
        dd = client.get(base).get_json()
        check('editor: the message as text, links kept, recipient email shown',
              dd.get('body') == 'Hi {{first_name}},\n\nDid the rate card (https://simisi.example/r) help?'
              and dd.get('to_email') == 'dana@acme.example' and dd.get('first_name') == 'Dana', dd.get('body'))
        when = (now + timedelta(days=4)).strftime('%Y-%m-%dT%H:%M:%SZ')
        rp = client.patch(base, json={'subject': 'Quick question, Dana', 'body': 'Hi {{first_name}},\n\nCould we talk Tuesday? A & B both work.',
                                      'scheduled_for': when})
        check('edit: saved', rp.status_code == 200, (rp.status_code, rp.get_json()))
        db.session.expire_all()
        st2 = ActionStep.query.get(st.id)
        check('edit: subject and time stored on the step',
              st2.subject == 'Quick question, Dana' and st2.scheduled_for == now + timedelta(days=4))
        check('edit: marked as edited by the member, and audited',
              st2.payload.get('edited_by_member') is True
              and AuditLog.query.filter_by(action='gcc_step_edited', resource_id=st.id).count() == 1)
        sent = {}
        _real_send = None
        import app.services.outreach_email_service as oes
        _real_send = oes.send_outreach_email
        oes.send_outreach_email = lambda **k: (sent.update(k), {'status': 'sent'})[1]
        try:
            action_step_service._execute_email_step(st2, st2.payload, 'me@simisi.example', 'Rhea')
        finally:
            oes.send_outreach_email = _real_send
        check('the runner sends exactly the edited email',
              sent.get('subject') == 'Quick question, Dana' and 'Hi Dana,' in sent.get('html_body', '')
              and 'Could we talk Tuesday? A &amp; B both work.' in sent.get('html_body', '')
              and sent.get('contact_id') == sc.id, sent)
        check('editor reopens with what was saved',
              client.get(base).get_json().get('body') == 'Hi {{first_name}},\n\nCould we talk Tuesday? A & B both work.')
        past = (now - timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
        check('edit: a time in the past is refused', client.patch(base, json={'scheduled_for': past}).status_code == 400)
        check('edit: an empty subject is refused', client.patch(base, json={'subject': '  '}).status_code == 400)
        check('edit: an empty message is refused', client.patch(base, json={'body': ''}).status_code == 400)
        limit = sim_page_config.get('gcc_step_body_max_chars')
        check('edit: a message over the admin limit is refused',
              client.patch(base, json={'body': 'x' * (limit + 1)}).status_code == 400)
        dbase = '/api/simulations/%s/layer6/steps/%s' % (busy.id, drip.id)
        check('non-email step: content edit refused, time change allowed',
              client.patch(dbase, json={'body': 'hello'}).status_code == 400
              and client.patch(dbase, json={'scheduled_for': when}).status_code == 200)
        login(other.id)
        check('someone else cannot edit or stop it',
              client.patch(base, json={'subject': 'x'}).status_code in (403, 404)
              and client.post(base + '/cancel').status_code in (403, 404))
        login(owner.id)
        rc = client.post(base + '/cancel')
        db.session.expire_all()
        check("Don't send: the step is cancelled and says why",
              rc.status_code == 200 and ActionStep.query.get(st.id).status == 'cancelled'
              and ActionStep.query.get(st.id).skip_reason == 'You stopped it')
        check('after it is stopped, edits and a second stop are refused (409)',
              client.patch(base, json={'subject': 'Again'}).status_code == 409
              and client.post(base + '/cancel').status_code == 409)
        check('upcoming-step setting exists', 'gcc_step_body_max_chars' in sim_page_config.all_settings())
        js = open('app/static/js/gcc_activity.js', encoding='utf-8').read()
        check('Activity JS: Coming up, edit, and a two-press Don\'t send',
              'function comingUp(' in js and "method: 'PATCH'" in js and "data-sure" in js)
        check('Activity JS: Coming up starts closed with a one-line summary of the next send',
              'class="gcc-coming-toggle" aria-expanded="false"' in js and "'\" hidden><ul class=\"gcc-upcoming\">'" in js
              and "'Next: '" in js)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED:', *FAIL, sep='\n  ')
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
