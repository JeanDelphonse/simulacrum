"""Onboarding stages (Admin -> Users) and "finish setting up" reminders
(Admin -> Outreach -> Setup reminders).

    python test_onboarding_nudges.py
"""
import os
import re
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
        def __init__(self, *a, **k):
            pass

        def send(self, message):
            SENT.append(message.get())
            return type('R', (), {'status_code': 202, 'headers': {'X-Message-Id': 'm%d' % len(SENT)}})()
    sendgrid.SendGridAPIClient = _FakeSG

    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False, SENDGRID_API_KEY='SG.t')

    with app.app_context():
        from flask import g
        from app import models as _models  # noqa: F401
        db.create_all()
        from app.models.user import User
        from app.models.profile import UserProfile
        from app.models.bio_page import BioPage
        from app.models.sme import SimiSME
        from app.models.audit_log import AuditLog
        from app.models.outreach_campaign import OutreachSend, OutreachTemplate
        from app.models.outreach_email import EmailSuppression
        from app.models.platform_settings import PlatformSetting
        from app.services import onboarding_nudge_service as ons

        now = datetime.utcnow()
        ago = lambda d: now - timedelta(days=d)  # noqa: E731

        def user(uid, email, name, verified=True, step=1, done=None, created=None, admin=False):
            u = User(id=uid, email=email, full_name=name, password_hash='x', email_verified=verified,
                     onboarding_step=step, onboarding_completed_at=done, is_admin=admin,
                     created_at=created or ago(2))
            db.session.add(u)
            db.session.commit()
            return u

        admin = user('ADMINND01', 'admin@x.com', 'Admin Person', admin=True, done=ago(100))
        unv = user('UNVND0001', 'unv@example.com', 'Una Verified', verified=False, created=ago(2))
        wiz = user('WIZND0001', 'wiz@example.com', 'Wes Wizard', step=2, created=ago(2))
        draft = user('DRAFTND01', 'draft@example.com', 'Dana Draft', step=7, done=ago(2), created=ago(3))
        pub = user('PUBND0001', 'pub@example.com', 'Pia Published', step=7, done=ago(5), created=ago(6))
        old = user('OLDND0001', 'old@example.com', 'Olga Old', step=3, created=ago(200))
        sme = user('SMEND0001', 'sme@example.com', 'Sam Expert', step=7, done=ago(50), created=ago(50))
        opted = user('OPTND0001', 'opted@example.com', 'Otto Opted', step=4, created=ago(2))
        db.session.add_all([
            UserProfile(user_id=draft.id, username='dana-draft', is_published=False),
            UserProfile(user_id=pub.id, username='pia-published', is_published=True),
            SimiSME(first_name='Sam', last_name='Expert', email='sme@example.com', auth_user_id=sme.id),
            EmailSuppression(email='opted@example.com', reason='unsubscribe'),
        ])
        db.session.commit()

        print('\n1. Stages')
        st = ons.stages_for(User.query.all())
        check('email not verified', st[unv.id]['key'] == 'unverified' and st[unv.id]['label'] == 'Email not verified')
        check('stopped in the wizard, with the step and its name', st[wiz.id]['key'] == 'wizard'
              and st[wiz.id]['label'] == 'Wizard 2/7 (Resume)', st[wiz.id])
        check('finished the wizard, bio still a draft', st[draft.id]['key'] == 'draft_bio')
        check('published bio (legacy profile flag counts)', st[pub.id]['key'] == 'published')
        db.session.add(BioPage(user_id=draft.id, slug='dana-draft', status=BioPage.STATUS_PUBLISHED))
        db.session.commit()
        check('a published bio page counts as published', ons.stages_for([draft])[draft.id]['key'] == 'published')
        BioPage.query.filter_by(user_id=draft.id).delete()
        db.session.commit()
        check('admins and SMEs are not members to remind', st[admin.id]['key'] == 'staff' and st[sme.id]['key'] == 'staff')

        print('\n2. Who is due')
        cfg = {'days': [1, 3, 7], 'max_age_days': 60, 'enabled': True}
        s_new = {'key': 'wizard', 'step': 2, 'since': now - timedelta(hours=12)}
        s_d2 = {'key': 'wizard', 'step': 2, 'since': ago(2)}
        check('nothing before day 1', ons.due_reminder(s_new, [], cfg, now) is None)
        check('reminder 1 after day 1', ons.due_reminder(s_d2, [], cfg, now) == 1)
        check('reminder 2 waits for day 3', ons.due_reminder(s_d2, [ago(1)], cfg, now) is None
              and ons.due_reminder({'key': 'wizard', 'step': 2, 'since': ago(3)}, [ago(2)], cfg, now) == 2)
        s_40 = {'key': 'wizard', 'step': 2, 'since': ago(40)}
        check('someone who stopped long ago gets them spaced out, not all at once',
              ons.due_reminder(s_40, [], cfg, now) == 1 and ons.due_reminder(s_40, [ago(0.5)], cfg, now) is None
              and ons.due_reminder(s_40, [ago(2)], cfg, now) == 2 and ons.due_reminder(s_40, [ago(5), ago(3)], cfg, now) is None
              and ons.due_reminder(s_40, [ago(9), ago(5)], cfg, now) == 3)
        check('no more after the last one', ons.due_reminder(s_40, [ago(20), ago(10), ago(5)], cfg, now) is None)
        check('past the "don\'t remind after" age: none', ons.due_reminder({'key': 'wizard', 'step': 2, 'since': ago(61)},
                                                                           [], cfg, now) is None)
        check('published members and staff never', ons.due_reminder({'key': 'published', 'since': None}, [], cfg, now) is None
              and ons.due_reminder({'key': 'staff', 'since': None}, [], cfg, now) is None)
        p = ons.plan()
        due = {d['user_id']: d for d in p['due']}
        check('due now: the unverified, wizard and draft members; not the old, opted-out, published or staff',
              set(due) == {unv.id, wiz.id, draft.id}, sorted(due))
        check('each gets the reminder for their stage', due[unv.id]['template_key'] == 'nudge_verify'
              and due[wiz.id]['template_key'] == 'nudge_wizard' and due[draft.id]['template_key'] == 'nudge_draft_bio')
        check('stage counts', p['counts']['unverified'] == 1 and p['counts']['published'] == 1
              and p['counts']['wizard'] == 3, p['counts'])

        print('\n3. Off by default')
        check('reminders start switched off', ons.config()['enabled'] is False)
        out = ons.send_due()
        check('the scheduler sends nothing while off', out['sent'] == 0 and not SENT and 'off' in (out['skipped'] or ''), out)
        out = ons.send_due(force=True)
        check('no postal address: nothing sent, nothing left queued', out['sent'] == 0 and not SENT
              and not OutreachSend.query.filter(OutreachSend.status.in_(OutreachSend.PENDING_STATUSES)).count(), out)
        OutreachSend.query.delete()
        db.session.commit()
        PlatformSetting.set('outreach_business_address', '1 Market St, Suite 100, San Francisco, CA 94105')

        print('\n4. Sending')
        ons.save_config({'enabled': True})
        out = ons.send_due()
        to = {t['email']: m for m in SENT for pz in m['personalizations'] for t in pz['to']}
        check('sends one reminder to each member who is due', out['sent'] == 3
              and set(to) == {'unv@example.com', 'wiz@example.com', 'draft@example.com'}, (out, list(to)))
        html = lambda m: m['content'][0]['value']  # noqa: E731
        check('wizard reminder names their step and links back to onboarding',
              to['wiz@example.com']['subject'] == 'Your SimiSI setup is waiting at step 2 of 7'
              and 'step 2 of 7 (Resume)' in html(to['wiz@example.com']) and '/onboarding' in html(to['wiz@example.com']))
        check('draft-bio reminder links to resumes, career history and the dashboard',
              all(x in html(to['draft@example.com']) for x in ('/resumes', '/settings/profile#career', '/dashboard')))
        m = re.search(r'/api/auth/verify/([A-Za-z0-9_\-]+)', html(to['unv@example.com']))
        check('verification reminder carries a fresh link', m is not None)
        check('every reminder has the unsubscribe footer', all('unsubscribe' in html(x).lower() for x in to.values()))
        rows = OutreachSend.query.filter_by(kind='nudge').all()
        check('logged as outreach sends, reminder 1', len(rows) == 3 and all(r.step_number == 1 and r.status == 'sent' for r in rows))
        g.pop('_login_user', None)
        r = app.test_client().get('/api/auth/verify/' + (m.group(1) if m else 'x'))
        db.session.refresh(unv)
        check('the link in the reminder verifies the email', r.status_code == 200 and unv.email_verified)
        n = len(SENT)
        out = ons.send_due()
        check('running again right away sends nothing more', out['sent'] == 0 and len(SENT) == n, out)

        print('\n5. Moving on stops the series')
        later = now + timedelta(days=3, hours=1)
        for r_ in OutreachSend.query.filter_by(kind='nudge').all():
            r_.sent_at = now - timedelta(days=1)       # outside the 24-hour cap
        db.session.commit()
        due = {d['user_id']: d for d in ons.plan(later)['due']}
        check('the member who verified is no longer sent the verify reminder; their wizard series starts',
              due.get(unv.id, {}).get('template_key') == 'nudge_wizard' and due[unv.id]['reminder'] == 1, due.get(unv.id))
        check('the others are due reminder 2 on day 3', due[wiz.id]['reminder'] == 2 and due[draft.id]['reminder'] == 2)
        wiz.onboarding_completed_at, wiz.onboarding_step = now, 7
        db.session.add(UserProfile(user_id=wiz.id, username='wes', is_published=True))
        db.session.commit()
        check('a member who publishes gets nothing more', wiz.id not in {d['user_id'] for d in ons.plan(later)['due']})

        print('\n6. The 24-hour cap')
        OutreachSend.query.filter_by(user_id=draft.id).update({'sent_at': now - timedelta(hours=2)})
        db.session.commit()
        n = len(SENT)
        out = ons.send_due(now=later)
        check('a member emailed in the last 24 hours is skipped and nothing is queued for later',
              'draft@example.com' not in [t['email'] for m_ in SENT[n:] for pz in m_['personalizations'] for t in pz['to']]
              and not OutreachSend.query.filter(OutreachSend.kind == 'nudge',
                                                OutreachSend.status.in_(OutreachSend.PENDING_STATUSES)).count(), out)

        print('\n7. Wording')
        check('defaults use the default copy', ons.get_template('nudge_wizard')['is_default'])
        try:
            ons.save_template('nudge_wizard', 'Hi', '', 'No link here')
            ok = False
        except ValueError as exc:
            ok = 'continue_url' in str(exc)
        check('a reminder without its link is refused', ok)
        t = ons.save_template('nudge_wizard', 'Come back, {{first_name}}', 'p', 'Finish here: {{continue_url}}', admin.id)
        check('edited wording is saved and used', not t['is_default'] and t['subject'] == 'Come back, {{first_name}}')
        check('reset goes back to the default', ons.reset_template('nudge_wizard')['is_default'])

        print('\n8. Admin screens')
        client = app.test_client()

        def as_user(uid):
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        def call(method, url, body=None):
            g.pop('_login_user', None)
            r = client.open(url, method=method, json=body)
            return r.status_code, (r.get_json(silent=True) or {}), r
        as_user(pub.id)
        check('members cannot open the reminder API', call('GET', '/api/admin/outreach/nudges')[0] in (302, 401, 403))
        as_user(admin.id)
        code, d, _ = call('GET', '/api/admin/outreach/nudges')
        check('admin sees settings, stage counts, who is due and the three reminders',
              code == 200 and set(d['counts']) >= {'unverified', 'wizard', 'draft_bio', 'published'}
              and len(d['templates']) == 3 and 'due' in d, code)
        code, d, _ = call('PUT', '/api/admin/outreach/nudges/config', {'days': '3, 1'})
        check('reminder days must go up', code == 400 and 'go up' in d.get('error', ''), d)
        code, d, _ = call('PUT', '/api/admin/outreach/nudges/config', {'days': '2, 5, 10', 'max_age_days': 30, 'enabled': False})
        check('settings save and are audited', code == 200 and ons.config() == {'enabled': False, 'days': [2, 5, 10], 'max_age_days': 30}
              and AuditLog.query.filter_by(action='onboarding_nudges_config').count() >= 1, d)
        code, d, _ = call('POST', '/api/admin/outreach/nudges/run', {})
        check('"send now" needs confirm', code == 400)
        code, d, _ = call('POST', '/api/admin/outreach/nudges/templates/nudge_draft_bio/preview',
                          {'subject': 'Hi {{first_name}}', 'body': 'Go: {{dashboard_url}}'})
        check('preview fills sample values', code == 200 and d['subject'] == 'Hi Alex' and '/dashboard' in d['html'])
        code, d, _ = call('GET', '/api/admin/outreach/templates')
        check('reminders stay out of the broadcast template list',
              not any(t['template_key'].startswith('nudge_') for t in d.get('templates', [])))
        ons.save_template('nudge_verify', 'S', '', 'x {{verify_url}}')
        code, d, _ = call('GET', '/api/admin/outreach/templates')
        check('even after one is saved', not any(t['template_key'].startswith('nudge_') for t in d.get('templates', [])))
        _, _, r = call('GET', '/admin/outreach')
        page = r.get_data(as_text=True)
        check('Outreach has a "Setup reminders" tab', 'data-tab="nudges"' in page and 'id="ndDueBody"' in page)
        _, _, r = call('GET', '/admin')
        page = r.get_data(as_text=True)
        check('Admin -> Users has a Stage column with each member\'s stage',
              '<th>Stage</th>' in page and 'Wizard 3/7 (Photo)' in page and '>Draft bio<' in page
              and '>Published<' in page and '>Admin or SME<' in page)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED: ' + '; '.join(FAIL))
        sys.exit(1)


if __name__ == '__main__':
    main()
