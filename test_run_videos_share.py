"""Run Videos, Phase 4: the share cut (redacted public copy, link expiry and
revoke), Admin language packs, and the member's photo choice. In-memory SQLite,
fictional data, no network.

    python test_run_videos_share.py
"""
import base64
import json
import os
import re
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


class _Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data
        self.ok = status < 400

    def json(self):
        return self._data


TTS_CALLS = []


def fake_post(url, headers=None, json=None, timeout=None, **k):
    if 'text-to-speech' in url:
        TTS_CALLS.append((url.split('/')[-2], json['text'], json.get('model_id')))
        n = len(json['text'])
        return _Resp(200, {'audio_base64': base64.b64encode(b'ID3' + b'\x00' * 200).decode(),
                           'alignment': {'characters': list(json['text']),
                                         'character_start_times_seconds': [i * 0.06 for i in range(n)],
                                         'character_end_times_seconds': [(i + 1) * 0.06 for i in range(n)]}})
    raise AssertionError('unexpected network call: %s' % url)


def no_network(*a, **k):
    raise AssertionError('unexpected network call')


def es_pack(transform=lambda t: 'ES ' + t):
    """A complete pack made from the English text (every value prefixed), so the
    placeholders match. Test data only: not a translation."""
    from app.services.run_video_lang import english_pack

    def walk(v):
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return transform(v) if isinstance(v, str) else v
    p = english_pack()
    out = {'name': 'Testish', 'templates': walk(p['templates']), 'legal': walk(p['legal']),
           'strings': walk(p['strings'])}
    out['strings']['months'] = 'Ene,Feb,Mar,Abr,May,Jun,Jul,Ago,Sep,Oct,Nov,Dic'
    out['agent_labels'] = {'role_search': 'Busqueda de roles'}
    out['voice_model'] = 'eleven_multilingual_v2'
    return out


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

    with app.app_context(), mock.patch('requests.post', no_network), mock.patch('requests.get', no_network):
        from flask import g
        from app.models.agent_action import AgentAction
        from app.models.bio_page import BioPage
        from app.models.contact import Contact
        from app.models.layer6 import Layer6ActionQueue, Layer6Config, Layer6Cycle
        from app.models.notification import Notification
        from app.models.observability import AgentRun
        from app.models.outreach_email import EmailLog
        from app.models.platform_settings import PlatformSetting
        from app.models.profile import UserProfile
        from app.models.run_video import RunVideo, RunVideoEvent
        from app.models.simulation import Simulation
        from app.models.user import User
        from app.services import legal_text
        from app.services import run_video_builder as rvb
        from app.services import run_video_config as rvc
        from app.services import run_video_data as rvd
        from app.services import run_video_lang as rvl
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
        other = mk_user('lee@example.test', 'Lee Other')
        os.makedirs(os.path.join(upload, 'avatars'), exist_ok=True)
        with open(os.path.join(upload, 'avatars', 'maya.png'), 'wb') as fh:
            fh.write(b'\x89PNG\r\n\x1a\n' + b'\x00' * 40)
        db.session.add(UserProfile(user_id=owner.id, username='maya-test', avatar_path='avatars/maya.png'))
        sim = Simulation(id=generate_id(), user_id=owner.id, name='Sim', status='complete',
                         expertise_zone='Product strategy')
        db.session.add(sim)
        db.session.add(Layer6Config(id=generate_id(), simulation_id=sim.id))
        db.session.commit()
        rvc.set('rv_enabled', True, admin.id)
        PlatformSetting.set('rv_enabled_since', (now - timedelta(days=10)).replace(microsecond=0).isoformat())
        rvc.set('rv_voice_orchestrator', 'orchVoice01', admin.id)
        rvc.set('rv_voices_agents', ['agentVoiceA', 'agentVoiceB'], admin.id)
        rvc.set('rv_cap_platform_month_usd', 50, admin.id)

        def seed_cycle(n, agents=(('role_search', 1), ('cold_email_campaign', 1), ('income_allocation', 5))):
            c = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=n, phase='explore',
                            cycle_started_at=now - timedelta(minutes=65), cycle_completed_at=now - timedelta(minutes=60),
                            orchestrator_reasoning='Fintech buyers answered best last time. Outreach can start now.')
            db.session.add(c)
            db.session.flush()
            for atype, layer in agents:
                a = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=layer, action_type=atype,
                                status='complete')
                db.session.add(a)
                db.session.flush()
                db.session.add(Layer6ActionQueue(id=generate_id(), simulation_id=sim.id, cycle_id=c.id,
                                                 source_layer=layer, action_type=atype, agent_action_id=a.id,
                                                 status='complete', dispatched_at=now - timedelta(minutes=62)))
                db.session.add(AgentRun(id=generate_id(), simulation_id=sim.id, action_id=a.id, agent_key=atype,
                                        layer='L%d' % layer, projected_value=3))
                if atype == 'cold_email_campaign':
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

        def api(cyc):
            return '/api/simulations/%s/cycles/%s/run-video' % (sim.id, cyc.id)

        W = {'Authorization': 'Bearer worker-secret-for-tests'}
        mp4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 80

        def render_next():
            """Worker: claim, record narration, fetch the job and film, upload."""
            out = client.post('/api/run-videos/worker/claim', headers=W).get_json()
            vid = out.get('id')
            if not vid:
                return None, None
            with mock.patch('requests.post', side_effect=fake_post):
                for _ in range(20):
                    if not client.post('/api/run-videos/worker/%s/clips' % vid, headers=W).get_json()['pending']:
                        break
            job = client.get('/api/run-videos/worker/%s/job' % vid, headers=W).get_json()
            page = client.get(job['film_url']).get_data(as_text=True)
            fd = json.loads(re.search(r'id="filmData">(.*?)</script>', page, re.S).group(1))
            v = db.session.get(RunVideo, vid)
            svc.complete(v, mp4, b'\xff\xd8\xff' + b'\x00' * 20, 30.0, 40.0)
            return v, (fd, page)

        # ------------------------------------------------------------------
        print('\n[1] Builder: share cut')
        c1 = seed_cycle(1)
        record, forbidden = rvd.collect(sim, c1)
        world = {'active': [], 'total': 10,
                 'suggestion': {'action_type': 'booking_page', 'label': 'Booking page', 'reason': 'it fits'}}
        cfg = rvc.all_settings()
        priv = rvb.build(record, world, cfg, legal_text.get, forbidden)
        check('private script has no cut or language keys (hashes unchanged)',
              'cut' not in priv and 'language' not in priv)
        rec_voice = json.loads(json.dumps(record))
        rec_voice['member']['voice_on'] = True
        sh = rvb.build(rec_voice, world, cfg, legal_text.get, forbidden, cut='share')
        blob = json.dumps(sh)
        check('share: standard voices even when the member voice is on',
              sh['voice_mode'] == 'standard' and not any(s.get('speaker') == 'member' for s in sh['scenes']))
        check('share: no photo, no avatar path', sh['photo'] is False and sh['member']['avatar_path'] is None)
        check('share: marked as share cut', sh['cut'] == 'share')
        check('share: opens with the S1 line, never the reasoning',
              sh['scenes'][1]['text'] == legal_text.get('rv_share_intro', first_name='Maya')
              and 'Fintech buyers' not in blob, sh['scenes'][1]['text'])
        check('share: no Layer 5 agent anywhere', 'income_allocation' not in blob
              and legal_text.get('rv_l5_note') not in blob)
        check('share: no replies, gate, booking, waiting or suggestion scenes',
              not {s['kind'] for s in sh['scenes']} & {'gate', 'results', 'booking', 'waiting'}
              and not any(s['id'] in ('suggest', 'back', 'came_back') for s in sh['scenes'])
              and 'came back' not in blob.lower(), [s['id'] for s in sh['scenes']])
        end = sh['scenes'][-1]
        check('share: end card has only dispatched, contacts, emails',
              [x['label'] for x in end['stats']] == ['Agents dispatched', 'Contacts added', 'Emails sent']
              and end['stats'][0]['value'] == 2, end['stats'])
        check('share: end card notes are S2 + footer, no private label',
              end['notes'] == [legal_text.get('rv_share_note', first_name='Maya'), legal_text.get('rv_footer')])
        check('share: no last name or contact details', 'Okafor' not in blob and 'Dana' not in blob
              and 'harborline' not in blob.lower())
        anon = json.loads(json.dumps(record))
        anon['member']['first_name'] = ''
        try:
            rvb.build(anon, world, cfg, legal_text.get, forbidden, cut='share')
            check('share needs a first name', False)
        except rvb.BuildError as exc:
            check('share needs a first name', exc.code == 'share_name')
        only5 = json.loads(json.dumps(record))
        only5['agents'] = [a for a in only5['agents'] if a['action_type'] == 'income_allocation']
        try:
            rvb.build(only5, world, cfg, legal_text.get, forbidden, cut='share')
            check('a Layer 5-only cycle cannot be shared', False)
        except rvb.BuildError as exc:
            check('a Layer 5-only cycle cannot be shared', exc.code == 'share_empty')

        # ------------------------------------------------------------------
        print('\n[2] Language packs: validation')
        good = es_pack()
        ok = rvl.validate_pack('es', good)
        check('a complete pack validates', ok['name'] == 'Testish' and ok['voice_model'] == 'eleven_multilingual_v2')
        for label, code, mutate in (
                ('English code refused', 'en', lambda p: p),
                ('bad code refused', 'Spanish', lambda p: p),
                ('missing name refused', 'es', lambda p: p.update(name='')),
                ('missing legal key refused', 'es', lambda p: p['legal'].pop('rv_share_note')),
                ('missing string refused', 'es', lambda p: p['strings'].pop('ui_crm')),
                ('changed placeholder refused', 'es',
                 lambda p: p['strings'].update(title_cycle='Ciclo {numero}')),
                ('dropped placeholder refused', 'es',
                 lambda p: p['templates']['agent'].update(contacts='Encontre contactos.')),
                ('11 months refused', 'es', lambda p: p['strings'].update(months='a,b,c,d,e,f,g,h,i,j,k')),
        ):
            p = json.loads(json.dumps(good))
            mutate(p)
            try:
                rvl.validate_pack(code, p)
                check(label, False)
            except rvl.PackError as exc:
                check(label, True, str(exc)[:90])
        from app.services.compliance_filter import banned_phrases
        sample = next(iter(json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config',
                                                       'compliance_phrases.json'), encoding='utf-8'))
                           .get('banned_phrases', [])), None)
        if sample:
            p = json.loads(json.dumps(good))
            p['legal']['rv_footer'] = 'ES ' + sample
            try:
                rvl.validate_pack('es', p)
                check('banned phrase in a pack refused', False)
            except rvl.PackError as exc:
                check('banned phrase in a pack refused', 'banned' in str(exc), banned_phrases('ES ' + sample))
        check('choices: English only before any pack', rvl.choices() == [('en', 'English')])

        # Admin: bad pack refused, good pack saved, template download
        login(admin.id)
        bad = json.loads(json.dumps(good))
        bad['strings'].pop('ui_crm')
        r = client.put('/api/admin/run-videos/settings', json={'settings': {'rv_language_packs': {'es': bad}}})
        check('admin: incomplete pack refused with the reason', r.status_code == 400
              and 'ui_crm' in r.get_json()['error'], r.get_json().get('error'))
        r = client.put('/api/admin/run-videos/settings', json={'settings': {'rv_language_packs': {'es': good}}})
        check('admin: complete pack saved', r.status_code == 200 and 'es' in rvc.get('rv_language_packs'))
        check('choices: pack offered once complete', ('es', 'Testish') in rvl.choices())
        r = client.get('/api/admin/run-videos/language-pack-template')
        tpl = json.loads(r.get_data(as_text=True))
        check('admin: English pack template download', r.status_code == 200 and 'attachment' in
              r.headers.get('Content-Disposition', '') and set(tpl['xx']) >= {'templates', 'legal', 'strings'}
              and tpl['xx']['strings']['title_cycle'] == 'Cycle {n}')
        page = client.get('/admin/run-videos').get_data(as_text=True)
        check('admin page links the template', 'language-pack-template' in page)
        login(owner.id)
        check('template download is admin only',
              client.get('/api/admin/run-videos/language-pack-template').status_code == 403)

        # ------------------------------------------------------------------
        print('\n[3] Builder: a language pack')
        pack = rvl.pack_for('es')
        es = rvb.build(record, world, cfg, legal_text.get, forbidden, lang=pack)
        eblob = json.dumps(es, ensure_ascii=False)
        check('pack: title from the pack strings and months', es['scenes'][0]['lines'][0].startswith('ES Cycle 1 · ')
              and any(m in es['scenes'][0]['lines'][0] for m in ('Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul',
                                                                 'Ago', 'Sep', 'Oct', 'Nov', 'Dic')),
              es['scenes'][0]['lines'][0])
        reason = next(s for s in es['scenes'] if s['id'] == 'reasoning')['text']
        check('pack: English reasoning replaced by the pack fallback',
              'Fintech buyers' not in eblob and pack['templates']['orchestrator']['fallback_reasoning'] in reason,
              reason)
        check('pack: counsel wording from the pack', es['scenes'][-1]['notes'][0] == pack['legal']['rv_private_label'])
        check('pack: agent name from the pack', 'Busqueda de roles' in eblob)
        check('pack: counts as digits, not English words', ' one ' not in eblob.lower() and 'One ' not in eblob)
        check('pack: language stored in the script', es['language'] == 'es')
        esh = rvb.build(record, world, cfg, legal_text.get, forbidden, lang=pack, cut='share')
        check('pack + share: S1 from the pack', esh['scenes'][1]['text'].startswith('ES '))

        # ------------------------------------------------------------------
        print('\n[4] Member settings: photo and language')
        r = client.post('/api/run-videos/member-settings', json={'photo': 'nope'})
        check('bad photo choice refused', r.status_code == 400)
        r = client.post('/api/run-videos/member-settings', json={'language': 'fr'})
        check('language without a pack refused', r.status_code == 400)
        r = client.post('/api/run-videos/member-settings', json={'photo': 'initials', 'language': 'es'})
        db.session.refresh(owner)
        check('photo + language saved', r.status_code == 200 and owner.run_video_photo == 'initials'
              and owner.run_video_language == 'es', r.get_json())
        rec2, _ = rvd.collect(sim, c1)
        check('initials: no photo in the record', rec2['member']['photo'] is False
              and rec2['member']['avatar_path'] is None)
        db.session.add(BioPage(user_id=owner.id, slug='maya-test', sections={'hero': {'hero_image_url': 'bio_heroes/x/hero.png'}}))
        db.session.commit()
        client.post('/api/run-videos/member-settings', json={'photo': 'bio'})
        rec3, _ = rvd.collect(sim, c1)
        check('bio photo chosen', rec3['member']['avatar_path'] == 'bio_heroes/x/hero.png')
        client.post('/api/run-videos/member-settings', json={'photo': 'profile'})
        db.session.refresh(owner)
        rec4, _ = rvd.collect(sim, c1)
        check('profile photo is the default', owner.run_video_photo is None
              and rec4['member']['avatar_path'] == 'avatars/maya.png')
        # simulation_videos is not created in the SQLite test schema (old FK issue): stub its query
        from app.models.simulation_video import SimulationVideo
        stub = mock.MagicMock()
        stub.filter_by.return_value.order_by.return_value.all.return_value = []
        with mock.patch.object(SimulationVideo, 'query', stub):
            r = client.get('/settings/videos')
        s = r.get_data(as_text=True)
        check('settings page shows the Cycle videos box with the language', 'Cycle videos' in s
              and 'value="es"' in s and 'rvPhoto' in s, (r.status_code, r.headers.get('Location'), s[:200]))

        d = client.get(api(c1)).get_json()
        v1 = RunVideo.query.filter_by(cycle_id=c1.id).first()
        check('new script uses the member language', v1.language == 'es' and v1.script.get('language') == 'es',
              v1.language)
        client.post('/api/run-videos/member-settings', json={'language': 'en'})
        db.session.refresh(owner)
        check('back to English clears the choice', owner.run_video_language is None)

        # ------------------------------------------------------------------
        print('\n[5] Rendering in a pack language')
        r = client.post(api(c1), json={'action': 'make'})
        TTS_CALLS.clear()
        v, (fd, page) = render_next()
        check('pack voice model used for narration', TTS_CALLS and all(c[2] == 'eleven_multilingual_v2'
                                                                       for c in TTS_CALLS))
        check('film page in the pack language', fd['ui']['ui_crm'] == 'ES CRM' and 'lang="es"' in page
              and fd['header'].startswith('ES ES Cycle 1') and fd['footer'] == pack['legal']['rv_footer'], fd['header'])
        check('film page: zones from the pack', 'ES Your agents' in page and 'ES The world' in page)

        # ------------------------------------------------------------------
        print('\n[6] Share: off by default')
        db.session.refresh(v1)
        check('video ready', v1.status == 'ready')
        d = client.get(api(c1)).get_json()
        check('share off: no share block on the card', 'share' not in d['video'])
        r = client.post(api(c1), json={'action': 'share'})
        check('share off: refused with a plain reason', r.status_code == 409 and r.get_json()['code'] == 'share_off')
        rvc.set('rv_share_enabled', True, admin.id)
        rvc.set('rv_share_days', 5, admin.id)
        d = client.get(api(c1)).get_json()
        check('share on: card explains what is shared (S3, admin days)', d['video']['share']['state'] == 'none'
              and d['video']['share']['explain'] == legal_text.get('rv_share_explain', days=5))

        print('\n[7] Share: make, render, watch')
        login(other.id)
        check('another member cannot share it', client.post(api(c1), json={'action': 'share'}).status_code == 403)
        login(owner.id)
        before = svc.member_month_count(owner.id)
        d = client.post(api(c1), json={'action': 'share'}).get_json()
        shr = svc.share_row(c1.id)
        check('share row queued, standard voice, separate from the card video',
              shr.status == 'queued' and shr.cut == 'share' and shr.voice_mode == 'standard' and shr.id != v1.id)
        check('card still shows the private video; share is preparing',
              d['video']['status'] == 'ready' and d['video']['share']['state'] == 'preparing', d['video'].get('share'))
        check('share counts toward the monthly cap', svc.member_month_count(owner.id) == before + 1)
        check('event written', RunVideoEvent.query.filter_by(run_video_id=shr.id, event='share_scripted').count() == 1)
        again = client.post(api(c1), json={'action': 'share'})
        check('sharing twice keeps one copy', again.status_code == 200
              and RunVideo.query.filter_by(cycle_id=c1.id, cut='share').count() == 1)
        vid_again, _ = svc.ensure_script(sim, c1)
        check('ensure_script never returns the share copy', vid_again.id == v1.id)

        TTS_CALLS.clear()
        sv, (sfd, spage) = render_next()
        check('worker rendered the share copy', sv.id == shr.id)
        check('share film: no photo, header names the sharer, "You" is the first name',
              sfd['member']['photo'] is None and 'Shared by Maya' in sfd['header']
              and sfd['ui']['ui_you'] == 'Maya' and sfd['ui']['ui_agents'] == "Maya's agents", sfd['header'])
        check('share narration: standard voices, no PII',
              {c[0] for c in TTS_CALLS} <= {'orchVoice01', 'agentVoiceA', 'agentVoiceB'}
              and not any('Dana' in c[1] or 'Fintech buyers' in c[1] for c in TTS_CALLS))
        db.session.refresh(shr)
        check('link minted at ready, expires after the admin days',
              shr.share_token and abs((shr.share_expires_at - datetime.utcnow()) - timedelta(days=5))
              < timedelta(minutes=1) and shr.expires_at == shr.share_expires_at)
        n = Notification.query.filter_by(user_id=owner.id).order_by(Notification.created_at.desc()).first()
        check('share ready notice', n and n.title == legal_text.get('rv_share_ready_title', n=1), n and n.title)
        d = client.get(api(c1)).get_json()
        url = d['video']['share'].get('url', '')
        check('card shows the live link', d['video']['share']['state'] == 'live' and '/s/' + shr.share_token in url)

        login(None)
        path = '/s/' + shr.share_token
        r = client.get(path)
        body = r.get_data(as_text=True)
        check('public page works signed out', r.status_code == 200, r.status_code)
        check('public page: noindex, no-store, no referrer', 'noindex' in r.headers.get('X-Robots-Tag', '')
              and 'no-store' in r.headers.get('Cache-Control', '') and r.headers.get('Referrer-Policy') == 'no-referrer'
              and 'noindex' in body)
        check('public page: S2 note, first name only', legal_text.get('rv_share_note', first_name='Maya') in body
              and 'Okafor' not in body)
        r = client.get(path + '/file')
        check('public file streams', r.status_code == 200 and r.mimetype == 'video/mp4' and r.data == mp4)
        r.close()
        r = client.get(path + '/file', headers={'Range': 'bytes=0-9'})
        check('public file supports ranges', r.status_code == 206 and len(r.data) == 10)
        r.close()
        r = client.get(path + '/file?part=thumb')
        check('public poster', r.status_code == 200 and r.mimetype == 'image/jpeg')
        r.close()
        check('wrong token: 404', client.get('/s/not-a-real-token').status_code == 404)
        check('private video is not reachable by the share link route',
              client.get('/s/' + svc.link_token(v1)).status_code == 404)

        print('\n[8] Share: off switch, expiry, revoke, share again')
        rvc.set('rv_share_enabled', False, admin.id)
        check('admin switch off: link 404s', client.get(path).status_code == 404)
        rvc.set('rv_share_enabled', True, admin.id)
        shr.share_expires_at = datetime.utcnow() - timedelta(seconds=1)
        db.session.commit()
        check('expired link: 404', client.get(path).status_code == 404)
        shr.share_expires_at = shr.expires_at = datetime.utcnow() + timedelta(days=1)
        db.session.commit()
        check('link back within its time', client.get(path).status_code == 200)
        login(owner.id)
        old_token = shr.share_token
        d = client.post(api(c1), json={'action': 'unshare'}).get_json()
        db.session.refresh(shr)
        check('turned off: link 404s, file deleted, event written',
              client.get(path).status_code == 404 and shr.share_revoked_at and shr.status == 'superseded'
              and not os.path.exists(svc.video_file(shr))
              and RunVideoEvent.query.filter_by(run_video_id=shr.id, event='share_revoked').count() == 1)
        check('card offers Share again', d['video']['share']['state'] == 'none')
        client.post(api(c1), json={'action': 'share'})
        render_next()
        db.session.refresh(shr)
        check('shared again: same row, new link', shr.status == 'ready' and shr.share_token
              and shr.share_token != old_token and shr.share_revoked_at is None)
        check('old link stays dead', client.get(path).status_code == 404)
        shr.expires_at = shr.share_expires_at = datetime.utcnow() - timedelta(minutes=1)
        db.session.commit()
        svc.sweep()
        db.session.refresh(shr)
        check('sweep expires the share copy and deletes its file', shr.status == 'expired'
              and not os.path.exists(svc.video_file(shr)))
        db.session.refresh(v1)
        check('private video untouched by share expiry', v1.status == 'ready' and os.path.exists(svc.video_file(v1)))

        print('\n[9] Share needs a ready video')
        c2 = seed_cycle(2)
        client.get(api(c2))
        r = client.post(api(c2), json={'action': 'share'})
        check('not-ready video cannot be shared', r.status_code == 409 and r.get_json()['code'] == 'state')

        print('\n[10] World replay')
        d = client.get(api(c1)).get_json()
        disp = next(x for x in d['scenes'] if x['kind'] == 'dispatch')
        check('storyboard lists the dispatched agents for the World',
              set(disp.get('agents') or []) == {'role_search', 'cold_email_campaign', 'income_allocation'},
              disp.get('agents'))
        PlatformSetting.set('world_enabled', 'true')
        # GCC v2: the World replay lives on Agents → Map
        MAP = '/simulations/%s/gcc?tab=agents&view=map' % sim.id
        gcc = client.get(MAP).get_data(as_text=True)
        check('GCC loads the World replay when World and videos are on', 'world_replay.js' in gcc
              and 'id="mapReplay"' in gcc)
        PlatformSetting.set('world_enabled', 'false')
        gcc = client.get(MAP).get_data(as_text=True)
        check('no World replay when the World is off', 'world_replay.js' not in gcc)
        PlatformSetting.set('world_enabled', 'true')
        rvc.set('rv_enabled', False, admin.id)
        gcc = client.get(MAP).get_data(as_text=True)
        check('no World replay when Run Videos is off', 'world_replay.js' not in gcc)
        rvc.set('rv_enabled', True, admin.id)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print('  FAILED:', f)
        sys.exit(1)


if __name__ == '__main__':
    main()
