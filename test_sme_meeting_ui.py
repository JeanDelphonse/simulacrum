"""SME meeting requests in the UI (PRD-SIM-SME-003): the console's "Request a
meeting" card, the scheduling link on the console profile, the member's
dashboard card, and notifications that open real pages.

    python test_sme_meeting_ui.py
"""
import os
import sys
import warnings
from datetime import datetime, timedelta

warnings.filterwarnings('ignore')
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail and not condition else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def main():
    from app import create_app
    from app.extensions import db, bcrypt
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')
    with app.app_context():
        from app import models as _models  # noqa: F401
        db.create_all()
        from app.models.user import User
        from app.models.profile import UserProfile
        from app.models.sme import SimiSME, SmeMeetingRequest
        from app.models.notification import Notification
        import app.services.email_service as es
        sent = []
        es._send = lambda **k: sent.append(k)

        now = datetime.utcnow()
        pw = bcrypt.generate_password_hash('pw12345678').decode()
        sme_user = User(id='SMEUSER01', email='sme@test.example', full_name='Ana Expert', password_hash=pw,
                        email_verified=True, onboarding_completed_at=now)
        member = User(id='MEMBERXX', email='member@test.example', full_name='Kai Member', password_hash=pw,
                      email_verified=True, onboarding_completed_at=now)
        other = User(id='OTHERXXX', email='other@test.example', full_name='Not Assigned', password_hash=pw,
                     email_verified=True, onboarding_completed_at=now)
        db.session.add_all([sme_user, member, other])
        sme = SimiSME(id='SMEID001', first_name='Ana', last_name='Expert', email='sme@test.example',
                      auth_user_id='SMEUSER01', status=SimiSME.STATUS_ACTIVE, capacity=50)
        sme.zones = ['marketing']
        db.session.add(sme)
        db.session.add_all([UserProfile(user_id='MEMBERXX', username='kaimember', sme_id='SMEID001'),
                            UserProfile(user_id='OTHERXXX', username='otheruser')])
        db.session.commit()
        client = app.test_client()

        def login(email):
            client.post('/api/auth/logout')
            r = client.post('/api/auth/login', json={'email': email, 'password': 'pw12345678'})
            assert r.status_code == 200, (email, r.status_code)

        # ── 1. SME console ──────────────────────────────────────────────────
        login('sme@test.example')
        html = client.get('/sme/users/MEMBERXX').get_data(as_text=True)
        check('member page has the "Request a meeting" card', 'id="meetings"' in html and 'Request a meeting' in html
              and 'id="mtgSend"' in html and 'id="mtgTemplate"' in html and 'id="mtgHistory"' in html)
        html = client.get('/sme/profile').get_data(as_text=True)
        check('profile has the scheduling link field', 'id="pfSched"' in html and 'Save scheduling link' in html)

        r = client.put('/api/sme/scheduling-url', json={'scheduling_url': 'https://cal.example/ana" onmouseover="x'})
        check('unsafe scheduling link refused', r.status_code == 400)
        r = client.put('/api/sme/scheduling-url', json={'scheduling_url': 'javascript:alert(1)'})
        check('non-http scheduling link refused', r.status_code == 400)
        r = client.put('/api/sme/scheduling-url', json={'scheduling_url': 'https://cal.example/ana/20min'})
        check('valid scheduling link saved', r.status_code == 200
              and client.get('/api/sme/scheduling-url').get_json()['scheduling_url'] == 'https://cal.example/ana/20min')

        t = client.get('/api/sme/meeting-templates').get_json()['templates']
        check('templates available for the picker', {'intro', 'followup', 'urgent'} <= set(t))
        r = client.post('/api/sme/users/MEMBERXX/send-meeting-request',
                        json={'subject': 'Quick <b>chat</b>', 'message_text': 'Line one\nLine two', 'template_name': 'intro'})
        check('send from the console: 201 and the SME\'s edited text is kept', r.status_code == 201
              and SmeMeetingRequest.query.filter_by(user_id='MEMBERXX').first().message_text == 'Line one\nLine two')
        r = client.post('/api/sme/users/OTHERXXX/send-meeting-request', json={'subject': 'x', 'message_text': 'y'})
        check('cannot send to a member not assigned to this SME', r.status_code in (403, 404))
        h = client.get('/api/sme/meeting-requests?user_id=MEMBERXX').get_json()['meeting_requests']
        check('history for this member lists the request as sent', len(h) == 1 and h[0]['status'] == 'sent')

        n = Notification.query.filter_by(user_id='MEMBERXX', notification_type='sme_meeting_request').first()
        check('member notification opens the dashboard card', n and n.cta_url == '/dashboard#sme-meetings',
              n and n.cta_url)

        # ── 2. Member dashboard ─────────────────────────────────────────────
        login('member@test.example')
        html = client.get('/dashboard').get_data(as_text=True)
        check('dashboard shows the meeting card with the request', 'id="sme-meetings"' in html
              and 'Your Simi Expert would like to meet' in html and 'from Ana Expert' in html)
        check('subject is escaped on the card', 'Quick &lt;b&gt;chat&lt;/b&gt;' in html and 'Quick <b>chat</b>' not in html)
        check('"Book a time" uses the SME\'s link', 'href="https://cal.example/ana/20min"' in html)

        req = SmeMeetingRequest.query.filter_by(user_id='MEMBERXX').first()
        req.scheduling_url = 'javascript:alert(1)'          # a bad value stored before validation existed
        db.session.commit()
        html = client.get('/dashboard').get_data(as_text=True)
        check('an unsafe stored link is never rendered', 'javascript:alert' not in html and 'Book a time ↗' not in html)

        when = (now + timedelta(days=2)).replace(microsecond=0).isoformat() + 'Z'
        r = client.post('/api/sme-advisor/meeting-requests/%s/schedule' % req.id, json={'scheduled_time': when})
        db.session.expire_all()
        check('member confirms a time', r.status_code == 200 and SmeMeetingRequest.query.get(req.id).status == 'scheduled')
        html = client.get('/dashboard').get_data(as_text=True)
        check('answered requests leave the dashboard', 'id="sme-meetings"' not in html)
        n = Notification.query.filter_by(user_id='SMEUSER01', notification_type='sme_meeting_scheduled').first()
        check('SME is told who confirmed, and the link opens that member in the console',
              n and 'Kai Member confirmed' in n.body and n.cta_url == '/sme/users/MEMBERXX#meetings', n and (n.body, n.cta_url))

        login('sme@test.example')
        client.post('/api/sme/users/MEMBERXX/send-meeting-request', json={'subject': 'Follow-up', 'message_text': 'Again?'})
        login('member@test.example')
        req2 = SmeMeetingRequest.query.filter_by(user_id='MEMBERXX', status='sent').first()
        r = client.post('/api/sme-advisor/meeting-requests/%s/decline' % req2.id, json={'notes': 'Busy this month'})
        n = Notification.query.filter_by(user_id='SMEUSER01', notification_type='sme_meeting_declined').first()
        check('decline: SME told who declined, with the reason, linked to the member',
              r.status_code == 200 and n and 'Kai Member declined' in n.body and 'Busy this month' in n.body
              and n.cta_url == '/sme/users/MEMBERXX#meetings', n and n.body)

        login('other@test.example')
        r = client.post('/api/sme-advisor/meeting-requests/%s/schedule' % req2.id, json={'scheduled_time': when})
        check('another member cannot answer someone else\'s request', r.status_code == 400)
        check('no notification links to the old missing route',
              Notification.query.filter(Notification.cta_url.like('/notifications/sme-meeting/%')).count() == 0)

        # ── 3. Templates carry the scheduling link ──────────────────────────
        login('sme@test.example')
        t = client.get('/api/sme/meeting-templates').get_json()['templates']
        check('every template body ends with the SME\'s booking link',
              all(v['body'].endswith('Book a time that suits you here: https://cal.example/ana/20min') for v in t.values()))
        from app.services import sme_meeting_service as msvc
        t2 = msvc.get_meeting_templates(None)
        check('without a link, templates ask the member to reply with times',
              all(v['body'].endswith('Reply to this email with a few times that work for you.') for v in t2.values()))
        check('an unsafe link is never put in a template',
              all('javascript' not in v['body'] for v in msvc.get_meeting_templates('javascript:alert(1)').values()))
        sent.clear()
        db.session.add(UserProfile(user_id='SECONDXX', username='secondmember', sme_id='SMEID001'))
        db.session.add(User(id='SECONDXX', email='second@test.example', full_name='Second Member', password_hash=pw,
                            email_verified=True, onboarding_completed_at=now))
        db.session.commit()
        r = client.post('/api/sme/users/SECONDXX/send-meeting-request',
                        json={'subject': t['intro']['subject'], 'message_text': t['intro']['body'], 'template_name': 'intro'})
        html = sent[-1].get('html') or ''
        body = sent[-1].get('body') or ''
        check('email from a template: the link is clickable inside the message, and not repeated',
              r.status_code == 201 and html.count('https://cal.example/ana/20min') == 2   # href + visible text
              and '<a href="https://cal.example/ana/20min"' in html and 'Schedule a meeting directly' not in html
              and body.count('https://cal.example/ana/20min') == 1, (html.count('https://cal.example/ana/20min'),))

        # ── 4. Red dot for SME on member replies ────────────────────────────
        html = client.get('/sme').get_data(as_text=True)
        check('red dot on "SME Console" while member replies are unopened',
              'class="ss-dot"' in html and 'new meeting replies' in html)
        cl = {u['user_id']: u for u in client.get('/api/sme/caseload').get_json()['users']}
        check('caseload flags the member who replied', cl['MEMBERXX']['meeting_replies'] == 2
              and cl.get('SECONDXX', {}).get('meeting_replies', 0) == 0, cl.get('MEMBERXX'))
        client.get('/sme/users/SECONDXX')
        check('opening another member\'s page leaves the dot', 'class="ss-dot"' in client.get('/sme').get_data(as_text=True))
        client.get('/sme/users/MEMBERXX')
        html = client.get('/sme').get_data(as_text=True)
        check('opening the member\'s page (with the full reply) clears the dot',
              'class="ss-dot"' not in html and msvc.unread_reply_count('SMEUSER01') == 0)
        cl = {u['user_id']: u for u in client.get('/api/sme/caseload').get_json()['users']}
        check('…and the caseload flag', cl['MEMBERXX']['meeting_replies'] == 0)
        login('second@test.example')
        req3 = SmeMeetingRequest.query.filter_by(user_id='SECONDXX', status='sent').first()
        client.post('/api/sme-advisor/meeting-requests/%s/decline' % req3.id, json={'notes': ''})
        check('members never see the SME dot', 'class="ss-dot"' not in client.get('/dashboard').get_data(as_text=True))
        login('sme@test.example')
        check('a new reply brings the dot back (1 reply)', 'new meeting reply"' in client.get('/sme').get_data(as_text=True))

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
