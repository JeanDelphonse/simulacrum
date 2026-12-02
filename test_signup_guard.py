"""Scripted sign-ups are declined (services/signup_guard.py).

    python test_signup_guard.py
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
    from app.services import signup_guard as sg
    now = datetime(2026, 12, 2, 12, 0)
    print('\n1. Rules')
    check('13-digit millisecond timestamp in the address', sg.has_timestamp('recheck1796176811437', now))
    check('10-digit second timestamp in the address', sg.has_timestamp('bot1796176811', now))
    check('ordinary addresses pass', not any(sg.has_timestamp(x, now) for x in (
        'jane.smith', 'john1985', 'mary2026', 'bob4155551234', 'k9x', 'a.b.c', '12345678901234')))
    check('an old timestamp (years ago) is not "current"', not sg.has_timestamp('x1500000000000', now))
    check('template strips digits', sg.template_of('recheck1796176811437') == 'recheck'
          and sg.template_of('jane.smith') == 'jane.smith')

    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
    with app.app_context():
        db.create_all()
        from app.models.user import User
        from app.models.audit_log import AuditLog
        from app.models.platform_settings import PlatformSetting
        import app.services.email_service as es
        for n in dir(es):
            if n.startswith('send_'):
                setattr(es, n, lambda *a, **k: None)
        client = app.test_client()
        PW = 'Correct-Horse-9!'

        def reg(name, email):
            client.post('/api/auth/logout')
            r = client.post('/api/auth/register', json={'full_name': name, 'email': email, 'password': PW})
            return r.status_code, (r.get_json() or {})

        print('\n2. Register endpoint')
        ts = int((datetime.utcnow() - datetime(1970, 1, 1)).total_seconds() * 1000)
        code, body = reg('Robin Hart', 'recheck%d@gmail.com' % ts)
        check('a timestamp address is declined, even on Gmail', code == 403
              and 'simi@simisi.io' in body.get('error', ''), (code, body))
        check('…and no account is created', User.query.filter(User.email.like('recheck%')).count() == 0)
        log = AuditLog.query.filter_by(action='signup_declined').first()
        meta = log.extra if log else {}
        check('…the decline is logged with rule and domain, never the full address',
              meta.get('rule') == 'timestamp_address' and meta.get('email_domain') == 'gmail.com'
              and 'recheck' not in str(meta), meta)

        c1 = reg('Riley Recheck', 'riley.one@qa-mail.example')[0]
        c2 = reg('Riley Recheck', 'riley.two@other-mail.example')[0]
        c3, b3 = reg('Riley Recheck', 'riley.three@third-mail.example')
        check('the same name twice is fine; the third time in 24h is declined',
              c1 == 201 and c2 == 201 and c3 == 403, (c1, c2, c3))
        check('…rule repeated_name, case-insensitive', reg('riley recheck', 'r4@fourth-mail.example')[0] == 403)

        c1 = reg('Ana Lima', 'tester1@acme-qa.example')[0]
        c2 = reg('Ben Ortiz', 'tester2@acme-qa.example')[0]
        c3 = reg('Cy Park', 'tester3@acme-qa.example')[0]
        check('one address template on one domain: third in 24h declined', (c1, c2, c3) == (201, 201, 403),
              (c1, c2, c3))
        g = [reg(n, 'sam%d@gmail.com' % i)[0] for i, n in enumerate(('Sam Rhee', 'Sam Vale', 'Sam Wu', 'Sam Yu'), 1)]
        check('templates on large providers are not counted (sam1..4@gmail.com all join)', g == [201] * 4, g)
        check('different people on one company domain join', [reg(n, e)[0] for n, e in (
            ('Dana Okafor', 'dana.okafor@northwind.example'), ('Lee Park', 'lee.park@northwind.example'),
            ('Mo Diaz', 'mo.diaz@northwind.example'))] == [201] * 3)

        old = User.query.filter_by(email='riley.one@qa-mail.example').first()
        for u in User.query.filter(User.full_name.ilike('riley recheck')).all():
            u.created_at = datetime.utcnow() - timedelta(hours=25)
        db.session.commit()
        check('after 24 hours the name is free again', reg('Riley Recheck', 'riley.five@fifth-mail.example')[0] == 201)

        PlatformSetting.set('signup_guard_domain_burst', '3')
        bursts = [reg(n, e)[0] for n, e in (('Ann One', 'ann@burst.example'), ('Bo Two', 'bo@burst.example'),
                                            ('Cid Three', 'cid@burst.example'))]
        check('a domain burst is logged but not declined', bursts == [201] * 3
              and AuditLog.query.filter_by(action='signup_domain_burst').count() >= 1, bursts)

        PlatformSetting.set('signup_guard_enabled', 'false')
        check('the guard can be switched off', reg('Riley Recheck', 'riley.six@sixth-mail.example')[0] == 201
              and reg('X Y', 'z%d@gmail.com' % ts)[0] == 201)
        PlatformSetting.set('signup_guard_enabled', 'true')

        rd = sg.recent_declines()
        check('recent declines list for admins (newest first, no addresses)',
              len(rd) >= 4 and rd[0]['at'] >= rd[-1]['at'] and all('@' not in str(x) for x in rd))
        check('euploading.com is on the throwaway list',
              reg('Real Name', 'real.name@euploading.com')[0] == 400)

        from app.extensions import bcrypt
        db.session.add(User(id='ADMINXXX1', email='admin@simisi.example', full_name='Admin Person', is_admin=True,
                            password_hash=bcrypt.generate_password_hash(PW).decode(), email_verified=True,
                            onboarding_completed_at=datetime.utcnow()))
        db.session.commit()
        client.post('/api/auth/logout')
        client.post('/api/auth/login', json={'email': 'admin@simisi.example', 'password': PW})
        html = client.get('/admin').get_data(as_text=True)
        check('admin sees the declined sign-ups panel, with rules and domains but no addresses',
              'id="signupDeclines"' in html and 'timestamp address' in html and 'repeated name' in html
              and 'recheck' not in html.split('id="signupDeclines"')[1].split('</section>')[0])

        print('\n3. Admin controls')
        card = html.split('id="signupGuardCard"')[1].split('</div>\n    </div>')[0] if 'id="signupGuardCard"' in html else ''
        check('settings card: switch on by default and the three limits', card != ''
              and 'id="signupGuardToggle"' in card and 'checked' in card.split('id="signupGuardToggle"')[1][:200]
              and 'id="sgNameLimit"' in card and 'value="2"' in card and 'id="sgDomainBurst"' in card)
        r = client.put('/api/admin/settings/signup_guard_enabled', json={'value': 'false'})
        html = client.get('/admin').get_data(as_text=True)
        check('the switch turns the guard off (and the page shows it off)', r.status_code == 200
              and 'checked' not in html.split('id="signupGuardToggle"')[1].split('onchange')[0]
              and sg._setting('signup_guard_enabled', True) is False)
        client.put('/api/admin/settings/signup_guard_enabled', json={'value': 'true'})
        check('…and back on', sg._setting('signup_guard_enabled', True) is True)
        client.put('/api/admin/settings/signup_guard_name_limit', json={'value': '0'})
        check('a stored limit of 0 counts as 1, never "decline everyone"',
              sg._setting('signup_guard_name_limit', 2) == 1)
        client.put('/api/admin/settings/signup_guard_name_limit', json={'value': '5'})
        check('a saved limit is used', sg._setting('signup_guard_name_limit', 2) == 5)
        client.put('/api/admin/settings/signup_guard_name_limit', json={'value': 'abc'})
        check('a non-number falls back to the default', sg._setting('signup_guard_name_limit', 2) == 2)
        client.post('/api/auth/logout')
        _r = client.put('/api/admin/settings/signup_guard_enabled', json={'value': 'false'})
        check('settings endpoint is admin-only', _r.status_code in (302, 401, 403)
              and sg._setting('signup_guard_enabled', True) is True)
        _ = old

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
