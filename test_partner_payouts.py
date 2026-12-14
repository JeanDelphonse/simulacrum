"""Referral partners: sign-in to apply, orphan-application linking, and
payouts through Stripe Connect Express (services/partner_payout_service.py).

    python test_partner_payouts.py
"""
import os
import sys
from datetime import datetime

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


class Obj(dict):
    __getattr__ = dict.get


class FakeStripe:
    """Records calls; behaves like the parts of the stripe module we use."""
    def __init__(self):
        self.calls = []
        self.ready = False
        self.fail_transfer = False
        fs = self

        class Account:
            @staticmethod
            def create(**kw):
                fs.calls.append(('Account.create', kw))
                return Obj(id='acct_test123')

            @staticmethod
            def retrieve(acct):
                fs.calls.append(('Account.retrieve', acct))
                return Obj(id=acct, payouts_enabled=fs.ready,
                           capabilities={'transfers': 'active' if fs.ready else 'inactive'})

            @staticmethod
            def create_login_link(acct):
                fs.calls.append(('Account.create_login_link', acct))
                return Obj(url='https://connect.stripe.com/express/login_test')

        class AccountLink:
            @staticmethod
            def create(**kw):
                fs.calls.append(('AccountLink.create', kw))
                return Obj(url='https://connect.stripe.com/setup/e/test')

        class Transfer:
            @staticmethod
            def create(**kw):
                fs.calls.append(('Transfer.create', kw))
                if fs.fail_transfer:
                    raise RuntimeError('insufficient platform balance')
                return Obj(id='tr_test456')

        self.Account, self.AccountLink, self.Transfer = Account, AccountLink, Transfer

    def names(self):
        return [c[0] for c in self.calls]


