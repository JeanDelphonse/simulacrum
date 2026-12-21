"""Admin -> Outreach -> Broadcasts: send an outreach email to one specific member.

Covers the member search (email or name, suppressed and deleted members), the
'member' segment (exactly that member, no one else, signup dates ignored),
admin-only access, the guards (no member chosen, unsubscribed member), the
24-hour frequency cap, token rendering and the audit log.

    python test_outreach_member.py
"""
import os
import sys
from datetime import datetime, timedelta

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    print('  %s %s%s' % ('ok  ' if condition else 'FAIL', label, ('  -- %s' % (detail,)) if detail and not condition else ''))


def main():
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))
    import sendgrid
    SENT = []

    class _FakeSG:
        def __init__(self, api_key=None, *a, **k):
            pass

        def send(self, message):
            SENT.append(message.get())
            return type('R', (), {'status_code': 202, 'headers': {'X-Message-Id': 'msg-%d' % len(SENT)}})()
    sendgrid.SendGridAPIClient = _FakeSG

    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False,
                      SENDGRID_API_KEY='SG.test')

    with app.app_context():
        from flask import g
        from app import models as _models  # noqa: F401
        db.create_all()
        from app.models.user import User
        from app.models.audit_log import AuditLog
        from app.models.outreach_campaign import OutreachSend
        from app.models.outreach_email import EmailSuppression
        from app.models.platform_settings import PlatformSetting
        PlatformSetting.set('outreach_business_address', '1 Market St, Suite 100, San Francisco, CA 94105')

        def user(uid, email, name, admin=False, **kw):
            u = User(id=uid, email=email, full_name=name, password_hash='x', email_verified=True,
                     is_admin=admin, onboarding_completed_at=datetime.utcnow(), **kw)
            db.session.add(u)
            db.session.commit()
            return u

        admin = user('ADMINOM01', 'admin@x.com', 'Admin Person', admin=True)
        ana = user('ANAOM0001', 'ana.lopez@example.com', 'Ana Lopez')
        user('BENOM0001', 'ben@example.com', 'Ben Ana-Smith')
        opted = user('OPTOM0001', 'opted@example.com', 'Ana Opted')
        gone = user('GONEOM001', 'gone@example.com', 'Ana Gone', deleted_at=datetime.utcnow())
        db.session.add(EmailSuppression(email='opted@example.com', reason='unsubscribe'))
        db.session.commit()

        client = app.test_client()

        def as_user(uid):
            with client.session_transaction() as s:
                s['_user_id'] = uid
                s['_fresh'] = True
            g.pop('_login_user', None)

        def get(url):
            g.pop('_login_user', None)
            r = client.get(url)
            return r.status_code, (r.get_json(silent=True) or {})

        def post(url, body):
            g.pop('_login_user', None)
            r = client.post(url, json=body)
            return r.status_code, (r.get_json(silent=True) or {})

        msg = {'subject': 'Hi {{first_name}}', 'body': 'Hello {{first_name}}, a note just for you.',
               'preview_text': 'For {{first_name}}'}

        print('\n1. Admin only')
        as_user(ana.id)
        code, _ = get('/api/admin/outreach/members?q=ana')
        code2, _ = post('/api/admin/outreach/broadcast/send', dict(msg, segment='member', user_id=ana.id))
        check('a member cannot search or send', code in (302, 401, 403) and code2 in (302, 401, 403) and not SENT,
              (code, code2))

        print('\n2. Member search')
        as_user(admin.id)
        code, d = get('/api/admin/outreach/members?q=ANA')
        found = {m['email']: m for m in d.get('members', [])}
        check('search by name or email, any case', code == 200 and 'ana.lopez@example.com' in found
              and 'ben@example.com' in found, list(found))
        check('deleted members are not offered', 'gone@example.com' not in found)
        check('an unsubscribed member is shown but cannot be chosen',
              found.get('opted@example.com', {}).get('can_email') is False
              and 'unsubscribed' in (found['opted@example.com'].get('reason') or ''))
        check('fewer than 2 characters returns nothing', get('/api/admin/outreach/members?q=a')[1].get('members') == [])
        check('% and _ are not wildcards', get('/api/admin/outreach/members?q=%25%25')[1].get('members') == [])

        print('\n3. Count and guards')
        code, d = post('/api/admin/outreach/broadcast/count', {'segment': 'member', 'user_id': ana.id,
                                                              'signup_from': '2000-01-01T00:00', 'signup_to': '2000-01-02T00:00'})
        check('the count is exactly one, whatever the signup dates', d.get('count') == 1, d)
        code, d = post('/api/admin/outreach/broadcast/send', dict(msg, segment='member'))
        check('no member chosen: refused with a clear message', code == 400 and 'Choose a member' in d.get('error', ''), d)
        code, d = post('/api/admin/outreach/broadcast/send', dict(msg, segment='member', user_id=opted.id))
        check('unsubscribed member: refused, nothing sent', code == 400 and "can't be emailed" in d.get('error', '')
              and not SENT, d)
        code, d = post('/api/admin/outreach/broadcast/send', dict(msg, segment='member', user_id=gone.id))
        check('deleted member: refused', code == 400 and not SENT, d)

        print('\n4. Sending')
        code, d = post('/api/admin/outreach/broadcast/send', dict(msg, segment='member', user_id=ana.id))
        to = [p['email'] for m in SENT for pz in m['personalizations'] for p in pz['to']]
        check('sends to that member only, no confirmation step', code == 200 and d.get('sent') == 1
              and to == ['ana.lopez@example.com'], (code, d, to))
        check('tokens use the member\'s own name', SENT and SENT[0]['subject'] == 'Hi Ana', SENT[0].get('subject') if SENT else None)
        row = OutreachSend.query.filter_by(user_id=ana.id).one()
        check('recorded as an outreach send (status sent, broadcast kind)',
              row.status == OutreachSend.STATUS_SENT and row.kind == OutreachSend.KIND_BROADCAST)
        a = AuditLog.query.filter_by(action='outreach_broadcast_sent').order_by(AuditLog.created_at.desc()).first()
        meta = a.extra if a is not None else {}
        check('audit log names the segment and the member', a is not None and 'member' in str(meta) and ana.id in str(meta),
              meta)

        print('\n5. Frequency cap and scheduling')
        code, d = get('/api/admin/outreach/members?q=ana.lopez')
        m = d['members'][0]
        check('search shows the last outreach and when the 24-hour cap lifts', m['last_outreach_at'] and m['cap_until'], m)
        n = len(SENT)
        code, d = post('/api/admin/outreach/broadcast/send', dict(msg, segment='member', user_id=ana.id))
        check('a second email the same day is held 24 hours, not sent', code == 200 and d.get('sent') == 0
              and d.get('deferred_frequency_cap') == 1 and len(SENT) == n, d)
        later = (datetime.utcnow() + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        code, d = post('/api/admin/outreach/broadcast/send', dict(msg, segment='member', user_id='BENOM0001',
                                                                 schedule_at=later))
        ben_row = OutreachSend.query.filter_by(user_id='BENOM0001').one()
        check('can be scheduled for later', code == 200 and ben_row.status == OutreachSend.STATUS_SCHEDULED
              and len(SENT) == n, d)

        print('\n6. Other segments unchanged')
        code, d = post('/api/admin/outreach/broadcast/count', {'segment': 'all'})
        check('"All users" still counts every emailable member (not the deleted or unsubscribed one)',
              d.get('count') == 3, d)

        print('\n7. Composer page')
        g.pop('_login_user', None)
        html = client.get('/admin/outreach').get_data(as_text=True)
        check('the Segment list offers "A specific member" with a search box',
              'value="member"' in html and 'id="bcMemberQ"' in html and '/members?q=' in html)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED: ' + '; '.join(FAIL))
        sys.exit(1)


if __name__ == '__main__':
    main()
