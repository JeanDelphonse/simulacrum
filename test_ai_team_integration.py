"""AI team (ai_team/) wired into SimiSI: access, settings gate, adapters, actions,
observability. In-memory SQLite, a stand-in for the Claude API, and a fake mailer:
no network, no real email, no live post.

Every adapter figure is checked against a hand-written SQL count on the same data
(printed as "adapter N / sql N"). The SQL is plain enough to run on MySQL too.

    python test_ai_team_integration.py
"""
import os
import re
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace as N

os.environ.setdefault('SECRET_KEY', 'test-only')
os.environ['SIMISI_NO_SCHEDULER'] = '1'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def same(label, adapter_value, sql_value):
    check('%s: adapter %s / sql %s' % (label, adapter_value, sql_value), adapter_value == sql_value)


# ── Hand-written SQL: who counts, and what counts as paid ────────────────────
PEOPLE = """
  FROM users u
 WHERE u.is_admin = 0 AND u.deleted_at IS NULL
   AND u.id NOT IN (SELECT auth_user_id FROM simi_smes WHERE auth_user_id IS NOT NULL)
   AND LOWER(u.email) NOT LIKE '%@mailosaur.net' AND LOWER(u.email) NOT LIKE '%.mailosaur.net'
   AND LOWER(u.email) NOT LIKE '%@mailosaur.io'  AND LOWER(u.email) NOT LIKE '%.mailosaur.io'
   AND LOWER(u.email) NOT LIKE '%@mailslurp.com' AND LOWER(u.email) NOT LIKE '%.mailslurp.com'
   AND LOWER(u.email) NOT LIKE '%@mailslurp.net' AND LOWER(u.email) NOT LIKE '%.mailslurp.net'
   AND LOWER(u.email) NOT LIKE '%@mailslurp.biz' AND LOWER(u.email) NOT LIKE '%.mailslurp.biz'
   AND LOWER(u.email) NOT LIKE '%@testmail.app'  AND LOWER(u.email) NOT LIKE '%.testmail.app'
   AND LOWER(u.email) NOT LIKE '%@mailtrap.io'   AND LOWER(u.email) NOT LIKE '%.mailtrap.io'
   AND LOWER(u.email) NOT LIKE '%@inbucket.org'  AND LOWER(u.email) NOT LIKE '%.inbucket.org'
"""
STARTED = "s.status IN ('processing','streaming','complete')"
PAID = STARTED + " AND s.stripe_charge_id IS NOT NULL AND s.stripe_charge_id <> '' AND s.amount_charged_cents > 0"

SQL = {
    'people': "SELECT COUNT(*)" + PEOPLE,
    'activated': "SELECT COUNT(*)" + PEOPLE + " AND EXISTS (SELECT 1 FROM simulations s WHERE s.user_id = u.id AND " + STARTED + ")",
    'payers': "SELECT COUNT(*)" + PEOPLE + " AND EXISTS (SELECT 1 FROM simulations s WHERE s.user_id = u.id AND " + PAID + ")",
    'paid_sims': "SELECT COUNT(*) FROM simulations s WHERE " + PAID + " AND s.user_id IN (SELECT u.id" + PEOPLE + ")",
    'resume': "SELECT COUNT(*)" + PEOPLE + " AND (EXISTS (SELECT 1 FROM resumes r WHERE r.user_id = u.id)"
              " OR EXISTS (SELECT 1 FROM audit_logs a WHERE a.user_id = u.id AND a.action = 'resume_uploaded'))",
    'bio': "SELECT COUNT(*)" + PEOPLE + " AND EXISTS (SELECT 1 FROM bio_pages b WHERE b.user_id = u.id AND b.published_at IS NOT NULL)",
    'coaching': "SELECT COUNT(*) FROM coaching_sessions c JOIN transition_seats t ON t.id = c.seat_id"
                " WHERE c.status = 'held' AND t.user_id IN (SELECT u.id" + PEOPLE + ")",
    'partner': "SELECT COUNT(*)" + PEOPLE + " AND u.id IN (SELECT referred_user_id FROM referral_signups)"
               " AND u.id NOT IN (SELECT user_id FROM corporate_employees WHERE user_id IS NOT NULL)"
               " AND u.id NOT IN (SELECT user_id FROM transition_seats WHERE user_id IS NOT NULL)",
    'organization': "SELECT COUNT(*)" + PEOPLE + " AND (u.id IN (SELECT user_id FROM corporate_employees WHERE user_id IS NOT NULL)"
                    " OR u.id IN (SELECT user_id FROM transition_seats WHERE user_id IS NOT NULL))",
    'member invite': "SELECT COUNT(*)" + PEOPLE + " AND u.id IN (SELECT joined_user_id FROM contact_invites WHERE joined_user_id IS NOT NULL)"
                     " AND u.id NOT IN (SELECT referred_user_id FROM referral_signups)"
                     " AND u.id NOT IN (SELECT user_id FROM corporate_employees WHERE user_id IS NOT NULL)"
                     " AND u.id NOT IN (SELECT user_id FROM transition_seats WHERE user_id IS NOT NULL)",
}


