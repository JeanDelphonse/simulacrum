"""Self-Directed Venture Agent (SIM-PRD-SDVA-001).

Schema and migration, settings, the budgeted model calls (estimate first, no
call past the cap), the full run through the admin API with a faked Claude
(discover with the 37% rule, draft, the Founder Track evaluation, assumptions
and forces, team, kill rules), the approval gate, the concept-test landing
page as the only automatic evidence, locked kill rules and their logged
override, the append-only ledger, tiers, kill / pivot / persevere, publish
and the /startups labels, the buyer agreement and Stripe fulfilment (one
buyer), personal-data purge, no rediscovery of archived ideas, and that a
human founder's page is unchanged. In-memory SQLite; network blocked.

    python test_sdva.py
"""
import io
import os
import re
import sys
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []

NEW_PY = ['app/models/sdva.py', 'app/services/sdva_service.py', 'app/services/sdva_config.py',
          'app/blueprints/sdva/__init__.py', 'app/blueprints/sdva/routes.py', 'app/services/venture_logo.py',
          'app/services/role_match.py']
SDVA_TABLES = ('sdva_run', 'sdva_step_log', 'sdva_assumption', 'sdva_kill_rule', 'sdva_evidence', 'sdva_approval',
               'sdva_listing', 'sdva_transfer', 'sdva_test_event')


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def sql_columns(path):
    out = {}
    txt = io.open(path, encoding='utf-8').read()
    for m in re.finditer(r'CREATE TABLE (\w+) \((.*?)\n\) ENGINE', txt, re.S):
        cols = {}
        for line in m.group(2).splitlines():
            line = line.strip()
            mm = re.match(r'(\w+)\s+([A-Z]+)', line)
            if not mm or mm.group(1) in ('UNIQUE', 'KEY', 'CONSTRAINT', 'PRIMARY', 'COMMENT'):
                continue
            cols[mm.group(1)] = 'NOT NULL' in line or 'PRIMARY KEY' in line
        out[m.group(1)] = cols
    return out


IDEAS_A = [
    {'title': 'Shift Swap Desk', 'one_liner': 'Shift swaps for clinic front desks', 'problem': 'Clinic managers '
     'spend hours each week covering front desk shifts by phone.', 'customer': 'Managers of small clinics',
     'score': 50},
    {'title': 'Invoice Nudge', 'one_liner': 'Polite overdue invoice reminders', 'problem': 'Small agencies chase '
     'late invoices by hand.', 'customer': 'Agency owners', 'score': 70},
    {'title': 'Vendor Pulse', 'one_liner': 'Vendor risk alerts for buyers', 'problem': 'Procurement teams learn '
     'about vendor problems too late.', 'customer': 'Procurement leads', 'score': 60},
    {'title': 'Onboard Kit', 'one_liner': 'First-week onboarding packs for new hires at small firms',
     'problem': 'New hires at small firms wait days for laptops, accounts and a plan.',
     'customer': 'Operations managers at firms of 20 to 200 people', 'score': 80},
    {'title': 'Quote Tidy', 'one_liner': 'Clean quotes for trades', 'problem': 'Trades lose jobs to slow quotes.',
     'customer': 'Plumbers and electricians', 'score': 65},
]


class FakeClaude(object):
    """Answers each forced tool. Records every call."""

    def __init__(self):
        self.calls, self.lock = [], threading.Lock()
        self.prompts = []
        self.messages = self
        self.ideas = IDEAS_A
        self.test = {'min_sample': 5, 'kill_below_pct': 10, 'persevere_at_pct': 30}
        self.db, self.open_tx = None, []

    def create(self, **kw):
        tool = (kw.get('tools') or [{}])[0].get('name')
        with self.lock:
            self.calls.append(tool)
            self.prompts.append((tool, str(kw.get('messages'))))
        if tool != 'evaluate_dimension' and self.db is not None:
            self.open_tx.append((tool, self.db.session().in_transaction()))
        usage = SimpleNamespace(input_tokens=1200, output_tokens=300, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        out = {}
        if tool == 'evaluate_dimension':
            first = kw['messages'][0]['content']
            dim = re.search(r'dimension "([a-z_]+)"', first[1]['text']).group(1)
            out = {'covered': True, 'score': 55, 'findings': []}
            if dim in ('customer', 'team'):
                out['findings'] = [{'ftype': 'gap', 'severity': 'high', 'title': 'Unproven %s' % dim,
                                    'detail': 'Stated, not shown.',
                                    'citation_text': 'Every figure and claim below is an assumption',
                                    'confidence': 0.8}]
        elif tool == 'propose_ideas':
            out = {'ideas': self.ideas}
        elif tool == 'draft_documents':
            out = {k: 'Onboard Kit %s. Assumption: managers will pay 40 per hire. ' % k + 'word ' * 50
                      + '\n\n### Team needs\n- **Founder**: owns discovery\n- <script>x()</script>\n'
                   for k in ('startup_plan', 'exec_summary', 'ops_plan', 'pitch_transcript')}
        elif tool == 'set_financial_assumptions':
            out = {'pricing': 'Per new hire, billed monthly',
                   'arpa_month_usd': {'value': 160, 'basis': '4 hires a month at 40 dollars'},
                   'customers_month1': {'value': 2, 'basis': 'Founder-led sales'},
                   'new_customer_growth_pct': {'value': 10, 'basis': 'Referrals'},
                   'churn_pct_month': {'value': 4, 'basis': 'Small-firm software'},
                   'gross_margin_pct': {'value': 85, 'basis': 'Templates, little delivery cost'},
                   'cac_usd': {'value': 300, 'basis': 'Outbound email'},
                   'fixed_costs': [{'item': 'Founder | salary', 'usd_month': 5000, 'start_month': 1, 'basis': 'Lean'}],
                   'risks': ['Churn above 8% breaks the unit economics.']}
            self.last_fin = out
        elif tool == 'rank_assumptions':
            out = {'assumptions': [
                {'category': 'desirability', 'statement': 'Operations managers want ready-made onboarding packs',
                 'importance': 5, 'uncertainty': 5, 'is_wtp': False, 'methods': ['landing_page', 'interviews']},
                {'category': 'viability', 'statement': 'Firms will pay 40 dollars per new hire',
                 'importance': 5, 'uncertainty': 4, 'is_wtp': True, 'methods': ['interviews', 'outreach']},
                {'category': 'feasibility', 'statement': 'Packs can be assembled in under a day',
                 'importance': 3, 'uncertainty': 2, 'is_wtp': False, 'methods': ['interviews']}],
                'forces': {k: {'assessment': '%s assessment, a hypothesis.' % k, 'risk': 'medium'}
                           for k in ('customers', 'competitors', 'suppliers', 'government', 'global_environment')},
                'pivot_change': 'Focus on remote hires only.'}
        elif tool == 'human_roles':
            out = {'roles': [{'title': 'Founder-seller', 'layer': 3, 'why': 'Agents cannot close the first deals.'}]}
        elif tool == 'design_test':
            out = dict(self.test, metric='Visitors who leave an email',
                       content={'headline': 'Onboarding packs, ready on day one', 'subheadline': 'Not built yet.',
                                'bullets': ['Laptop checklist', 'Accounts list'], 'cta': 'Tell me',
                                'channel': 'LinkedIn', 'text': 'Would you use this?', 'audience': 'Ops managers',
                                'questions': ['How do you onboard today?'], 'success_signal': 'Asks for a trial',
                                'subject': 'Quick question', 'body': 'Would this help?'})
        elif tool == 'explain_verdict':
            out = {'explanation': 'The locked rule and the sample decide this.'}
        block = SimpleNamespace(type='tool_use', id='tu', name=tool, input=out)
        return SimpleNamespace(content=[block], usage=usage, model=kw.get('model'))


def main():
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))

    print('\n1. New files are Python 3.9 safe')
    missing = [f for f in NEW_PY if 'from __future__ import annotations' not in
               io.open(os.path.join(ROOT, f), encoding='utf-8').read()]
    check('every new .py file has "from __future__ import annotations"', not missing, missing)

    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    import tempfile
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False, SERVER_NAME='simisi.test',
                      STRIPE_SECRET_KEY='sk_test_x', UPLOAD_FOLDER=tempfile.mkdtemp(prefix='sdva_test_'))
    with app.app_context():
        db.create_all()
        run_all(app, db)
    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    for label in FAIL:
        print('FAILED: ' + label)
    return 1 if FAIL else 0