def main():
    from app import create_app
    from app.extensions import db, bcrypt
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
    with app.app_context():
        db.create_all()
        from app.models.user import User
        from app.models.partner import ReferralPartner, Commission, PartnerPayout
        from app.models.platform_settings import PlatformSetting
        import app.services.partner_payout_service as pps
        import app.services.email_service as es
        es.send_partner_application_received_email = lambda *a, **k: None
        es.send_partner_approved_email = lambda *a, **k: None
        fake = FakeStripe()
        pps._stripe = lambda: fake

        now = datetime.utcnow()

        def make_user(email, name, admin=False, verified=True):
            u = User(id=generate_id(), email=email, full_name=name, is_admin=admin, email_verified=verified,
                     password_hash=bcrypt.generate_password_hash('pw12345678').decode(), onboarding_completed_at=now)
            db.session.add(u)
            db.session.commit()
            return u

        client = app.test_client()

        def login(u):
            client.post('/api/auth/logout')
            if u:
                r = client.post('/api/auth/login', json={'email': u.email, 'password': 'pw12345678'})
                assert r.status_code == 200, (u.email, r.status_code)

        rosa = make_user('rosa@delgadocareer.example', 'Rosa Delgado')
        admin = make_user('staff@simisi.example', 'Staff', admin=True)
        form = {'full_name': 'Rosa Delgado', 'email': 'rosa@delgadocareer.example', 'partner_type': 'Career Coach',
                'business_name': 'Delgado Career Studio'}

        # ── sign in to apply ────────────────────────────────────────────────
        login(None)
        html = client.get('/partners').get_data(as_text=True)
        check('signed out: the page asks to sign in, no form', 'Sign in to apply' in html and 'id="applyForm"' not in html
              and 'next=/partners' in html)
        res = client.get('/partners/apply?x=1')
        check('old /partners/apply address redirects permanently to /partners (query kept)',
              res.status_code == 301 and res.headers['Location'].endswith('/partners?x=1'))
        check('apply copy no longer promises automated payouts',
              'Automated payouts' not in html and 'get paid automatically' not in html and 'through Stripe' in html)
        check('partner page: benefits, how it works, consent, FAQ and the apply section',
              all(x in html for x in ('id="benefits"', 'id="how"', 'id="consent"', 'id="faq"', 'id="apply"',
                                      'Recurring commission', 'Your clients decide what you see',
                                      'within 30 days of signing up', 'Payouts are sent from your pending balance')))
        bar = html[html.find('<nav class="ss-subnav"'):html.find('</nav>', html.find('<nav class="ss-subnav"'))]
        check('section bar: How it works, What you get, Apply, FAQ; signed out the button invites sign-up',
              bar.count('<a href="#') == 4 and all(x in bar for x in ('href="#how">How it works', 'href="#benefits">What you get',
              'href="#apply">Apply', 'href="#faq">FAQ', 'Create a free account to apply'))
              and 'ss-has-subnav' in html and 'scroll-margin-top:80px' not in html, bar[:300])
        media = os.path.join(app.static_folder, 'media')
        real = [os.path.join(media, 'simisi_partner_%s.mp4' % c) for c in ('60s', 'full')]
        moved = [f for f in real if os.path.exists(f)]
        for f in moved:
            os.rename(f, f + '.testbak')
        try:
            nohtml = client.get('/partners').get_data(as_text=True)
        finally:
            for f in moved:
                os.rename(f + '.testbak', f)
        check('…no video player until both cuts are in static/media', 'id="ppVideo"' not in nohtml and 'pp-art"' in nohtml)
        made = []
        for c in ('60s', 'full'):
            f = os.path.join(media, 'simisi_partner_%s.mp4' % c)
            if not os.path.exists(f):
                open(f, 'wb').close()
                made.append(f)
        try:
            vhtml = client.get('/partners').get_data(as_text=True)
        finally:
            for f in made:
                os.remove(f)
        check('…with both cuts present: hero video, Sound on, and the full video in a dialog',
              'id="ppVideo"' in vhtml and 'simisi_partner_60s.mp4' in vhtml and 'id="ppFullModal"' in vhtml
              and 'simisi_partner_full.mp4' in vhtml)
        res = client.post('/api/partners/apply', json=form)
        check('signed out: the API refuses with 401', res.status_code == 401 and res.get_json().get('login_required'))
        check('…and stores nothing', ReferralPartner.query.count() == 0)

        login(rosa)
        html = client.get('/partners').get_data(as_text=True)
        check('signed in: the bar button jumps to the form', 'class="btn primary sm" href="#apply">Apply now' in html)
        check('signed in: the form, prefilled from the account', 'id="applyForm"' in html
              and 'value="rosa@delgadocareer.example"' in html)
        res = client.post('/api/partners/apply', json=form)
        p = ReferralPartner.query.filter_by(email='rosa@delgadocareer.example').first()
        check('signed in: application saved and linked to the account', res.status_code == 201 and p.user_id == rosa.id)
        html = client.get('/partners').get_data(as_text=True)
        check('…the page now shows "in review" instead of the form',
              'Your application is in review' in html and 'id="applyForm"' not in html)
        check('…a second application is refused', client.post('/api/partners/apply', json=form).status_code == 409)

        # ── orphan applications (sent while signed out, before this fix) ─────
        orphan = ReferralPartner(id=generate_id(), user_id=None, full_name='Kai Moana', email='Kai@Coach.example',
                                 partner_type='Life Coach', status='active', referral_code=generate_id(),
                                 approved_at=now)
        unverified_orphan = ReferralPartner(id=generate_id(), user_id=None, full_name='Lee Park', email='lee@coach.example',
                                            partner_type='Life Coach', status='active', referral_code=generate_id())
        db.session.add_all([orphan, unverified_orphan])
        db.session.commit()
        kai = make_user('kai@coach.example', 'Kai Moana')
        lee = make_user('lee@coach.example', 'Lee Park', verified=False)
        login(kai)
        res = client.get('/partners/dashboard')
        db.session.expire_all()
        check('orphan: an approved application links to the verified account with that email (case-insensitive)',
              ReferralPartner.query.get(orphan.id).user_id == kai.id and User.query.get(kai.id).is_partner)
        check('…and the dashboard opens', res.status_code == 200 and 'Partner Dashboard' in res.get_data(as_text=True))
        pps.link_orphan_applications(lee)          # unverified accounts can't sign in either
        db.session.expire_all()
        check('orphan: never linked to an unverified account', ReferralPartner.query.get(unverified_orphan.id).user_id is None)

        pending_orphan = ReferralPartner(id=generate_id(), user_id=None, full_name='Mia Chen', email='mia@coach.example',
                                         partner_type='Business Coach', status='pending')
        db.session.add(pending_orphan)
        db.session.commit()
        mia = make_user('mia@coach.example', 'Mia Chen')
        login(admin)
        res = client.post('/api/admin/partners/%s/approve' % pending_orphan.id)
        db.session.expire_all()
        check('admin approval links a signed-out application to the matching verified account',
              res.status_code == 200 and ReferralPartner.query.get(pending_orphan.id).user_id == mia.id
              and User.query.get(mia.id).is_partner)

        # ── payouts: Stripe Connect Express ─────────────────────────────────
        client.post('/api/admin/partners/%s/approve' % p.id)
        p = ReferralPartner.query.get(p.id)
        p.commission_rate_override = 0.3
        db.session.commit()
        login(rosa)
        data = client.get('/api/partners/dashboard').get_json()
        check('Commission Rate tile shows the partner\'s own rate', round(data['earnings_summary']['commission_rate_pct']) == 30,
              data['earnings_summary'])
        check('…payouts not set up yet', data['payout_info']['payouts_enabled'] is False
              and data['payout_info']['setup_started'] is False)
        html = client.get('/partners/dashboard').get_data(as_text=True)
        check('dashboard: "Set up payouts" button replaces the dead-end banner',
              'id="payoutSetupBtn"' in html and 'Set up payouts' in html and 'Complete Payout Setup' not in html)

        res = client.post('/api/partners/payouts/setup')
        db.session.expire_all()
        p = ReferralPartner.query.get(p.id)
        acct_kw = fake.calls[0][1]
        link_kw = fake.calls[1][1]
        check('setup: creates an Express account with transfers requested', fake.names()[:2] == ['Account.create', 'AccountLink.create']
              and acct_kw['type'] == 'express' and acct_kw['capabilities'] == {'transfers': {'requested': True}}
              and acct_kw['metadata']['simisi_partner_id'] == p.id, fake.calls[:2])
        check('…returns Stripe\'s onboarding URL, with our return and refresh pages',
              res.status_code == 200 and res.get_json()['url'].startswith('https://connect.stripe.com/')
              and link_kw['return_url'].endswith('/partners/payouts/return')
              and link_kw['refresh_url'].endswith('/partners/payouts/refresh') and link_kw['type'] == 'account_onboarding')
        check('…stores the account id, not yet enabled', p.stripe_connect_id == 'acct_test123' and not p.payouts_enabled)
        n = len(fake.calls)
        client.post('/api/partners/payouts/setup')
        check('…resuming reuses the account (no second Account.create)',
              fake.names()[n:] == ['AccountLink.create'], fake.names()[n:])

        res = client.get('/partners/payouts/return', follow_redirects=True)
        html = res.get_data(as_text=True)
        check('return before Stripe finishes: "still checking", button says Finish',
              'Stripe is still checking' in html and 'Finish payout setup' in html)
        fake.ready = True
        res = client.get('/partners/payouts/return', follow_redirects=True)
        db.session.expire_all()
        check('return after Stripe enables the account: payouts set up',
              ReferralPartner.query.get(p.id).payouts_enabled and 'Payouts set up' in res.get_data(as_text=True))
        res = client.post('/api/partners/payouts/stripe-dashboard')
        check('"View in Stripe" opens the Express dashboard', res.status_code == 200
              and 'login_test' in res.get_json()['url'])

        p = ReferralPartner.query.get(p.id)
        p.payouts_enabled = False
        db.session.commit()
        check('webhook account.updated syncs the flag',
              pps.sync_account({'id': 'acct_test123', 'payouts_enabled': True, 'capabilities': {'transfers': 'active'}})
              and ReferralPartner.query.get(p.id).payouts_enabled)
        check('…unknown accounts are ignored', pps.sync_account({'id': 'acct_other'}) is False)

        # ── admin Pay Out: a real transfer ──────────────────────────────────
        login(admin)
        res = client.post('/api/admin/partners/%s/payout' % p.id)
        check('pay out with nothing pending is refused', res.status_code == 400
              and 'No pending' in res.get_json()['error'])
        small = Commission(id=generate_id(), partner_id=p.id, simulation_charge=50, commission_rate=0.3,
                           commission_amount=15.00, status='pending')
        db.session.add(small)
        db.session.commit()
        res = client.post('/api/admin/partners/%s/payout' % p.id)
        check('below the minimum payout is refused', res.status_code == 400 and 'minimum' in res.get_json()['error'])
        big = Commission(id=generate_id(), partner_id=p.id, simulation_charge=100, commission_rate=0.3,
                         commission_amount=30.00, status='pending')
        db.session.add(big)
        db.session.commit()

        fake.fail_transfer = True
        res = client.post('/api/admin/partners/%s/payout' % p.id)
        db.session.expire_all()
        failed = PartnerPayout.query.filter_by(partner_id=p.id).first()
        check('transfer refused by Stripe: 400, payout marked failed',
              res.status_code == 400 and 'Stripe refused' in res.get_json()['error'] and failed.status == 'failed')
        check('…commissions stay pending (nothing marked paid without money moving)',
              Commission.query.filter_by(partner_id=p.id, status='pending').count() == 2)

        fake.fail_transfer = False
        n = len(fake.calls)
        res = client.post('/api/admin/partners/%s/payout' % p.id)
        db.session.expire_all()
        tr = [c for c in fake.calls[n:] if c[0] == 'Transfer.create'][0][1]
        payout = PartnerPayout.query.filter_by(partner_id=p.id, status='completed').first()
        check('pay out: one transfer of the pending total, in cents, to the partner\'s account',
              res.status_code == 201 and tr['amount'] == 4500 and tr['currency'] == 'usd'
              and tr['destination'] == 'acct_test123', tr)
        check('…with an idempotency key tied to the payout',
              payout and tr['idempotency_key'] == 'simisi-partner-payout-%s' % payout.id)
        check('…payout completed with the transfer id; commissions paid and linked to it',
              payout.stripe_payout_id == 'tr_test456' and payout.completed_at is not None
              and Commission.query.filter_by(partner_id=p.id, status='paid', stripe_transfer_id='tr_test456').count() == 2)

        db.session.add(Commission(id=generate_id(), partner_id=p.id, simulation_charge=200, commission_rate=0.3,
                                  commission_amount=60.00, status='pending'))
        db.session.add(PartnerPayout(id=generate_id(), partner_id=p.id, payout_amount=1, status='processing'))
        db.session.commit()
        n = len(fake.calls)
        res = client.post('/api/admin/partners/%s/payout' % p.id)
        check('a payout already in flight blocks a second one (double click)',
              res.status_code == 400 and 'in progress' in res.get_json()['error']
              and 'Transfer.create' not in fake.names()[n:])
        PartnerPayout.query.filter_by(status='processing').delete()
        fake.ready = False
        db.session.commit()
        res = client.post('/api/admin/partners/%s/payout' % p.id)
        check('an account Stripe has disabled is refused', res.status_code == 400 and 'not ready' in res.get_json()['error'])

        # ── commission rates from admin ─────────────────────────────────────
        html = client.get('/admin/partners').get_data(as_text=True)
        check('admin: default commission rate field, prefilled with the current default (20%)',
              'id="defaultRateInput"' in html and 'value="20"' in html)
        check('admin: a partner with their own rate shows "custom" and a Use default button',
              'id="rate-reset-%s"' % p.id in html)
        res = client.put('/api/admin/partners/default-commission-rate', json={'rate': 0.25})
        db.session.expire_all()
        check('admin: set the default to 25%', res.status_code == 200
              and PlatformSetting.get('partner_commission_rate') == '0.25')
        check('…the public /partners page shows 25%', 'earn 25% on every Simulation' in client.get('/partners').get_data(as_text=True))
        for bad in (0, 1.5, -0.1, 'abc', None):
            if client.put('/api/admin/partners/default-commission-rate', json={'rate': bad}).status_code != 400:
                check('admin: invalid default %r refused' % (bad,), False)
                break
        else:
            check('admin: invalid defaults refused (0, >100%, negative, text, missing)', True)
        check('…and left unchanged', PlatformSetting.get('partner_commission_rate') == '0.25')
        check('…custom-rate partner keeps their own rate', round(ReferralPartner.query.get(p.id).effective_commission_rate(), 4) == 0.3)
        res = client.put('/api/admin/partners/%s/commission-rate' % p.id, json={'rate': None})
        db.session.expire_all()
        check('admin: "Use default" clears the partner own rate -> follows the default',
              res.status_code == 200 and res.get_json()['uses_default']
              and ReferralPartner.query.get(p.id).commission_rate_override is None
              and ReferralPartner.query.get(p.id).effective_commission_rate() == 0.25)
        res = client.put('/api/admin/partners/%s/commission-rate' % p.id, json={'rate': 0.35})
        check('admin: per-partner rate still settable', res.status_code == 200
              and abs(res.get_json()['effective_commission_rate'] - 0.35) < 1e-9)
        check('admin: a past commission keeps its recorded rate',
              all(abs(float(c.commission_rate) - 0.3) < 1e-9 for c in Commission.query.filter_by(partner_id=p.id).all()))
        login(rosa)
        check('rate endpoints are admin-only', client.put('/api/admin/partners/default-commission-rate',
                                                          json={'rate': 0.5}).status_code in (401, 403)
              and PlatformSetting.get('partner_commission_rate') == '0.25')
        login(admin)
        html = client.get('/admin/partners').get_data(as_text=True)
        check('admin page loads; Pay Out confirmation names a Stripe transfer',
              'Send a Stripe transfer of all pending commissions to' in html)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
