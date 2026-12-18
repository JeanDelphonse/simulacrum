"""Per-venture comp of the Founder Track fee (Admin -> Founder Track -> Ventures).

The comp service (reason required, owner required, unpaid only), the admin
API (admin only; POST comps, DELETE removes a comp, never a real payment),
the venture unlocking (is_paid, checkout redirects), the refund webhook never
matching a comp, metrics and the Ventures tab controls.
In-memory SQLite; requests is blocked.

    python test_founder_comp.py
"""
import io
import os
import sys
from datetime import datetime

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def main():
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))

    print('\n1. Python 3.9 safe')
    for f in ('app/services/founder_ventures.py', 'app/blueprints/founder/admin.py'):
        check('%s has the __future__ import' % f,
              'from __future__ import annotations' in io.open(os.path.join(ROOT, f), encoding='utf-8').read())

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False,
                      STRIPE_SECRET_KEY='sk_test_fake')

    with app.app_context():
        db.create_all()
        from flask import g
        from app.models.audit_log import AuditLog
        from app.models.founder import FounderVenture
        from app.models.user import User
        from app.services import founder_feature, founder_ventures as fv
        from app.blueprints.founder import billing
        now = datetime.utcnow()

        def user(email, admin=False):
            u = User(id=generate_id(), email=email, full_name=email.split('@')[0].title(), password_hash='x',
                     is_admin=admin, email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            db.session.commit()
            return u

        admin, founder, other = user('admin@x.com', True), user('founder@x.com'), user('other@x.com')
        A_ID, F_ID, O_ID = admin.id, founder.id, other.id
        founder_feature.set_mode('founder_track', new_mode='on', admin_id=A_ID)

        client = app.test_client()
        for verb in ('get', 'post', 'delete'):
            orig = getattr(client, verb)
            setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

        def login(uid):
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        def api(method, path, body=None, uid=A_ID):
            login(uid)
            r = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
            return r.status_code, (r.get_json(silent=True) or {})

        v = fv.create_venture(db.session.get(User, F_ID), 'Acme Robotics', 'Robots for docks', 'seed')
        VID = v.id
        url = '/api/admin/founder/ventures/%s/comp' % VID
        V = lambda: db.session.get(FounderVenture, VID)

        print('\n2. Before the comp')
        check('the venture starts locked', not fv.is_paid(V()) and not fv.is_comped(V()))
        login(F_ID)
        r = client.get('/founder/v/%s/checkout' % VID)
        check('the owner sees checkout', r.status_code == 200, r.status_code)

        print('\n3. Access and validation')
        code, _ = api('post', url, {'reason': 'Pilot founder'}, uid=F_ID)
        check('a non-admin cannot comp', code in (401, 403, 404), code)
        code, b = api('post', url, {'reason': ''})
        check('a reason is required', code == 400 and 'reason' in b.get('message', ''), b)
        code, b = api('post', url, {'reason': 'x' * 301})
        check('an over-long reason is refused', code == 400, b)
        code, _ = api('post', '/api/admin/founder/ventures/nope/comp', {'reason': 'Pilot founder'})
        check('an unknown venture is 404', code == 404, code)
        code, b = api('delete', url)
        check('an unpaid venture has no comp to remove', code == 400, b)
        check('still locked after the refusals', not fv.is_paid(V()))

        print('\n4. Comp')
        code, b = api('post', url, {'reason': 'Pilot founder, fee waived'})
        check('the admin comps the fee', code == 200 and b.get('comped') and b.get('paid'), b)
        db.session.expire_all()
        check('the venture is unlocked', fv.is_paid(V()) and fv.is_comped(V()))
        check('nothing was charged (amount 0)', V().amount_cents == 0)
        a = AuditLog.query.filter_by(action='founder_comped', resource_id=VID).first()
        check('the comp is audit-logged with the reason', a is not None and 'Pilot founder' in str(a._metadata), a)
        login(F_ID)
        r = client.get('/founder/v/%s/checkout' % VID)
        check('checkout now redirects to the report', r.status_code == 302 and '/report' in r.headers.get('Location', ''),
              r.headers.get('Location'))
        code, b = api('post', url, {'reason': 'Again'})
        check('comping twice is refused', code == 400, b)

        print('\n5. Refund webhook never matches a comp')
        check('revoke_founder_payment("comp") locks nothing',
              billing.revoke_founder_payment('comp') is False)
        db.session.expire_all()
        check('... the venture stays unlocked', fv.is_paid(V()))

        print('\n6. Admin page')
        login(A_ID)
        html = client.get('/admin/founder?tab=ventures').get_data(as_text=True)
        check('the Ventures tab shows the comped badge', '>comped</span>' in html)
        check('... and a Remove comp button', 'data-comp="remove"' in html)
        check('the overview counts comped ventures', '1 comped)' in html, html[html.find('add-on'):html.find('add-on') + 40])

        print('\n7. Remove the comp')
        code, b = api('delete', url, uid=O_ID)
        check('a non-admin cannot remove it', code in (401, 403, 404), code)
        code, b = api('delete', url)
        check('the admin removes the comp', code == 200 and not b.get('paid') and not b.get('comped'), b)
        db.session.expire_all()
        check('the venture is locked again', not fv.is_paid(V()) and V().payment_intent_id is None)
        check('the removal is audit-logged',
              AuditLog.query.filter_by(action='founder_comp_removed', resource_id=VID).count() == 1)
        html = client.get('/admin/founder?tab=ventures').get_data(as_text=True)
        check('the unpaid venture shows "Comp the fee" again', 'data-comp="add"' in html)

        print('\n8. A real payment is never touched')
        V().paid_at, V().payment_intent_id, V().amount_cents = now, 'pi_real_123', 49900
        db.session.commit()
        code, b = api('delete', url)
        check('removing a comp from a paid venture is refused', code == 400 and 'Stripe' in b.get('message', ''), b)
        db.session.expire_all()
        check('... the payment stays', V().paid_at is not None and V().payment_intent_id == 'pi_real_123')
        code, b = api('post', url, {'reason': 'Pilot founder'})
        check('comping a paid venture is refused', code == 400, b)

        print('\n9. Unowned (concierge) venture')
        cv = FounderVenture(id=generate_id(), name='Case Co', stage='idea', status='concierge', track='concierge',
                            owner_user_id=None)
        db.session.add(cv)
        db.session.commit()
        code, b = api('post', '/api/admin/founder/ventures/%s/comp' % cv.id, {'reason': 'Pilot founder'})
        check('a venture without an owner cannot be comped', code == 400 and 'owner' in b.get('message', ''), b)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    for f in FAIL:
        print('FAILED: ' + f)
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
