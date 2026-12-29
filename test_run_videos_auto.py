"""Run Videos, Phase 3: automatic videos (activity score, threshold, quiet-cycle
recaps, caps, per-run limit, look-back), Remake in my voice, ready notifications,
the cycle deep link. In-memory SQLite, fictional data, no network.

    python test_run_videos_auto.py
"""
import base64
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from unittest import mock

os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def no_network(*a, **k):
    raise AssertionError('unexpected network call')


def main():
    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id

    upload = tempfile.mkdtemp()
    os.environ['RUN_VIDEO_WORKER_TOKEN'] = 'worker-secret-for-tests'
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', UPLOAD_FOLDER=upload)

    with app.app_context(), mock.patch('requests.post', no_network), mock.patch('requests.get', no_network):
        from flask import g
        from app.models.agent_action import AgentAction
        from app.models.contact import Contact
        from app.models.layer6 import Layer6ActionQueue, Layer6Config, Layer6Cycle
        from app.models.notification import Notification
        from app.models.observability import AgentRun
        from app.models.outreach_email import EmailLog
        from app.models.platform_settings import PlatformSetting
        from app.models.run_video import RunVideo, RunVideoEvent
        from app.models.simulation import Simulation
        from app.models.user import User
        from app.services import run_video_config as rvc
        from app.services import run_video_service as svc

        db.create_all()
        now = datetime.utcnow()

        def mk_user(email, name, admin=False):
            u = User(id=generate_id(), email=email, full_name=name, password_hash='x', is_admin=admin,
                     email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            db.session.commit()
            return u

        owner = mk_user('maya@example.test', 'Maya Okafor')
        admin = mk_user('admin@example.test', 'Admin Person', admin=True)
        sim = Simulation(id=generate_id(), user_id=owner.id, name='Sim', status='complete',
                         expertise_zone='Product strategy')
        db.session.add(sim)
        db.session.add(Layer6Config(id=generate_id(), simulation_id=sim.id))
        db.session.commit()
        rvc.set('rv_enabled', True, admin.id)
        PlatformSetting.set('rv_enabled_since', (now - timedelta(days=10)).replace(microsecond=0).isoformat())

        def seed_cycle(n, agents=('role_search', 'cold_email_campaign'), email=True, done_ago=60, qstatus='complete'):
            c = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=n, phase='explore',
                            cycle_started_at=now - timedelta(minutes=done_ago + 5),
                            cycle_completed_at=now - timedelta(minutes=done_ago),
                            orchestrator_reasoning='Outreach can start now. Buyers answered best last time.')
            db.session.add(c)
            db.session.flush()
            for atype in agents:
                a = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type=atype,
                                status='complete')
                db.session.add(a)
                db.session.flush()
                db.session.add(Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=c.id,
                                                 source_layer=1, action_type=atype, agent_action_id=a.id,
                                                 status=qstatus, dispatched_at=now - timedelta(minutes=done_ago + 2)))
                db.session.add(AgentRun(id=generate_id(), simulation_id=sim.id, action_id=a.id, agent_key=atype,
                                        layer='L1', projected_value=3))
                if email and atype == 'cold_email_campaign':
                    ct = Contact(id=generate_id(), user_id=owner.id, first_name='Dana', last_name='Whit%d' % n,
                                 email='dana%d@harborline.example' % n, company_name='Harborline',
                                 industry='fintech', source_action_id=a.id, source_cycle_id=c.id)
                    db.session.add(ct)
                    db.session.flush()
                    db.session.add(EmailLog(id=generate_id(), simulation_id=sim.id, contact_id=ct.id, action_id=a.id,
                                            subject='s', from_email='m@x.example', from_name='M', to_email=ct.email,
                                            sent_at=now, replied_at=now))
            db.session.commit()
            return c

        client = app.test_client()
        for verb in ('get', 'post', 'put', 'delete'):
            orig = getattr(client, verb)
            setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

        def login(uid):
            with client.session_transaction() as s:
                if uid:
                    s['_user_id'], s['_fresh'] = uid, True
                else:
                    s.pop('_user_id', None)

        def row(cyc):
            return RunVideo.query.filter_by(cycle_id=cyc.id).order_by(RunVideo.created_at.desc()).first()

        def card(cyc):
            return client.get('/api/simulations/%s/cycles/%s/run-video' % (sim.id, cyc.id)).get_json()

        W = {'Authorization': 'Bearer worker-secret-for-tests'}

        # ------------------------------------------------------------------
        print('\n[1] Activity score')
        cfg = rvc.all_settings()
        rec = {'dispatched': 2, 'emails': {'sent': 1, 'replied': 1}, 'bookings': [{}], 'approvals': {'approved': 1}}
        check('score = weighted sum of dispatches, emails, replies, bookings, approvals',
              svc.activity_score(rec, cfg) == 2 * 1.0 + 0.5 + 2.0 + 3.0 + 1.0, svc.activity_score(rec, cfg))
        rvc.set('rv_weight_reply', 0, admin.id)
        check('weights come from Admin settings', svc.activity_score(rec, rvc.all_settings()) == 6.5)
        rvc.set('rv_weight_reply', 2.0, admin.id)

        # ------------------------------------------------------------------
        print('\n[2] Automatic videos off / on')
        busy = seed_cycle(1)
        check('auto off: nothing happens', not any(svc.auto_run().values()) and row(busy) is None)
        rvc.set('rv_auto_enabled', True, admin.id)
        out = svc.auto_run()
        r = row(busy)
        check('no voices yet: scripted, refused, reason recorded',
              r.status == 'scripted' and out['refused'] == 1
              and 'No orchestrator voice' in (RunVideoEvent.query.filter_by(run_video_id=r.id, event='refused')
                                              .one().detail or ''), out)
        check('a cycle with a row is not picked again', not any(svc.auto_run().values()))
        db.session.execute(db.text('DELETE FROM run_video_events'))
        db.session.execute(db.text('DELETE FROM run_videos'))
        db.session.commit()
        rvc.set('rv_voice_orchestrator', 'orchVoice01', admin.id)
        rvc.set('rv_voices_agents', ['agentVoiceA', 'agentVoiceB'], admin.id)
        out = svc.auto_run()
        r = row(busy)
        check('platform cap 0: capped, not queued', r.status == 'capped' and out['capped'] == 1, out)
        db.session.execute(db.text('DELETE FROM run_video_events'))
        db.session.execute(db.text('DELETE FROM run_videos'))
        db.session.commit()
        rvc.set('rv_cap_platform_month_usd', 25, admin.id)

        low = seed_cycle(2, agents=('role_search',), email=False)
        quiet = seed_cycle(3, agents=())
        settling = seed_cycle(4, done_ago=1, qstatus='dispatched')
        old = seed_cycle(5, done_ago=60 * 24 * 5)               # older than the 3-day look-back
        PlatformSetting.set('rv_enabled_since', (now - timedelta(days=10)).replace(microsecond=0).isoformat())
        out = svc.auto_run()
        check('busy cycle: standard-voice video queued by "auto"',
              row(busy).status == 'queued' and row(busy).voice_mode == 'standard'
              and RunVideoEvent.query.filter_by(run_video_id=row(busy).id, to_status='queued').one().actor == 'auto',
              out)
        ev = RunVideoEvent.query.filter_by(run_video_id=row(low).id, to_status='quiet_recap').one()
        check('low-activity cycle: quiet-cycle recap with its score', row(low).status == 'quiet_recap'
              and json.loads(ev.detail)['score'] == 1.0 and json.loads(ev.detail)['threshold'] == 2.0, ev.detail)
        check('no dispatches: quiet card, no video', row(quiet).status == 'quiet')
        check('still settling: left for the next run', row(settling) is None and out['waiting'] == 1, out)
        check('older than the look-back: untouched', row(old) is None)
        rvc.set('rv_auto_lookback_days', 7, admin.id)
        svc.auto_run()
        check('a longer look-back picks it up', row(old) is not None and row(old).status == 'queued')

        # cycles finished before "Turned on at" never qualify
        PlatformSetting.set('rv_enabled_since', (now - timedelta(minutes=30)).replace(microsecond=0).isoformat())
        before = seed_cycle(6, done_ago=45)
        svc.auto_run()
        check('finished before "Turned on at": no video', row(before) is None)
        PlatformSetting.set('rv_enabled_since', (now - timedelta(days=10)).replace(microsecond=0).isoformat())

        # per-run limit
        rvc.set('rv_auto_max_per_run', 2, admin.id)
        extra = [seed_cycle(10 + i) for i in range(4)]
        svc.auto_run()
        check('per-run limit: only 2 cycles handled this run', sum(1 for c in extra if row(c) is not None) == 2)
        svc.auto_run()
        check('the rest are handled next run', all(row(c) is not None for c in extra))

        # member cap
        rvc.set('rv_cap_per_member_month', svc.member_month_count(owner.id) + 1, admin.id)
        a1, a2 = seed_cycle(20), seed_cycle(21)
        svc.auto_run()
        check('member monthly cap stops automatic renders', sorted([row(a1).status, row(a2).status]) == ['capped', 'queued'],
              [row(a1).status, row(a2).status])
        rvc.set('rv_cap_per_member_month', 500, admin.id)

        # ------------------------------------------------------------------
        print('\n[3] Quiet-cycle recap card')
        login(owner.id)
        d = card(low)
        check('recap keeps the storyboard, says why, and can still be made',
              d['state'] == 'quiet_recap' and d['scenes'] and 'quieter cycle' in d['video'].get('message', '')
              and d['video']['can_make'], d.get('video'))
        r = client.post('/api/simulations/%s/cycles/%s/run-video' % (sim.id, low.id), json={'action': 'make'})
        check('Make my video on a recap queues it', r.status_code == 200 and row(low).status == 'queued',
              (r.status_code, row(low).status))

        # ------------------------------------------------------------------
        print('\n[4] Ready notification')
        mp4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 80
        client.post('/api/run-videos/worker/claim', headers=W)
        claimed = RunVideo.query.filter_by(status='rendering').first()
        db.session.refresh(claimed)
        svc.complete(claimed, mp4, None, 40.0, 60.0)
        n = Notification.query.filter_by(user_id=owner.id, notification_type='run_video_ready').all()
        cyc_n = db.session.get(Layer6Cycle, claimed.cycle_id).cycle_number
        check('member notified when the video is ready', len(n) == 1 and n[0].title == 'Your cycle %s video is ready' % cyc_n,
              [x.title for x in n])
        check('notice links to the cycle card, never to the file',
              n[0].cta_url == '/simulations/%s/gcc?tab=activity&cycle=%s' % (sim.id, claimed.cycle_id)
              and '/rv/' not in (n[0].cta_url + n[0].body), n[0].cta_url)
        check('notice text has no contact details', 'Dana' not in n[0].body and 'harborline' not in n[0].body.lower())
        rvc.set('rv_notify_ready', False, admin.id)
        client.post('/api/run-videos/worker/claim', headers=W)
        second = RunVideo.query.filter_by(status='rendering').first()
        db.session.refresh(second)
        svc.complete(second, mp4, None, 40.0, 60.0)
        check('notices off: none sent',
              Notification.query.filter_by(user_id=owner.id, notification_type='run_video_ready').count() == 1)
        rvc.set('rv_notify_ready', True, admin.id)
        html = client.get('/settings/notifications').get_data(as_text=True)
        check('members can manage the notice in Settings', 'Cycle video ready' in html)

        # ------------------------------------------------------------------
        print('\n[5] Member voice with automatic videos')
        now2 = datetime.utcnow()
        owner.elevenlabs_voice_id, owner.voice_consent_accepted_at = 'mayaClone77', now2
        owner.run_video_voice_opt_in_at = now2
        db.session.commit()
        mv = seed_cycle(30)
        svc.auto_run()
        r = row(mv)
        check('automatic video uses standard voices even for an opted-in member',
              r.voice_mode == 'standard' and r.status == 'queued')
        db.session.execute(db.text("UPDATE run_videos SET status='ready' WHERE id = :i"), {'i': r.id})
        db.session.commit()
        d = card(mv)
        check('the card offers Remake in my voice', d['video']['can_member'] is True, d['video'])
        r2 = client.post('/api/simulations/%s/cycles/%s/run-video' % (sim.id, mv.id), json={'action': 'member'})
        d = r2.get_json()
        mem = RunVideo.query.filter_by(cycle_id=mv.id, voice_mode='member').one()
        check('Remake in my voice waits for review (nothing recorded yet)',
              r2.status_code == 200 and mem.status == 'awaiting_review' and d['video']['review']['lines'], d.get('video'))
        check('the member version is now the one on the card', card(mv)['voice_mode'] == 'member')
        check('the standard video is kept', db.session.get(RunVideo, r.id).status == 'ready')
        check('no second member version offered', card(mv)['video']['can_member'] is False)
        r3 = client.post('/api/simulations/%s/cycles/%s/run-video' % (sim.id, mv.id), json={'action': 'generate'})
        db.session.refresh(mem)
        check('Generate queues the member version', r3.status_code == 200 and mem.status == 'queued')
        owner.run_video_voice_opt_in_at = None
        db.session.commit()
        mv2 = seed_cycle(31)
        svc.auto_run()
        d = card(mv2)
        check('opted out: no Remake in my voice', d['video']['can_member'] is False)
        r4 = client.post('/api/simulations/%s/cycles/%s/run-video' % (sim.id, mv2.id), json={'action': 'member'})
        check('remake refused without the opt-in', r4.status_code == 409 and r4.get_json()['code'] == 'member_voice')

        # ------------------------------------------------------------------
        print('\n[6] Deep link, admin page, cron script')
        html = client.get('/simulations/%s/gcc?tab=activity&cycle=%s' % (sim.id, mv.id)).get_data(as_text=True)
        check('GCC page opens the linked cycle', ('openCycle: "%s"' % mv.id) in html and 'gcc_activity.js' in html)
        login(admin.id)
        html = client.get('/admin/run-videos').get_data(as_text=True)
        check('admin page shows the automatic settings', 'rv_auto_max_per_run' in html and 'rv_auto_lookback_days' in html
              and 'rv_notify_ready' in html)
        import cron_run_videos
        check('cron script imports and exposes main()', callable(cron_run_videos.main))
        rvc.set('rv_enabled', False, admin.id)
        check('Run Videos off: automatic run does nothing', not any(svc.auto_run().values()))

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
