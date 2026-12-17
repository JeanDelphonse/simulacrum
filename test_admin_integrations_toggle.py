"""The home-page integrations section and its Admin switch
(site_integrations_section) are gone: the Dec 2026 homepage rewrite removed the
section, then the switch that controlled it was removed from Admin. This keeps
them from coming back half-wired.

    python test_admin_integrations_toggle.py
"""
import os
import sys
import warnings
from datetime import datetime

warnings.filterwarnings('ignore')
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []
ROOT = os.path.dirname(os.path.abspath(__file__))


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    print('  %s %s%s' % ('ok  ' if condition else 'FAIL', label, ('  -- %s' % (detail,)) if detail and not condition else ''))


def main():
    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False)
    with app.app_context():
        from flask import g
        from app import models as _models  # noqa: F401
        db.create_all()
        from app.models.user import User
        from app.models.platform_settings import PlatformSetting
        from app.services import site_context
        for uid, admin in (('ADMINTG01', True), ('MEMBRTG01', False)):
            db.session.add(User(id=uid, email='%s@t.local' % uid.lower(), full_name='T ' + uid, password_hash='x',
                                email_verified=True, is_admin=admin, onboarding_completed_at=datetime.utcnow()))
        db.session.commit()

        def as_user(client, uid):
            with client.session_transaction() as s:
                s['_user_id'] = uid
                s['_fresh'] = True
            g.pop('_login_user', None)

        admin, member, anon = app.test_client(), app.test_client(), app.test_client()
        as_user(admin, 'ADMINTG01')
        as_user(member, 'MEMBRTG01')

        print('\nAdmin -> Platform Settings')
        g.pop('_login_user', None)
        r = admin.get('/admin')
        page = r.get_data(as_text=True)
        check('the main Admin page still renders', r.status_code == 200, r.status_code)
        check('the "Show integrations on the home page" switch is gone',
              'siteIntegrationsToggle' not in page and 'site_integrations_section' not in page
              and 'Show integrations on the home page' not in page)
        check('the other platform switches stay (LinkedIn, simulation price)',
              'linkedinToggle' in page and 'simPriceInput' in page)

        print('\nCode')
        check('site_context no longer has the switch or the copy it showed',
              not hasattr(site_context, 'show_integrations') and not hasattr(site_context, 'integration_unlocks'))
        hits = []
        for base in ('app',):
            for dirpath, _dirs, files in os.walk(os.path.join(ROOT, base)):
                for f in files:
                    if f.endswith(('.py', '.html', '.js')):
                        path = os.path.join(dirpath, f)
                        if 'site_integrations_section' in open(path, encoding='utf-8', errors='ignore').read():
                            hits.append(os.path.relpath(path, ROOT))
        check('nothing in app/ reads site_integrations_section', not hits, hits)

        print('\nHome page')
        PlatformSetting.set('site_integrations_section', 'on')     # a stale row left in the database
        db.session.commit()
        for who, client in (('visitors', anon), ('members', member)):
            g.pop('_login_user', None)
            home = client.get('/').get_data(as_text=True)
            check('%s never see an integrations section, even with a stale "on" row' % who,
                  'id="integrations"' not in home and 'href="#integrations"' not in home)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