def run_all(app, db):
    from flask import g
    from app.models.user import User
    from utils.id_gen import generate_id
    from app.services import founder_evaluation_service as fes
    from app.services import founder_feature as ff
    from app.services import sdva_service as ss
    now = datetime.utcnow()

    def user(email, admin=False):
        u = User(id=generate_id(), email=email, full_name=email.split('@')[0].title(), password_hash='x',
                 is_admin=admin, email_verified=True, onboarding_completed_at=now)
        db.session.add(u)
        db.session.commit()
        return u

    admin = user('sdva-admin@x.com', admin=True)
    buyer = user('buyer@x.com')
    buyer2 = user('buyer2@x.com')
    founder = user('human-founder@x.com')
    client = app.test_client()
    for verb in ('get', 'post'):
        orig = getattr(client, verb)
        setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

    def login(uid):
        with client.session_transaction() as s:
            if uid:
                s['_user_id'], s['_fresh'] = uid, True
            else:
                s.pop('_user_id', None)

    fake = FakeClaude()
    fake.db = db
    ss.AI_CLIENT = fake
    fes.AI_CLIENT = fake
    ss.RUN_INLINE = True
    ss._rng.seed(7)
    ss.visitor_hash = lambda req: req.headers.get('X-Test-Visitor') or 'anon'
    ff.set_mode(ff.TRACK, 'on', admin.id)
    ctx = SimpleNamespace(app=app, db=db, admin=admin, buyer=buyer, buyer2=buyer2, founder=founder, client=client,
                          login=login, fake=fake, ss=ss)

    schema(ctx)
    settings(ctx)
    budget_math(ctx)
    full_run(ctx)
    gate_and_landing(ctx)
    publish_and_labels(ctx)
    sale(ctx)
    pivot_kill_and_rediscovery(ctx)
    markets(ctx)
    reopen_incomplete(ctx)
    budget_exhaustion(ctx)
    controls_and_purge(ctx)
    human_unchanged(ctx)
    compliance(ctx)


def schema(ctx):
    db = ctx.db
    print('\n2. Migration 091 matches the models')
    path = os.path.join(ROOT, 'sql', '091_sdva.sql')
    sql = sql_columns(path)
    for m in re.finditer(r'ADD COLUMN (\w+)\s+[A-Z]+[^,;]*', io.open(os.path.join(ROOT, 'sql', '092_sdva_location.sql'),
                                                              encoding='utf-8').read()):
        sql['sdva_run'][m.group(1)] = 'NOT NULL' in m.group(0)
    for t in SDVA_TABLES:
        table = db.metadata.tables[t]
        model = {c.name: not c.nullable for c in table.columns}
        check('%s: SQL and model have the same columns and nullability' % t, sql.get(t) == model,
              (set(model) ^ set(sql.get(t) or {}), [c for c in model if sql.get(t, {}).get(c) != model[c]]))
    txt = io.open(path, encoding='utf-8').read()
    check('091 adds startup_page.origin NOT NULL DEFAULT human',
          "ADD COLUMN origin VARCHAR(8) NOT NULL DEFAULT 'human'" in txt)
    check('no run_id / step_id / session_id column names (delete-user mapping)',
          not any(c.name in ('run_id', 'step_id', 'session_id') for t in SDVA_TABLES
                  for c in db.metadata.tables[t].columns))
    gen = io.open(os.path.join(ROOT, 'sql', 'tools', 'gen_delete_user.py'), encoding='utf-8').read()
    check('every SDVA table is classified for delete-user', all("'%s'" % t in gen for t in SDVA_TABLES))


def settings(ctx):
    from app.services import sdva_config as sc
    print('\n3. Settings (Admin -> SDVA -> Settings), nothing hardcoded')
    check('defaults: $10 budget, 80% warning, 1 concurrent run, 70% explore, Early signal to publish',
          (sc.get('sdva_budget_usd'), sc.get('sdva_warn_pct'), sc.get('sdva_max_concurrent'),
           sc.get('sdva_explore_pct'), sc.get('sdva_min_publish_tier')) == (10.0, 80, 1, 70, 'early_signal'))
    check('refund default: none after transfer', sc.get('sdva_refund_policy') == 'none_after_transfer')
    for key, bad in (('sdva_budget_usd', 'lots'), ('sdva_warn_pct', 150), ('sdva_model_scan', 'gpt'),
                     ('sdva_methods', 'carrier_pigeon'), ('sdva_incorporated_on', '12/11/2026')):
        try:
            sc.set(key, bad, ctx.admin.id)
            check('%s rejects %r' % (key, bad), False)
        except sc.SdvaConfigError:
            check('%s rejects %r' % (key, bad), True)
    ctx.client.post  # noqa
    ctx.login(ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/settings', json={'changes': {
        'sdva_min_sample': '5', 'sdva_early_signal_sample': '5', 'sdva_validated_sample': '20',
        'sdva_explore_pct': '100'}})
    check('admin saves settings through the API', r.status_code == 200 and sc.get('sdva_min_sample') == 5, r.data[:200])
    from app.models.audit_log import AuditLog
    check('a settings change is audited', AuditLog.query.filter_by(action='sdva_setting').count() >= 4)
    ctx.login(ctx.buyer.id)
    r = ctx.client.post('/admin/sdva/api/settings', json={'changes': {'sdva_budget_usd': 1}})
    check('a non-admin cannot change settings', r.status_code == 403)
    r = ctx.client.get('/admin/sdva')
    check('a non-admin cannot open /admin/sdva', r.status_code == 403)
    ctx.login(ctx.admin.id)
    r = ctx.client.get('/admin/sdva?tab=settings')
    check('the settings tab renders every setting', r.status_code == 200 and all(
        ('name="%s"' % k) in r.get_data(as_text=True) for k in sc._SPEC))


def budget_math(ctx):
    ss = ctx.ss
    print('\n4. Budget: estimate before the call, actual cost after')
    usd, tin = ss.estimate_usd('sonnet', 3500, 1000)
    check('estimate = chars/3.5 tokens at the input price + max_tokens at the output price',
          tin == 1000 and abs(usd - (1000 * 3 + 1000 * 15) / 1e6) < 1e-9, (usd, tin))
    usd, a, b = ss.actual_usd('haiku', SimpleNamespace(input_tokens=1000, output_tokens=100,
                                                        cache_read_input_tokens=0, cache_creation_input_tokens=0))
    check('actual cost from usage', abs(usd - (1000 * 1 + 100 * 5) / 1e6) < 1e-9 and (a, b) == (1000, 100))
    check('37% rule: looks at 2 of 5, then takes the first that beats the bar',
          ss.optimal_stop([50, 70, 60, 80, 65]) == {'index': 3, 'looked': 2, 'bar': 70})
    check('37% rule: none beats the bar -> the last one', ss.optimal_stop([90, 10, 20])['index'] == 2)
    name_desc = ss._discover_tool(5)['input_schema']['properties']['ideas']['items']['properties']['title']['description']
    check('discovery asks for a brandable business name, not a job title or function description',
          'brandable business name' in name_desc and 'job title' in name_desc and 'Tax Deduction Finder' in name_desc)
    check('similarity: same idea scores high, different idea low',
          ss.similarity('Onboard Kit first-week onboarding packs new hires',
                        'Onboard Kit onboarding packs for new hires first week') > 0.5 and
          ss.similarity('Onboard Kit onboarding packs', 'Quote Tidy plumbers quotes') < 0.2)


