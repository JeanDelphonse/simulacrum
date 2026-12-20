"""Self-Directed Venture Agent (SIM-PRD-SDVA-001).

An admin-run agent that finds a startup idea, drafts its documents, runs them
through the Founder Track evaluation and team, tests the riskiest assumption
with a real (admin-approved) test, gives a kill / pivot / persevere verdict
from the evidence, and, with admin approval, lists the venture on /startups
for sale. The venture is a normal FounderVenture with no owner and status
'sdva' until a buyer pays; then it is transferred like a concierge venture.

    sdva_run          one run per idea; status, step, budget, idea, forces
    sdva_step_log     every step, model call (tokens, model, USD), gate and
                      override, in order (seq): the live view replays it
    sdva_assumption   ranked desirability / viability / feasibility assumptions
    sdva_kill_rule    the test and its kill / pivot thresholds, locked when the
                      test starts
    sdva_evidence     append-only ledger; a correction is a new row with
                      supersedes_id. Model text is never evidence.
    sdva_approval     the admin gates (landing page, public post, outreach,
                      interviews, publish) with the exact content approved
    sdva_listing      the venture on /startups: visibility, price, stake, tier
    sdva_transfer     the sale: buyer, agreement version and acceptance time,
                      payment, stake instrument and incorporation status
    sdva_test_event   landing-page visits and sign-ups. The only personal data
                      (sign-up emails); it stays with SimiSI, is never
                      transferred and is purged after the retention period.

Column names avoid run_id / step_id / session_id / venture-owned-by-user
meanings that sql/tools/gen_delete_user.py maps elsewhere: runs are
sdva_run_id. Every primary key is CHAR(9) from generate_pk().

Migration: sql/091_sdva.sql.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.dialects.mysql import LONGTEXT

from app.extensions import db
from utils.id_gen import generate_pk

_LongText = db.Text().with_variant(LONGTEXT(), 'mysql')
_Money = db.Numeric(12, 6, asdecimal=False)


class SdvaRun(db.Model):
    __tablename__ = 'sdva_run'
    __table_args__ = (db.Index('ix_sdva_run_status', 'status'),)

    STATUSES = ('running', 'paused', 'awaiting_approval', 'testing', 'killed', 'incomplete', 'published',
                'cancelled')
    OPEN = ('running', 'paused', 'awaiting_approval', 'testing')
    STEPS = ('discover', 'draft', 'evaluate', 'assumptions', 'team', 'kill_rules', 'test', 'verdict', 'publish',
             'done')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    venture_id = db.Column(db.String(9), nullable=True, index=True)
    status = db.Column(db.String(20), nullable=False, default='running')
    step = db.Column(db.String(20), nullable=False, default='discover')
    cycle = db.Column(db.Integer, nullable=False, default=1)
    area_requested = db.Column(db.String(120), nullable=True)
    area = db.Column(db.String(120), nullable=True)
    area_mode = db.Column(db.String(10), nullable=True)            # chosen | explore | exploit
    location_requested = db.Column(db.String(250), nullable=True)  # sql/092; 'Anywhere' = no market
    location = db.Column(db.String(250), nullable=True)            # 'Country > State > City', NULL = anywhere
    location_mode = db.Column(db.String(10), nullable=True)        # chosen | explore | exploit | anywhere
    idea_title = db.Column(db.String(200), nullable=True)
    idea_summary = db.Column(db.Text, nullable=True)
    idea_customer = db.Column(db.Text, nullable=True)
    idea_problem = db.Column(db.Text, nullable=True)
    discovery = db.Column(db.JSON, nullable=True)                  # candidates and the stopping decision
    forces = db.Column(db.JSON, nullable=True)                     # five outside forces
    human_roles = db.Column(db.JSON, nullable=True)                # roles a buyer should fill
    budget_usd = db.Column(_Money, nullable=False, default=10.0)   # the cap, fixed when the run starts
    spent_usd = db.Column(_Money, nullable=False, default=0.0)
    warned_at = db.Column(db.DateTime, nullable=True)
    verdict = db.Column(db.String(12), nullable=True)              # kill | pivot | persevere | incomplete
    verdict_reason = db.Column(db.Text, nullable=True)
    evidence_tier = db.Column(db.String(16), nullable=False, default='assumptions')
    error = db.Column(db.Text, nullable=True)
    started_by = db.Column(db.String(9), nullable=True)
    worker_token = db.Column(db.String(32), nullable=True)
    heartbeat_at = db.Column(db.DateTime, nullable=True)
    paused_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class SdvaStepLog(db.Model):
    __tablename__ = 'sdva_step_log'
    __table_args__ = (db.UniqueConstraint('sdva_run_id', 'seq', name='uq_sdva_step_log_seq'),)

    KINDS = ('status', 'step_start', 'step_done', 'model_call', 'artifact', 'gate', 'decision', 'override',
             'warning', 'error', 'evidence', 'budget')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    sdva_run_id = db.Column(db.String(9), nullable=False, index=True)
    seq = db.Column(db.Integer, nullable=False)
    step = db.Column(db.String(20), nullable=True)
    kind = db.Column(db.String(12), nullable=False)
    model = db.Column(db.String(60), nullable=True)
    tokens_in = db.Column(db.Integer, nullable=True)
    tokens_out = db.Column(db.Integer, nullable=True)
    cost_usd = db.Column(_Money, nullable=True)
    summary = db.Column(db.Text, nullable=True)
    data = db.Column(db.JSON, nullable=True)
    actor_user_id = db.Column(db.String(9), nullable=True)
    obs_run_id = db.Column(db.String(9), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class SdvaAssumption(db.Model):
    __tablename__ = 'sdva_assumption'

    CATEGORIES = ('desirability', 'viability', 'feasibility')
    STATUSES = ('untested', 'testing', 'passed', 'failed', 'inconclusive')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    sdva_run_id = db.Column(db.String(9), nullable=False, index=True)
    cycle = db.Column(db.Integer, nullable=False, default=1)
    category = db.Column(db.String(14), nullable=False)
    statement = db.Column(db.Text, nullable=False)
    importance = db.Column(db.Integer, nullable=False, default=3)    # 1-5
    uncertainty = db.Column(db.Integer, nullable=False, default=3)   # 1-5
    risk_rank = db.Column(db.Integer, nullable=False, default=1)     # 1 = riskiest
    is_wtp = db.Column(db.Boolean, nullable=False, default=False)    # willingness to pay
    methods = db.Column(db.JSON, nullable=True)                      # test methods that fit
    status = db.Column(db.String(12), nullable=False, default='untested')
    alpha = db.Column(db.Float, nullable=False, default=1.0)         # Beta posterior, evidence only
    beta = db.Column(db.Float, nullable=False, default=1.0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    @property
    def confidence(self) -> float:
        a, b = float(self.alpha or 1.0), float(self.beta or 1.0)
        return a / (a + b)


class SdvaKillRule(db.Model):
    __tablename__ = 'sdva_kill_rule'

    METHODS = ('landing_page', 'organic_post', 'interviews', 'outreach')
    STATUSES = ('draft', 'locked', 'evaluated', 'void')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    sdva_run_id = db.Column(db.String(9), nullable=False, index=True)
    assumption_id = db.Column(db.String(9), nullable=False)
    cycle = db.Column(db.Integer, nullable=False, default=1)
    method = db.Column(db.String(14), nullable=False)
    metric = db.Column(db.String(200), nullable=False)              # what counts as a success, in words
    min_sample = db.Column(db.Integer, nullable=False)
    kill_below_pct = db.Column(db.Float, nullable=False)            # success rate below this: kill
    persevere_at_pct = db.Column(db.Float, nullable=False)          # at or above this: passed; between: pivot
    test_content = db.Column(db.JSON, nullable=True)                # landing copy / post / message / script
    public_token = db.Column(db.String(40), nullable=True, unique=True)
    status = db.Column(db.String(10), nullable=False, default='draft')
    locked_at = db.Column(db.DateTime, nullable=True)
    test_started_at = db.Column(db.DateTime, nullable=True)
    test_closed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class SdvaEvidence(db.Model):
    __tablename__ = 'sdva_evidence'

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    sdva_run_id = db.Column(db.String(9), nullable=False, index=True)
    assumption_id = db.Column(db.String(9), nullable=False)
    kill_rule_id = db.Column(db.String(9), nullable=True)
    method = db.Column(db.String(14), nullable=False)
    sample_size = db.Column(db.Integer, nullable=False)
    successes = db.Column(db.Integer, nullable=False, default=0)
    result = db.Column(db.Text, nullable=False)                     # aggregate result, in words
    source = db.Column(db.String(500), nullable=False)              # link or description of where it came from
    observed_on = db.Column(db.Date, nullable=False)
    gathered_by = db.Column(db.String(6), nullable=False)           # sdva | admin
    recorded_by = db.Column(db.String(9), nullable=True)
    supersedes_id = db.Column(db.String(9), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    @property
    def rate_pct(self) -> float:
        return (100.0 * self.successes / self.sample_size) if self.sample_size else 0.0


class SdvaApproval(db.Model):
    __tablename__ = 'sdva_approval'

    KINDS = ('landing_page', 'organic_post', 'interviews', 'outreach', 'publish')
    STATUSES = ('pending', 'approved', 'rejected', 'void')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    sdva_run_id = db.Column(db.String(9), nullable=False, index=True)
    kind = db.Column(db.String(14), nullable=False)
    kill_rule_id = db.Column(db.String(9), nullable=True)
    payload = db.Column(db.JSON, nullable=True)                     # exactly what is approved
    status = db.Column(db.String(10), nullable=False, default='pending')
    decided_by = db.Column(db.String(9), nullable=True)
    decided_at = db.Column(db.DateTime, nullable=True)
    note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class SdvaListing(db.Model):
    __tablename__ = 'sdva_listing'

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    sdva_run_id = db.Column(db.String(9), nullable=False, unique=True)
    venture_id = db.Column(db.String(9), nullable=False, unique=True)
    startup_page_id = db.Column(db.String(9), nullable=False)
    visibility = db.Column(db.String(8), nullable=False, default='listed')       # listed | unlisted
    status = db.Column(db.String(10), nullable=False, default='for_sale')       # for_sale | sold | withdrawn
    evidence_tier = db.Column(db.String(16), nullable=False)
    price_cents = db.Column(db.Integer, nullable=False)
    stake_pct = db.Column(db.Float, nullable=False)
    listed_at = db.Column(db.DateTime, nullable=True)
    sold_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class SdvaTransfer(db.Model):
    __tablename__ = 'sdva_transfer'

    STATUSES = ('accepted', 'transferred', 'payment_problem', 'abandoned')
    INCORPORATION = ('pending', 'incorporated')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    listing_id = db.Column(db.String(9), nullable=False, index=True)
    venture_id = db.Column(db.String(9), nullable=False)
    buyer_user_id = db.Column(db.String(9), nullable=False)
    agreement_version = db.Column(db.String(60), nullable=False)
    accepted_at = db.Column(db.DateTime, nullable=False)
    amount_cents = db.Column(db.Integer, nullable=False)
    stake_pct = db.Column(db.Float, nullable=False)
    stripe_checkout_id = db.Column(db.String(255), nullable=True)
    stripe_payment_id = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(16), nullable=False, default='accepted')
    transferred_at = db.Column(db.DateTime, nullable=True)
    stake_instrument = db.Column(db.String(200), nullable=True)
    stake_issued_at = db.Column(db.DateTime, nullable=True)
    incorporation_status = db.Column(db.String(14), nullable=False, default='pending')
    note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class SdvaTestEvent(db.Model):
    __tablename__ = 'sdva_test_event'
    __table_args__ = (db.Index('ix_sdva_test_event_rule', 'kill_rule_id', 'kind'),)

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    sdva_run_id = db.Column(db.String(9), nullable=False)
    kill_rule_id = db.Column(db.String(9), nullable=False)
    kind = db.Column(db.String(8), nullable=False)                   # visit | signup
    visitor_hash = db.Column(db.String(64), nullable=True)
    email = db.Column(db.String(255), nullable=True)                 # sign-ups only; purged after retention
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class SdvaPickRun(db.Model):
    """One daily-picks run (/ventures "Today's five"), unique per pick date.
    The row is the claim: a second run for the same date finds it and resumes."""
    __tablename__ = 'sdva_pick_run'
    STATUSES = ('picking', 'researching', 'done', 'failed')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    pick_date = db.Column(db.Date, nullable=False, unique=True)
    status = db.Column(db.String(12), nullable=False, default='picking')
    spent_usd = db.Column(db.Float, nullable=False, default=0.0)
    budget_usd = db.Column(db.Float, nullable=True)
    obs_run_id = db.Column(db.String(64), nullable=True)
    error = db.Column(db.Text, nullable=True)
    started_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    finished_at = db.Column(db.DateTime, nullable=True)


class SdvaDailyPick(db.Model):
    """One of the day's randomly picked SDVA ventures, with at most one sourced
    market fact. Facts show publicly only when approved (or when the admin
    allows publishing without review) and are never research made up."""
    __tablename__ = 'sdva_daily_pick'
    __table_args__ = (db.UniqueConstraint('pick_date', 'position', name='uq_sdva_daily_pick_position'),
                      db.UniqueConstraint('pick_date', 'venture_id', name='uq_sdva_daily_pick_venture'))
    STATUSES = ('draft', 'approved', 'rejected', 'no_data', 'failed')

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    pick_date = db.Column(db.Date, nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False)
    venture_id = db.Column(db.String(9), db.ForeignKey('founder_venture.id', ondelete='CASCADE'), nullable=False,
                           index=True)
    best_run_by = db.Column(db.String(300), nullable=True)
    stat = db.Column(db.String(120), nullable=True)
    why = db.Column(db.String(500), nullable=True)
    source_name = db.Column(db.String(200), nullable=True)
    source_url = db.Column(db.String(1000), nullable=True)
    source_date = db.Column(db.Date, nullable=True)
    hard_part = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(10), nullable=False, default='draft')
    researched_at = db.Column(db.DateTime, nullable=True)
    cost_usd = db.Column(db.Float, nullable=False, default=0.0)
    note = db.Column(db.String(500), nullable=True)
    reviewed_by = db.Column(db.String(9), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