class FakeClaude:
    """Plays back replies; each reply may be a function of the request."""
    def __init__(self, script):
        self.script, self.calls, self.messages = list(script), [], self

    def create(self, **kw):
        self.calls.append(kw)
        r = self.script.pop(0)
        return r(kw) if callable(r) else r


def reply(*content):
    return N(content=list(content), stop_reason='tool_use' if any(c.type == 'tool_use' for c in content) else 'end_turn',
             usage=N(input_tokens=1000, output_tokens=200, cache_creation_input_tokens=0, cache_read_input_tokens=0,
                     server_tool_use=N(web_search_requests=0)))


def tool(name, **inp):
    return N(type='tool_use', name=name, input=inp, id='tu_' + name)


def main():
    from app import create_app
    from app.extensions import db, bcrypt
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False)

    print('\nRegistration')
    app2 = create_app('testing')
    check('registered as app.extensions["ai_team"]', 'ai_team' in app.extensions)
    check('a second app reuses the same models (no "table already defined")',
          app.extensions['ai_team'].m.Run is app2.extensions['ai_team'].m.Run)
    check('AI_TEAM_BASE is the admin frame', app.config['AI_TEAM_BASE'] == 'admin/ai_team_base.html')

    with app.app_context():
        from sqlalchemy import text
        from app.models.user import User
        from app.models.simulation import Simulation
        from app.models.resume import Resume
        from app.models.audit_log import AuditLog
        from app.models.bio_page import BioPage
        from app.models.sme import SimiSME, SmeMeetingRequest, SmeScheduledMeeting
        from app.models.partner import ReferralSignup
        from app.models.contact_invite import ContactInvite
        from app.models.corporate import CorporateAccount, CorporateEmployee
        from app.models.transition import TransitionSeat, CoachingSession
        from app.models.outreach_campaign import OutreachSend
        from app.models.outreach_email import EmailSuppression
        from app.models.blog import BlogPost
        from app.models.platform_settings import PlatformSetting
        from app.services import ai_team_adapters as ata
        from ai_team.adapters import COLUMNS
        db.create_all()
        team = app.extensions['ai_team']
        m = team.m

        # ── Seed ────────────────────────────────────────────────────────────
        pw = bcrypt.generate_password_hash('pw12345678').decode()
        d = lambda s: datetime.fromisoformat(s)

        def user(uid, email, created, **kw):
            u = User(id=uid, email=email, full_name='Person ' + uid, password_hash=pw, email_verified=True,
                     onboarding_completed_at=d(created), created_at=d(created), **kw)
            db.session.add(u)
            return u

        user('ADMIN0001', 'ada@simisi.example', '2026-11-01', is_admin=True)
        user('STAFF0001', 'sam@simisi.example', '2026-11-02')
        user('TESTX0001', 'bot@x1.mailosaur.net', '2026-11-02')
        user('DELET0001', 'gone@example.com', '2026-11-02', deleted_at=d('2026-11-20'))
        for uid, created in (('PEOPL0001', '2026-11-02'), ('PEOPL0002', '2026-11-03'), ('PEOPL0003', '2026-11-10'),
                             ('PEOPL0004', '2026-11-11'), ('PEOPL0005', '2026-11-12'), ('PEOPL0006', '2026-11-12')):
            user(uid, uid.lower() + '@example.com', created)
        user('PLAIN0001', 'plain@example.com', '2026-11-01')   # signed-in non-admin for access checks
        db.session.flush()
        db.session.add(SimiSME(first_name='Sam', last_name='Staff', email='sam@simisi.example', auth_user_id='STAFF0001'))

        def sim(uid, created, status, charge=None, cents=None, zone='Data science'):
            db.session.add(Simulation(user_id=uid, name='Simulation', resume_id=None, expertise_zone=zone, status=status,
                                      stripe_charge_id=charge, amount_charged_cents=cents, created_at=d(created)))

        sim('PEOPL0001', '2026-11-05', 'complete', 'ch_1', 69500)
        sim('PEOPL0001', '2026-11-20', 'complete', 'ch_2', 69500, zone='data  Science')   # same zone, spaced
        sim('PEOPL0002', '2026-11-06', 'complete', None, 0, zone='Product')               # comp: activated, not paid
        sim('PEOPL0003', '2026-11-12', 'pending', None, 69500)                            # unpaid: neither
        sim('PEOPL0004', '2026-11-13', 'refunded', 'ch_4', 69500)                         # refunded: neither
        sim('PEOPL0005', '2026-11-13', 'error', 'ch_5', 69500)                            # failed: neither
        sim('PEOPL0005', '2026-11-14', 'processing', 'ch_6', 69500, zone='Finance')       # paid
        for uid in ('ADMIN0001', 'STAFF0001', 'TESTX0001', 'DELET0001'):                 # excluded people's payments
            sim(uid, '2026-11-05', 'complete', 'ch_x' + uid, 69500)

        db.session.add(Resume(user_id='PEOPL0001', label='cv', created_at=d('2026-11-03')))
        db.session.add(AuditLog(action='resume_uploaded', user_id='PEOPL0002', created_at=d('2026-11-04')))
        db.session.add(Resume(user_id='TESTX0001', label='cv', created_at=d('2026-11-03')))
        db.session.add(BioPage(user_id='PEOPL0001', slug='p1', status='published', published_at=d('2026-11-04')))
        db.session.add(BioPage(user_id='PEOPL0003', slug='p3', status='draft'))

        # SQLite does not enforce the partner foreign key; only the referred user matters here.
        db.session.add(ReferralSignup(partner_id='PARTN0001', referred_user_id='PEOPL0001',
                                      referral_code='REF000001', clicked_at=d('2026-11-01')))
        db.session.add(ContactInvite(user_id='PEOPL0001', contact_id='CNT000001', email='peopl0002@example.com',
                                     token='tok-1', status='joined', joined_user_id='PEOPL0002'))
        org = CorporateAccount(org_name='Cohort Org', contact_name='HR', contact_email='hr@example.com',
                               org_type=CorporateAccount.ORG_COHORT)
        db.session.add(org)
        db.session.flush()
        db.session.add(CorporateEmployee(org_id=org.id, user_id='PEOPL0003', email='peopl0003@example.com', join_source='csv'))
        seat = TransitionSeat(cohort_id='COHRT0001', org_id='ORGTR0001', tier='plus', user_id='PEOPL0004')
        db.session.add(seat)
        db.session.flush()
        for st in ('held', 'held', 'no_show'):
            db.session.add(CoachingSession(seat_id=seat.id, coach_id='COACH0001', status=st))
        db.session.add(OutreachSend(user_id='PEOPL0001', to_email='peopl0001@example.com', kind='drip', status='sent', template_key='drip_1',
                                    subject='s', body_snapshot='b', sent_at=d('2026-11-10')))
        db.session.add(SmeMeetingRequest(sme_id='SME000001', user_id='PEOPL0004', subject='s', message_text='m',
                                         created_at=d('2026-11-15')))
        db.session.add(SmeScheduledMeeting(request_id='REQ000001', sme_id='SME000001', user_id='PEOPL0004', scheduled_time=d('2026-11-16')))
        db.session.add(SmeScheduledMeeting(request_id='REQ000002', sme_id='SME000001', user_id='PEOPL0004', scheduled_time=datetime.utcnow() + timedelta(days=30)))
        db.session.commit()

        sql = lambda q: db.session.execute(text(SQL[q])).scalar()
        A = ata.SimiSIAdapters()

        # ── Adapters against hand-written SQL ───────────────────────────────
        print('\nAdapters vs hand-written SQL')
        users, customers, signups = A.users(), A.customers(), A.signups()
        same('people counted (admin, staff, test inbox, deleted left out)', len(users), sql('people'))
        same('customers rows', len(customers), sql('people'))
        same('activated (first simulation reached)', sum(1 for r in users if r['simulation']), sql('activated'))
        same('payers (cleared, unrefunded, above zero)', sum(1 for r in customers if r['first_paid']), sql('payers'))
        same('paid simulations', sum(r['paid_simulations'] for r in customers), sql('paid_sims'))
        same('resume uploaded (incl. deleted resumes via audit log)', sum(1 for r in users if r['resume']), sql('resume'))
        same('bio published', sum(1 for r in users if r['bio']), sql('bio'))
        same('coaching sessions held', sum(r['coaching_sessions'] for r in customers), sql('coaching'))
        same('signups total', sum(r['signups'] for r in signups), sql('people'))
        same('signups activated total', sum(r['activated'] for r in signups), sql('activated'))
        for ch in ('partner', 'organization', 'member invite'):
            same('channel %s' % ch, sum(r['signups'] for r in signups if r['channel'] == ch), sql(ch))
        by = {r['user_id']: r for r in customers}
        check('zones_simulated counts one zone despite case and spacing', by['PEOPL0001']['zones_simulated'] == 1)
        check('last_contact = latest sent email / request / past meeting, not a future one',
              by['PEOPL0004']['last_contact'] == '2026-11-16' and by['PEOPL0001']['last_contact'] == '2026-11-10',
              (by['PEOPL0004']['last_contact'], by['PEOPL0001']['last_contact']))
        ub = {r['user_id']: r for r in users}
        check('cohort is an ID, from an org cohort or a transition cohort',
              ub['PEOPL0003']['cohort'] == 'org-' + org.id and ub['PEOPL0004']['cohort'] == 'transition-COHRT0001')
        check('weeks start on Monday', all(datetime.fromisoformat(r['week_start']).weekday() == 0 for r in signups))
        check('fields with no source are blank',
              all(r['zones'] is None and r['workshop_invited'] is None and r['workshop_completed'] is None
                  and r['nps'] is None for r in users)
              and all(r['first_result'] is None for r in customers)
              and all(r['visitors'] is None and r['spend'] is None for r in signups))
        check('keys match the module contract',
              all(set(r) == set(COLUMNS['users'].split(',')) for r in users)
              and all(set(r) == set(COLUMNS['customers'].split(',')) for r in customers)
              and all(set(r) == set(COLUMNS['signups'].split(',')) for r in signups))
        dump = repr(users) + repr(customers) + repr(signups)
        check('no names or email addresses leave the adapters', '@' not in dump and 'Person ' not in dump)

        # ── Reports on the adapter data, against the same SQL ───────────────
        print('\nReports on live adapter data')
        from ai_team.tools import Toolbox
        team.adapters = A                  # same object type register() installs
        A.team = team

        def report(agent, name):
            run = m.Run(agent=agent, task='other', brief='', requested_by='test')
            db.session.add(run)
            db.session.commit()
            return Toolbox(team, run).run_report(name)

        out = report('growth', 'signup_report')
        tot = int(re.search(r'Total in file: (\d+)', out).group(1))
        same('signup_report total', tot, sql('people'))
        check('signup_report shows spend and visitors as not available', 'organic' not in out and 'not available' in out)
        out = report('onboarding', 'activation_report')
        n, tot = map(int, re.search(r'Activation rate: [\d.]+% \((\d+)/(\d+)\)', out).groups())
        same('activation_report activated', n, sql('activated'))
        same('activation_report users', tot, sql('people'))
        check('activation_report: zones step not available, not a drop-off',
              '| Expertise zones reviewed | not available | not available |' in out)
        out = report('coaching', 'conversion_report')
        n, tot = map(int, re.search(r'Free to paid: [\d.]+% \((\d+)/(\d+)\)', out).groups())
        same('conversion_report payers', n, sql('payers'))
        held = int(float(re.search(r'Coaching sessions held: ([\d.]+)', out).group(1)))
        same('conversion_report coaching sessions', held, sql('coaching'))
        spp = re.search(r'Simulations per payer: ([\d.]+)', out).group(1)
        same('conversion_report simulations per payer', spp, '%.2f' % (sql('paid_sims') / sql('payers')))

        # ── Access ──────────────────────────────────────────────────────────
        print('\nAccess')
        anon = app.test_client()
        rid = m.Run.query.first().id
        urls = ['/admin/ai-team/', '/admin/ai-team/drafts', '/admin/ai-team/registers', '/admin/ai-team/registers/deals',
                '/admin/ai-team/settings', '/admin/ai-team/run/%s' % rid, '/admin/ai-team/run/%s/events' % rid]
        posts = ['/admin/ai-team/run', '/admin/ai-team/settings', '/admin/ai-team/schedule',
                 '/admin/ai-team/run/%s/stop' % rid, '/admin/ai-team/registers/deals', '/admin/ai-team/stop-waiting']
        check('signed out: every page redirects to login',
              all(anon.get(u).status_code == 302 and '/login' in anon.get(u).headers.get('Location', '') for u in urls))
        check('signed out: every POST is refused', all(anon.post(u, data={}).status_code in (302, 401) for u in posts))
        plain = app.test_client()
        check('member login', plain.post('/api/auth/login', json={'email': 'plain@example.com', 'password': 'pw12345678'}).status_code == 200)
        check('signed-in non-admin: every page is 403', all(plain.get(u).status_code == 403 for u in urls))
        check('signed-in non-admin: every POST is 403', all(plain.post(u, data={'enabled': 'on'}).status_code == 403 for u in posts))
        check('non-admin did not change settings', team.setting('enabled') == 'off')
        codes = (plain.get('/api/admin/observability/ai-team').status_code,
                 anon.get('/api/admin/observability/ai-team').status_code)
        check('observability AI team list is admin-only', codes[0] == 403 and codes[1] in (302, 401, 403), codes)
        admin = app.test_client()
        check('admin login', admin.post('/api/auth/login', json={'email': 'ada@simisi.example', 'password': 'pw12345678'}).status_code == 200)
        check('admin: every page renders', all(admin.get(u).status_code == 200 for u in urls))

        # ── Blank settings: nothing runs, and the page says why ─────────────
        print('\nSettings gate')
        home = admin.get('/admin/ai-team/').get_data(as_text=True)
        check('page says why runs cannot start', "Runs can't start yet. The AI team is switched off in Settings." in home)
        check('Start buttons are disabled', 'disabled style="opacity:.5"' in home)
        team.set_setting('enabled', 'on')
        db.session.commit()
        home = admin.get('/admin/ai-team/').get_data(as_text=True)
        check('switched on but no model: says so', 'Choose a Claude model in Settings.' in home)
        called = []
        team.client_factory = lambda: called.append(1)
        db.session.add(m.Run(agent='growth', task='weekly-report', brief='', requested_by='x'))
        db.session.commit()
        check('work() runs nothing with settings blank', team.work() == 0 and not called)
        check('a start request is refused while blank',
              admin.post('/admin/ai-team/run', data={'agent': 'growth', 'task': 'weekly-report'}).status_code == 302
              and m.Run.query.filter_by(status='running').count() == 0)
        m.Run.query.filter_by(status='queued').delete()
        db.session.commit()

        # ── One full run through the engine on live data ────────────────────
        print('\nEngine run (stand-in for the Claude API)')
        for k, v in dict(model='test-model', price_in='1', price_out='5', price_search='10', cap_run='1', cap_month='20').items():
            team.set_setting(k, v)
        db.session.commit()

        def after_report(kw):
            last = kw['messages'][-1]['content'][0]['content']
            return reply(tool('save_draft', kind='report', title='Weekly growth report', content=last),
                         tool('finish', result='Report saved', needs_you='none', not_verified='visitors, spend', hand_off='none'))
        fake = FakeClaude([reply(tool('run_report', report='signup_report')), after_report])
        held = []
        _create = fake.create
        fake.create = lambda **kw: (held.append(db.session().in_transaction()), _create(**kw))[1]
        team.client_factory = lambda: fake
        run = team.enqueue('growth', 'weekly-report', '', 'Ada')
        check('cron-style work() runs one job', team.work() == 1)
        db.session.refresh(run)
        rep = m.Draft.query.filter_by(run_id=run.id).first()
        check('run finished', run.status == 'done', (run.status, run.error))
        check('the filed report carries the live signup total',
              rep is not None and 'Total in file: %d' % sql('people') in rep.content)
        check('cost recorded', float(run.cost_usd) > 0, run.cost_usd)
        check('no database transaction is held open during a Claude call (MySQL idle timeout)',
              held and not any(held), held)
        obs = admin.get('/api/admin/observability/ai-team').get_json()
        row = [r for r in obs['runs'] if r['id'] == run.id]
        check('observability lists the run with status and cost',
              row and row[0]['status'] == 'done' and row[0]['employee'] == 'Growth & Marketing Lead'
              and row[0]['cost_usd'] == '%.4f' % run.cost_usd, row)
        # A Claude API refusal shows the API's own message on the run page.
        import anthropic, httpx
        class Refusing:
            class messages:
                @staticmethod
                def create(**kw):
                    body = {'type': 'error', 'error': {'type': 'not_found_error', 'message': 'model: claude-sonnet-5.5'}}
                    raise anthropic.NotFoundError('nf', response=httpx.Response(
                        404, request=httpx.Request('POST', 'https://api.anthropic.com/v1/messages'), json=body), body=body)
        team.client_factory = lambda: Refusing()
        bad = team.enqueue('growth', 'weekly-report', '', 'Ada')
        team.work()
        db.session.refresh(bad)
        check('a refused API call fails the run with the API message',
              bad.status == 'failed' and bad.error == 'Claude API error 404 (NotFoundError): model: claude-sonnet-5.5', bad.error)
        check('the run page shows it', 'model: claude-sonnet-5.5' in admin.get('/admin/ai-team/run/%s' % bad.id).get_data(as_text=True))
        team.client_factory = lambda: fake
        page = admin.get('/admin/observability').get_data(as_text=True)
        check('observability page has the AI team tab', 'id="obAiTeamTab"' in page and 'id="panel-aiteam"' in page)
        check('Admin menu links AI team (Platform group)', 'href="/admin/ai-team/"' in page)

        # ── Approving an email: one message, even after a double click ──────
        print('\nApproved email')
        from app.services import email_service
        sent = []
        real_send = email_service._send
        email_service._send = lambda subject, to, body, html=None: sent.append((subject, tuple(to), body, html))
        try:
            def draft(kind, title, content, recipient=None, failed=False):
                r = m.Run(agent='events', task='meetings', brief='', requested_by='Ada', status='needs_review')
                db.session.add(r)
                db.session.flush()
                x = m.Draft(run_id=r.id, kind=kind, title=title, content=content, recipient=recipient,
                            check_text='FAIL x' if failed else 'PASS', check_failed=failed)
                db.session.add(x)
                db.session.commit()
                return x

            def approve(x, **extra):
                form = dict(action='approve', version=str(x.version), title=x.title, content=x.content,
                            recipient=x.recipient or '', **extra)
                return admin.post('/admin/ai-team/draft/%s' % x.id, data=form)

            body = 'Hello,\n\nThanks for joining SimiSI. Could we meet on Tuesday at 10?'
            e = draft('email', 'Welcome to SimiSI', body, 'new.member@example.org')
            approve(e)
            db.session.refresh(e)
            check('no postal address: not sent, marked failed', not sent and e.status == 'action_failed', e.status)

            PlatformSetting.set('outreach_business_address', '100 Example Street, Suite 1, San Francisco, CA 94105')
            db.session.commit()
            e = draft('email', 'Welcome to SimiSI', body, 'new.member@example.org')
            approve(e)
            approve(e)                       # double click
            db.session.refresh(e)
            check('approve sends exactly one message', len(sent) == 1, len(sent))
            check('to the one recipient, with the subject', sent and sent[0][1] == ('new.member@example.org',)
                  and sent[0][0] == 'Welcome to SimiSI')
            check('carries the postal address and an unsubscribe link',
                  sent and '100 Example Street' in sent[0][2] and '/outreach/unsubscribe/' in sent[0][2]
                  and 'Unsubscribe' in (sent[0][3] or ''))
            check('draft approved, note says sent', e.status == 'approved' and 'Sent to new.member@example.org' in (e.decision_note or ''),
                  e.decision_note)
            try:
                A.send_email('new.member@example.org', 'Welcome', body, e.id)
                again = 'sent again'
            except ata.AlreadyDone:
                again = 'refused'
            check('a repeated call with the same draft ID is refused', again == 'refused' and len(sent) == 1)
            check('send recorded in the audit log',
                  AuditLog.query.filter_by(action='outreach_send', resource_id=e.id).count() == 1)

            db.session.add(EmailSuppression(email='optout@example.org', reason='unsubscribe'))
            db.session.commit()
            o = draft('email', 'Hello', body, 'OptOut@example.org')
            approve(o)
            db.session.refresh(o)
            check('opted-out recipient: nothing sent, marked failed', len(sent) == 1 and o.status == 'action_failed'
                  and 'RecipientOptedOut' in (o.decision_note or ''), o.decision_note)

            c = draft('campaign', 'Help with your resume', body)
            approve(c)
            db.session.refresh(c)
            check('a campaign draft is approved for copying, never sent', len(sent) == 1 and c.status == 'approved')

            f = draft('email', 'Checked', body, 'other@example.org', failed=True)
            approve(f)
            db.session.refresh(f)
            check('a failed check blocks approval', f.status == 'pending' and len(sent) == 1)
            approve(f, override='Checked the figures by hand')
            db.session.refresh(f)
            check('a reason lets it through', f.status == 'approved' and len(sent) == 2
                  and 'Approved despite a failed check' in (f.decision_note or ''))
        finally:
            email_service._send = real_send

        # ── Approving an article: one Journal draft ─────────────────────────
        print('\nApproved article')
        md = '## Why rates matter\n\nA rate card sets the floor for every proposal. ' * 3 + '\n\nSource: [BLS](https://www.bls.gov/)'
        a = draft('article', 'Setting a consulting rate', md)
        before = BlogPost.query.count()
        approve(a)
        approve(a)                           # double click
        db.session.refresh(a)
        posts_now = BlogPost.query.all()
        check('approve creates exactly one post', len(posts_now) == before + 1, len(posts_now) - before)
        p = posts_now[-1] if posts_now else None
        check('as a draft, not live', p is not None and p.status == BlogPost.STATUS_DRAFT and p.published_at is None)
        check('credited to the approving admin', p is not None and p.author_user_id == 'ADMIN0001')
        check('rendered with the Journal renderer', p is not None and '<h3>Why rates matter</h3>' in (p.body_html or '') and p.excerpt)
        check('note says it is a draft', 'draft' in (a.decision_note or '') and 'not live' in (a.decision_note or ''), a.decision_note)
        try:
            A.publish_article('Setting a consulting rate', md, 'Ada', a.id)
            again = 'posted again'
        except ata.AlreadyDone:
            again = 'refused'
        check('a repeated call with the same draft ID is refused', again == 'refused' and BlogPost.query.count() == before + 1)

        # ── Stop from the list ──────────────────────────────────────────────
        print('\nStop from the list')
        m.Run.query.filter(m.Run.status.in_(('queued', 'running'))).update({'status': 'done'}, synchronize_session=False)
        q1, q2, q3 = (m.Run(agent='growth', task='weekly-report', brief='', requested_by='schedule') for _ in range(3))
        busy = m.Run(agent='growth', task='weekly-report', brief='', requested_by='x', status='running')
        db.session.add_all([q1, q2, q3, busy])
        db.session.commit()
        home = admin.get('/admin/ai-team/').get_data(as_text=True)
        check('each waiting/running row has a Stop button', home.count('name="next" value="home"') == 4, home.count('name="next" value="home"'))
        check('Stop all waiting is offered', 'Stop all waiting' in home)
        r = admin.post('/admin/ai-team/run/%s/stop' % q1.id, data={'next': 'home'})
        db.session.refresh(q1)
        check('row Stop returns to the list', r.status_code == 302 and r.headers['Location'].rstrip('/').endswith('/admin/ai-team'), r.headers.get('Location'))
        check('a waiting run is stopped at once', q1.status == 'stopped' and q1.error == 'Stopped before it started')
        admin.post('/admin/ai-team/run/%s/stop' % busy.id, data={'next': 'home'})
        db.session.refresh(busy)
        check('a running run is asked to stop, not cut off', busy.status == 'running' and busy.stop_requested)
        home = admin.get('/admin/ai-team/').get_data(as_text=True)
        check('the running row then shows Stopping', 'Stopping' in home)
        r = admin.post('/admin/ai-team/stop-waiting')
        db.session.refresh(q2); db.session.refresh(q3); db.session.refresh(busy)
        check('Stop all waiting stops every waiting run', q2.status == q3.status == 'stopped')
        check('Stop all waiting leaves the running job alone', busy.status == 'running')
        check('it says how many', 'Stopped 2 waiting runs.' in admin.get('/admin/ai-team/').get_data(as_text=True))
        check('stop without next still opens the run page',
              admin.post('/admin/ai-team/run/%s/stop' % q2.id).headers['Location'].endswith('/run/%s' % q2.id))

    print('\n{} passed, {} failed'.format(len(PASS), len(FAIL)))
    if FAIL:
        print('failed: ' + ', '.join(FAIL))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
