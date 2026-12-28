"""Run Videos, Phase 2: Make my video, member-voice review, narration cache,
worker API, film page, signed links, caps, retries, sweeps, voice deletion.
In-memory SQLite, fictional data; ElevenLabs is mocked (no network, no spend).

    python test_run_videos_render.py
"""
import base64
import json
import os
import re
import sys
import tempfile
import time as _time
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


TTS_CALLS = []


class _Resp:
    def __init__(self, code, data=None, content=b''):
        self.status_code, self._data, self.content = code, data, content or (json.dumps(data).encode() if data else b'')

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def fake_post(url, headers=None, json=None, timeout=None, **k):
    if 'text-to-speech' in url:
        TTS_CALLS.append((url.split('/')[-2], json['text']))
        audio = b'ID3' + b'\x00' * 200
        n = len(json['text'])
        return _Resp(200, {'audio_base64': base64.b64encode(audio).decode(),
                           'alignment': {'characters': list(json['text']),
                                         'character_start_times_seconds': [i * 0.06 for i in range(n)],
                                         'character_end_times_seconds': [(i + 1) * 0.06 for i in range(n)]}})
    raise AssertionError('unexpected network call: %s' % url)


def main():
    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id

    upload = tempfile.mkdtemp()
    os.environ['RUN_VIDEO_WORKER_TOKEN'] = 'worker-secret-for-tests'
    os.environ['ELEVENLABS_API_KEY'] = 'test-key-not-real'
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', UPLOAD_FOLDER=upload,
                      ELEVENLABS_API_KEY='test-key-not-real')

    with app.app_context():
        from flask import g
        from app.models.agent_action import AgentAction
        from app.models.contact import Contact
        from app.models.layer6 import Layer6ActionQueue, Layer6Config, Layer6Cycle
        from app.models.observability import AgentRun
        from app.models.outreach_email import EmailLog
        from app.models.platform_settings import PlatformSetting
        from app.models.profile import UserProfile
        from app.models.run_video import RunVideo, RunVideoClip, RunVideoEvent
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
        other = mk_user('other@example.test', 'Other Member')
        admin = mk_user('admin@example.test', 'Admin Person', admin=True)
        os.makedirs(os.path.join(upload, 'avatars'), exist_ok=True)
        with open(os.path.join(upload, 'avatars', 'maya.png'), 'wb') as fh:
            fh.write(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='))
        db.session.add(UserProfile(user_id=owner.id, username='mayao', display_name='Maya Okafor',
                                   avatar_path='avatars/maya.png'))
        sim = Simulation(id=generate_id(), user_id=owner.id, name='Sim', status='complete',
                         expertise_zone='Product strategy')
        db.session.add(sim)
        db.session.add(Layer6Config(id=generate_id(), simulation_id=sim.id))
        db.session.commit()
        rvc.set('rv_enabled', True, admin.id)
        PlatformSetting.set('rv_enabled_since', (now - timedelta(hours=3)).replace(microsecond=0).isoformat())

        def seed_cycle(n):
            c = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=n, phase='explore',
                            cycle_started_at=now - timedelta(minutes=60), cycle_completed_at=now - timedelta(minutes=55),
                            orchestrator_reasoning='Outreach can start now. Buyers answered best last time.')
            db.session.add(c)
            db.session.flush()
            for atype, val in (('role_search', 5), ('cold_email_campaign', 9)):
                a = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type=atype,
                                status='complete')
                db.session.add(a)
                db.session.flush()
                db.session.add(Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=c.id,
                                                 source_layer=1, action_type=atype, agent_action_id=a.id,
                                                 status='complete', dispatched_at=now - timedelta(minutes=58)))
                db.session.add(AgentRun(id=generate_id(), simulation_id=sim.id, action_id=a.id, agent_key=atype,
                                        layer='L1', projected_value=val))
                ct = Contact(id=generate_id(), user_id=owner.id, first_name='Dana', last_name='Whitlock%d%s' % (n, atype[:2]),
                             email='dana%d%s@harborline.example' % (n, atype[:2]), company_name='Harborline',
                             industry='fintech', source_action_id=a.id, source_cycle_id=c.id)
                db.session.add(ct)
                db.session.flush()
                if atype == 'cold_email_campaign':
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

        W = {'Authorization': 'Bearer worker-secret-for-tests'}
        cyc = seed_cycle(1)
        url = '/api/simulations/%s/cycles/%s/run-video' % (sim.id, cyc.id)

        # ------------------------------------------------------------------
        print('\n[1] Make my video: setup, caps, access')
        login(owner.id)
        d = client.get(url).get_json()
        check('scripted with video controls', d['state'] == 'scripted' and d['video']['can_make'], d.get('video'))
        login(other.id)
        check('another member cannot make it', client.post(url, json={'action': 'make'}).status_code == 403)
        login(owner.id)
        r = client.post(url, json={'action': 'make'})
        check('no voices chosen: refused, generic message', r.status_code == 409 and r.get_json()['code'] == 'voices'
              and 'ElevenLabs' not in r.get_json()['error'], r.get_json())
        ev = RunVideoEvent.query.filter_by(event='refused').all()
        check('refusal recorded with the real reason', len(ev) == 1 and 'No orchestrator voice' in (ev[0].detail or '')
              and '"action": "make"' in ev[0].detail and ev[0].from_status == ev[0].to_status == 'scripted',
              [e.detail for e in ev])
        check('status unchanged by a refusal', RunVideo.query.filter_by(cycle_id=cyc.id).one().status == 'scripted')
        login(admin.id)
        html = client.get('/admin/run-videos').get_data(as_text=True)
        check('admin sees the refusal reason', 'Recent refusals' in html and 'No orchestrator voice is set' in html)
        login(owner.id)
        rvc.set('rv_voice_orchestrator', 'orchVoice01', admin.id)
        rvc.set('rv_voices_agents', ['agentVoiceA', 'agentVoiceB'], admin.id)
        r = client.post(url, json={'action': 'make'})
        v = RunVideo.query.filter_by(cycle_id=cyc.id).one()
        check('platform cap 0 means no renders: capped', r.status_code == 200 and v.status == 'capped', v.status)
        rvc.set('rv_cap_platform_month_usd', 25, admin.id)
        rvc.set('rv_voice_usd_per_1k_chars', 0.3, admin.id)
        rvc.set('rv_render_usd_per_min', 0.02, admin.id)
        r = client.post(url, json={'action': 'make'})
        db.session.refresh(v)
        check('queued after the cap is set', r.status_code == 200 and v.status == 'queued'
              and r.get_json()['video']['status'] == 'queued')
        check('queued event written', RunVideoEvent.query.filter_by(run_video_id=v.id, event='queued').count() == 1)
        r = client.post(url, json={'action': 'make'})
        check('cannot queue twice', r.status_code == 409 and r.get_json()['code'] == 'state')

        # ------------------------------------------------------------------
        print('\n[2] Worker API')
        saved = os.environ.pop('RUN_VIDEO_WORKER_TOKEN')
        check('no worker token configured: 503', client.post('/api/run-videos/worker/claim', headers=W).status_code == 503)
        os.environ['RUN_VIDEO_WORKER_TOKEN'] = saved
        check('wrong token: 401', client.post('/api/run-videos/worker/claim',
                                              headers={'Authorization': 'Bearer nope'}).status_code == 401)
        check('no token: 401', client.post('/api/run-videos/worker/claim').status_code == 401)
        r = client.post('/api/run-videos/worker/claim', headers=W)
        check('claim returns the queued video', r.get_json()['id'] == v.id)
        db.session.refresh(v)
        check('claimed: rendering, attempt 1', v.status == 'rendering' and v.attempts == 1)
        check('nothing else to claim', client.post('/api/run-videos/worker/claim', headers=W).get_json()['id'] is None)
        r = client.get('/api/run-videos/worker/%s/job' % v.id, headers=W)
        check('job waits for narration', r.status_code == 409 and r.get_json()['error'] == 'clips')

        rvc.set('rv_clip_batch', 2, admin.id)
        spoken = [s for s in v.script['scenes'] if s.get('text')]
        with mock.patch('requests.post', side_effect=fake_post):
            out1 = client.post('/api/run-videos/worker/%s/clips' % v.id, headers=W).get_json()
            rounds = 1
            out = out1
            while out['pending'] and rounds < 20:
                out = client.post('/api/run-videos/worker/%s/clips' % v.id, headers=W).get_json()
                rounds += 1
        check('narration recorded in batches', out1['recorded'] == 2 and out['pending'] == 0
              and len(TTS_CALLS) == len(spoken), (out1, len(TTS_CALLS), len(spoken)))
        voices_used = {c[0] for c in TTS_CALLS}
        check('orchestrator and agent voices used, never the member', voices_used <= {'orchVoice01', 'agentVoiceA',
                                                                                     'agentVoiceB'}, voices_used)
        db.session.refresh(v)
        chars = sum(len(s['text']) for s in spoken)
        check('characters and voice cost estimated', v.chars_used == chars
              and abs(float(v.voice_cost_usd) - chars / 1000.0 * 0.3) < 0.001, (v.chars_used, v.voice_cost_usd))
        check('no contact PII sent to the voice service', not any('Dana' in t or 'Harborline' in t for _, t in TTS_CALLS))

        job = client.get('/api/run-videos/worker/%s/job' % v.id, headers=W).get_json()
        starts = [a['start'] for a in job['audio']]
        check('job: timings, size, film and clip urls', starts == sorted(starts) and len(starts) == len(spoken)
              and job['width'] == 1280 and job['height'] == 720 and job['fps'] == 24 and job['duration'] > 10
              and '/run-videos/film/' in job['film_url'] and 'CLIPID' in job['clip_url'], job.get('duration'))
        clip_id = job['audio'][0]['clip_id']
        r = client.get(job['clip_url'].replace('CLIPID', clip_id), headers=W)
        check('clip download', r.status_code == 200 and r.data.startswith(b'ID3'))
        stranger = RunVideoClip(id='ZZZZZZZZZ', voice_id='x', voice_mode='standard', text_hash='0' * 64, path=__file__)
        db.session.add(stranger)
        db.session.commit()
        check('a clip outside the job: 404', client.get(job['clip_url'].replace('CLIPID', 'ZZZZZZZZZ'),
                                                         headers=W).status_code == 404)
        check('clip without the worker token: 401', client.get(job['clip_url'].replace('CLIPID', clip_id)).status_code == 401)

        # Film page
        login(None)
        r = client.get(job['film_url'])
        page = r.get_data(as_text=True)
        check('film page with its token', r.status_code == 200 and 'renderFrame' not in page and 'run_film.js' in page
              and 'filmData' in page, r.status_code)
        fd = json.loads(re.search(r'id="filmData">(.*?)</script>', page, re.S).group(1))
        check('film data: timed scenes, photo inline, no source refs', fd['scenes'][1]['start'] > 0
              and fd['member']['photo'].startswith('data:image/png;base64,') and 'source_refs' not in page
              and 'Harborline' not in page and 'Whitlock' not in page)
        check('film page without token: 403', client.get('/run-videos/film/%s' % v.id).status_code == 403)
        check('film page, wrong token: 403', client.get('/run-videos/film/%s?t=abc' % v.id).status_code == 403)

        # Upload
        r = client.post('/api/run-videos/worker/%s/upload' % v.id, headers=W,
                        data={'video': (__import__('io').BytesIO(b'not a video at all' * 10), 'v.mp4'), 'duration_s': '60'},
                        content_type='multipart/form-data')
        check('non-MP4 upload refused', r.status_code == 400)
        mp4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 2000
        jpg = b'\xff\xd8\xff\xe0' + b'\x00' * 100
        io = __import__('io')
        r = client.post('/api/run-videos/worker/%s/upload' % v.id, headers=W,
                        data={'video': (io.BytesIO(mp4), 'v.mp4'), 'thumb': (io.BytesIO(jpg), 't.jpg'),
                              'duration_s': '72.5', 'render_seconds': '190'}, content_type='multipart/form-data')
        db.session.refresh(v)
        check('upload: ready, expiry, render cost', r.status_code == 200 and v.status == 'ready'
              and v.expires_at > now + timedelta(days=89) and abs(float(v.render_cost_usd) - 72.5 / 60 * 0.02) < 0.0005,
              (v.status, v.render_cost_usd))
        check('file stored privately under uploads/run_videos', os.path.exists(svc.video_file(v))
              and os.path.join(upload, 'run_videos') in svc.video_file(v))

        # ------------------------------------------------------------------
        print('\n[3] Signed links')
        login(owner.id)
        d = client.get(url).get_json()
        vurl, turl = d['video']['url'], d['video']['thumb_url']
        check('ready payload has a link and poster', vurl.startswith('/rv/') and turl and d['video']['link_minutes'] == 60)
        r = client.get(vurl)
        check('owner streams the video', r.status_code == 200 and r.mimetype == 'video/mp4' and r.data == mp4
              and 'no-store' in r.headers.get('Cache-Control', ''))
        r.close()   # Windows keeps a streamed file locked until the response is closed
        r = client.get(vurl, headers={'Range': 'bytes=0-15'})
        check('range requests work (seeking)', r.status_code == 206 and len(r.data) == 16)
        r.close()
        r = client.get(turl)
        check('poster', r.mimetype == 'image/jpeg')
        r.close()
        login(other.id)
        check('another member with the link: 403', client.get(vurl).status_code == 403)
        login(None)
        check('signed out with the link: redirected to sign in', client.get(vurl).status_code in (302, 401))
        login(owner.id)
        real = _time.time()
        with mock.patch('time.time', return_value=real - 61 * 60):     # a link made 61 minutes ago
            old_link = '/rv/' + svc.link_token(v)
        with mock.patch('time.time', return_value=real - 59 * 60):     # ... and 59 minutes ago
            young_link = '/rv/' + svc.link_token(v)
        check('link expires on time', client.get(old_link).status_code == 403)
        r = client.get(young_link)
        r.close()
        check('link still works before expiry', r.status_code == 200)
        check('tampered link: 403', client.get(vurl[:-3] + 'abc').status_code == 403)

        # ------------------------------------------------------------------
        print('\n[4] Retries, timeouts, expiry, orphans')
        cyc2 = seed_cycle(2)
        url2 = '/api/simulations/%s/cycles/%s/run-video' % (sim.id, cyc2.id)
        client.get(url2)
        client.post(url2, json={'action': 'make'})
        v2 = RunVideo.query.filter_by(cycle_id=cyc2.id).one()
        n_tts = len(TTS_CALLS)
        client.post('/api/run-videos/worker/claim', headers=W)
        with mock.patch('requests.post', side_effect=fake_post):
            while client.post('/api/run-videos/worker/%s/clips' % v2.id, headers=W).get_json()['pending']:
                pass
        new_lines = len(TTS_CALLS) - n_tts
        check('identical lines are not recorded twice (cache)', new_lines < len([s for s in v2.script['scenes'] if s.get('text')]),
              new_lines)
        client.post('/api/run-videos/worker/%s/fail' % v2.id, headers=W, json={'code': 'Chromium crashed!'})
        db.session.refresh(v2)
        check('first failure goes back to the queue', v2.status == 'queued' and v2.error == 'chromiumcrashed')
        client.post('/api/run-videos/worker/claim', headers=W)
        with mock.patch('requests.post', side_effect=fake_post):
            out = client.post('/api/run-videos/worker/%s/clips' % v2.id, headers=W).get_json()
        check('retry costs nothing: every clip cached', out == {'pending': 0, 'recorded': 0}, out)
        client.post('/api/run-videos/worker/%s/fail' % v2.id, headers=W, json={'code': 'x'})
        client.post('/api/run-videos/worker/claim', headers=W)
        client.post('/api/run-videos/worker/%s/fail' % v2.id, headers=W, json={'code': 'x'})
        db.session.refresh(v2)
        check('past the retry limit: failed', v2.status == 'failed' and v2.attempts == 3, (v2.status, v2.attempts))
        d = client.get(url2).get_json()
        check('member can try again after a failure', 'video' in d and d['video']['status'] == 'failed' and d['video']['can_make'])

        client.post(url2, json={'action': 'make'})
        client.post('/api/run-videos/worker/claim', headers=W)
        db.session.refresh(v2)
        v2.updated_at = datetime.utcnow() - timedelta(minutes=31)
        db.session.commit()
        svc.sweep()
        db.session.refresh(v2)
        check('stuck render is retried after the timeout', v2.status == 'queued' and v2.error == 'timeout')

        v.expires_at = datetime.utcnow() - timedelta(minutes=1)
        db.session.commit()
        orphan_dir = os.path.join(upload, 'run_videos', 'someone')
        os.makedirs(orphan_dir, exist_ok=True)
        open(os.path.join(orphan_dir, 'GONE00000.mp4'), 'wb').close()
        res = svc.sweep()
        db.session.refresh(v)
        check('expired video: files deleted', v.status == 'expired' and not os.path.exists(svc.video_file(v))
              and res['expired'] == 1, (v.status, os.path.exists(svc.video_file(v)), res))
        check('orphan files deleted', not os.path.exists(os.path.join(orphan_dir, 'GONE00000.mp4')) and res['orphans'] >= 1)
        d = client.get(url).get_json()
        check('expired: can make again', d['video']['status'] == 'expired' and d['video']['can_make'])

        # Member cap
        rvc.set('rv_cap_per_member_month', 2, admin.id)
        r = client.post(url, json={'action': 'make'})
        db.session.refresh(v)
        check('member monthly cap stops renders', v.status == 'capped', v.status)
        rvc.set('rv_cap_per_member_month', 50, admin.id)

        # ------------------------------------------------------------------
        print('\n[5] Member voice')
        r = client.post('/api/run-videos/voice-opt-in', json={'on': True})
        check('opt-in refused without a trained voice', r.status_code == 409)
        owner.elevenlabs_voice_id, owner.voice_consent_accepted_at, owner.voice_trained_at = 'mayaClone77', now, now
        owner.voice_training_paid_at = now
        db.session.commit()
        r = client.post('/api/run-videos/voice-opt-in', json={'on': True})
        db.session.refresh(owner)
        check('opt-in saved', r.get_json()['on'] and owner.run_video_voice_opt_in_at is not None)
        html = client.get('/settings/voice').get_data(as_text=True)
        check('settings shows the opt-in label', 'rvVoiceOptIn' in html and 'Use my voice in cycle videos' in html,
              ('rvVoiceOptIn' in html, html[html.find('rvVoiceOptIn')-50:html.find('rvVoiceOptIn')+400] if 'rvVoiceOptIn' in html else len(html)))
        cyc3 = seed_cycle(3)
        url3 = '/api/simulations/%s/cycles/%s/run-video' % (sim.id, cyc3.id)
        d = client.get(url3).get_json()
        v3 = RunVideo.query.filter_by(cycle_id=cyc3.id).one()
        check('new script in member mode', v3.voice_mode == 'member' and d['video']['voice_mode'] == 'member')
        d = client.post(url3, json={'action': 'make'}).get_json()
        db.session.refresh(v3)
        check('member voice waits for review', v3.status == 'awaiting_review' and d['video']['review']['lines']
              and all(l in [s['text'] for s in v3.script['scenes'] if s.get('speaker') == 'member']
                      for l in d['video']['review']['lines']))
        d = client.post(url3, json={'action': 'generate'}).get_json()
        db.session.refresh(v3)
        check('Generate queues it', v3.status == 'queued')
        client.post('/api/run-videos/worker/claim', headers=W)   # v2 first (older)
        client.post('/api/run-videos/worker/%s/fail' % v2.id, headers=W, json={'code': 'x'})
        db.session.refresh(v2)
        cid = client.post('/api/run-videos/worker/claim', headers=W).get_json()['id']
        while cid and cid != v3.id:
            client.post('/api/run-videos/worker/%s/fail' % cid, headers=W, json={'code': 'x'})
            cid = client.post('/api/run-videos/worker/claim', headers=W).get_json()['id']
        TTS_CALLS.clear()
        with mock.patch('requests.post', side_effect=fake_post):
            while client.post('/api/run-videos/worker/%s/clips' % v3.id, headers=W).get_json()['pending']:
                pass
        member_calls = [t for vid, t in TTS_CALLS if vid == 'mayaClone77']
        expected = [s['text'] for s in v3.script['scenes'] if s.get('speaker') == 'member']
        check('member voice speaks only the fixed member lines', sorted(member_calls) == sorted(expected), member_calls)
        mclips = RunVideoClip.query.filter_by(voice_id='mayaClone77').all()
        check('member clips belong to the member only', mclips and all(c.owner_user_id == owner.id and c.voice_mode == 'member'
                                                                   for c in mclips))
        job3 = client.get('/api/run-videos/worker/%s/job' % v3.id, headers=W).get_json()
        client.post('/api/run-videos/worker/%s/upload' % v3.id, headers=W,
                    data={'video': (io.BytesIO(mp4), 'v.mp4'), 'duration_s': '70'}, content_type='multipart/form-data')
        d = client.get(url3).get_json()
        check('member-voiced ready video carries E3', d['video']['member_voice_note'] == 'Narrated with your AI voice model.')

        # Voice deletion
        with mock.patch('app.services.elevenlabs_service.delete_voice', return_value=True):
            r = client.delete('/api/voice')
        db.session.refresh(v3)
        db.session.refresh(owner)
        check('voice delete: member video superseded and file gone', r.status_code == 200 and v3.status == 'superseded'
              and not os.path.exists(svc.video_file(v3)))
        check('voice delete: member clips deleted, opt-in cleared',
              RunVideoClip.query.filter_by(voice_id='mayaClone77').count() == 0 and owner.run_video_voice_opt_in_at is None)
        d = client.get(url3).get_json()
        check('card shows V3 and offers standard voices', d['video']['message'].startswith('Your AI voice is deleted')
              and d['video']['can_standard'])
        d = client.post(url3, json={'action': 'standard'}).get_json()
        std = RunVideo.query.filter_by(cycle_id=cyc3.id, voice_mode='standard').one()
        check('standard-voice version queued', std.status == 'queued' and d['video']['voice_mode'] == 'standard'
              and not any(s.get('speaker') == 'member' for s in std.script['scenes']))

        # ------------------------------------------------------------------
        print('\n[6] Admin and observability')
        login(owner.id)
        check('costs: members 403', client.get('/api/admin/run-videos/costs').status_code == 403)
        login(admin.id)
        c = client.get('/api/admin/run-videos/costs').get_json()
        check('costs this month', c['videos'] >= 3 and c['ready'] >= 0 and c['total_usd'] > 0 and c['cap_usd'] == 25, c)
        stamp = rvc.get('rv_enabled_since')
        r = client.put('/api/admin/run-videos/settings', json={'settings': {'rv_enabled_since': '', 'rv_enabled': True,
                                                                          'rv_retention_days': 30}})
        check('a stale form with a blank launch stamp keeps the stamp', r.status_code == 200 and stamp
              and rvc.get('rv_enabled_since') == stamp, (r.status_code, stamp, rvc.get('rv_enabled_since')))
        client.put('/api/admin/run-videos/settings', json={'settings': {'rv_enabled_since': '2026-12-28T08:54:03'}})
        check('the launch stamp can still be moved', rvc.get('rv_enabled_since') == '2026-12-28T08:54:03')
        client.put('/api/admin/run-videos/settings', json={'settings': {'rv_enabled_since': stamp}})
        html = client.get('/admin/run-videos').get_data(as_text=True)
        check('checklist shows the launch stamp line', 'Turned on at (UTC)&#34; is set' in html or 'Turned on at (UTC)" is set' in html)
        check('admin setup checklist', 'RUN_VIDEO_WORKER_TOKEN is set' in html and 'Load voices' in html
              and 'worker-secret-for-tests' not in html and 'test-key-not-real' not in html)
        html = client.get('/admin/observability').get_data(as_text=True)
        check('observability has the Run videos tab', 'obRunVideosTab' in html and 'panel-runvideos' in html)
        with mock.patch('requests.get', return_value=_Resp(200, {'voices': [
                {'voice_id': 'v1', 'name': 'Calm', 'category': 'premade'},
                {'voice_id': 'mayaClone77', 'name': 'Maya clone', 'category': 'cloned'}]})):
            vs = client.get('/api/admin/run-videos/voices').get_json()['voices']
        check('voice list never offers cloned member voices', [x['id'] for x in vs] == ['v1'])

        # ------------------------------------------------------------------
        print('\n[7] Deleting the simulation deletes videos, scripts and audio files')
        db.session.execute(db.text('PRAGMA foreign_keys=ON'))
        std.status = 'ready'
        std.video_path = svc.video_file(std)
        os.makedirs(os.path.dirname(std.video_path), exist_ok=True)
        open(std.video_path, 'wb').write(mp4)
        db.session.commit()
        std_file = std.video_path
        for t in ('email_logs', 'contacts', 'agent_runs'):
            db.session.execute(db.text('DELETE FROM %s' % t))
        db.session.execute(db.text('DELETE FROM layer6_action_queue'))
        db.session.execute(db.text('DELETE FROM agent_actions'))
        db.session.execute(db.text('DELETE FROM layer6_configs'))
        db.session.execute(db.text('DELETE FROM layer6_cycles'))
        db.session.execute(db.text('DELETE FROM simulations WHERE id = :s'), {'s': sim.id})
        db.session.commit()
        db.session.execute(db.text('PRAGMA foreign_keys=OFF'))
        check('rows gone with the simulation', RunVideo.query.count() == 0 and RunVideoEvent.query.count() == 0)
        svc.sweep()
        check('the video file is swept', not os.path.exists(std_file))

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