def full_run(ctx):
    db, ss, fake = ctx.db, ctx.ss, ctx.fake
    from app.models.founder import AgentBlueprint, FounderRunMeta, FounderVenture, VentureArtifact
    from app.models.sdva import SdvaApproval, SdvaAssumption, SdvaKillRule, SdvaRun, SdvaStepLog
    print('\n5. Run SDVA: discover -> draft -> evaluate -> assumptions -> team -> kill rules -> gate')
    ctx.login(ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/runs', json={'area': 'Human resources and hiring'})
    check('Run SDVA starts a run', r.status_code == 200, r.data[:300])
    run = db.session.get(SdvaRun, r.get_json()['run_id'])
    ctx.run = run
    check('the run stops at the first approval gate', run.status == 'awaiting_approval' and run.step == 'test',
          (run.status, run.step, run.error))
    check('area chosen by the admin is used', run.area == 'Human resources and hiring' and run.area_mode == 'chosen')
    check('37% rule picked the 4th idea (beats the first two)', run.idea_title == 'Onboard Kit', run.idea_title)
    v = db.session.get(FounderVenture, run.venture_id)
    check('the venture is ownerless with status sdva (kept out of founder jobs)',
          v.owner_user_id is None and v.status == 'sdva' and v.track == 'sdva')
    arts = VentureArtifact.query.filter_by(venture_id=v.id, is_current=True).all()
    check('five artifacts drafted, the financial model included', sorted(a.kind for a in arts) ==
          ['exec_summary', 'financial_model', 'ops_plan', 'pitch_transcript', 'startup_plan'])
    fm = next(a.text_content for a in arts if a.kind == 'financial_model')
    check('the financial model has assumptions with their basis, annual summary, unit economics, months and scenarios',
          all(h in fm for h in ('### Assumptions', '| $160 | 4 hires a month at 40 dollars |', '### Annual summary',
                                '### Unit economics', '### First 12 months', '### Scenarios', '| Low |', '| High |',
                                'Churn above 8%', 'Founder / salary')))
    rows = ss.fin_project(ss.fin_inputs(fake.last_fin))
    y1 = sum(r['revenue'] for r in rows[:12])
    check('the model figures are computed, not written by the model (Year 1 revenue and cash match the maths)',
          ss._usd(y1) in fm and ss._usd(rows[11]['cash']) in fm and rows[0]['customers'] == 2
          and abs(rows[1]['customers'] - (2 * 0.96 + 2.2)) < 1e-9, (ss._usd(y1), ss._usd(rows[11]['cash'])))
    clipped = ss._clip('word ' * 200, 50)
    check('long assumption bases are cut at a word boundary and marked', clipped.endswith('\u2026')
          and len(clipped) <= 50 and clipped[:-1].strip().endswith('word'))
    check('bad model inputs are clamped, never crash',
          ss.fin_inputs({'arpa_month_usd': 'abc', 'churn_pct_month': {'value': float('nan')}, 'fixed_costs': 'x',
                         'new_customer_growth_pct': {'value': 900}})['drivers']['new_customer_growth_pct']['value'] == 50.0)
    check('every artifact says it is a hypothesis, not evidence',
          all(a.text_content.startswith('Hypothesis document drafted by SimiSI') for a in arts))
    check('the Founder Track evaluation ran (13 dimensions per artifact)',
          fake.calls.count('evaluate_dimension') == 5 * 13, fake.calls.count('evaluate_dimension'))
    check('assumptions ranked by risk (importance x uncertainty)',
          [a.risk_rank for a in SdvaAssumption.query.filter_by(sdva_run_id=run.id)
           .order_by(SdvaAssumption.risk_rank)] == [1, 2, 3] and
          SdvaAssumption.query.filter_by(sdva_run_id=run.id, risk_rank=1).first().statement.startswith('Operations'))
    check('five outside forces assessed', sorted(run.forces) ==
          ['competitors', 'customers', 'global_environment', 'government', 'suppliers'])
    check('team accepted (no recommended blueprints left) and human roles named',
          AgentBlueprint.query.filter_by(venture_id=v.id, status='accepted').count() > 0 and
          AgentBlueprint.query.filter_by(venture_id=v.id, status='recommended').count() == 0 and
          run.human_roles and run.human_roles[0]['title'] == 'Founder-seller')
    rule = SdvaKillRule.query.filter_by(sdva_run_id=run.id).first()
    check('shortest job first: the riskiest assumption gets the cheapest method (landing page)',
          rule.method == 'landing_page' and rule.assumption_id ==
          SdvaAssumption.query.filter_by(sdva_run_id=run.id, risk_rank=1).first().id)
    check('thresholds written before the test; not locked yet', rule.status == 'draft' and rule.locked_at is None
          and (rule.min_sample, rule.kill_below_pct, rule.persevere_at_pct) == (5, 10.0, 30.0))
    ap = SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending').first()
    check('the approval shows the exact content', ap.kind == 'landing_page' and
          ap.payload['content']['headline'] == 'Onboarding packs, ready on day one')
    calls = SdvaStepLog.query.filter_by(sdva_run_id=run.id, kind='model_call').all()
    check('every model call logged with model, tokens and USD',
          len(calls) >= 6 and all(c.model and c.cost_usd is not None and c.tokens_in is not None for c in calls))
    check('spending matches the logged calls', abs(float(run.spent_usd) - sum(float(c.cost_usd) for c in calls))
          < 1e-6, (float(run.spent_usd), sum(float(c.cost_usd) for c in calls)))
    check('no database transaction is open during a model call (MySQL drops idle connections)',
          fake.open_tx and not any(t for _n, t in fake.open_tx), [n for n, t in fake.open_tx if t])
    check('model routing per role: scan on Haiku, drafting on Sonnet',
          any('haiku' in (c.model or '') and 'Discovery' in c.summary for c in calls) and
          any('sonnet' in (c.model or '') and 'Draft' in c.summary for c in calls))
    check('SDVA calls recorded for observability (FounderRunMeta sdva_*)',
          FounderRunMeta.query.filter(FounderRunMeta.agent_key.like('sdva_%')).count() > 0)
    seqs = [e.seq for e in SdvaStepLog.query.filter_by(sdva_run_id=run.id).order_by(SdvaStepLog.seq)]
    check('the step log is ordered and complete (replayable)', seqs == list(range(1, len(seqs) + 1)))
    r = ctx.client.get('/admin/sdva/run/%s' % run.id)
    body = r.get_data(as_text=True)
    check('the live view renders with the snapshot', r.status_code == 200 and 'srSnap' in body and 'Onboard Kit' in body)
    snap = ctx.client.get('/admin/sdva/api/run/%s' % run.id).get_json()
    check('snapshot has budget, timeline, artifacts, evidence and approvals',
          snap['run']['budget']['cap'] == 10.0 and len(snap['run']['timeline']) == 9 and len(snap['artifacts']) == 5
          and snap['approvals'] and snap['evidence'] == [])
    act = snap['run']['activity']
    check('activity: a run waiting on approval shows no live worker, with time since last log entry',
          act['working'] is False and isinstance(act['idle_s'], int) and act['stale_minutes'] == ss.HEARTBEAT_STALE_MINUTES)
    keep = (run.status, run.worker_token, run.heartbeat_at)
    run.status, run.worker_token, run.heartbeat_at = 'running', 'tok', ss._now()
    fresh = ss.activity(run)['working']
    run.heartbeat_at = ss._now() - timedelta(seconds=ss.WORKING_FRESH_SECONDS + 5)
    stale = ss.activity(run)['working']
    run.worker_token = None; run.heartbeat_at = ss._now()
    released = ss.activity(run)['working']
    run.status, run.worker_token, run.heartbeat_at = keep
    check('activity: working only with a claimed worker and a fresh heartbeat',
          fresh is True and stale is False and released is False, (fresh, stale, released))
    # The first event comes on the first poll; the long window only matters if the machine stalls.
    gen = ss.stream(run.id, after_seq=0, max_seconds=60, poll_seconds=0, sleep=lambda s: None)
    first = next(gen)
    gen.close()
    check('SSE replays the log from the start', first.startswith('event: log') and '"seq": 1' in first)
    r = ctx.client.post('/admin/sdva/api/runs', json={})
    check('a run waiting at a gate does not count toward the concurrency limit',
          r.status_code == 200, r.data[:200])
    other = db.session.get(SdvaRun, r.get_json()['run_id'])
    ss.cancel(other, ctx.admin, 'test cleanup')


def gate_and_landing(ctx):
    db, ss = ctx.db, ctx.ss
    from app.models.sdva import SdvaApproval, SdvaEvidence, SdvaKillRule, SdvaStepLog, SdvaTestEvent
    print('\n6. Gate -> locked kill rule -> landing page -> evidence -> verdict')
    run = ctx.run
    ap = SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending').first()
    r = ctx.client.post('/admin/sdva/api/approval/%s' % ap.id, json={'action': 'approve'})
    check('approve the landing page', r.status_code == 200 and '/try/' in (r.get_json().get('landing_url') or ''),
          r.data[:200])
    rule = SdvaKillRule.query.filter_by(sdva_run_id=run.id).first()
    db.session.refresh(run)
    check('the kill rule locks when the test starts', rule.status == 'locked' and rule.locked_at is not None
          and run.status == 'testing')
    r = ctx.client.post('/admin/sdva/api/kill_rule/%s/override' % rule.id, json={'kill_below_pct': 1})
    check('changing a locked rule without a reason is refused', r.status_code == 400)
    r = ctx.client.post('/admin/sdva/api/kill_rule/%s/override' % rule.id,
                        json={'kill_below_pct': 12, 'reason': 'Benchmark from last quarter'})
    db.session.refresh(rule)
    check('a locked rule changes only by a logged override with a reason',
          r.status_code == 200 and rule.kill_below_pct == 12.0 and
          SdvaStepLog.query.filter_by(sdva_run_id=run.id, kind='override').count() == 1)
    ctx.login(None)
    url = '/try/%s' % rule.public_token
    r = ctx.client.get(url, headers={'X-Test-Visitor': 'v1'})
    body = r.get_data(as_text=True)
    check('the landing page discloses it is a SimiSI concept test, with the privacy note',
          r.status_code == 200 and 'concept test run by SimiSI' in body and 'deleted within' in body
          and 'noindex' in r.headers.get('X-Robots-Tag', ''))
    ctx.client.get(url, headers={'X-Test-Visitor': 'v1'})
    check('a repeat visit is not counted twice', ss.landing_counts(rule)['visitors'] == 1)
    ctx.client.post(url, data={'email': 'not-an-email'}, headers={'X-Test-Visitor': 'v2'})
    for vid, em in (('v2', 'a@example.com'), ('v3', 'b@example.com'), ('v4', 'c@example.com')):
        ctx.client.post(url, data={'email': em}, headers={'X-Test-Visitor': vid})
    ctx.client.post(url, data={'email': 'spam@example.com', 'website': 'http://x'}, headers={'X-Test-Visitor': 'bot'})
    check('sign-ups recorded; honeypot ignored', ss.landing_counts(rule)['signups'] == 3 and
          SdvaTestEvent.query.filter_by(email='spam@example.com').count() == 0)
    check('no evidence before the sample is reached', SdvaEvidence.query.filter_by(sdva_run_id=run.id).count() == 0)
    ctx.client.get(url, headers={'X-Test-Visitor': 'v5'})
    db.session.expire_all()
    ev = SdvaEvidence.query.filter_by(sdva_run_id=run.id).all()
    check('reaching the sample closes the test and records evidence gathered by SDVA',
          len(ev) == 1 and ev[0].gathered_by == 'sdva' and (ev[0].sample_size, ev[0].successes) == (5, 3)
          and '/try/' in ev[0].source, [(e.sample_size, e.successes) for e in ev])
    run = ss.get_run(run.id)
    check('passed (60% >= 30%) -> Early signal -> persevere -> publish gate',
          run.verdict == 'persevere' and run.evidence_tier == 'early_signal' and run.status == 'awaiting_approval'
          and run.step == 'publish', (run.verdict, run.evidence_tier, run.status, run.step))
    r = ctx.client.get(url, headers={'X-Test-Visitor': 'v9'})
    check('a closed test page says it has ended', 'has ended' in r.get_data(as_text=True))
    from app.models.sdva import SdvaAssumption
    a = db.session.get(SdvaAssumption, rule.assumption_id)
    check('Bayesian confidence updated from evidence only (Beta(1+3, 1+2))', abs(a.confidence - 4 / 7.0) < 1e-9
          and a.status == 'passed')
    print('\n7. The ledger is append-only')
    ctx.login(ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/run/%s/evidence' % run.id, json={
        'kill_rule_id': rule.id, 'sample_size': 5, 'successes': 4, 'result': 'Recount: 4 of 5',
        'source': 'Server log review', 'supersedes_id': ev[0].id, 'close': '0'})
    db.session.expire_all()
    # Find each row by its role, not by position: two rows can share a created_at.
    rows = SdvaEvidence.query.filter_by(sdva_run_id=run.id).all()
    rows.sort(key=lambda e: e.supersedes_id is not None)
    check('a correction is a new row that supersedes the old one; the old row is unchanged',
          r.status_code == 200 and len(rows) == 2 and rows[1].supersedes_id == rows[0].id and rows[0].successes == 3
          and rows[1].gathered_by == 'admin', r.data[:200])
    check('current evidence excludes the superseded row', [e.id for e in ss.current_evidence(run)] == [rows[1].id])
    check('the service has no update or delete path for evidence',
          not re.search(r'SdvaEvidence\.query[^\n]*\.(update|delete)\(',
                        io.open(os.path.join(ROOT, 'app/services/sdva_service.py'), encoding='utf-8').read()))
    r = ctx.client.post('/admin/sdva/api/run/%s/evidence' % run.id, json={
        'kill_rule_id': rule.id, 'sample_size': 3, 'successes': 5, 'result': 'x', 'source': 'y'})
    check('successes above the sample are refused', r.status_code == 400)


