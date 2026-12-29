"""Run Videos, Phase 1 (SIM-PRD-RUNVIDEO-001): settings, cycle record, script
builder, storyboard endpoint, admin page. In-memory SQLite, fictional data,
no network.

    python test_run_videos.py
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta

os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def main():
    from sqlalchemy import event

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id

    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')

    with app.app_context():
        from app.models.action_step import ActionStep
        from app.models.agent_action import AgentAction
        from app.models.agent_plan import ActionApproval, AgentPlan, PlanStep
        from app.models.artifact import ArtifactVersion
        from app.models.contact import Contact, ContactActivity
        from app.models.layer6 import Layer6ActionQueue, Layer6Config, Layer6Cycle, Layer6ExecutionLog
        from app.models.observability import AgentRun
        from app.models.outreach_email import EmailLog
        from app.models.platform_settings import PlatformSetting
        from app.models.profile import UserProfile
        from app.models.run_video import RunVideo, RunVideoEvent
        from app.models.simulation import Simulation
        from app.models.user import User
        from app.services import run_video_builder as rvb
        from app.services import run_video_config as rvc
        from app.services import run_video_data as rvd
        from app.services import run_video_service as rvs
        from app.services import legal_text

        db.create_all()
        now = datetime.utcnow()

        def mk_user(email, name, admin=False):
            u = User(id=generate_id(), email=email, full_name=name, password_hash='x', is_admin=admin,
                     email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            return u

        owner = mk_user('maya@example.test', 'Maya Okafor')
        other = mk_user('other@example.test', 'Other Member')
        admin = mk_user('admin@example.test', 'Admin Person', admin=True)
        db.session.flush()
        db.session.add(UserProfile(user_id=owner.id, username='mayao', display_name='Maya Okafor',
                                   avatar_path='u/maya.png'))
        sim = Simulation(id=generate_id(), user_id=owner.id, name='Sim', status='complete',
                         expertise_zone='Product strategy')
        db.session.add(sim)
        db.session.add(Layer6Config(id=generate_id(), simulation_id=sim.id))
        db.session.commit()

        client = app.test_client()
        from flask import g
        # The test runs inside one app context, so flask-login's cached user in g
        # must be dropped before each request.
        for verb in ('get', 'post', 'put'):
            orig = getattr(client, verb)
            setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

        def login(uid):
            with client.session_transaction() as s:
                if uid:
                    s['_user_id'], s['_fresh'] = uid, True
                else:
                    s.pop('_user_id', None)

        # ------------------------------------------------------------------
        print('\n[1] Settings')
        check('off by default', rvc.get('rv_enabled') is False)
        check('no launch time before first switch-on', rvc.enabled_since() is None)
        check('templates default present', 'contacts' in rvc.templates()['agent'])
        for key, bad in (('rv_max_agent_lines', 0), ('rv_max_agent_lines', 'x'), ('rv_plan_inclusion', 'paid'),
                         ('rv_voices_agents', '{"a":1}')):
            try:
                rvc.set(key, bad, admin.id)
                check('rejects %s=%r' % (key, bad), False)
            except rvc.RunVideoConfigError:
                check('rejects %s=%r' % (key, bad), True)
        try:
            rvc.set('rv_line_templates', {'agent': {'done': 'Guaranteed results, effortless.'}}, admin.id)
            check('rejects banned phrase in templates', False)
        except rvc.RunVideoConfigError as exc:
            check('rejects banned phrase in templates', 'banned' in str(exc).lower(), exc)
        try:
            rvc.set('rv_line_templates', {'agent': {'nonsense': 'x'}}, admin.id)
            check('rejects unknown template kind', False)
        except rvc.RunVideoConfigError:
            check('rejects unknown template kind', True)
        merged = rvc._validate('rv_line_templates', {'agent': {'done': 'All set: {label}.'}})
        check('partial template edit keeps other defaults',
              merged['agent']['done'] == 'All set: {label}.' and merged['agent']['contacts']
              == rvc.DEFAULT_TEMPLATES['agent']['contacts'])

        # A cycle that finished before launch
        old_cycle = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=1,
                                cycle_started_at=now - timedelta(days=3),
                                cycle_completed_at=now - timedelta(days=3) + timedelta(minutes=5),
                                orchestrator_reasoning='Old cycle.')
        db.session.add(old_cycle)
        db.session.commit()

        rvc.set('rv_enabled', True, admin.id)
        since = rvc.enabled_since()
        check('first switch-on stamps the launch time', since is not None and abs((since - now).total_seconds()) < 120)
        rvc.set('rv_enabled', False, admin.id)
        rvc.set('rv_enabled', True, admin.id)
        check('launch time is not moved by a second switch-on', rvc.enabled_since() == since)
        # Pretend launch was an hour ago, so the seeded cycles below are after it.
        PlatformSetting.set('rv_enabled_since', (now - timedelta(hours=1)).replace(microsecond=0).isoformat())

        # ------------------------------------------------------------------
        print('\n[2] Seed a busy cycle (fictional)')
        cyc = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=7, phase='explore',
                          cycle_started_at=now - timedelta(minutes=50),
                          cycle_completed_at=now - timedelta(minutes=45),
                          orchestrator_reasoning=('Your rate card is ready, so outreach can start. '
                                                  'Fintech buyers answered best last time. '
                                                  'A third sentence that must not appear.'))
        db.session.add(cyc)
        db.session.flush()

        def dispatch(atype, layer, status='complete', value=None):
            a = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=layer, action_type=atype,
                            status='complete')
            db.session.add(a)
            db.session.flush()
            q = Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=cyc.id, source_layer=layer,
                                  action_type=atype, agent_action_id=a.id, status=status,
                                  dispatched_at=now - timedelta(minutes=48))
            db.session.add(q)
            if value is not None:
                db.session.add(AgentRun(id=generate_id(), simulation_id=sim.id, action_id=a.id, agent_key=atype,
                                        layer='L%d' % layer, projected_value=value))
            db.session.flush()
            return a, q

        a_search, q_search = dispatch('role_search', 1, value=500)
        a_email, q_email = dispatch('cold_email_campaign', 1, value=900)
        a_prop, q_prop = dispatch('consulting_proposal', 1, value=300)
        a_l5, q_l5 = dispatch('income_allocation', 5, value=10)
        # An escalated item (never dispatched) and a queued one (not shown)
        db.session.add(Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=cyc.id, source_layer=1,
                                         action_type='rate_card', status='escalated'))
        db.session.add(Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=cyc.id, source_layer=1,
                                         action_type='booking_page', status='queued'))
        db.session.add(ArtifactVersion(id=generate_id(), action_id=a_prop.id, simulation_id=sim.id, layer_number=1,
                                       action_type='consulting_proposal', version_number=1, version_label='v1',
                                       content='x', file_type='text', is_current=True, created_by='agent'))

        # Contacts the search agent added (names, emails, companies are PII)
        people = [('Dana', 'Whitlock', 'dana@harborline.example', 'Harborline Capital', 'Financial Services'),
                  ('Luis', 'Arceneaux', 'luis@quillpay.example', 'Quillpay', 'fintech'),
                  ('Priya', 'Venkataraman', 'priya@quillpay.example', 'Quillpay', 'fintech')]
        contacts = []
        for fn, ln, em, co, ind in people:
            c = Contact(id=generate_id(), user_id=owner.id, first_name=fn, last_name=ln, email=em, company_name=co,
                        industry=ind, phone='+1 415 555 0134', job_title='VP Product', source='agent',
                        source_action_id=a_search.id, source_cycle_id=cyc.id)
            db.session.add(c)
            contacts.append(c)
        db.session.flush()

        # Three emails from the campaign: one opened+replied, one bounced, one plain; plus one by a follow-up step
        def mail(contact, action_id=None, step_id=None, **when):
            db.session.add(EmailLog(id=generate_id(), simulation_id=sim.id, contact_id=contact.id, action_id=action_id,
                                    step_id=step_id, subject='Hello %s' % contact.first_name,
                                    from_email='maya@example.test', from_name='Maya', to_email=contact.email,
                                    sent_at=now - timedelta(minutes=40), **when))
        mail(contacts[0], a_email.id, opened_at=now, replied_at=now)
        mail(contacts[1], a_email.id, bounced_at=now)
        mail(contacts[2], a_email.id)
        step = ActionStep(id=generate_id(), agent_action_id=a_email.id, parent_action_id=q_email.id,
                          simulation_id=sim.id, step_number=2, total_steps=3, action_type='cold_email_campaign',
                          step_type='email', scheduled_for=now - timedelta(minutes=30), status='executed')
        db.session.add(step)
        db.session.flush()
        mail(contacts[2], None, step.id, opened_at=now)

        # The member approved the proposal's send step; a pending approval waits on the proposal too
        plan = AgentPlan(id=generate_id(), agent_key='cold_email_campaign', simulation_id=sim.id,
                         action_id=a_email.id, user_id=owner.id)
        plan2 = AgentPlan(id=generate_id(), agent_key='consulting_proposal', simulation_id=sim.id,
                          action_id=a_prop.id, user_id=owner.id)
        db.session.add_all([plan, plan2])
        db.session.flush()
        ps1 = PlanStep(id=generate_id(), plan_id=plan.id, method='send', approval_status='approved')
        ps2 = PlanStep(id=generate_id(), plan_id=plan2.id, method='send', approval_status='pending')
        db.session.add_all([ps1, ps2])
        db.session.flush()
        db.session.add(ActionApproval(id=generate_id(), target_type='plan_step', target_id=ps1.id,
                                      decided_by=owner.id, decision='approve'))
        # A booking by an emailed contact
        db.session.add(ContactActivity(id=generate_id(), contact_id=contacts[0].id, simulation_id=sim.id,
                                       activity_type='call_booked', activity_date=now - timedelta(minutes=10),
                                       notes='Call with Dana Whitlock at Harborline Capital'))
        db.session.commit()

        # ------------------------------------------------------------------
        print('\n[3] cycle_record')
        stmts = []

        def count(conn, cursor, statement, *a):
            stmts.append(statement)
        event.listen(db.engine, 'before_cursor_execute', count)
        record, forbidden = rvd.collect(sim, cyc)
        n_queries = len(stmts)
        event.remove(db.engine, 'before_cursor_execute', count)

        blob = json.dumps(record)
        check('dispatched count (escalated and queued excluded)', record['dispatched'] == 4, record['dispatched'])
        check('escalated item listed as an agent', any(a['status'] == 'escalated' for a in record['agents']))
        check('queued item not listed', not any(a['action_type'] == 'booking_page' for a in record['agents']))
        check('emails: sent counts sends only', record['emails']['sent'] == 4, record['emails'])
        check('emails: replied / opened / bounced',
              (record['emails']['replied'], record['emails']['opened'], record['emails']['bounced']) == (1, 2, 1))
        check('every send covered by the approval', record['emails']['approved_sends'] == 4)
        check('approvals counted', record['approvals']['approved'] == 1)
        check('pending approvals counted', record['pending'] == 1)
        check('contacts added', record['contacts']['added'] == 3)
        check('industry tally, cleaned', record['contacts']['industries'] == {'fintech': 2, 'financial services': 1},
              record['contacts']['industries'])
        check('booking found through the emailed contact', len(record['bookings']) == 1)
        check('per-agent facts', next(a for a in record['agents'] if a['action_type'] == 'role_search')
              ['facts']['contacts_added'] == 3)
        check('member photo and initials', record['member']['photo'] and record['member']['initials'] == 'MO')
        check('member voice off without consent and opt-in', record['member']['voice_on'] is False)
        leaked = [p for p in ('Dana', 'Whitlock', 'harborline', 'Quillpay', '@', '555') if p.lower() in blob.lower()]
        check('record holds no contact name, email, company or phone', not leaked, leaked)
        check('forbidden list has the PII', 'Dana Whitlock' in forbidden and 'Quillpay' in forbidden
              and 'dana@harborline.example' in forbidden)

        # Query count stays flat as agents, emails and contacts grow
        for i in range(6):
            a, q = dispatch('consulting_outreach', 1, value=1)
            for k in range(3):
                c = Contact(id=generate_id(), user_id=owner.id, first_name='P%d' % k, last_name='Q%d%d' % (i, k),
                            email='p%d%d@x.example' % (i, k), source_action_id=a.id, source_cycle_id=cyc.id)
                db.session.add(c)
                db.session.flush()
                db.session.add(EmailLog(id=generate_id(), simulation_id=sim.id, contact_id=c.id, action_id=a.id,
                                        subject='s', from_email='f@x.example', from_name='f', to_email=c.email,
                                        sent_at=now))
        db.session.commit()
        stmts.clear()
        event.listen(db.engine, 'before_cursor_execute', count)
        big, _ = rvd.collect(sim, cyc)
        n_big = len(stmts)
        event.remove(db.engine, 'before_cursor_execute', count)
        check('query count flat as the cycle grows', n_big == n_queries, '%d vs %d' % (n_big, n_queries))
        check('bigger cycle counted', big['dispatched'] == 10 and big['emails']['sent'] == 22,
              (big['dispatched'], big['emails']['sent']))
        check('unapproved sends make the gate mixed', rvb.gate_key(big) == 'rv_gate_mixed')
        check('all-approved sends use G1', rvb.gate_key(record) == 'rv_gate_all')
        nosends = json.loads(json.dumps(record))
        nosends['emails'].update(sent=0, approved_sends=0)
        check('no sends + approvals uses G3', rvb.gate_key(nosends) == 'rv_gate_none')
        nosends['approvals']['approved'] = 0
        check('no sends, no approvals: no gate scene', rvb.gate_key(nosends) is None)
        chan = json.loads(json.dumps(record))
        chan['approvals']['approved'] = 0
        chan['emails']['approved_sends'] = 0
        check('sends without approvals use the channels line', rvb.gate_key(chan) == 'rv_gate_channels')

        # ------------------------------------------------------------------
        print('\n[4] Script builder')
        cfg = rvc.all_settings()
        world = {'active': [{'action_type': 'role_search', 'label': 'Role search', 'layer': 1}] * 6, 'total': 49,
                 'suggestion': {'action_type': 'booking_page', 'label': 'Create Booking Page Configuration',
                                'reason': 'it plugs straight into what is already running'}}
        s1 = rvb.build(record, world, cfg, legal_text.get, forbidden)
        s2 = rvb.build(json.loads(json.dumps(record)), json.loads(json.dumps(world)), rvc.all_settings(),
                       legal_text.get, list(reversed(forbidden)))
        check('same input, same hash', s1['hash'] == s2['hash'] and s1 == s2)
        check('hash is the canonical sha256', s1['hash'] == rvb.script_hash(s1) and re.fullmatch(r'[0-9a-f]{64}', s1['hash']))
        check('every scene has source_refs', all(s['source_refs'] for s in s1['scenes']),
              [s['id'] for s in s1['scenes'] if not s['source_refs']])
        kinds = [s['kind'] for s in s1['scenes']]
        check('scene order', kinds[0] == 'title' and kinds[1] == 'orchestrator' and kinds[-1] == 'end', kinds)
        reason = next(s for s in s1['scenes'] if s['id'] == 'reasoning')['text']
        check('reasoning cut to two sentences, with greeting',
              reason.startswith('Hi Maya.') and 'third sentence' not in reason and 'Fintech buyers' in reason, reason)
        agent_lines = [s for s in s1['scenes'] if s['kind'] == 'agent']
        check('agents ranked by projected value', [s['agent'] for s in agent_lines][:3]
              == ['cold_email_campaign', 'role_search', 'consulting_proposal'], [s['agent'] for s in agent_lines])
        email_line = next(s for s in agent_lines if s['agent'] == 'cold_email_campaign')['text']
        check('email line counts its own sends and replies', email_line.startswith('Four emails') and 'one came back' in email_line,
              email_line)
        search_line = next(s for s in agent_lines if s['agent'] == 'role_search')['text']
        check('contacts line names the top industry only', '3 new contacts in fintech' in search_line, search_line)
        l5 = next(s for s in agent_lines if s['agent'] == 'income_allocation')
        check('Layer 5 line carries the L1 note', l5['line_kind'] == 'layer5' and 'never move money' in l5['note'])
        prop = next(s for s in agent_lines if s['agent'] == 'consulting_proposal')
        check('pending approval reads as waiting for review', prop['line_kind'] == 'review', prop['line_kind'])
        gate = next(s for s in s1['scenes'] if s['kind'] == 'gate')
        from app.services.run_video_builder import _singular
        check('gate uses G1 wording (singular for one)', gate['hud'] == _singular(legal_text.get('rv_gate_all', approved=1))
              and '1 draft ' in gate['hud'], gate['hud'])
        end = s1['scenes'][-1]
        stats = {x['label']: x['value'] for x in end['stats']}
        check('end card: sent is sends only', stats['Emails sent'] == 4 and stats['Replies'] == 1, stats)
        check('end card carries the disclaimers', legal_text.get('rv_disclaimer') in end['notes']
              and legal_text.get('rv_private_label') in end['notes'] and legal_text.get('rv_not_advice') in end['notes'])
        check('no member-voice note in a standard video', legal_text.get('rv_member_voice_note') not in end['notes'])
        check('no member lines without voice', not any(s['speaker'] == 'member' for s in s1['scenes']))
        check('title uses the world total, not a fixed 49', '6 of 49 agents active' in s1['scenes'][0]['lines'][2])
        world50 = dict(world, total=50)
        check('total comes from the world record',
              '6 of 50' in rvb.build(record, world50, cfg, legal_text.get, forbidden)['scenes'][0]['lines'][2])
        check('booking line present without names', any(s['id'] == 'booking' for s in s1['scenes']))
        sblob = json.dumps(s1).lower()
        check('script has no contact PII', not any(p.lower() in sblob for p in
                                                    ('Dana', 'Whitlock', 'Harborline', 'Quillpay', 'priya', '555')))

        # Agent line cap and the length cap
        cfg_cap = dict(cfg, rv_max_agent_lines=2)
        sc = rvb.build(record, world, cfg_cap, legal_text.get, forbidden)
        check('agent line cap + "more" scene', sum(1 for s in sc['scenes'] if s['kind'] == 'agent') == 2
              and any(s['kind'] == 'more' for s in sc['scenes']))
        cfg_short = dict(cfg, rv_max_seconds=20)
        st = rvb.build(record, world, cfg_short, legal_text.get, forbidden)
        check('length cap drops agent lines, keeps one', sum(1 for s in st['scenes'] if s['kind'] == 'agent') == 1
              and st['trimmed_agent_lines'] > 0)

        # No booking, no contact agent: no crash
        bare = json.loads(json.dumps(record))
        bare['bookings'] = []
        bare['agents'] = [a for a in bare['agents'] if a['action_type'] == 'consulting_proposal']
        bare['contacts'] = {'added': 0, 'industries': {}}
        sb = rvb.build(bare, dict(world, suggestion=None), cfg, legal_text.get, forbidden)
        check('no booking / no contact agent / no suggestion builds', sb['scenes'][-1]['kind'] == 'end'
              and not any(s['id'] in ('booking', 'suggest') for s in sb['scenes']))

        # Member voice: only lines from legal text, the note on the end card
        mv = json.loads(json.dumps(record))
        mv['member']['voice_on'] = True
        sm = rvb.build(mv, world, cfg, legal_text.get, forbidden)
        member_lines = [s for s in sm['scenes'] if s['speaker'] == 'member']
        check('member voice speaks fixed lines only', [s['id'] for s in member_lines] == ['member_intro', 'gate', 'back']
              and member_lines[0]['text'] == legal_text.get('rv_member_intro', n=7), [s['id'] for s in member_lines])
        check('member voice note on end card', legal_text.get('rv_member_voice_note') in sm['scenes'][-1]['notes'])
        check('member lines capped', len([s for s in rvb.build(mv, world, dict(cfg, rv_max_member_lines=1),
                                                               legal_text.get, forbidden)['scenes']
                                           if s['speaker'] == 'member']) == 1)
        check('different voice mode, different hash', sm['hash'] != s1['hash'])

        # Guards
        leaky = json.loads(json.dumps(record))
        leaky['simulation']['expertise_zone'] = 'Advising Dana Whitlock'
        try:
            rvb.build(leaky, world, cfg, legal_text.get, forbidden)
            check('seeded contact name fails the build', False)
        except rvb.BuildError as exc:
            check('seeded contact name fails the build', exc.code == 'pii', exc.code)
        leaky['simulation']['expertise_zone'] = 'write to dana@harborline.example'
        try:
            rvb.build(leaky, world, cfg, legal_text.get, [])
            check('an email address fails the build even unlisted', False)
        except rvb.BuildError as exc:
            check('an email address fails the build even unlisted', exc.code == 'pii')
        banned_t = json.loads(json.dumps(cfg))
        banned_t['rv_line_templates']['agent']['contacts'] = 'Passive income: I found {contacts_added} contacts.'
        try:
            rvb.build(record, world, banned_t, legal_text.get, forbidden)
            check('banned phrase fails the build', False)
        except rvb.BuildError as exc:
            check('banned phrase fails the build', exc.code == 'banned', exc.code)
        pii_reason = json.loads(json.dumps(record))
        pii_reason['cycle']['reasoning'] = 'Dana Whitlock at Quillpay replied. Follow up now.'
        sr = rvb.build(pii_reason, world, cfg, legal_text.get, forbidden)
        rtext = next(s for s in sr['scenes'] if s['id'] == 'reasoning')
        check('reasoning naming a contact falls back', 'Dana' not in rtext['text']
              and rtext['source_refs'] == ['template:orchestrator.fallback_reasoning'], rtext['text'])
        gr = json.loads(json.dumps(record))
        gr['cycle']['reasoning'] = 'This is guaranteed to work. Trust me.'
        rg = next(s for s in rvb.build(gr, world, cfg, legal_text.get, forbidden)['scenes'] if s['id'] == 'reasoning')
        check('reasoning with a banned phrase falls back', 'guaranteed' not in rg['text'].lower())
        quiet = json.loads(json.dumps(record))
        quiet['dispatched'] = 0
        try:
            rvb.build(quiet, world, cfg, legal_text.get, forbidden)
            check('no dispatches: no script', False)
        except rvb.BuildError as exc:
            check('no dispatches: no script', exc.code == 'quiet' and 'Quiet cycle' in str(exc))

        # ------------------------------------------------------------------
        print('\n[5] Storyboard endpoint')
        # Remove the bulk agents again so the storyboard matches section 4
        url = '/api/simulations/%s/cycles/%s/run-video' % (sim.id, cyc.id)
        login(None)
        r = client.get(url)
        check('signed out: no storyboard', r.status_code in (302, 401), r.status_code)
        login(other.id)
        r = client.get(url)
        check('another member: 403', r.status_code == 403, r.status_code)
        check('403 creates no row', RunVideo.query.count() == 0)
        login(owner.id)
        r = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, 'NOPE00000'))
        check('unknown cycle: 404', r.status_code == 404)
        r = client.get(url)
        d = r.get_json()
        check('owner gets the storyboard', r.status_code == 200 and d['state'] == 'scripted', d.get('state'))
        check('no-store', 'no-store' in r.headers.get('Cache-Control', ''))
        check('payload carries no source refs or PII', 'source_refs' not in r.get_data(as_text=True)
              and 'Whitlock' not in r.get_data(as_text=True) and 'harborline' not in r.get_data(as_text=True).lower())
        check('photo url from the profile', d['member']['photo_url'] == '/avatars/u/maya.png')
        check('speaker labels', any(s.get('speaker') == 'Orchestrator' for s in d['scenes']))
        v = RunVideo.query.filter_by(cycle_id=cyc.id).one()
        check('row scripted with hash', v.status == 'scripted' and v.script_hash == v.script['hash']
              and v.voice_mode == 'standard' and v.photo_used is True)
        ev = RunVideoEvent.query.filter_by(run_video_id=v.id).all()
        check('state change wrote an event', len(ev) == 1 and ev[0].from_status is None and ev[0].to_status == 'scripted'
              and ev[0].actor == owner.id)
        check('pk is CHAR(9) uppercase', re.fullmatch(r'[A-Z0-9]{9}', v.id) and re.fullmatch(r'[A-Z0-9]{9}', ev[0].id))
        h = v.script_hash
        client.get(url)
        check('second open reuses the stored script', RunVideo.query.count() == 1
              and RunVideo.query.one().script_hash == h and RunVideoEvent.query.count() == 1)

        r = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, old_cycle.id))
        check('cycle finished before launch: none', r.get_json()['state'] == 'before_launch')

        quiet_c = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=8,
                              cycle_started_at=now - timedelta(minutes=20), cycle_completed_at=now - timedelta(minutes=19))
        running_c = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=9,
                                cycle_started_at=now - timedelta(minutes=5))
        settling_c = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=10,
                                 cycle_started_at=now - timedelta(minutes=3), cycle_completed_at=now - timedelta(minutes=2))
        db.session.add_all([quiet_c, running_c, settling_c])
        db.session.flush()
        db.session.add(Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=settling_c.id, source_layer=1,
                                         action_type='rate_card', status='dispatched', dispatched_at=now))
        db.session.commit()
        d = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, quiet_c.id)).get_json()
        check('quiet cycle card', d['state'] == 'quiet' and d['message'] == legal_text.get('rv_quiet_cycle'))
        check('quiet row + event', RunVideo.query.filter_by(cycle_id=quiet_c.id).one().status == 'quiet')
        d = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, running_c.id)).get_json()
        check('running cycle: none yet', d['state'] == 'running')
        d = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, settling_c.id)).get_json()
        check('agents still working: settling', d['state'] == 'settling')
        PlatformSetting.set('rv_settle_minutes', '1')
        d = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, settling_c.id)).get_json()
        check('settle time passed: scripted', d['state'] == 'scripted', d.get('state'))

        rvc.set('rv_enabled', False, admin.id)
        d = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, running_c.id)).get_json()
        check('switched off: off', d['state'] == 'off')
        rvc.set('rv_enabled', True, admin.id)

        # Guard failure is stored as failed with a code only
        pii_c = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=11,
                            cycle_started_at=now - timedelta(minutes=40), cycle_completed_at=now - timedelta(minutes=39))
        db.session.add(pii_c)
        db.session.flush()
        ax, qx = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='rate_card',
                             status='complete'), None
        db.session.add(ax)
        db.session.flush()
        db.session.add(Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=pii_c.id, source_layer=1,
                                         action_type='rate_card', agent_action_id=ax.id, status='complete',
                                         dispatched_at=now))
        db.session.add(Contact(id=generate_id(), user_id=owner.id, first_name='Zed', last_name='Product',
                               email='zed@x.example', company_name='Strategy Group', source_cycle_id=pii_c.id))
        sim.expertise_zone = 'Product strategy group'      # contains a company name from the records
        db.session.commit()
        d = client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, pii_c.id)).get_json()
        fv = RunVideo.query.filter_by(cycle_id=pii_c.id).one()
        check('guard failure: unavailable, failed row, no script', d['state'] == 'unavailable' and fv.status == 'failed'
              and fv.error == 'pii' and fv.script_json is None, (d, fv.status, fv.error))
        sim.expertise_zone = 'Product strategy'
        db.session.commit()

        # ------------------------------------------------------------------
        print('\n[6] Cycle page hook and admin page')
        # GCC v2: cycles live on the Activity tab (/gcc with no tab redirects to Today)
        r = client.get('/simulations/%s/gcc?tab=activity' % sim.id)
        html = r.get_data(as_text=True)
        check('cycle page loads the storyboard when on', r.status_code == 200 and 'run_storyboard.js' in html, r.status_code)
        rvc.set('rv_enabled', False, admin.id)
        html = client.get('/simulations/%s/gcc?tab=activity' % sim.id).get_data(as_text=True)
        check('cycle page omits it when off', 'run_storyboard.js' not in html)
        rvc.set('rv_enabled', True, admin.id)

        r = client.get('/admin/run-videos')
        check('admin page: members get 403', r.status_code == 403)
        r = client.put('/api/admin/run-videos/settings', json={'settings': {'rv_max_agent_lines': 9}})
        check('admin API: members get 403', r.status_code == 403)
        login(admin.id)
        r = client.get('/admin/run-videos')
        page = r.get_data(as_text=True)
        check('admin page renders', r.status_code == 200 and 'rv_line_templates' in page and 'Run Videos' in page,
              r.status_code)
        r = client.put('/api/admin/run-videos/settings', json={'settings': {'rv_max_agent_lines': 9,
                                                                            'rv_settle_minutes': 15}})
        check('admin saves settings', r.status_code == 200 and rvc.get('rv_max_agent_lines') == 9
              and rvc.get('rv_settle_minutes') == 15)
        r = client.put('/api/admin/run-videos/settings', json={'settings': {'rv_max_agent_lines': 999}})
        check('admin save validates', r.status_code == 400 and rvc.get('rv_max_agent_lines') == 9)
        r = client.put('/api/admin/run-videos/settings',
                       json={'settings': {'rv_line_templates': {'orchestrator': {'greeting': 'Hello {first_name}.'}}}})
        check('admin edits a template', r.status_code == 200
              and rvc.templates()['orchestrator']['greeting'] == 'Hello {first_name}.')

        # ------------------------------------------------------------------
        print('\n[7] Deletes cascade (FK on)')
        db.session.commit()
        db.session.execute(db.text('PRAGMA foreign_keys=ON'))
        cyc_id = cyc.id
        n_before = RunVideo.query.filter_by(cycle_id=cyc_id).count()
        db.session.execute(db.text('DELETE FROM layer6_execution_log WHERE cycle_id = :c'), {'c': cyc.id})
        db.session.execute(db.text('DELETE FROM action_steps WHERE parent_action_id IN '
                                   '(SELECT id FROM layer6_action_queue WHERE cycle_id = :c)'), {'c': cyc.id})
        db.session.execute(db.text('DELETE FROM layer6_action_queue WHERE cycle_id = :c'), {'c': cyc.id})
        db.session.execute(db.text('DELETE FROM layer6_cycles WHERE id = :c'), {'c': cyc.id})
        db.session.commit()
        check('deleting a cycle deletes its video and events', n_before == 1
              and RunVideo.query.filter_by(cycle_id=cyc_id).count() == 0
              and RunVideoEvent.query.filter(~RunVideoEvent.run_video_id.in_(
                  db.session.query(RunVideo.id))).count() == 0)
        db.session.execute(db.text('PRAGMA foreign_keys=OFF'))

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
