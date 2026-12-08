"""Admin -> Paywalls: the members and Founder Track paywall switches.

Members paywall off: simulations, prospect tier upgrades and voice training
cost nothing (no PaymentIntent, no Stripe Checkout), while the prices set in
Admin are kept and come back when it is on again. Founder Track paywall off:
every owned venture is unlocked and a concierge case is accepted without
payment; a concierge case still under review (no owner) stays locked.
Investor access is not covered. In-memory SQLite; Stripe and Claude stubbed.

    python test_paywalls.py
"""
import os
import sys
import types
from datetime import datetime, timedelta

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
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))
    import stripe
    stripe_calls = []
    stripe.checkout.Session.create = staticmethod(
        lambda **kw: (stripe_calls.append(kw), types.SimpleNamespace(url='https://stripe.test/x', id='cs_1'))[1])
    stripe.PaymentIntent.create = staticmethod(
        lambda **kw: (stripe_calls.append(kw), types.SimpleNamespace(id='pi_1', client_secret='sec', status='requires_payment_method'))[1])
    import app.tasks.simulation as sim_tasks
    started = []
    sim_tasks.generate_simulation_task = type('T', (), {'apply': staticmethod(lambda args=None, **k: started.append(args))})

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False,
                      STRIPE_SECRET_KEY='sk_test_x', BASE_URL='http://localhost')
    from app.services import email_service
    email_service._send = lambda *a, **k: None

    with app.app_context():
        db.create_all()
        from flask import g
        from app.models.user import User
        from app.models.resume import Resume
        from app.models.simulation import Simulation
        from app.models.platform_settings import PlatformSetting
        from app.services import founder_feature, founder_ventures, paywall, pricing_service as ps
        now = datetime.utcnow()

        def user(email, admin=False):
            u = User(id=generate_id(), email=email, full_name=email.split('@')[0].title(), password_hash='x',
                     is_admin=admin, email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            db.session.commit()
            return u.id

        A, M, F = user('admin@x.com', True), user('member@x.com'), user('founder@x.com')
        client = app.test_client()
        for verb in ('get', 'post', 'put'):
            orig = getattr(client, verb)
            setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

        def login(uid):
            with client.session_transaction() as s:
                s.clear()
                s['_user_id'], s['_fresh'] = uid, True

        PlatformSetting.set('simulation_price', '4900')
        PlatformSetting.set('voice_training_price_cents', '799')
        db.session.commit()
        db.session.add(Resume(id=generate_id(), user_id=M, label='CV', file_path='x.pdf', file_type='pdf',
                              parsed_text='Ops leader.'))
        db.session.commit()
        RID = Resume.query.filter_by(user_id=M).first().id

        print('\n1. Defaults: both paywalls on, members pay')
        check('both switches default to on', paywall.state() == {'paywall_members': True, 'paywall_founder': True})
        login(M)
        q = client.get('/api/simulations/price').get_json()
        check('the simulation is quoted at the admin price', q['amount_cents'] == 4900, q)
        check('voice training costs the admin price', ps.voice_training_price_cents() == 799)
        check('tier upgrades cost the admin prices', ps.get_prospect_tier_config(effective=True)['tier2_price_cents'] == 500)

        print('\n2. Admin switches')
        login(A)
        html = client.get('/admin').get_data(as_text=True)
        check('the admin page has the Paywalls section', 'id="pwMembers"' in html and 'id="pwFounder"' in html)
        login(M)
        check('a member cannot switch a paywall', client.put('/api/admin/paywalls', json={'paywall_members': False}).status_code == 403)
        login(A)
        r = client.put('/api/admin/paywalls', json={'paywall_members': False})
        check('the admin turns the members paywall off', r.status_code == 200 and r.get_json()['paywall_members'] is False
              and r.get_json()['paywall_founder'] is True, r.get_json())

        print('\n3. Members paywall off: nothing to pay')
        login(M)
        q = client.get('/api/simulations/price').get_json()
        check('the simulation is quoted at $0', q['amount_cents'] == 0 and q['label'] == 'Free', q)
        n_stripe = len(stripe_calls)
        login(M)
        r = client.post('/api/simulations', json={'resume_id': RID, 'expertise_zone': 'Operations', 'name': 'Free run'})
        body = r.get_json() or {}
        check('a simulation starts on the free path, with no PaymentIntent',
              r.status_code == 201 and body.get('is_free') and len(stripe_calls) == n_stripe and started, body)
        sim = Simulation.query.filter_by(user_id=M).first()
        check('... and records nothing charged', sim is not None and sim.amount_charged_cents == 0)
        login(M)
        r = client.get('/api/simulations/%s/prospect-tier' % sim.id)
        check('the prospect tier options are free', r.status_code == 200 and '$5' not in r.get_data(as_text=True), r.get_data(as_text=True)[:200])
        sim.status = Simulation.STATUS_COMPLETE
        db.session.commit()
        login(M)
        r = client.post('/api/simulations/%s/prospect-tier/upgrade' % sim.id, json={'target_tier': 3})
        db.session.expire_all()
        check('a tier upgrade is granted without checkout', r.status_code == 200 and (r.get_json() or {}).get('upgraded')
              and db.session.get(Simulation, sim.id).prospect_tier == 3 and len(stripe_calls) == n_stripe, r.get_json())
        login(M)
        html = client.get('/settings/voice').get_data(as_text=True)
        check('Settings -> Voice says Free', 'Free · Unlimited videos after' in html and '$7.99' not in html)
        login(M)
        r = client.post('/api/voice/checkout')
        db.session.expire_all()
        check('voice training is granted without Stripe', (r.get_json() or {}).get('free')
              and db.session.get(User, M).voice_training_paid_at is not None and len(stripe_calls) == n_stripe)
        login(A)
        check('Admin still shows the voice price it set',
              client.get('/api/admin/voice-training-price').get_json()['voice_training_price_cents'] == 799)
        check('Admin still shows the tier prices it set',
              client.get('/api/admin/prospect-tier-config').get_json()['tier2_price_cents'] == 500)

        print('\n4. Members paywall back on: prices return')
        login(A)
        client.put('/api/admin/paywalls', json={'paywall_members': True})
        login(M)
        check('the simulation is priced again', client.get('/api/simulations/price').get_json()['amount_cents'] == 4900)
        check('voice training is priced again', ps.voice_training_price_cents() == 799)

        print('\n5. Founder Track paywall off')
        founder_feature.set_mode('founder_track', 'on', A)
        v = founder_ventures.create_venture(db.session.get(User, F), 'Dockwise', 'Dock scheduling', 'seed')
        db.session.commit()
        V = v.id
        login(F)
        check('paywall on: an unpaid venture is locked (402)',
              client.get('/api/founder/v/%s/next' % V).status_code == 402 and not founder_ventures.is_paid(v))
        login(A)
        client.put('/api/admin/paywalls', json={'paywall_founder': False})
        check('paywall off: the owned venture counts as paid', founder_ventures.is_paid(db.session.get(type(v), V)))
        login(F)
        check('... the team, plan and agents open', client.get('/api/founder/v/%s/next' % V).status_code != 402)
        login(F)
        r = client.get('/founder/v/%s/checkout' % V)
        check('... and the checkout page sends the founder to the report', r.status_code in (301, 302, 303)
              and '/report' in r.headers.get('Location', ''), (r.status_code, r.headers.get('Location')))
        from app.models.founder import FounderVenture
        review = FounderVenture(name='Under review', stage='idea', status='active', track='concierge')
        db.session.add(review)
        db.session.commit()
        check('a concierge case still under review (no owner) stays locked', not founder_ventures.is_paid(review))

        print('\n6. Concierge accepted without payment')
        from app.models.founder import ConciergeCase
        from app.services import concierge_service as cs
        case = ConciergeCase(venture_id=review.id, state='shared', primary_email='founder@x.com',
                             primary_name='Founder', shared_at=now, expires_at=now + timedelta(days=10))
        db.session.add(case)
        db.session.commit()
        check('the case can be accepted with no fee set', cs.can_accept(case))
        check('the preview shows no fee and a plain Accept', cs.preview_data(review, case)['fee']['line'] == ''
              and cs.preview_data(review, case)['actions']['accept_free'])
        n_stripe = len(stripe_calls)
        login(F)
        r = client.post('/founder/concierge/%s/accept' % case.id, headers={'Origin': 'http://localhost'})
        db.session.expire_all()
        c2 = db.session.get(ConciergeCase, case.id)
        v2 = db.session.get(FounderVenture, review.id)
        check('accepting skips Stripe and transfers the venture', r.status_code in (302, 303) and len(stripe_calls) == n_stripe
              and c2.state in ('accepted_paid', 'active') and v2.owner_user_id == F and (c2.amount_cents or 0) == 0,
              (r.status_code, c2.state, v2.owner_user_id))
        check('... and the venture is unlocked', founder_ventures.is_paid(v2))

        print('\n7. Founder Track paywall back on')
        login(A)
        client.put('/api/admin/paywalls', json={'paywall_founder': True})
        check('the unpaid venture is locked again', not founder_ventures.is_paid(db.session.get(FounderVenture, V)))
        check('the concierge venture keeps its acceptance', founder_ventures.is_paid(db.session.get(FounderVenture, review.id)))
        check('switches are audit-logged', __import__('app.models.audit_log', fromlist=['AuditLog']).AuditLog.query
              .filter_by(action='paywall_switched').count() == 4)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