def publish_and_labels(ctx):
    db, ss = ctx.db, ctx.ss
    from app.models.founder import StartupPage
    from app.models.sdva import SdvaApproval, SdvaListing
    print('\n8. Publish (admin approval) and the /startups labels')
    run = ss.get_run(ctx.run.id)
    ap = SdvaApproval.query.filter_by(sdva_run_id=run.id, kind='publish', status='pending').first()
    check('the publish gate carries the Settings sale price and stake', ap.payload['price_cents'] == 49900
          and ap.payload['stake_pct'] == 10.0)
    # Dec 2026: price and stake are not per listing; every unsold venture follows Settings -> Sale.
    from app.services import sdva_config as _sc
    _sc.set('sdva_default_price_cents', 150000, ctx.admin.id)
    _sc.set('sdva_default_stake_pct', 12.5, ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/approval/%s' % ap.id, json={
        'action': 'approve', 'visibility': 'listed', 'price_dollars': '9', 'stake_pct': '50'})
    check('publish approved', r.status_code == 200, r.data[:300])
    run = ss.get_run(run.id)
    page = StartupPage.query.filter_by(venture_id=run.venture_id).first()
    listing = SdvaListing.query.filter_by(sdva_run_id=run.id).first()
    ctx.page, ctx.listing = page, listing
    check('page live, origin sdva, in the directory; run published',
          page.status == 'published' and page.origin == 'sdva' and page.show_in_directory and
          run.status == 'published' and listing.price_cents == 150000 and listing.stake_pct == 12.5)
    check('every story field is marked as stated, not evidenced',
          {'problem', 'customer', 'solution'} <= set(page.founder_stated or []))
    from PIL import Image
    path = ss.logo_file(page)
    img = Image.open(path) if path else None
    check('a logo is generated at the publish step: a 512px PNG under startup_logos',
          img is not None and img.size == (512, 512) and page.logo_path == 'startup_logos/%s.png' % page.id)
    first = open(path, 'rb').read()
    check('the same name always gets the same design', ctx.ss and __import__('app.services.venture_logo',
          fromlist=['render']).render(page.name) == first)
    r = ctx.client.get('/admin/sdva/run/%s/logo' % run.id)
    check('admins see the logo on the run page', r.status_code == 200 and r.mimetype == 'image/png')
    r = ctx.client.post('/admin/sdva/api/run/%s/logo' % run.id, json={})
    check('"New logo" draws another design and keeps the same file',
          r.status_code == 200 and r.get_json()['snapshot']['page']['logo'] and open(path, 'rb').read() != first
          and db.session.get(StartupPage, page.id).logo_path == page.logo_path, r.data[:200])
    from app.services import venture_logo
    now = open(path, 'rb').read()
    by_design = {}
    for v in range(1, 10001):        # one variant per distinct design, then find the one on disk
        by_design.setdefault(tuple(sorted(venture_logo.design(page.name, v).items())), v)
    same = next(v for v in by_design.values() if venture_logo.render(page.name, v) == now)
    picks, real = iter([same - 1, same - 1]), ss.secrets.randbelow

    def colliding_then_random(n):    # the first two picks redraw the current logo
        v = next(picks, None)
        return real(n) if v is None else v
    ss.secrets.randbelow = colliding_then_random
    try:
        r = ctx.client.post('/admin/sdva/api/run/%s/logo' % run.id, json={})
    finally:
        ss.secrets.randbelow = real
    check('"New logo" picks again when the random design matches the current one',
          r.status_code == 200 and open(path, 'rb').read() != now, r.data[:200])
    check('an existing logo is kept (no silent overwrite)', ss.ensure_logo(page) is False)
    from app.models.founder import VentureArtifact
    VentureArtifact.query.filter_by(venture_id=page.venture_id, kind='financial_model').update({'is_current': False})
    db.session.commit()
    r = ctx.client.post('/admin/sdva/api/run/%s/financial_model' % run.id, json={})
    kinds = [a['kind'] for a in (r.get_json() or {}).get('snapshot', {}).get('artifacts', [])]
    check('admins can add a financial model to a venture drafted before it existed',
          r.status_code == 200 and 'financial_model' in kinds, r.data[:200])
    keep_logo = open(path, 'rb').read()
    page.logo_path = None
    db.session.commit()
    check('cron backfill gives a logo to a published SDVA venture that has none (the ventures already live)',
          ss.backfill_logos() == 1 and db.session.get(StartupPage, page.id).logo_path and ss.backfill_logos() == 0)
    open(path, 'wb').write(keep_logo)
    ctx.login(None)
    body = ctx.client.get('/startups').get_data(as_text=True)
    check('/startups leaves out SDVA ventures SimiSI owns (they are listed on /ventures, Dec 2026)',
          'Onboard Kit' not in body and 'Onboard Kit' not in ctx.client.get('/startups?origin=sdva').get_data(as_text=True)
          and ctx.client.get('/startup/%s/logo' % page.slug).status_code == 200)
    body = ctx.client.get('/ventures').get_data(as_text=True)
    check('/ventures lists it with the Settings price and the buyer\'s share, and no evidence tier',
          'Onboard Kit' in body and '$1,500' in body and '87.5%' in body and 'Early signal' not in body)
    from app.blueprints.pages.routes import _get_recent_startups
    home, fpage = ctx.client.get('/'), ctx.client.get('/founder')
    check('"Startups on SimiSI" on the home page and /founder leaves out SDVA ventures SimiSI owns',
          all(s_['slug'] != page.slug for s_ in _get_recent_startups())
          and home.status_code == 200 and fpage.status_code == 200
          and 'Onboard Kit' not in home.get_data(as_text=True) and 'Onboard Kit' not in fpage.get_data(as_text=True),
          (home.status_code, fpage.status_code, _get_recent_startups()))
    from app.models.sdva import SdvaRun
    from app.services import startup_page_service as sps
    prun = SdvaRun.query.filter_by(venture_id=page.venture_id).first()
    prun.location = 'United States > Texas > Austin'
    db.session.commit()
    body = ctx.client.get('/ventures').get_data(as_text=True)
    check('/ventures shows the market the venture was designed for', 'Austin, Texas, United States' in body)
    check('market_in matches a level and below, never a sibling or a prefix of a word',
          sps.market_in('United States > Texas > Austin', 'united states > texas')
          and not sps.market_in('United States > Texas', 'United States > Texas > Austin')
          and not sps.market_in('United Statesville', 'United States') and not sps.market_in(None, 'Canada'))
    data = sps.directory(market_filter='Canada > Ontario')
    check('a market with no ventures: none listed, founders\' ventures left out', data['total'] == 0)
    prun.location = None
    db.session.commit()
    body = ctx.client.get('/startups').get_data(as_text=True)
    check('no market filter when no listed venture has a market', 'id="sdMarket"' not in body)
    r = ctx.client.get('/startup/%s' % page.slug)
    body = r.get_data(as_text=True)
    check('page: labels, ledger with source, forces, roles, documents and the no-warranty disclaimer',
          r.status_code == 200 and 'SDVA venture' in body and 'Evidence ledger' in body and 'Server log review' in body
          and 'Five outside forces' in body and 'Recommended team roles' in body and 'Venture documents' in body
          and 'gives no warranty' in body, r.status_code)
    forces_txt = [str(v.get('assessment') or '') for v in
                  (SdvaRun.query.filter_by(venture_id=page.venture_id).first().forces or {}).values()]

    def sec(html, sid):
        m = re.search(r'<section[^>]*id="%s".*?</section>' % sid, html, re.S)
        return m.group(0) if m else ''
    locked = sec(body, 'sdva-forces') + sec(body, 'sdva-roles') + sec(body, 'sdva-docs')
    check('signed out: forces, roles and documents are faded filler, never the real text',
          'Founder-seller' not in body and not any(t and t in locked for t in forces_txt)
          and 'Team needs' not in body and 'Onboard Kit startup_plan' not in body
          and 'Startup plan' not in locked and 'Financial model' not in locked and ' words)' not in body
          and 'class="sdva-forces sdva-faded" aria-hidden="true"' in locked
          and 'class="sdva-roles sdva-faded" aria-hidden="true"' in locked
          and 'class="sdva-locked sdva-faded" aria-hidden="true"' in locked
          and 'members only sign up free' in locked and 'Sign up to SimiSI to read the five outside forces' in locked
          and 'Sign up to SimiSI to read the recommended team roles' in locked
          and '/login?next=/startup/%s' % page.slug in body.replace('%2F', '/'))
    ctx.login(ctx.buyer.id)
    mbody = ctx.client.get('/startup/%s' % page.slug).get_data(as_text=True)
    ctx.login(None)
    mlocked = sec(mbody, 'sdva-forces') + sec(mbody, 'sdva-roles') + sec(mbody, 'sdva-docs')
    check('signed in: forces, roles and document names are readable, nothing faded',
          'Founder-seller' in mlocked and 'sdva-faded' not in mlocked and 'Startup plan' in mlocked
          and 'Financial model' in mlocked and all(t in mlocked for t in forces_txt if t))
    check('signed in: venture documents render in full as Markdown, with HTML escaped',
          '<h4>Team needs</h4>' in mbody and '<strong>Founder</strong>' in mbody and '### Team' not in mbody
          and '<script>x()' not in mbody and '&lt;script&gt;x()' in mbody and 'Sign up free' not in mbody)
    check('page: buy panel instead of the intro request; no investor promotion',
          'Buy this venture' in body and 'id="stReq"' not in body and '/unlock' not in body)
    from app.services import founder_onepager
    r1 = ctx.client.get('/startup/%s/onepager.pdf' % page.slug)
    one = founder_onepager.build_html(page, False)
    check('one-pager: downloads for anyone (investor phase closed), with no ask',
          r1.status_code == 200 and r1.mimetype == 'application/pdf' and 'The ask' not in one, r1.status_code)
    check('one-pager: SDVA venture, Founder: SimiSI, tier, sale terms and the no-warranty disclaimer',
          'SDVA venture' in one and 'Founder: SimiSI' in one and 'Evidence: Early signal' in one
          and '$1,500' in one and 'gives no warranty' in one)
    check('page: every "Buy this venture" button goes to the buy page, not the #contact anchor',
          'href="/founder/buy/%s">Buy this venture' % listing.id in body
          and 'href="#contact">Buy this venture' not in body)
    # Recommended team roles: up to 4 opted-in public members per role
    from app.models.bio_page import BioPage
    from app.models.profile import UserProfile
    from app.models.user import User
    from app.services import role_match
    from utils.id_gen import generate_id

    def member(handle, tagline, private=False, explore=True):
        u = User(id=generate_id(), email='%s@example.com' % handle, full_name=handle.title(), password_hash='x',
                 email_verified=True, onboarding_completed_at=datetime.utcnow())
        db.session.add(u)
        db.session.flush()
        db.session.add(UserProfile(user_id=u.id, username=handle, display_name=handle.title(), tagline=tagline,
                                   privacy_mode='private' if private else 'public'))
        db.session.add(BioPage(user_id=u.id, slug=handle, status=BioPage.STATUS_PUBLISHED,
                               published_at=datetime.utcnow(), show_on_explore=explore))
        db.session.commit()
    for i in range(5):
        member('seller%d' % i, 'Founder and enterprise seller closing first deals for startups')
    member('privseller', 'Founder and enterprise seller closing first deals', private=True)
    member('hiddenseller', 'Founder and enterprise seller closing first deals', explore=False)
    member('gardener', 'Landscape gardener and beekeeper')
    role_match._pool_cache['rows'] = None
    anon = ctx.client.get('/startup/%s' % page.slug).get_data(as_text=True)
    check('roles: signed-out visitors see no matched members', 'href="/u/seller' not in anon
          and 'SimiSI members with related experience' not in anon)
    ctx.login(ctx.buyer.id)
    body = ctx.client.get('/startup/%s' % page.slug).get_data(as_text=True)
    ctx.login(None)
    shown = re.findall(r'href="/u/([a-z0-9]+)"', body)
    check('roles: up to 4 matching members per role, linked to their bio pages',
          len([h for h in shown if h.startswith('seller')]) == 4 and 'SimiSI members with related experience' in body
          and 'not an endorsement or an introduction' in body, shown)
    check('roles: private-mode, hidden-from-explore and unrelated members are never shown',
          'privseller' not in shown and 'hiddenseller' not in shown and 'gardener' not in shown, shown)
    check('roles: each member shows a 1-5 fit rating, its label and the words that matched',
          re.search(r'aria-label="Fit [1-5] out of 5: (Very strong|Strong|Good|Partial|Weak) fit"', body) is not None
          and 'Matched on: ' in body and 'Fit</b> (1 to 5 dots)' in body)
    doc = {'tagline': role_match.stem_words('Sales leader closing partnerships'), 'career': {}, 'zones': {},
           'bio': {}}
    a1 = role_match.assess('Sales and Partnership Negotiator', 'Close deals.', doc)
    check('fit rating: a profile word counts once, even when it is also a synonym of another title word',
          a1['matched'].count('sales (tagline)') == 1 and 1 <= a1['rating'] <= 5, a1)
    strong = role_match.assess('Regulatory Compliance', 'Safety standards.',
                               {'tagline': role_match.stem_words('Regulatory compliance and safety standards lead'),
                                'career': {}, 'zones': {}, 'bio': {}})
    weak = role_match.assess('Regulatory Compliance', 'Safety standards.',
                             {'tagline': {}, 'career': {}, 'zones': {},
                              'bio': role_match.stem_words('Once worked near a compliance team')})
    check('fit rating: full coverage in the tagline rates higher than one word in the bio',
          strong['rating'] == 5 and weak['rating'] <= 2, (strong['rating'], weak['rating']))
    check('roles: a role nobody fits shows nobody',
          role_match.match('Marine Biologist', 'Agents cannot dive.') == [])
    r = ctx.client.post('/startup/%s/request' % page.slug, json={'name': 'A', 'email': 'a@b.co', 'kind': 'intro'})
    check('intro requests refused while SimiSI owns it', r.status_code == 409)
    from app.services import startup_access_service as sas
    from app.services import founder_config
    founder_config.set('fnd_counsel_signoff_at', '2026-12-01', ctx.admin.id)
    from app.services import founder_feature as ff
    ff.set_mode(ff.INVESTOR, 'on', ctx.admin.id)
    check('investor gate stays off for an SDVA venture SimiSI owns', not sas.gate_open(page))
    ff.set_mode(ff.INVESTOR, 'off', ctx.admin.id)
    ctx.login(ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/listing/%s' % listing.id, json={'visibility': 'unlisted'})
    ctx.login(None)
    check('unlisted: hidden from the public', r.status_code == 200 and
          ctx.client.get('/startup/%s' % page.slug).status_code == 404)
    ctx.login(ctx.admin.id)
    check('unlisted: admins see it through the preview',
          ctx.client.get('/admin/sdva/run/%s/preview' % run.id).status_code == 200)
    ctx.client.post('/admin/sdva/api/listing/%s' % listing.id, json={'visibility': 'listed'})
    db.session.expire_all()
    check('listed again', db.session.get(StartupPage, page.id).status == 'published')


def sale(ctx):
    db, ss = ctx.db, ctx.ss
    from app.models.founder import DecisionRight, FounderVenture, VentureMember
    from app.models.sdva import SdvaListing, SdvaTransfer
    from app.services import sdva_config as sc, stripe_service
    print('\n9. Sale: agreement, checkout, one buyer, transfer')
    listing = db.session.get(SdvaListing, ctx.listing.id)
    ctx.login(ctx.buyer.id)
    body = ctx.client.get('/founder/buy/%s' % listing.id).get_data(as_text=True)
    check('sales closed until incorporation and counsel sign-off are set', 'Sales of SDVA ventures open once' in body)
    sc.set('sdva_incorporated_on', '2026-12-01', ctx.admin.id)
    sc.set('sdva_counsel_signoff_at', '2026-12-05', ctx.admin.id)
    body = ctx.client.get('/founder/buy/%s' % listing.id).get_data(as_text=True)
    check('agreement shows IP assignment, stake, no warranty, limitation of liability, refund policy and version',
          'assigns to you all of its rights' in body and '12.5% equity stake' in body and 'No warranty' in body
          and 'Limitation of liability' in body and 'No refund is given once ownership' in body
          and 'sdva_transfer_agreement@v1' in body)
    created = []

    def fake_create(**kw):
        created.append(kw)
        return SimpleNamespace(id='cs_test_%d' % len(created), url='https://checkout.stripe.test/%d' % len(created))
    stripe_service._stripe = lambda: SimpleNamespace(checkout=SimpleNamespace(Session=SimpleNamespace(
        create=fake_create)))
    r = ctx.client.post('/founder/buy/%s' % listing.id, data={})
    check('checkout refused without accepting the agreement', r.status_code == 200 and not created)
    r = ctx.client.post('/founder/buy/%s' % listing.id, data={'accept': 'yes'})
    t1 = SdvaTransfer.query.filter_by(buyer_user_id=ctx.buyer.id).first()
    check('acceptance recorded (account, time, version) before checkout',
          r.status_code == 303 and t1 is not None and t1.accepted_at and t1.agreement_version ==
          'sdva_transfer_agreement@v1' and created[0]['metadata']['product'] == 'sdva_purchase'
          and created[0]['line_items'][0]['price_data']['unit_amount'] == 150000)
    check('checkout is for the sale price only, held for the hold window',
          len(created[0]['line_items']) == 1 and created[0].get('expires_at'))
    ctx.login(ctx.buyer2.id)
    body = ctx.client.get('/founder/buy/%s' % listing.id).get_data(as_text=True)
    r = ctx.client.post('/founder/buy/%s' % listing.id, data={'accept': 'yes'})
    check('a second buyer cannot open a checkout while the first one is held',
          'Another buyer is checking out' in body and r.status_code == 200 and len(created) == 1
          and SdvaTransfer.query.filter_by(buyer_user_id=ctx.buyer2.id).count() == 0)
    # The hold expires: the second buyer may open a checkout (the paid-first rule below still applies).
    t1.created_at = datetime.utcnow() - timedelta(minutes=int(sc.get('sdva_checkout_hold_minutes')) + 1)
    db.session.commit()
    ctx.client.post('/founder/buy/%s' % listing.id, data={'accept': 'yes'})
    t2 = SdvaTransfer.query.filter_by(buyer_user_id=ctx.buyer2.id).first()
    ctx.login(ctx.buyer.id)
    r = ctx.client.get('/founder/buy/%s/done?session_id=%s' % (listing.id, t1.stripe_checkout_id))
    check('the success page never grants ownership (only the webhook does)',
          r.status_code == 200 and db.session.get(SdvaListing, listing.id).status == 'for_sale')

    def session(t, pi):
        return {'id': t.stripe_checkout_id, 'payment_status': 'paid', 'payment_intent': pi, 'amount_total': 150000,
                'metadata': {'product': 'sdva_purchase', 'listing_id': listing.id, 'transfer_id': t.id,
                             'user_id': t.buyer_user_id, 'amount_cents': '150000'}}
    check('payment fulfils the first buyer', ss.fulfil(session(t1, 'pi_1')) is True)
    check('a replay is a no-op', ss.fulfil(session(t1, 'pi_1')) is False)
    check('a second buyer is refused and flagged for a refund', ss.fulfil(session(t2, 'pi_2')) is False and
          db.session.get(SdvaTransfer, t2.id).status == 'payment_problem')
    v = db.session.get(FounderVenture, listing.venture_id)
    listing = db.session.get(SdvaListing, listing.id)
    check('ownership transferred: owner, active, paid, owner member and decision rights',
          v.owner_user_id == ctx.buyer.id and v.status == 'active' and v.paid_at is not None and
          VentureMember.query.filter_by(venture_id=v.id, user_id=ctx.buyer.id, role='owner').count() == 1 and
          DecisionRight.query.filter_by(venture_id=v.id).count() == len(DecisionRight.DECISION_TYPES))
    check('listing marked Sold', listing.status == 'sold' and listing.sold_at is not None)
    pg_sold = db.session.get(__import__('app.models.founder', fromlist=['StartupPage']).StartupPage, ctx.page.id)
    before = open(ss.logo_file(pg_sold), 'rb').read()
    ctx.login(ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/run/%s/logo' % ctx.run.id, json={})
    r2 = ctx.client.post('/admin/sdva/api/run/%s/financial_model' % ctx.run.id, json={})
    check('after sale no admin financial model either (the documents are the buyer\'s)', r2.status_code >= 400)
    check('after sale the logo belongs to the buyer: no regenerate, no overwrite, no backfill',
          r.status_code >= 400 and ss.ensure_logo(pg_sold, force=True) is False and ss.backfill_logos() == 0
          and open(ss.logo_file(pg_sold), 'rb').read() == before, r.status_code)
    from app.models.founder import StartupPage
    from app.services import startup_page_service as sps
    pg = db.session.get(StartupPage, ctx.page.id)
    ctx.login(None)
    gone = ctx.client.get('/startup/%s' % ctx.page.slug).status_code
    directory = ctx.client.get('/startups').get_data(as_text=True)
    check('after sale: the page is unpublished, out of the directory and no longer public',
          pg.status == 'unpublished' and not pg.show_in_directory and gone == 404
          and ctx.page.slug not in directory, (pg.status, pg.show_in_directory, gone))
    check('buy and payment pages tell the buyer the page comes off /ventures',
          'comes off /ventures' in io.open(os.path.join(ROOT, 'app/templates/sdva/buy.html'), encoding='utf-8').read()
          and 'taken off /ventures' in io.open(os.path.join(ROOT, 'app/templates/sdva/buy_pending.html'),
                                               encoding='utf-8').read())
    try:
        sps.publish(pg, ctx.buyer)
        republished = pg.status == 'published'
    except sps.PageError as exc:
        republished = str(exc)
    check('the buyer holds the publish right and can republish', republished is True, republished)
    body = ctx.client.get('/startup/%s' % ctx.page.slug).get_data(as_text=True)
    check('after sale: Sold and "Originated by SDVA"; badge and Founder: SimiSI removed; tier kept',
          'Sold' in body and 'Originated by' in body and 'SDVA venture</span>' not in body and
          'Founder: SimiSI' not in body and 'Evidence: Early signal' in body)
    check('after sale: the buyer can receive intro requests again', 'id="stReq"' in body)
    from app.blueprints.pages.routes import _get_recent_startups
    pg.show_in_directory = True                     # the buyer opts back in to the directory
    db.session.commit()
    check('after sale and republish: the bought venture shows in "Startups on SimiSI" (/founder; the home '
          'page dropped the strip in the Dec 2026 rewrite)',
          any(s_['slug'] == pg.slug for s_ in _get_recent_startups())
          and '/startup/%s"' % pg.slug in ctx.client.get('/founder').get_data(as_text=True))
    check('personal data never transferred (sign-ups stay with SimiSI, unlinked from the venture)',
          not hasattr(__import__('app.models.sdva', fromlist=['SdvaTestEvent']).SdvaTestEvent, 'venture_id'))
    ctx.login(ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/transfer/%s' % t1.id, json={
        'incorporation_status': 'incorporated', 'stake_instrument': 'Common stock', 'stake_issued_on': '2027-01-15'})
    body = ctx.client.get('/admin/sdva?tab=portfolio').get_data(as_text=True)
    check('portfolio lists buyer, price, stake, incorporation, stake issued date and tier',
          r.status_code == 200 and 'Buyer' in body and '$1,500' in body and '12.5%' in body and
          'incorporated' in body and '2027-01-15' in body and 'Early signal' in body and 'payment problem' in body)
    payments = io.open(os.path.join(ROOT, 'app/blueprints/payments/routes.py'), encoding='utf-8').read()
    check('the Stripe webhook dispatches sdva_purchase to fulfil', "'sdva_purchase'" in payments and
          'sdva_service.fulfil(session)' in payments)


def pivot_kill_and_rediscovery(ctx):
    db, ss, fake = ctx.db, ctx.ss, ctx.fake
    from app.models.sdva import SdvaApproval, SdvaAssumption, SdvaKillRule, SdvaRun
    print('\n10. Pivot, then kill; killed ideas are not rediscovered')
    fake.ideas = [dict(IDEAS_A[0], title='Payroll Peek', problem='Payroll clerks recheck every payslip by hand.',
                       one_liner='Payslip checks', score=90)]
    run = ss.start(ctx.admin)
    run = ss.get_run(run.id)

    def approve_and_visit(run, signups):
        ap = SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending').first()
        ss.decide(ap, True, ctx.admin)
        rule = db.session.get(SdvaKillRule, ap.kill_rule_id)
        for i in range(5):
            if i < signups:
                ss.landing_signup(rule, 'p%s-%d' % (rule.id, i), 'p%d@example.com' % i)
            else:
                ss.landing_visit(rule, 'p%s-%d' % (rule.id, i))
        return ss.get_run(run.id)
    run = approve_and_visit(run, 1)               # 20%: between 12 and 30 -> pivot
    check('between the lines -> pivot: a new cycle from assumption ranking',
          run.cycle == 2 and run.verdict == 'pivot' and run.status == 'awaiting_approval' and
          SdvaAssumption.query.filter_by(sdva_run_id=run.id, cycle=2).count() == 3, (run.cycle, run.verdict,
                                                                                    run.status, run.error))
    check('the pivot reuses the team (no second team step)', 'Pivot 1' in (run.idea_summary or ''))
    run = approve_and_visit(run, 0)               # 0%: below the kill line
    check('below the kill line -> kill; the idea is archived', run.status == 'killed' and run.verdict == 'kill')
    fake.ideas = [dict(IDEAS_A[0], title='Payroll Peek', problem='Payroll clerks recheck every payslip by hand.',
                       one_liner='Payslip checks', score=90),
                  {'title': 'Desk Booker', 'one_liner': 'Desk booking for hybrid teams',
                   'problem': 'Hybrid teams fight over meeting rooms and desks.', 'customer': 'Office managers',
                   'score': 40}]
    run3 = ss.get_run(ss.start(ctx.admin).id)
    check('a killed idea is skipped in discovery (kept searchable)',
          run3.idea_title == 'Desk Booker' and run3.discovery['skipped'][0]['similar_to'] == 'Payroll Peek',
          (run3.idea_title, (run3.discovery or {}).get('skipped')))
    ss.cancel(run3, ctx.admin)
    from app.models.sdva import SdvaRun as R
    check('explore/exploit: the area is recorded with its mode', all(
        r.area_mode in ('chosen', 'explore', 'exploit') for r in R.query.filter(R.area.isnot(None))))


def markets(ctx):
    db, ss, fake = ctx.db, ctx.ss, ctx.fake
    from app.services import sdva_config as sc
    print('\n10a. Markets: discovery by country or region, state or province, city')
    check('markets default to none (look anywhere)', sc.get('sdva_locations') == [])
    saved = sc.set('sdva_locations', 'United States >Texas>  Austin\nCanada\ncanada\nEurope > Germany', ctx.admin.id)
    check('markets: one per line, levels tidied, duplicates dropped',
          saved == ['United States > Texas > Austin', 'Canada', 'Europe > Germany'], saved)
    for bad in ('Canada > > Toronto', 'A > B > C > D > E', 'Anywhere'):
        try:
            sc.set('sdva_locations', bad, ctx.admin.id)
            check('markets reject %r' % bad, False)
        except sc.SdvaConfigError:
            check('markets reject %r' % bad, True)
    check('label reads narrowest first', ss.market_label('United States > Texas > Austin') == 'Austin, Texas, United States'
          and ss.market_label('Anywhere') == '' and ss.market_label(None) == '')
    ctx.login(ctx.admin.id)
    body = ctx.client.get('/admin/sdva?tab=settings').get_data(as_text=True)
    check('settings tab: Markets and focus share under Discovery',
          'name="sdva_locations"' in body and 'United States &gt; Texas &gt; Austin' in body
          and 'name="sdva_location_pct"' in body)

    words = {'Kerbwise': 'kerbside parcel lockers apartment couriers',
             'Tillbright': 'bakery till reconciliation cashiers evenings',
             'Portolan': 'marina berth bookings sailors harbour',
             'Quaywell': 'dental recall reminders hygienists patients'}

    def idea(title):
        w = words[title]
        return [{'title': title, 'one_liner': w, 'problem': w + ' ' + title.lower(),
                 'customer': w.split()[-1], 'score': 80}]

    sc.set('sdva_locations', 'United States > Texas > Austin', ctx.admin.id)
    fake.ideas, fake.prompts = idea('Kerbwise'), []
    run = ss.get_run(ss.start(ctx.admin).id)
    disc = [p for t, p in fake.prompts if t == 'propose_ideas']
    check('a configured market is used and recorded with its mode',
          run.location == 'United States > Texas > Austin' and run.location_mode in ('explore', 'exploit'),
          (run.location, run.location_mode))
    check('discovery asks for ideas in that market', disc and 'Market: Austin, Texas, United States.' in disc[0]
          and 'in this market' in disc[0], disc[:1])
    check('drafting, financials, forces and the test design all carry the market', all(
        any(t == tool and 'Austin, Texas, United States' in p for t, p in fake.prompts)
        for tool in ('draft_documents', 'set_financial_assumptions', 'rank_assumptions', 'design_test')),
        sorted({t for t, p in fake.prompts if 'Austin' in p}))
    snap = ss.snapshot(run)['run']
    check('run snapshot shows the market', snap['market'] == 'Austin, Texas, United States')
    body = ctx.client.get('/admin/sdva').get_data(as_text=True)
    check('runs table shows the market under the area', 'Austin, Texas, United States' in body
          and 'id="sdLoc"' in body and '<option value="United States &gt; Texas &gt; Austin">' in body)
    ss.cancel(run, ctx.admin)

    fake.ideas, fake.prompts = idea('Tillbright'), []
    r = ctx.client.post('/admin/sdva/api/runs', json={'location': 'anywhere'})
    run = ss.get_run(r.get_json()['run_id'])
    disc = [p for t, p in fake.prompts if t == 'propose_ideas']
    check('the admin can ask for Anywhere even with markets configured',
          run.location is None and run.location_mode == 'anywhere' and disc and 'Market:' not in disc[0],
          (run.location, run.location_mode))
    ss.cancel(run, ctx.admin)

    fake.ideas = idea('Portolan')
    r = ctx.client.post('/admin/sdva/api/runs', json={'location': 'Nigeria > Lagos > Ikeja'})
    run = ss.get_run(r.get_json()['run_id'])
    check('the admin can type any market at start, even one not configured',
          run.location == 'Nigeria > Lagos > Ikeja' and run.location_mode == 'chosen')
    ss.cancel(run, ctx.admin)
    r = ctx.client.post('/admin/sdva/api/runs', json={'location': 'Canada >> Toronto'})
    check('a malformed market is refused at start', r.status_code == 409 and 'Market' in r.get_json().get('message', ''),
          (r.status_code, r.data[:200]))

    sc.set('sdva_location_pct', 0, ctx.admin.id)
    fake.ideas = idea('Quaywell')
    run = ss.get_run(ss.start(ctx.admin).id)
    check('focus share 0%: markets stay configured but runs look anywhere',
          run.location is None and run.location_mode == 'anywhere')
    ss.cancel(run, ctx.admin)
    sc.set('sdva_location_pct', 100, ctx.admin.id)
    sc.set('sdva_locations', '', ctx.admin.id)
    check('clearing Markets goes back to anywhere', sc.get('sdva_locations') == [])

    from app.models.sdva import SdvaRun
    pub = SdvaRun.query.filter_by(venture_id=ctx.page.venture_id).first()
    keep = pub.location
    pub.location = 'Canada > Ontario > Toronto'
    db.session.commit()
    check('startup page and directory card labels carry the market',
          ss.page_labels(ctx.page)['market'] == 'Toronto, Ontario, Canada'
          and (ss.card_labels(ctx.page) or {}).get('market') == 'Toronto, Ontario, Canada')
    pub.location = keep
    db.session.commit()


def reopen_incomplete(ctx):
    db, ss, fake = ctx.db, ctx.ss, ctx.fake
    from app.services import sdva_config as sc
    from app.models.sdva import SdvaApproval, SdvaKillRule
    print('\n10b. An Incomplete run can be reopened to gather evidence')
    sc.set('sdva_early_signal_sample', 15, ctx.admin.id)        # a pass on 5 no longer reaches Early signal
    fake.ideas = [{'title': 'Shelf Scout', 'one_liner': 'Shelf gap alerts for corner shops',
                   'problem': 'Corner shops find empty shelves too late.', 'customer': 'Shop owners', 'score': 70}]
    run = ss.get_run(ss.start(ctx.admin).id)
    ap = SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending').first()
    ss.decide(ap, True, ctx.admin)
    rule = db.session.get(SdvaKillRule, ap.kill_rule_id)
    for i in range(5):
        if i < 3:
            ss.landing_signup(rule, 'ri-%d' % i, 'ri%d@example.com' % i)
        else:
            ss.landing_visit(rule, 'ri-%d' % i)
    run = ss.get_run(run.id)
    # the run moved on to test the next assumption; stop it there as the live run stopped
    for p in SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending'):
        p.status = 'void'
    db.session.commit()
    ss._finish(run, 'incomplete', 'incomplete', 'Not enough evidence to publish (tier: Assumptions only).')
    rep = ss.tier_report(run)
    first = rep['assumptions'][0]
    check('tier report: says why a passed test did not reach Early signal',
          rep['tier'] == 'assumptions' and not rep['rules'][0]['met'] and
          '#%d passed on 5; the sample needs at least 15.' % first['rank'] in rep['rules'][0]['why'],
          rep['rules'][0]['why'])
    snap = ctx.client.get('/admin/sdva/api/run/%s' % run.id).get_json()
    check('snapshot: tier report, allowed methods and reopenable', snap['reopenable'] and snap['tier_report']
          and snap['methods'])
    r = ctx.client.post('/admin/sdva/api/run/%s/reopen' % run.id, json={'mode': 'verdict', 'reason': ''})
    check('reopen needs a reason', r.status_code == 400)
    r = ctx.client.post('/admin/sdva/api/run/%s/reopen' % run.id, json={'mode': 'test', 'reason': 'More data',
                        'assumption_id': first['id'], 'method': 'telepathy'})
    check('reopen refuses a method that is not allowed', r.status_code == 400)
    r = ctx.client.post('/admin/sdva/api/run/%s/reopen' % run.id, json={'mode': 'verdict', 'reason': 'Recheck'})
    run = ss.get_run(run.id)
    check('re-check the verdict under the same settings: still Incomplete, and logged',
          r.status_code == 200 and run.status == 'incomplete' and
          any('Reopened by an admin' in (e['summary'] or '') for e in r.get_json()['snapshot']['events']),
          (r.status_code, run.status))
    sc.set('sdva_early_signal_sample', 5, ctx.admin.id)
    r = ctx.client.post('/admin/sdva/api/run/%s/reopen' % run.id, json={'mode': 'verdict',
                        'reason': 'Early-signal sample lowered to 5'})
    run = ss.get_run(run.id)
    pub = SdvaApproval.query.filter_by(sdva_run_id=run.id, kind='publish', status='pending').first()
    check('after the settings change the re-checked verdict is Persevere and the publish gate opens',
          r.status_code == 200 and run.evidence_tier == 'early_signal' and run.verdict == 'persevere'
          and run.status == 'awaiting_approval' and pub is not None,
          (run.evidence_tier, run.verdict, run.status))
    r = ctx.client.post('/admin/sdva/api/run/%s/reopen' % run.id, json={'mode': 'verdict', 'reason': 'x'})
    check('only an Incomplete run can be reopened', r.status_code >= 400)
    pub.status = 'void'
    db.session.commit()
    ss._finish(run, 'incomplete', 'incomplete', 'stopped for the next check')
    run.spent_usd = run.budget_usd
    db.session.commit()
    r = ctx.client.post('/admin/sdva/api/run/%s/reopen' % run.id, json={'mode': 'test', 'reason': 'More data',
                        'assumption_id': first['id'], 'method': 'landing_page'})
    check('a spent budget needs extra budget to rerun', r.status_code == 400 and 'budget' in r.get_json()['message'])
    spent_before = float(run.spent_usd)
    r = ctx.client.post('/admin/sdva/api/run/%s/reopen' % run.id, json={'mode': 'test', 'reason': 'Bigger sample',
                        'assumption_id': first['id'], 'method': 'landing_page', 'add_budget_usd': '2'})
    run = ss.get_run(run.id)
    ap2 = SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending').first()
    rule2 = db.session.get(SdvaKillRule, ap2.kill_rule_id) if ap2 else None
    check('run another test: the chosen assumption and method are designed and wait for approval; budget raised',
          r.status_code == 200 and run.status == 'awaiting_approval' and rule2 is not None and
          rule2.assumption_id == first['id'] and rule2.method == 'landing_page' and
          abs(float(run.budget_usd) - (spent_before + 2)) < 1e-6 and 'next_test' not in (run.discovery or {}),
          (r.status_code, run.status, getattr(rule2, 'method', None), r.data[:200]))
    ss.cancel(run, ctx.admin)


def budget_exhaustion(ctx):
    ss, fake = ctx.ss, ctx.fake
    from app.services import sdva_config as sc
    from app.models.sdva import SdvaStepLog
    print('\n11. Budget cap: no call past the cap; Incomplete without evidence')
    sc.set('sdva_budget_usd', 0.1, ctx.admin.id)
    sc.set('sdva_price_haiku_in', 1000, ctx.admin.id)        # the discovery estimate now exceeds $0.10
    before = len(fake.calls)
    run = ss.get_run(ss.start(ctx.admin).id)
    check('the call that would exceed the cap does not run', len(fake.calls) == before)
    check('no evidence -> Incomplete, not published', run.status == 'incomplete' and run.verdict == 'incomplete')
    check('the refusal is logged with the estimate', SdvaStepLog.query.filter_by(sdva_run_id=run.id, kind='budget')
          .count() >= 1)
    sc.set('sdva_price_haiku_in', 1, ctx.admin.id)
    sc.set('sdva_warn_pct', 1, ctx.admin.id)
    run = ss.get_run(ss.start(ctx.admin).id)
    check('the budget warning is logged once at the threshold',
          SdvaStepLog.query.filter_by(sdva_run_id=run.id, kind='warning').count() == 1 and run.warned_at is not None)
    check('spending never exceeds the cap', float(run.spent_usd) <= float(run.budget_usd) + 1e-9,
          (float(run.spent_usd), float(run.budget_usd)))
    if run.status not in ss.TERMINAL:
        ss.cancel(run, ctx.admin)
    sc.set('sdva_budget_usd', 10, ctx.admin.id)
    sc.set('sdva_warn_pct', 80, ctx.admin.id)


def controls_and_purge(ctx):
    db, ss = ctx.db, ctx.ss
    from app.models.sdva import SdvaRun, SdvaTestEvent
    print('\n12. Pause / resume / cancel; crash recovery; personal data purge')
    run = SdvaRun(status='running', step='discover', budget_usd=10, spent_usd=0, created_at=datetime.utcnow(),
                  updated_at=datetime.utcnow())
    db.session.add(run)
    db.session.commit()
    r = ctx.client.post('/admin/sdva/api/run/%s/pause' % run.id)
    check('pause', r.status_code == 200 and ss.get_run(run.id).status == 'paused')
    r = ctx.client.post('/admin/sdva/api/runs', json={})
    check('max concurrent runs (default 1): a second run is refused while one is executing',
          r.status_code == 409 and 'limit is 1' in r.get_json()['message'], r.data[:200])
    ctx.fake.ideas = [{'title': 'Lease Lens', 'one_liner': 'Lease clause alerts', 'problem': 'Tenants miss '
                       'renewal dates in commercial leases.', 'customer': 'Small retailers', 'score': 60}]
    r = ctx.client.post('/admin/sdva/api/run/%s/resume' % run.id)
    check('resume continues server-side to the next gate', r.status_code == 200 and
          ss.get_run(run.id).status == 'awaiting_approval', ss.get_run(run.id).status)
    r = ctx.client.post('/admin/sdva/api/run/%s/cancel' % run.id, json={'reason': 'done testing'})
    check('cancel voids pending approvals', r.status_code == 200 and ss.get_run(run.id).status == 'cancelled')
    stuck = SdvaRun(status='running', step='discover', budget_usd=10, spent_usd=0, worker_token='dead',
                    heartbeat_at=datetime.utcnow() - timedelta(minutes=30), created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow())
    db.session.add(stuck)
    db.session.commit()
    ctx.fake.ideas = [{'title': 'Shelf Sense', 'one_liner': 'Shelf gap photos', 'problem': 'Store staff miss empty '
                       'shelves.', 'customer': 'Grocery managers', 'score': 60}]
    check('cron resumes a run whose worker died', ss.resume_stale() >= 1 and
          ss.get_run(stuck.id).status == 'awaiting_approval')
    ss.cancel(ss.get_run(stuck.id), ctx.admin)
    old = SdvaTestEvent(sdva_run_id='X', kill_rule_id='Y', kind='signup', visitor_hash='h', email='old@example.com',
                        created_at=datetime.utcnow() - timedelta(days=400))
    db.session.add(old)
    db.session.commit()
    n = ss.purge_personal_data()
    check('sign-up emails past the retention period are deleted', n >= 1 and
          SdvaTestEvent.query.filter_by(email='old@example.com').count() == 0)
    check('recent sign-ups are kept', SdvaTestEvent.query.filter(SdvaTestEvent.email.isnot(None)).count() > 0)


def human_unchanged(ctx):
    db = ctx.db
    from app.models.founder import FounderVenture, StartupPage
    print('\n13. A human founder\'s venture behaves as before')
    v = FounderVenture(owner_user_id=ctx.founder.id, name='Human Co', stage='idea', status='active',
                       paid_at=datetime.utcnow())
    db.session.add(v)
    db.session.flush()
    p = StartupPage(venture_id=v.id, slug='human-co', status='published', name='Human Co', one_liner='Made by hand',
                    problem='A real problem', name_check='clear', show_in_directory=True,
                    published_at=datetime.utcnow(), founder_stated=[], traction=[])
    db.session.add(p)
    db.session.commit()
    check('new pages default to origin human', p.origin == 'human')
    ctx.login(None)
    body = ctx.client.get('/startup/human-co').get_data(as_text=True)
    check('a human page keeps the intro request and shows no SDVA labels',
          'id="stReq"' in body and 'SDVA' not in body and 'Request an introduction' in body)
    body = ctx.client.get('/startups').get_data(as_text=True)
    i_h, i_s = body.find('Human Co'), body.find('Onboard Kit')
    check('/startups lists founders\' ventures before SDVA ventures', 0 <= i_h < i_s or i_s < 0, (i_h, i_s))
    from app.services import startup_page_service as sps
    check('public context for a human page has no SDVA block', sps.public_context(p)['sdva'] is None)


def compliance(ctx):
    print('\n14. Wording: no banned phrases in the new files')
    try:
        import test_compliance_phrases as tcp
    except Exception as exc:
        check('compliance scanner importable', False, exc)
        return
    files = NEW_PY + ['app/templates/admin/sdva.html', 'app/templates/admin/sdva_run.html',
                      'app/templates/sdva/landing.html', 'app/templates/sdva/buy.html',
                      'app/templates/startup/_sdva_labels.html', 'app/templates/startup/_sdva_sections.html',
                      'app/templates/startup/_sdva_buy.html']
    hits = []
    for f in files:
        full = os.path.join(ROOT, f)
        text = tcp.py_strings(full) if f.endswith('.py') else tcp.visible(io.open(full, encoding='utf-8').read())
        found = tcp.scan(text)
        if found:
            hits.append((f, found))
    from app.services import legal_text
    for k, (_l, body) in legal_text.DEFAULTS.items():
        if k.startswith('sdva_') and tcp.scan(body):
            hits.append((k, tcp.scan(body)))
    check('no banned phrases', not hits, hits)


if __name__ == '__main__':
    sys.exit(main())
