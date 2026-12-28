"""Self-Directed Venture Agent (SIM-PRD-SDVA-001).

SDVA may generate hypotheses, plans and artifacts. It may never generate
evidence. Evidence enters the ledger only from a real test: the concept-test
landing page (counted visitors and sign-ups) or results an admin records from
a post, outreach or interviews they ran after approving the exact content.

Run lifecycle (sdva_run.step), executed server-side by a worker thread (and
resumed by cron_sdva.py), so a run survives a closed browser:

    discover     pick an area (explore/exploit), ask for candidate ideas, skip
                 ideas like earlier ones, choose with the 37% stopping rule
    draft        startup plan, executive summary, operations plan and a spoken
                 pitch, length-capped, stored as Founder Track artifacts
    evaluate     the Founder Track evaluation (13 dimensions), then the team
    assumptions  ranked desirability / viability / feasibility assumptions and
                 the five outside forces
    team         accept the recommended five-layer team, build the plan, and
                 name the human roles a buyer should fill
    kill_rules   the cheapest test of the riskiest untested assumption, with
                 kill / pivot thresholds written before it runs -> approval gate
    test         waiting on the outside world (status 'testing')
    verdict      kill / pivot / persevere from the locked rule and the evidence
    publish      the startup page drafted -> publish approval gate
    done

Every model call goes through call(): the model is picked per role from the
settings, the cost is estimated first and the call does not run if it would
take spending past the run's cap. Every call, step, gate decision and
override is written to sdva_step_log (the live view) and to observability.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import re
import secrets
import threading
from datetime import date, datetime, timedelta, timezone

logger = logging.getLogger(__name__)

AI_CLIENT = None            # tests replace this with a fake client
RUN_INLINE = False          # tests: run the worker in the request instead of a thread
PROMPT_VERSION = 'sdva-1'
OBS_LAYER = 'F1'
HEARTBEAT_STALE_MINUTES = 5
MAX_STEPS_PER_WORKER = 40
OPTIMAL_STOP_SHARE = 0.37

_rng = random.Random()

STEP_LABELS = {
    'discover': 'Discover idea', 'draft': 'Draft artifacts', 'evaluate': 'Evaluate',
    'assumptions': 'Rank assumptions and outside forces', 'team': 'Design agent team',
    'kill_rules': 'Lock kill rules', 'test': 'Run the cheapest test', 'verdict': 'Verdict',
    'publish': 'Publish and list', 'done': 'Done',
}
TIMELINE = ('discover', 'draft', 'evaluate', 'assumptions', 'team', 'kill_rules', 'test', 'verdict', 'publish')
STATUS_LABELS = {
    'running': 'Running', 'paused': 'Paused', 'awaiting_approval': 'Awaiting approval', 'testing': 'Testing',
    'killed': 'Killed', 'incomplete': 'Incomplete', 'published': 'Published', 'cancelled': 'Cancelled',
}
TERMINAL = ('killed', 'incomplete', 'published', 'cancelled')
TIER_LABELS = {'assumptions': 'Assumptions only', 'early_signal': 'Early signal', 'validated': 'Validated'}
TIER_RANK = {'assumptions': 0, 'early_signal': 1, 'validated': 2}
METHOD_LABELS = {'landing_page': 'Landing page', 'organic_post': 'Organic post', 'interviews': 'Interviews',
                 'outreach': 'Outreach'}
METHOD_COST_ORDER = ('landing_page', 'organic_post', 'interviews', 'outreach')   # shortest job first
VERDICTS = ('kill', 'pivot', 'persevere')
FORCES = (('customers', 'Customers'), ('competitors', 'Competitors'), ('suppliers', 'Suppliers and vendors'),
          ('government', 'Government'), ('global_environment', 'Global environment'))
DRAFT_KINDS = (('startup_plan', 'Startup plan'), ('exec_summary', 'Executive summary'),
               ('ops_plan', 'Operations plan'), ('pitch_transcript', 'Pitch'))
ARTIFACT_KINDS = DRAFT_KINDS + (('financial_model', 'Financial model'),)
ARTIFACT_HEADER = ('Hypothesis document drafted by SimiSI\'s Self-Directed Venture Agent. Every figure and claim '
                   'below is an assumption to be tested, not evidence.\n\n')
PAGE_FIELDS = ('one_liner', 'problem', 'customer', 'solution', 'competition', 'why_now')

SYSTEM_BASE = (
    'You are SimiSI\'s Self-Directed Venture Agent. You may generate hypotheses, plans and documents. You may '
    'never generate evidence: never invent customers, quotes, interviews, survey results, sign-ups, revenue, '
    'traction, partnerships or test outcomes, and never present a number as measured. Every figure you use is '
    'an assumption to be tested and must be labelled as one. Do not promise results or returns, and give no '
    'legal, tax or investment advice. Write plainly and specifically.'
)


class SdvaError(ValueError):
    """A refusal the admin route turns into a message. status is the HTTP code."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class BudgetExhausted(Exception):
    pass


def _cfg(key):
    from app.services import sdva_config
    return sdva_config.get(key)


def _now():
    return datetime.utcnow()


def _db():
    from app.extensions import db
    return db


def _clean(value, limit: int) -> str:
    return re.sub(r'[ \t]+', ' ', str(value or '')).strip()[:limit]


def money(cents) -> str:
    try:
        return '${:,.2f}'.format(int(cents or 0) / 100.0).replace('.00', '')
    except (TypeError, ValueError):
        return '$0'


def get_run(run_id):
    from app.models.sdva import SdvaRun
    return _db().session.get(SdvaRun, run_id or '-')


def venture_of(run):
    from app.models.founder import FounderVenture
    return _db().session.get(FounderVenture, run.venture_id) if run is not None and run.venture_id else None


# ---------------------------------------------------------------------------
# Step log (the live view replays it) and observability
# ---------------------------------------------------------------------------

def log(run, kind: str, summary: str, step: str = None, data: dict = None, model: str = None,
        tokens_in: int = None, tokens_out: int = None, cost_usd: float = None, actor_user_id: str = None,
        obs_run_id: str = None):
    """Append one step-log row and commit. seq is per run; a collision (two
    writers at once) retries with the next number."""
    from sqlalchemy import func
    from sqlalchemy.exc import IntegrityError
    from app.models.sdva import SdvaStepLog
    db = _db()
    db.session.commit()                 # the caller's state first, so a retry never loses it
    for _attempt in range(6):
        seq = (db.session.query(func.max(SdvaStepLog.seq)).filter(SdvaStepLog.sdva_run_id == run.id).scalar()
               or 0) + 1
        row = SdvaStepLog(sdva_run_id=run.id, seq=seq, step=step or run.step, kind=kind, model=model,
                          tokens_in=tokens_in, tokens_out=tokens_out,
                          cost_usd=round(float(cost_usd), 6) if cost_usd is not None else None,
                          summary=(summary or '')[:4000], data=data, actor_user_id=actor_user_id,
                          obs_run_id=obs_run_id, created_at=_now())
        db.session.add(row)
        try:
            db.session.commit()
            return row
        except IntegrityError:
            db.session.rollback()
    logger.error('sdva log: could not write %s for run %s', kind, run.id)
    return None


def _obs(run, agent_key: str, message: str, model: str = None, tokens_in: int = None, tokens_out: int = None,
         cost_usd: float = None, status: str = None, **detail):
    """One observability run (layer F1, dispatch source sdva) per model call,
    gate decision and override, joined to the venture through FounderRunMeta."""
    try:
        from app.services import observability_service as obs
        r = obs.start_run(agent_key, OBS_LAYER, user_id=None, model=model, dispatch_source='sdva',
                          params={'sdva_run_id': run.id, 'venture_id': run.venture_id, 'step': run.step})
        if r is None:
            return None
        rid = getattr(r, 'id', None)
        obs.record_decision(message, **detail)
        if model:
            obs.record_usage(model=model, prompt_tokens=tokens_in, completion_tokens=tokens_out)
        obs.finish_run(status=status or obs.STATUS_SUCCESS, model=model, prompt_tokens=tokens_in,
                       completion_tokens=tokens_out)
        if rid and run.venture_id:
            from app.models.founder import FounderRunMeta
            db = _db()
            db.session.add(FounderRunMeta(obs_run_id=rid, venture_id=run.venture_id, agent_key=agent_key[:60],
                                          trigger='dispatch', prompt_version=PROMPT_VERSION,
                                          cost_cents=int(round((cost_usd or 0) * 100))))
            db.session.commit()
        return rid
    except Exception as exc:
        _db().session.rollback()
        logger.warning('sdva observability record skipped (%s): %s', agent_key, exc)
        return None


def _note(run, kind: str, summary: str, agent_key: str = None, actor=None, **data):
    """A step-log row plus an observability record for a decision."""
    rid = _obs(run, agent_key or ('sdva_' + (run.step or 'run')), summary, **{k: v for k, v in data.items()
                                                                            if not isinstance(v, (dict, list))})
    return log(run, kind, summary, data=data or None, actor_user_id=getattr(actor, 'id', actor), obs_run_id=rid)


def _step_done(run, step: str):
    """A finished step: in the step log and, like every model call and gate, in observability."""
    rid = _obs(run, 'sdva_' + step, 'Step done: %s' % STEP_LABELS.get(step, step), step_done=step,
               spent_usd=round(float(run.spent_usd or 0), 6))
    return log(run, 'step_done', STEP_LABELS.get(step, step), step=step, obs_run_id=rid)


def _audit(action: str, actor, run, **meta):
    from app.models.audit_log import AuditLog
    AuditLog.log(action, user_id=getattr(actor, 'id', actor), resource_id=run.venture_id or run.id,
                 metadata=dict(meta, sdva_run=run.id))
    _db().session.commit()


# ---------------------------------------------------------------------------
# Budgeted model calls
# ---------------------------------------------------------------------------

def _client():
    if AI_CLIENT is not None:
        return AI_CLIENT
    from app.services import claude
    c = claude._client()
    try:
        return c.with_options(max_retries=4, timeout=180.0)
    except Exception:
        return c


def model_for(role: str) -> tuple:
    """(tier, model id) for a role: scan | draft | evaluate | verdict."""
    from utils.model_router import MODELS, ModelTier
    tier = _cfg('sdva_model_%s' % role)
    return tier, MODELS[ModelTier(tier)]


def tier_of_model(model_id: str) -> str:
    m = (model_id or '').lower()
    for t in ('haiku', 'opus', 'sonnet'):
        if t in m:
            return t
    return 'sonnet'


def estimate_usd(tier: str, chars: int, max_tokens: int) -> tuple:
    """(usd, input_tokens): a ceiling, since every output token is counted."""
    from app.services import sdva_config
    pin, pout = sdva_config.price_per_mtok(tier)
    tin = int(math.ceil(max(0, chars) / float(_cfg('sdva_chars_per_token'))))
    return (tin * pin + int(max_tokens) * pout) / 1_000_000.0, tin


def actual_usd(tier: str, usage) -> tuple:
    """(usd, tokens_in, tokens_out) from the API usage block."""
    from app.services import sdva_config
    pin, pout = sdva_config.price_per_mtok(tier)
    g = lambda k: int(getattr(usage, k, 0) or 0) if usage is not None else 0
    tin = g('input_tokens') + g('cache_read_input_tokens') + g('cache_creation_input_tokens')
    tout = g('output_tokens')
    usd = (g('input_tokens') * pin + g('cache_read_input_tokens') * pin * 0.1
           + g('cache_creation_input_tokens') * pin * 1.25 + tout * pout) / 1_000_000.0
    return usd, tin, tout


def remaining_usd(run) -> float:
    return max(0.0, float(run.budget_usd or 0) - float(run.spent_usd or 0))


def check_budget(run, estimate: float, what: str) -> None:
    """Raise BudgetExhausted when the call would take spending past the cap."""
    _db().session.refresh(run)
    spent, cap = float(run.spent_usd or 0), float(run.budget_usd or 0)
    if spent + estimate > cap + 1e-9:
        log(run, 'budget', 'Not run: %s would cost up to $%.4f; $%.4f of $%.2f left.'
            % (what, estimate, max(0.0, cap - spent), cap),
            data={'estimate_usd': round(estimate, 6), 'spent_usd': round(spent, 6), 'budget_usd': cap})
        raise BudgetExhausted('%s needs up to $%.4f; $%.4f left of $%.2f' % (what, estimate, max(0.0, cap - spent),
                                                                            cap))


def add_spend(run, usd: float) -> None:
    from app.models.sdva import SdvaRun
    db = _db()
    if usd:
        (SdvaRun.query.filter_by(id=run.id)
         .update({'spent_usd': SdvaRun.spent_usd + round(float(usd), 6), 'updated_at': _now()},
                 synchronize_session=False))
    db.session.commit()
    db.session.refresh(run)
    warn_pct = int(_cfg('sdva_warn_pct'))
    if run.warned_at is None and float(run.budget_usd or 0) > 0 \
            and float(run.spent_usd or 0) >= float(run.budget_usd) * warn_pct / 100.0:
        run.warned_at = _now()
        db.session.commit()
        _note(run, 'warning', 'Budget warning: $%.4f of $%.2f spent (%d%% threshold).'
              % (float(run.spent_usd), float(run.budget_usd), warn_pct), agent_key='sdva_budget')


def _tool_input(resp) -> dict:
    for b in getattr(resp, 'content', None) or []:
        if getattr(b, 'type', '') == 'tool_use':
            return dict(getattr(b, 'input', None) or {})
    return {}


def _reattach(run_id: str):
    """After a long call: clear a connection the server dropped, then reload the run."""
    from sqlalchemy import text
    db = _db()
    try:
        db.session.execute(text('SELECT 1'))
    except Exception:
        db.session.rollback()
    return get_run(run_id)


def call(run, role: str, system: str, user_text: str, tool: dict, max_tokens: int, what: str) -> dict:
    """One forced-tool model call inside the run's budget. Returns the tool input."""
    tier, model = model_for(role)
    chars = len(system) + len(user_text) + len(json.dumps(tool))
    est, _tin = estimate_usd(tier, chars, max_tokens)
    check_budget(run, est, what)
    run_id = run.id
    # A call can take minutes. No database connection may stay checked out
    # (inside an open transaction) that long: MySQL drops idle connections
    # and SQLAlchemy then refuses to continue (PendingRollbackError). Commit
    # now so the connection goes back to the pool; the writes below check out
    # a fresh one (pool_pre_ping). Same rule as founder_evaluation_service.
    _db().session.commit()
    resp = _client().messages.create(model=model, max_tokens=int(max_tokens), temperature=0.5, system=system,
                                     tools=[tool], tool_choice={'type': 'tool', 'name': tool['name']},
                                     messages=[{'role': 'user', 'content': user_text}])
    run = _reattach(run_id)
    usd, tin, tout = actual_usd(tier, getattr(resp, 'usage', None))
    add_spend(run, usd)
    rid = _obs(run, 'sdva_' + run.step, what, model=model, tokens_in=tin, tokens_out=tout, cost_usd=usd)
    log(run, 'model_call', '%s (%s): %d tokens in, %d out, $%.4f' % (what, tier, tin, tout, usd), model=model,
        tokens_in=tin, tokens_out=tout, cost_usd=usd, obs_run_id=rid,
        data={'role': role, 'estimate_usd': round(est, 6)})
    return _tool_input(resp)


# ---------------------------------------------------------------------------
# Starting and controlling runs
# ---------------------------------------------------------------------------

def executing_count() -> int:
    from app.models.sdva import SdvaRun
    return SdvaRun.query.filter(SdvaRun.status.in_(('running', 'paused'))).count()


def start(admin, area: str = None, location: str = None):
    """Start a run. Raises SdvaError when the concurrency limit is reached or the
    market is malformed. location: 'Country > State > City', 'Anywhere', or None
    to let SDVA choose from the configured markets."""
    from app.models.sdva import SdvaRun
    from app.services import sdva_config as sc
    db = _db()
    try:
        location = sc.normalize_location(location) or None
    except sc.SdvaConfigError as exc:
        raise SdvaError('Market: %s' % exc)
    limit = int(_cfg('sdva_max_concurrent'))
    if executing_count() >= limit:
        raise SdvaError('%d run%s already executing (the limit is %d). Pause or finish one first.'
                        % (executing_count(), '' if limit == 1 else 's', limit))
    area = _clean(area, 120) or None
    run = SdvaRun(status='running', step='discover', cycle=1, area_requested=area, location_requested=location,
                  budget_usd=float(_cfg('sdva_budget_usd')), spent_usd=0.0, started_by=getattr(admin, 'id', None),
                  created_at=_now(), updated_at=_now())
    db.session.add(run)
    db.session.commit()
    _note(run, 'status', 'Run started%s%s with a $%.2f budget.'
          % (' in "%s"' % area if area else '', ' for %s' % market_label(location) if location else '',
             float(run.budget_usd)),
          agent_key='sdva_run', actor=admin, area=area or '', location=location or '')
    _audit('sdva_run_started', admin, run, area=area, location=location, budget_usd=float(run.budget_usd))
    spawn(run.id)
    return run


def pause(run, admin):
    if run.status not in ('running',):
        raise SdvaError('Only a running run can be paused.')
    run.status, run.paused_at = 'paused', _now()
    _db().session.commit()
    _note(run, 'status', 'Paused by an admin.', agent_key='sdva_control', actor=admin)
    _audit('sdva_run_paused', admin, run)
    return run


def resume(run, admin):
    if run.status != 'paused':
        raise SdvaError('Only a paused run can be resumed.')
    from app.models.sdva import SdvaRun
    if executing_count() > int(_cfg('sdva_max_concurrent')):
        raise SdvaError('Too many runs are executing; the limit is %d.' % int(_cfg('sdva_max_concurrent')))
    run.status, run.paused_at, run.error = 'running', None, None
    run.worker_token = None
    _db().session.commit()
    _note(run, 'status', 'Resumed by an admin.', agent_key='sdva_control', actor=admin)
    _audit('sdva_run_resumed', admin, run)
    spawn(run.id)
    return SdvaRun.query.get(run.id)


def cancel(run, admin, reason: str = ''):
    from app.models.sdva import SdvaApproval, SdvaKillRule
    if run.status in TERMINAL:
        raise SdvaError('This run has already finished.')
    now = _now()
    run.status, run.finished_at, run.step = 'cancelled', now, 'done'
    for a in SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending').all():
        a.status, a.decided_by, a.decided_at, a.note = 'void', getattr(admin, 'id', None), now, 'run cancelled'
    for r in SdvaKillRule.query.filter_by(sdva_run_id=run.id).filter(SdvaKillRule.test_closed_at.is_(None)).all():
        if r.status == 'locked':
            r.test_closed_at = now
    _db().session.commit()
    _note(run, 'status', 'Cancelled by an admin%s.' % (': ' + _clean(reason, 300) if reason else ''),
          agent_key='sdva_control', actor=admin)
    _audit('sdva_run_cancelled', admin, run, reason=_clean(reason, 300))
    return run


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

def spawn(run_id: str) -> None:
    if RUN_INLINE:
        advance(run_id)
        return
    from flask import current_app
    app = current_app._get_current_object()

    def _work():
        with app.app_context():
            try:
                advance(run_id)
            except Exception as exc:
                logger.exception('sdva worker for %s crashed: %s', run_id, exc)
    threading.Thread(target=_work, daemon=True).start()


def _claim(run_id: str):
    from sqlalchemy import or_
    from app.models.sdva import SdvaRun
    db = _db()
    token = secrets.token_hex(8)
    stale = _now() - timedelta(minutes=HEARTBEAT_STALE_MINUTES)
    n = (SdvaRun.query.filter(SdvaRun.id == run_id, SdvaRun.status == 'running',
                              or_(SdvaRun.worker_token.is_(None), SdvaRun.heartbeat_at.is_(None),
                                  SdvaRun.heartbeat_at < stale))
         .update({'worker_token': token, 'heartbeat_at': _now()}, synchronize_session=False))
    db.session.commit()
    return token if n == 1 else None


def _beat(run_id: str, token: str) -> bool:
    from app.models.sdva import SdvaRun
    n = (SdvaRun.query.filter_by(id=run_id, worker_token=token)
         .update({'heartbeat_at': _now()}, synchronize_session=False))
    _db().session.commit()
    return n == 1


def _release(run_id: str, token: str) -> None:
    from app.models.sdva import SdvaRun
    try:
        SdvaRun.query.filter_by(id=run_id, worker_token=token).update({'worker_token': None},
                                                                      synchronize_session=False)
        _db().session.commit()
    except Exception:
        _db().session.rollback()


HEARTBEAT_SECONDS = 60


def _keep_alive(run_id: str, token: str):
    """Beat every minute from a side thread while a long step (the evaluation
    takes several minutes) runs, so cron never mistakes a busy worker for a
    dead one and starts a second. Returns the Event that stops it."""
    stop = threading.Event()
    try:
        from flask import current_app
        app = current_app._get_current_object()
    except Exception:
        return stop

    def _loop():
        with app.app_context():
            while not stop.wait(HEARTBEAT_SECONDS):
                try:
                    if not _beat(run_id, token):
                        return
                except Exception as exc:
                    _db().session.rollback()
                    logger.warning('sdva heartbeat for %s failed: %s', run_id, exc)
                finally:
                    _db().session.remove()
    threading.Thread(target=_loop, daemon=True).start()
    return stop


def advance(run_id: str) -> bool:
    """Run steps until a gate, a test, a pause or the end. False when another
    worker holds the run."""
    db = _db()
    token = _claim(run_id)
    if token is None:
        return False
    stop = _keep_alive(run_id, token)
    try:
        for _ in range(MAX_STEPS_PER_WORKER):
            db.session.expire_all()
            run = get_run(run_id)
            if run is None or run.status != 'running' or not _beat(run_id, token):
                break
            fn = STEP_FUNCS.get(run.step)
            if fn is None:
                break
            try:
                if not fn(run):
                    break
            except BudgetExhausted as exc:
                db.session.rollback()
                on_budget_exhausted(get_run(run_id), str(exc))
            except Exception as exc:
                db.session.rollback()
                logger.exception('sdva step %s failed for %s', getattr(run, 'step', '?'), run_id)
                run = get_run(run_id)
                run.status, run.paused_at = 'paused', _now()
                run.error = ('%s: %s' % (exc.__class__.__name__, exc))[:2000]
                db.session.commit()
                _note(run, 'error', 'Step "%s" failed and the run is paused: %s. Resume to retry the step.'
                      % (STEP_LABELS.get(run.step, run.step), run.error[:300]), agent_key='sdva_error')
                break
    finally:
        stop.set()
        _release(run_id, token)
    return True


def resume_stale() -> int:
    """cron: continue running runs whose worker died (no heartbeat)."""
    from sqlalchemy import or_
    from app.models.sdva import SdvaRun
    stale = _now() - timedelta(minutes=HEARTBEAT_STALE_MINUTES)
    ids = [r.id for r in SdvaRun.query.filter(SdvaRun.status == 'running',
                                              or_(SdvaRun.worker_token.is_(None), SdvaRun.heartbeat_at.is_(None),
                                                  SdvaRun.heartbeat_at < stale)).all()]
    n = 0
    for rid in ids:
        if advance(rid):
            n += 1
    return n


def _goto(run, step: str, status: str = None) -> None:
    run.step = step
    if status:
        run.status = status
    run.updated_at = _now()
    _db().session.commit()


def _finish(run, status: str, verdict: str = None, reason: str = None) -> None:
    run.status, run.step, run.finished_at = status, 'done', _now()
    if verdict:
        run.verdict = verdict
    if reason:
        run.verdict_reason = reason[:4000]
    _db().session.commit()


# ---------------------------------------------------------------------------
# 1. Discover (explore/exploit area, 37% stopping rule, no rediscovery)
# ---------------------------------------------------------------------------

_STOP = frozenset('the and for with that this from into your their about which while where when what will '
                  'than then them they have has had are was were been being more most less over under also '
                  'only just very such each other some many much like using based small large'.split())


def _tokens(text: str) -> set:
    return {w for w in re.findall(r'[a-z0-9]+', (text or '').lower()) if len(w) > 3 and w not in _STOP}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def prior_ideas(exclude_run_id: str = None) -> list:
    """Every earlier idea, killed ones included (kept so they are not rediscovered)."""
    from app.models.sdva import SdvaRun
    q = SdvaRun.query.filter(SdvaRun.idea_title.isnot(None))
    if exclude_run_id:
        q = q.filter(SdvaRun.id != exclude_run_id)
    return [{'run_id': r.id, 'title': r.idea_title,
             'text': '%s %s %s' % (r.idea_title, r.idea_summary or '', r.idea_problem or ''),
             'status': r.status} for r in q.order_by(SdvaRun.created_at.desc()).limit(500).all()]


def idea_similarity(cand: dict, prior: dict) -> float:
    """The closer of: the whole idea, or the name alone (a reworded pivot keeps its name)."""
    text = '%s %s %s' % (cand.get('title'), cand.get('one_liner'), cand.get('problem'))
    by_name = similarity(cand.get('title') or '', prior.get('title') or '')         if len(_tokens(cand.get('title') or '')) >= 2 else 0.0
    return max(similarity(text, prior['text']), by_name)


def choose_area(areas: list, field: str = 'area') -> tuple:
    """(area, 'explore'|'exploit'). Exploit picks the area with the best share
    of persevere verdicts; explore picks among the least-tried areas. field
    'location' does the same for markets."""
    from app.models.sdva import SdvaRun
    stats = {a: [0, 0] for a in areas}
    col = getattr(SdvaRun, field)
    for r in SdvaRun.query.filter(col.isnot(None)).all():
        key = getattr(r, field)
        if key in stats:
            stats[key][0] += 1
            if r.verdict == 'persevere' or r.status == 'published':
                stats[key][1] += 1
    wins = {a: s[1] / float(s[0]) for a, s in stats.items() if s[0] and s[1]}
    explore = _rng.random() * 100 < int(_cfg('sdva_explore_pct')) or not wins
    if explore:
        least = min(s[0] for s in stats.values())
        return _rng.choice([a for a, s in stats.items() if s[0] == least]), 'explore'
    best = max(wins.values())
    return _rng.choice([a for a, w in wins.items() if w == best]), 'exploit'


def optimal_stop(scores: list) -> dict:
    """The 37% rule: look at the first 37% without choosing, then take the
    first candidate that beats all of them (the last one if none does)."""
    n = len(scores)
    if n == 0:
        return {'index': None, 'looked': 0, 'bar': None}
    k = int(math.ceil(OPTIMAL_STOP_SHARE * n)) if n > 1 else 0
    k = min(k, n - 1)
    bar = max(scores[:k]) if k else None
    for i in range(k, n):
        if bar is None or scores[i] > bar:
            return {'index': i, 'looked': k, 'bar': bar}
    return {'index': n - 1, 'looked': k, 'bar': bar}


def market_label(location) -> str:
    """'United States > Texas > Austin' -> 'Austin, Texas, United States'; '' for anywhere."""
    from app.services import sdva_config as sc
    if not location or location == sc.ANYWHERE:
        return ''
    return sc.location_label(location)


def choose_location(run) -> tuple:
    """(location or None, mode). The admin's choice wins; otherwise a configured
    market (explore/exploit like areas) with the focus share, else anywhere."""
    from app.services import sdva_config as sc
    if run.location_requested:
        if run.location_requested == sc.ANYWHERE:
            return None, 'anywhere'
        return run.location_requested, 'chosen'
    locs = list(_cfg('sdva_locations') or [])
    if not locs or _rng.random() * 100 >= int(_cfg('sdva_location_pct')):
        return None, 'anywhere'
    return choose_area(locs, 'location')


def _market(run, lead: str = '') -> str:
    """The market line for a prompt, or '' when the run looks anywhere."""
    label = market_label(getattr(run, 'location', None))
    return ('%sMarket: %s.' % (lead, label)) if label else ''


MARKET_RULE = ('Every idea must serve customers in this market. Account for its language, currency, '
               'regulation, buying habits and local competitors, and keep them as hypotheses.')


NAME_RULE = ('A brandable business name, 1-3 words, that a founder could keep or change after buying: '
             'an invented or evocative word, a blend, or a short phrase (styles like "Ledgerly", '
             '"Brightwell", "Fieldnote HQ"). It names a company, not the job it does: never a function '
             'description or a job title such as "Tax Deduction Finder", "Compliance Training Automator" '
             'or "Invoice Manager". Do not use the name of a company or product you know exists. The '
             'one_liner, not the name, says what it does.')


def _discover_tool(n: int) -> dict:
    return {
        'name': 'propose_ideas',
        'description': 'Propose distinct startup ideas for the functional area.',
        'input_schema': {'type': 'object', 'properties': {'ideas': {
            'type': 'array', 'minItems': 1, 'maxItems': n,
            'items': {'type': 'object', 'properties': {
                'title': {'type': 'string', 'description': NAME_RULE},
                'one_liner': {'type': 'string', 'description': 'What it does, for whom, in one sentence.'},
                'problem': {'type': 'string', 'description': 'The problem, as a hypothesis.'},
                'customer': {'type': 'string', 'description': 'Who has the problem and would pay.'},
                'score': {'type': 'integer', 'minimum': 0, 'maximum': 100,
                          'description': 'Your judgement of promise: pain, reachable customers, '
                                         'cheap to test. Not a measurement.'},
            }, 'required': ['title', 'one_liner', 'problem', 'customer', 'score']}}},
            'required': ['ideas']},
    }


def _step_discover(run) -> bool:
    from app.models.founder import FounderVenture
    db = _db()
    log(run, 'step_start', STEP_LABELS['discover'])
    if run.area_requested:
        area, mode = run.area_requested, 'chosen'
    else:
        area, mode = choose_area(list(_cfg('sdva_areas')))
    run.area, run.area_mode = area, mode
    if run.location_mode is None:          # decided once; pivots keep the market
        run.location, run.location_mode = choose_location(run)
    db.session.commit()
    _note(run, 'decision', 'Area: %s (%s).' % (area, {'chosen': 'chosen by the admin', 'explore': 'explore',
                                                      'exploit': 'exploit the best-performing area'}[mode]),
          area=area, mode=mode)
    _note(run, 'decision', 'Market: %s (%s).' % (
        market_label(run.location) or 'anywhere',
        {'chosen': 'chosen by the admin', 'explore': 'explore', 'exploit': 'exploit the best-performing market',
         'anywhere': 'no market focus'}[run.location_mode]), location=run.location or '', mode=run.location_mode)
    n = int(_cfg('sdva_discovery_candidates'))
    earlier = prior_ideas(run.id)
    avoid = '\n'.join('- %s' % p['title'] for p in earlier[:60])
    market = _market(run, '\n')
    user = ('Functional area: %s.%s\nPropose %d distinct startup ideas a small team could start and test '
            'cheaply%s. Give each a business name, not a description of what it does. Order them as they '
            'occur to you; do not sort them.%s\nCall propose_ideas.'
            % (area, ('%s %s' % (market, MARKET_RULE)) if market else '', n, ' in this market' if market else '',
               ('\nDo not propose these earlier ideas or close variants:\n' + avoid) if avoid else ''))
    out = call(run, 'scan', SYSTEM_BASE, user, _discover_tool(n), max_tokens=min(6000, 220 * n + 400),
               what='Discovery scan of %d ideas' % n)
    cands, skipped = [], []
    threshold = int(_cfg('sdva_similarity_pct')) / 100.0
    for c in (out.get('ideas') or [])[:n]:
        if not isinstance(c, dict) or not _clean(c.get('title'), 200):
            continue
        c = {'title': _clean(c.get('title'), 200), 'one_liner': _clean(c.get('one_liner'), 300),
             'problem': _clean(c.get('problem'), 1500), 'customer': _clean(c.get('customer'), 1000),
             'score': max(0, min(100, int(c.get('score') or 0)))}
        close = max(((idea_similarity(c, p), p) for p in earlier), key=lambda x: x[0], default=(0, None))
        if close[1] is not None and close[0] >= threshold:
            skipped.append(dict(c, similar_to=close[1]['title'], similarity=round(close[0], 2)))
            continue
        cands.append(c)
    stop = optimal_stop([c['score'] for c in cands])
    run.discovery = {'area': area, 'mode': mode, 'location': run.location, 'candidates': cands, 'skipped': skipped,
                     'looked': stop['looked'], 'bar': stop['bar'], 'picked': stop['index']}
    if stop['index'] is None:
        db.session.commit()
        _finish(run, 'incomplete', 'incomplete', 'Discovery found no new idea (%d skipped as too close to '
                                                  'earlier ideas).' % len(skipped))
        _note(run, 'decision', run.verdict_reason, agent_key='sdva_verdict')
        return False
    pick = cands[stop['index']]
    run.idea_title, run.idea_summary = pick['title'], pick['one_liner']
    run.idea_problem, run.idea_customer = pick['problem'], pick['customer']
    venture = FounderVenture(owner_user_id=None, name=pick['title'][:200], one_liner=pick['one_liner'][:300] or None,
                             stage='idea', status='sdva', track='sdva', rung=1, created_at=_now(),
                             updated_at=_now())
    db.session.add(venture)
    db.session.flush()
    run.venture_id = venture.id
    db.session.commit()
    _note(run, 'decision', '37%% rule: looked at %d of %d ideas to set the bar (%s), picked "%s" (score %d). '
                           '%d skipped as close to earlier ideas.'
          % (stop['looked'], len(cands), stop['bar'] if stop['bar'] is not None else 'none', pick['title'],
             pick['score'], len(skipped)), agent_key='sdva_discover', idea=pick['title'])
    _goto(run, 'draft')
    _step_done(run, 'discover')
    return True


# ---------------------------------------------------------------------------
# 2. Draft artifacts
# ---------------------------------------------------------------------------

def _draft_tool(words: int) -> dict:
    props = {k: {'type': 'string', 'description': '%s, at most %d words.' % (label, words)}
             for k, label in DRAFT_KINDS}
    props['pitch_transcript']['description'] = 'A spoken two-minute pitch to an evaluator, at most %d words.' % words
    return {'name': 'draft_documents', 'description': 'The venture documents, as hypotheses.',
            'input_schema': {'type': 'object', 'properties': props, 'required': [k for k, _l in DRAFT_KINDS]}}


def _cap_words(text: str, words: int) -> str:
    parts = re.split(r'(\s+)', (text or '').strip())
    out, n = [], 0
    for p in parts:
        if p and not p.isspace():
            n += 1
            if n > words:
                break
        out.append(p)
    return ''.join(out).strip()


def _step_draft(run) -> bool:
    from app.services import founder_intake_service as fis
    log(run, 'step_start', STEP_LABELS['draft'])
    venture = venture_of(run)
    words = int(_cfg('sdva_artifact_max_words'))
    user = ('Venture: %s\nOne line: %s\nProblem (hypothesis): %s\nCustomer (hypothesis): %s\nArea: %s%s\n\n'
            'Write the startup plan, executive summary, operations plan and a spoken pitch. Mark every number '
            'and market claim as an assumption. Name the riskiest assumptions plainly. Do not invent customers, '
            'quotes, traction or results. Call draft_documents.'
            % (run.idea_title, run.idea_summary, run.idea_problem, run.idea_customer, run.area, _market(run, '\n')))
    out = call(run, 'draft', SYSTEM_BASE, user, _draft_tool(words),
               max_tokens=min(16000, int(words * 4 * 1.5) + 400), what='Draft the venture documents')
    for kind, label in DRAFT_KINDS:
        text = _cap_words(out.get(kind) or '', words)
        if not text:
            continue
        art = fis._store(venture, kind, ARTIFACT_HEADER + text, None, filename='%s_sdva_v{version}.txt' % kind)
        log(run, 'artifact', '%s v%d drafted (%d words).' % (label, art.version, len(text.split())),
            data={'kind': kind, 'version': art.version, 'artifact_id': art.id, 'words': len(text.split())})
    draft_financial_model(run, plan_text=out.get('startup_plan') or '')
    _goto(run, 'evaluate')
    _step_done(run, 'draft')
    return True


# ---------------------------------------------------------------------------
# 2b. Financial model: the model sets the assumptions, code does the maths
# ---------------------------------------------------------------------------

FIN_MONTHS = 36
# driver -> (label, unit, min, max)
FIN_DRIVERS = {
    'arpa_month_usd': ('Revenue per paying customer per month', 'usd', 1.0, 100000.0),
    'customers_month1': ('New paying customers in month 1', 'count', 0.0, 10000.0),
    'new_customer_growth_pct': ('Monthly growth in new customers', 'pct', -10.0, 50.0),
    'churn_pct_month': ('Monthly customer churn', 'pct', 0.0, 50.0),
    'gross_margin_pct': ('Gross margin', 'pct', 0.0, 100.0),
    'cac_usd': ('Cost to acquire one customer (CAC)', 'usd', 0.0, 100000.0),
}
FIN_SCENARIOS = (
    ('Low', 'New-customer growth halved, churn up 50%, price down 20%',
     {'new_customer_growth_pct': 0.5, 'churn_pct_month': 1.5, 'arpa_month_usd': 0.8}),
    ('Base', 'The assumptions above', {}),
    ('High', 'New-customer growth up 25%, churn down 25%, price up 10%',
     {'new_customer_growth_pct': 1.25, 'churn_pct_month': 0.75, 'arpa_month_usd': 1.1}),
)


def _fin_tool() -> dict:
    driver = lambda desc: {'type': 'object', 'properties': {  # noqa: E731
        'value': {'type': 'number', 'description': desc},
        'basis': {'type': 'string', 'description': 'Why this number: the reasoning or comparable it rests on. '
                                                   'A hypothesis, never a claimed result.'}},
        'required': ['value', 'basis']}
    return {
        'name': 'set_financial_assumptions',
        'description': 'The assumptions behind a 36-month financial model. SimiSI computes the projection.',
        'input_schema': {'type': 'object', 'properties': {
            'pricing': {'type': 'string', 'description': 'How the venture charges, in one sentence '
                                                         '(e.g. "per seat per month, billed monthly").'},
            'arpa_month_usd': driver('Average revenue per paying customer per month, USD. For one-off or '
                                     'annual pricing, the monthly equivalent.'),
            'customers_month1': driver('New paying customers won in month 1.'),
            'new_customer_growth_pct': driver('Monthly growth rate of new customers won, percent.'),
            'churn_pct_month': driver('Share of paying customers lost each month, percent.'),
            'gross_margin_pct': driver('Gross margin after direct costs (hosting, payment fees, delivery), percent.'),
            'cac_usd': driver('Sales and marketing cost to win one paying customer, USD.'),
            'fixed_costs': {'type': 'array', 'maxItems': 8, 'description': 'Monthly fixed costs (people, tools, '
                            'legal, rent), each from the month it starts.',
                            'items': {'type': 'object', 'properties': {
                                'item': {'type': 'string'},
                                'usd_month': {'type': 'number', 'minimum': 0},
                                'start_month': {'type': 'integer', 'minimum': 1, 'maximum': FIN_MONTHS},
                                'basis': {'type': 'string'}},
                                'required': ['item', 'usd_month', 'start_month']}},
            'risks': {'type': 'array', 'maxItems': 5, 'items': {'type': 'string'},
                      'description': 'The assumptions the model is most sensitive to, and what would show '
                                     'they are wrong.'},
        }, 'required': ['pricing'] + list(FIN_DRIVERS) + ['fixed_costs', 'risks']},
    }


def _clip(value, limit: int) -> str:
    """Like _clean, but cuts at a word boundary and marks the cut."""
    text = _clean(value, 100000)
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(' ', 1)[0].rstrip(' ,;:-')
    return cut + '\u2026'


def _fin_num(v, lo, hi, default=0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return lo if x != x else max(lo, min(hi, x))      # NaN -> lo


def fin_inputs(raw: dict) -> dict:
    """Clean, clamped model inputs (values and their stated basis)."""
    raw = raw if isinstance(raw, dict) else {}
    out = {'pricing': _clean(raw.get('pricing'), 300), 'drivers': {}, 'fixed_costs': [], 'risks': []}
    for key, (_label, _unit, lo, hi) in FIN_DRIVERS.items():
        d = raw.get(key) if isinstance(raw.get(key), dict) else {'value': raw.get(key)}
        out['drivers'][key] = {'value': _fin_num(d.get('value'), lo, hi, max(lo, 0.0)),
                               'basis': _clip(d.get('basis'), 600)}
    for c in (raw.get('fixed_costs') or [])[:8]:
        if isinstance(c, dict) and _clean(c.get('item'), 120):
            out['fixed_costs'].append({'item': _clean(c.get('item'), 120),
                                       'usd_month': _fin_num(c.get('usd_month'), 0.0, 1000000.0),
                                       'start_month': int(_fin_num(c.get('start_month'), 1, FIN_MONTHS, 1)),
                                       'basis': _clip(c.get('basis'), 400)})
    out['risks'] = [_clip(r, 400) for r in (raw.get('risks') or [])[:5] if _clean(r, 400)]
    return out


def fin_project(inputs: dict, mult: dict = None) -> list:
    """Month-by-month projection. Cash starts at 0, so the lowest cumulative
    cash is the funding the plan needs."""
    v = {k: d['value'] * (mult or {}).get(k, 1.0) for k, d in inputs['drivers'].items()}
    churn = min(1.0, max(0.0, v['churn_pct_month'] / 100.0))
    growth = v['new_customer_growth_pct'] / 100.0
    gm = min(1.0, max(0.0, v['gross_margin_pct'] / 100.0))
    rows, customers, cash = [], 0.0, 0.0
    for m in range(1, FIN_MONTHS + 1):
        new = v['customers_month1'] * ((1 + growth) ** (m - 1))
        customers = customers * (1 - churn) + new
        revenue = customers * v['arpa_month_usd']
        gross = revenue * gm
        sm = new * v['cac_usd']
        fixed = sum(c['usd_month'] for c in inputs['fixed_costs'] if c['start_month'] <= m)
        net = gross - sm - fixed
        cash += net
        rows.append({'month': m, 'new': new, 'customers': customers, 'revenue': revenue, 'gross': gross,
                     'sm': sm, 'fixed': fixed, 'net': net, 'cash': cash})
    return rows


def fin_summary(rows: list) -> dict:
    be = next((r['month'] for r in rows if r['net'] >= 0 and r['revenue'] > 0), None)
    return {'breakeven_month': be, 'funding_need': max(0.0, -min(r['cash'] for r in rows)),
            'y3_revenue': sum(r['revenue'] for r in rows[24:36])}


def _usd(x: float) -> str:
    x = round(x)
    return ('-$%s' if x < 0 else '$%s') % '{:,}'.format(abs(int(x)))


def _fin_value(key: str, value: float) -> str:
    unit = FIN_DRIVERS[key][1]
    if unit == 'usd':
        return '$%s' % ('{:,.2f}'.format(value) if value < 100 else '{:,}'.format(int(round(value))))
    if unit == 'pct':
        return '%g%%' % round(value, 2)
    return '%g' % round(value, 1)


def fin_markdown(name: str, inputs: dict) -> str:
    """The financial model document: assumptions, annual summary, unit
    economics, first 12 months and scenarios. All arithmetic is here."""
    rows = fin_project(inputs)
    base = fin_summary(rows)
    d = {k: x['value'] for k, x in inputs['drivers'].items()}
    gm = d['gross_margin_pct'] / 100.0
    L = ['## %s: financial model' % name, '',
         'A 36-month hypothesis model. SDVA chose the assumptions; SimiSI computed every figure from them. '
         'Nothing here is a result: each number holds only if its assumption does.', '',
         '**Pricing (assumption):** %s' % (inputs['pricing'] or 'not stated'), '',
         '### Assumptions', '', '| Driver | Value | Basis (hypothesis) |', '|---|---|---|']
    for key, (label, _u, _lo, _hi) in FIN_DRIVERS.items():
        L.append('| %s | %s | %s |' % (label, _fin_value(key, d[key]), (inputs['drivers'][key]['basis'] or '—')
                                       .replace('|', '/')))
    for c in inputs['fixed_costs']:
        L.append('| Fixed cost: %s (from month %d) | %s / month | %s |' % (
            c['item'].replace('|', '/'), c['start_month'], _usd(c['usd_month']), (c['basis'] or '—').replace('|', '/')))
    L += ['', '### Annual summary (base case)', '', '| | Year 1 | Year 2 | Year 3 |', '|---|---|---|---|']
    years = [rows[i * 12:(i + 1) * 12] for i in range(3)]
    line = lambda label, fn: L.append('| %s | %s |' % (label, ' | '.join(fn(y) for y in years)))  # noqa: E731
    line('Paying customers at year end', lambda y: '{:,}'.format(int(round(y[-1]['customers']))))
    line('Revenue', lambda y: _usd(sum(r['revenue'] for r in y)))
    line('Gross profit', lambda y: _usd(sum(r['gross'] for r in y)))
    line('Sales and marketing (CAC x new customers)', lambda y: _usd(sum(r['sm'] for r in y)))
    line('Fixed costs', lambda y: _usd(sum(r['fixed'] for r in y)))
    line('Net income (loss)', lambda y: _usd(sum(r['net'] for r in y)))
    line('Cash at year end (from zero)', lambda y: _usd(y[-1]['cash']))
    L += ['', '### Unit economics', '']
    margin_month = d['arpa_month_usd'] * gm
    churn = d['churn_pct_month'] / 100.0
    if churn > 0:
        ltv = margin_month / churn
        L.append('- Lifetime value (gross margin per month / churn): **%s**' % _usd(ltv))
        if d['cac_usd'] > 0:
            L.append('- Lifetime value to CAC: **%.1f : 1** (3 : 1 or better is the usual bar)' % (ltv / d['cac_usd']))
    else:
        L.append('- Lifetime value: not computed (the model assumes no churn, which is itself a risk)')
    if d['cac_usd'] > 0 and margin_month > 0:
        L.append('- Months to earn back CAC: **%.1f**' % (d['cac_usd'] / margin_month))
    L.append('- First month with a positive net result: **%s**' % ('month %d' % base['breakeven_month']
                                                                 if base['breakeven_month'] else 'not within 36 months'))
    L.append('- Funding needed (the lowest cash point in 36 months, starting from zero): **%s**'
             % _usd(base['funding_need']))
    L += ['', '### First 12 months (base case)', '',
          '| Month | New customers | Paying customers | Revenue | Net | Cash |', '|---|---|---|---|---|---|']
    for r in rows[:12]:
        L.append('| %d | %s | %s | %s | %s | %s |' % (r['month'], '{:,.1f}'.format(r['new']),
                                                    '{:,.1f}'.format(r['customers']), _usd(r['revenue']),
                                                    _usd(r['net']), _usd(r['cash'])))
    L += ['', '### Scenarios', '', '| Scenario | What changes | Year 3 revenue | Break-even | Funding needed |',
          '|---|---|---|---|---|']
    for label, what, mult in FIN_SCENARIOS:
        sm = fin_summary(fin_project(inputs, mult))
        L.append('| %s | %s | %s | %s | %s |' % (label, what, _usd(sm['y3_revenue']),
                                               'month %d' % sm['breakeven_month'] if sm['breakeven_month']
                                               else 'not within 36 months', _usd(sm['funding_need'])))
    if inputs['risks']:
        L += ['', '### What would change this model', ''] + ['- %s' % r for r in inputs['risks']]
    return '\n'.join(L) + '\n'


def add_financial_model(run, admin):
    """Admin action for ventures drafted before the financial model existed."""
    venture = venture_of(run)
    if venture is None:
        raise SdvaError('This run has no venture yet.')
    if venture.owner_user_id is not None:
        raise SdvaError('This venture has been sold; its documents belong to the buyer.')
    if run.status == 'running':
        raise SdvaError('Wait until the run stops at a gate or finishes.')
    art = draft_financial_model(run, actor=admin)
    _note(run, 'decision', 'Financial model v%d added by an admin.' % art.version, agent_key='sdva_draft', actor=admin)


def draft_financial_model(run, plan_text: str = '', actor=None):
    """One budgeted call for the assumptions, then the computed model, stored
    as the venture's financial_model artifact. Returns the artifact."""
    from app.services import founder_intake_service as fis
    venture = venture_of(run)
    if venture is None:
        raise SdvaError('This run has no venture yet.')
    if not plan_text:
        from app.services import founder_evaluation_service as fes
        from app.services.founder_intake_service import artifact_text
        cur = {a.kind: a for a in fes.current_artifacts(venture)}
        plan_text = artifact_text(cur['startup_plan']) if 'startup_plan' in cur else ''
    user = ('Venture: %s\nOne line: %s\nCustomer (hypothesis): %s\nArea: %s%s\n\nStartup plan (hypothesis):\n%s\n\n'
            'Set the assumptions for a 36-month financial model of this venture as a small team would run it. '
            'Be conservative and specific: realistic prices for this customer, a modest start, churn and costs '
            'a skeptical investor would accept. Give the basis for every number. Do not invent customers, '
            'traction or results. Call set_financial_assumptions.'
            % (run.idea_title, run.idea_summary, run.idea_customer, run.area,
               _market(run, '\n') + (' Use prices and costs typical there, converted to USD.' if _market(run) else ''),
               (plan_text or '')[:6000]))
    out = call(run, 'draft', SYSTEM_BASE, user, _fin_tool(), max_tokens=2000,
               what='Set the financial model assumptions')
    inputs = fin_inputs(out)
    text = fin_markdown(run.idea_title or venture.name, inputs)
    art = fis._store(venture, 'financial_model', ARTIFACT_HEADER + text, None,
                     filename='financial_model_sdva_v{version}.txt')
    base = fin_summary(fin_project(inputs))
    log(run, 'artifact', 'Financial model v%d computed: break-even %s, funding needed %s.'
        % (art.version, 'month %d' % base['breakeven_month'] if base['breakeven_month'] else 'not within 36 months',
           _usd(base['funding_need'])),
        data={'kind': 'financial_model', 'version': art.version, 'artifact_id': art.id, 'inputs': inputs},
        actor_user_id=getattr(actor, 'id', None))
    return art


# ---------------------------------------------------------------------------
# 3. Evaluate (the Founder Track evaluation, inside the budget)
# ---------------------------------------------------------------------------

EVAL_SYSTEM_CHARS = 7000      # the evaluation's system prompt and tool, for the estimate
EVAL_MAX_TOKENS = 2000


def evaluation_estimate(venture) -> tuple:
    from app.services import founder_evaluation_service as fes
    from app.services.founder_intake_service import artifact_text
    model = fes._model()
    tier = tier_of_model(model)
    total = 0.0
    arts = fes.current_artifacts(venture)
    for a in arts:
        chars = min(len(artifact_text(a) or ''), fes.MAX_DOC_CHARS) + EVAL_SYSTEM_CHARS
        usd, _t = estimate_usd(tier, chars, EVAL_MAX_TOKENS)
        total += usd * len(fes.DIMENSIONS)
    return total, model, len(arts) * len(fes.DIMENSIONS)


def _step_evaluate(run) -> bool:
    from app.models.founder import EvaluationFinding, EvaluationRun
    from app.services import founder_evaluation_service as fes
    from app.services import founder_team_service as fts
    db = _db()
    log(run, 'step_start', STEP_LABELS['evaluate'])
    venture = venture_of(run)
    est, model, calls = evaluation_estimate(venture)
    check_budget(run, est, 'Founder Track evaluation (%d checks)' % calls)
    if AI_CLIENT is not None and fes.AI_CLIENT is None:
        fes.AI_CLIENT = AI_CLIENT
    r, _created = fes._claim_run(venture, 'running')
    rid = r.id
    fes._execute(rid, None)
    db.session.expire_all()
    r = db.session.get(EvaluationRun, rid)
    usd = float(r.cost_cents or 0) / 100.0 if r is not None else 0.0
    add_spend(run, usd)
    tin = tout = None
    if r is not None and r.obs_run_id:
        try:
            from app.models.observability import AgentRun
            ar = db.session.get(AgentRun, r.obs_run_id)
            tin, tout = (ar.prompt_tokens, ar.completion_tokens) if ar is not None else (None, None)
        except Exception:
            tin = tout = None
    if r is None or r.status != 'done':
        why = fes.failure_for(venture, r)['message'] if r is not None else 'the run did not start'
        raise RuntimeError('the evaluation did not finish: %s' % why)
    n = EvaluationFinding.query.filter_by(evaluation_run_id=rid).count()
    log(run, 'model_call', 'Founder Track evaluation: %d checks, %d findings, score %s, $%.4f'
        % (calls, n, ('%.0f' % r.overall_score) if r.overall_score is not None else 'n/a', usd),
        model=model, tokens_in=tin, tokens_out=tout, cost_usd=usd, obs_run_id=r.obs_run_id,
        data={'evaluation_run_id': rid, 'findings': n, 'estimate_usd': round(est, 6)})
    fts.build(venture)
    _goto(run, 'assumptions')
    _step_done(run, 'evaluate')
    return True


# ---------------------------------------------------------------------------
# 4. Rank assumptions and the five outside forces
# ---------------------------------------------------------------------------

def _assumption_tool(methods: list) -> dict:
    force = {'type': 'object', 'properties': {
        'assessment': {'type': 'string', 'description': 'Two or three sentences, as a hypothesis.'},
        'risk': {'type': 'string', 'enum': ['low', 'medium', 'high']}}, 'required': ['assessment', 'risk']}
    return {
        'name': 'rank_assumptions',
        'description': 'The assumptions the venture depends on, and the five outside forces.',
        'input_schema': {'type': 'object', 'properties': {
            'assumptions': {'type': 'array', 'minItems': 3, 'maxItems': 10, 'items': {
                'type': 'object', 'properties': {
                    'category': {'type': 'string', 'enum': ['desirability', 'viability', 'feasibility']},
                    'statement': {'type': 'string', 'description': 'A testable statement.'},
                    'importance': {'type': 'integer', 'minimum': 1, 'maximum': 5,
                                   'description': 'How much the venture depends on it.'},
                    'uncertainty': {'type': 'integer', 'minimum': 1, 'maximum': 5,
                                    'description': 'How little is known about it.'},
                    'is_wtp': {'type': 'boolean', 'description': 'True if it is about willingness to pay.'},
                    'methods': {'type': 'array', 'items': {'type': 'string', 'enum': list(methods)},
                                'description': 'Test methods that could check it.'},
                }, 'required': ['category', 'statement', 'importance', 'uncertainty', 'is_wtp', 'methods']}},
            'forces': {'type': 'object', 'properties': {k: force for k, _l in FORCES},
                       'required': [k for k, _l in FORCES]},
            'pivot_change': {'type': 'string', 'description': 'On a pivot: what changes and why.'},
        }, 'required': ['assumptions', 'forces']},
    }


def _artifact_excerpt(venture, kinds=('exec_summary', 'startup_plan'), limit: int = 6000) -> str:
    from app.services import founder_evaluation_service as fes
    from app.services.founder_intake_service import artifact_text
    by = {a.kind: a for a in fes.current_artifacts(venture)}
    out = []
    for k in kinds:
        if k in by:
            out.append('<%s>\n%s\n</%s>' % (k, (artifact_text(by[k]) or '')[:limit // len(kinds)], k))
    return '\n'.join(out)


def _step_assumptions(run) -> bool:
    from app.models.founder import EvaluationFinding
    from app.models.sdva import SdvaAssumption
    db = _db()
    log(run, 'step_start', STEP_LABELS['assumptions'])
    venture = venture_of(run)
    methods = [m for m in _cfg('sdva_methods')]
    findings = (EvaluationFinding.query.filter_by(venture_id=venture.id, superseded_at=None)
                .filter(EvaluationFinding.ftype != 'strength').limit(15).all())
    failed = (SdvaAssumption.query.filter_by(sdva_run_id=run.id)
              .filter(SdvaAssumption.status.in_(('failed', 'inconclusive'))).all())
    pivot = ''
    if run.cycle > 1 and failed:
        pivot = ('\n\nThis is pivot %d. These assumptions failed or could not be shown in real tests; change the '
                 'venture so it no longer depends on them, say what changes in pivot_change, and rank the new '
                 'assumptions:\n%s' % (run.cycle - 1, '\n'.join('- %s (%s)' % (a.statement, a.status)
                                                              for a in failed)))
    user = ('Venture: %s. %s\nCustomer (hypothesis): %s%s\n\n%s\n\nOpen evaluation findings:\n%s%s\n\n'
            'List the assumptions the venture depends on (desirability, viability, feasibility; include at least '
            'one about willingness to pay) and assess the five outside forces: customers, competitors, suppliers '
            'and vendors, government, global environment. Call rank_assumptions.'
            % (run.idea_title, run.idea_summary or '', run.idea_customer or '',
               _market(run, '\n') + (' Assess the forces as they apply in this market.' if _market(run) else ''),
               _artifact_excerpt(venture),
               '\n'.join('- %s' % f.title for f in findings) or '- none', pivot))
    out = call(run, 'evaluate', SYSTEM_BASE, user, _assumption_tool(methods), max_tokens=3000,
               what='Rank assumptions and assess outside forces (cycle %d)' % run.cycle)
    rows = []
    for a in (out.get('assumptions') or [])[:10]:
        if not isinstance(a, dict) or not _clean(a.get('statement'), 2000):
            continue
        cat = a.get('category') if a.get('category') in SdvaAssumption.CATEGORIES else 'desirability'
        imp = max(1, min(5, int(a.get('importance') or 3)))
        unc = max(1, min(5, int(a.get('uncertainty') or 3)))
        ms = [m for m in (a.get('methods') or []) if m in methods] or list(methods)
        rows.append(SdvaAssumption(sdva_run_id=run.id, cycle=run.cycle, category=cat,
                                   statement=_clean(a.get('statement'), 2000), importance=imp, uncertainty=unc,
                                   is_wtp=bool(a.get('is_wtp')), methods=ms, status='untested', alpha=1.0,
                                   beta=1.0, created_at=_now()))
    if not rows:
        raise RuntimeError('the model returned no usable assumptions')
    cat_order = {'desirability': 0, 'viability': 1, 'feasibility': 2}
    rows.sort(key=lambda r: (-(r.importance * r.uncertainty), cat_order[r.category]))
    for i, r in enumerate(rows, 1):
        r.risk_rank = i
        db.session.add(r)
    forces = {}
    for k, label in FORCES:
        f = (out.get('forces') or {}).get(k) or {}
        forces[k] = {'label': label, 'assessment': _clean(f.get('assessment'), 1200) or 'Not assessed.',
                     'risk': f.get('risk') if f.get('risk') in ('low', 'medium', 'high') else 'medium'}
    run.forces = forces
    if run.cycle > 1 and _clean(out.get('pivot_change'), 1500):
        run.idea_summary = _clean('%s (Pivot %d: %s)' % (run.idea_summary or '', run.cycle - 1,
                                                         _clean(out.get('pivot_change'), 1200)), 4000)
    db.session.commit()
    _note(run, 'decision', 'Ranked %d assumptions; riskiest: "%s".' % (len(rows), rows[0].statement[:200]),
          agent_key='sdva_assumptions', count=len(rows))
    _goto(run, 'team' if run.cycle == 1 else 'kill_rules')
    _step_done(run, 'assumptions')
    return True


# ---------------------------------------------------------------------------
# 5. Design the agent team (and the human roles a buyer fills)
# ---------------------------------------------------------------------------

def _roles_tool() -> dict:
    return {'name': 'human_roles', 'description': 'The human roles a buyer should fill.',
            'input_schema': {'type': 'object', 'properties': {'roles': {
                'type': 'array', 'minItems': 1, 'maxItems': 6, 'items': {'type': 'object', 'properties': {
                    'title': {'type': 'string'}, 'layer': {'type': 'integer', 'minimum': 1, 'maximum': 5},
                    'why': {'type': 'string', 'description': 'One sentence: what the agents cannot do.'}},
                    'required': ['title', 'layer', 'why']}}}, 'required': ['roles']}}


def _step_team(run) -> bool:
    from app.models.founder import AgentBlueprint
    from app.services import founder_orchestrator as fo
    from app.services import founder_registry
    from app.services import founder_team_service as fts
    db = _db()
    log(run, 'step_start', STEP_LABELS['team'])
    venture = venture_of(run)
    if not fts.blueprints(venture):
        fts.build(venture)
    accepted = 0
    for bp in AgentBlueprint.query.filter_by(venture_id=venture.id, status='recommended').all():
        bp.status = 'accepted'
        accepted += 1
    db.session.commit()
    try:
        fo.build_plan(venture)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        log(run, 'warning', 'Plan not built yet: %s' % exc)
    bps = AgentBlueprint.query.filter_by(venture_id=venture.id, status='accepted').all()
    team = []
    for bp in bps:
        try:
            team.append('L%d %s' % (bp.layer, founder_registry.get(bp.agent_key).get('label') or bp.agent_key))
        except Exception:
            team.append('L%d %s' % (bp.layer, bp.agent_key))
    user = ('Venture: %s. %s\nAgent team (five Founder Track layers):\n%s\n\nName the human roles a buyer '
            'should fill: the work these agents cannot do. Call human_roles.'
            % (run.idea_title, run.idea_summary or '', '\n'.join('- ' + t for t in team) or '- none yet'))
    out = call(run, 'scan', SYSTEM_BASE, user, _roles_tool(), max_tokens=1000, what='Name the human roles')
    roles = [{'title': _clean(r.get('title'), 120), 'layer': max(1, min(5, int(r.get('layer') or 1))),
              'why': _clean(r.get('why'), 400)} for r in (out.get('roles') or []) if isinstance(r, dict)
             and _clean(r.get('title'), 120)]
    run.human_roles = roles
    db.session.commit()
    _note(run, 'decision', 'Team: %d agents accepted; %d human roles for a buyer.' % (len(bps), len(roles)),
          agent_key='sdva_team', agents=len(bps))
    _goto(run, 'kill_rules')
    _step_done(run, 'team')
    return True


# ---------------------------------------------------------------------------
# 6. Kill rules: the cheapest test of the riskiest assumption, written first
# ---------------------------------------------------------------------------

def _test_tool(method: str) -> dict:
    content = {
        'landing_page': {'headline': {'type': 'string'}, 'subheadline': {'type': 'string'},
                         'bullets': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 4},
                         'cta': {'type': 'string', 'description': 'Button text for leaving an email.'}},
        'organic_post': {'channel': {'type': 'string', 'description': 'Where the admin posts it.'},
                         'text': {'type': 'string', 'description': 'The exact post.'}},
        'interviews': {'audience': {'type': 'string'},
                       'questions': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 10},
                       'success_signal': {'type': 'string'}},
        'outreach': {'audience': {'type': 'string'}, 'subject': {'type': 'string'},
                     'body': {'type': 'string', 'description': 'The exact message.'}},
    }[method]
    return {'name': 'design_test', 'description': 'The test and its kill and pivot thresholds.',
            'input_schema': {'type': 'object', 'properties': {
                'metric': {'type': 'string', 'description': 'What counts as a success, in one sentence.'},
                'min_sample': {'type': 'integer', 'minimum': 1},
                'kill_below_pct': {'type': 'number', 'minimum': 0, 'maximum': 100,
                                   'description': 'Success rate below which the idea is killed.'},
                'persevere_at_pct': {'type': 'number', 'minimum': 0, 'maximum': 100,
                                     'description': 'Success rate at or above which the assumption passes. '
                                                    'Between the two: pivot.'},
                'content': {'type': 'object', 'properties': content, 'required': list(content)},
            }, 'required': ['metric', 'min_sample', 'kill_below_pct', 'persevere_at_pct', 'content']}}


def _methods_tried(run, assumption_id: str) -> set:
    from app.models.sdva import SdvaKillRule
    return {r.method for r in SdvaKillRule.query.filter_by(sdva_run_id=run.id, assumption_id=assumption_id).all()}


def next_test(run, consume: bool = False):
    """(assumption, method) for the riskiest untested assumption of the cycle
    and the cheapest method not yet tried for it, or (None, None). A test an
    admin chose when reopening the run comes first (``consume`` clears it)."""
    from app.models.sdva import SdvaAssumption
    forced = (run.discovery or {}).get('next_test') if isinstance(run.discovery, dict) else None
    if isinstance(forced, dict):
        fa = _db().session.get(SdvaAssumption, forced.get('assumption_id') or '-')
        if fa is not None and fa.sdva_run_id == run.id and forced.get('method') in METHOD_LABELS:
            if consume:
                run.discovery = {k: v for k, v in run.discovery.items() if k != 'next_test'}
                _db().session.commit()
            return fa, forced['method']
    allowed = [m for m in METHOD_COST_ORDER if m in _cfg('sdva_methods')]
    for a in (SdvaAssumption.query.filter_by(sdva_run_id=run.id, cycle=run.cycle)
              .filter(SdvaAssumption.status.in_(('untested', 'inconclusive')))
              .order_by(SdvaAssumption.risk_rank).all()):
        tried = _methods_tried(run, a.id)
        fits = [m for m in allowed if m in (a.methods or allowed) and m not in tried] or \
               [m for m in allowed if m not in tried]
        if fits:
            return a, fits[0]
    return None, None


def _clean_content(method: str, c: dict) -> dict:
    c = c if isinstance(c, dict) else {}
    if method == 'landing_page':
        return {'headline': _clean(c.get('headline'), 160), 'subheadline': _clean(c.get('subheadline'), 400),
                'bullets': [_clean(b, 200) for b in (c.get('bullets') or []) if _clean(b, 200)][:4],
                'cta': _clean(c.get('cta'), 60) or 'Tell me when it is ready'}
    if method == 'organic_post':
        return {'channel': _clean(c.get('channel'), 120), 'text': str(c.get('text') or '').strip()[:3000]}
    if method == 'interviews':
        return {'audience': _clean(c.get('audience'), 300),
                'questions': [_clean(q, 300) for q in (c.get('questions') or []) if _clean(q, 300)][:10],
                'success_signal': _clean(c.get('success_signal'), 400)}
    return {'audience': _clean(c.get('audience'), 300), 'subject': _clean(c.get('subject'), 200),
            'body': str(c.get('body') or '').strip()[:4000]}


def _step_kill_rules(run) -> bool:
    from app.models.sdva import SdvaApproval, SdvaKillRule
    db = _db()
    log(run, 'step_start', STEP_LABELS['kill_rules'])
    a, method = next_test(run, consume=True)
    if a is None:
        _note(run, 'decision', 'No untested assumption is left in this cycle; giving the verdict from the '
                               'evidence so far.', agent_key='sdva_kill_rules')
        _goto(run, 'verdict')
        return True
    user = ('Venture: %s. %s\nCustomer (hypothesis): %s%s\nRiskiest untested assumption (%s): %s\nTest method: '
            '%s.\n\nDesign the cheapest real test of this assumption with this method, and write the thresholds '
            'BEFORE the test runs: the success metric, the minimum sample, the success rate below which the idea '
            'is killed and the rate at or above which the assumption passes. The admin reviews the exact '
            'content before anything is shown to anyone. %s Call design_test.'
            % (run.idea_title, run.idea_summary or '', run.idea_customer or '',
               _market(run, '\n') + (' Reach people in this market.' if _market(run) else ''),
               a.category, a.statement, METHOD_LABELS[method],
               'A landing page must describe the product honestly as not built yet; it only collects emails.'
               if method == 'landing_page' else ''))
    out = call(run, 'draft', SYSTEM_BASE, user, _test_tool(method), max_tokens=1800,
               what='Design the %s test and its kill rule' % METHOD_LABELS[method].lower())
    floor = int(_cfg('sdva_min_sample'))
    min_sample = max(floor, int(out.get('min_sample') or floor))
    kill = max(0.0, min(100.0, float(out.get('kill_below_pct') or 0)))
    persevere = max(kill + 0.1, min(100.0, float(out.get('persevere_at_pct') or kill + 0.1)))
    rule = SdvaKillRule(sdva_run_id=run.id, assumption_id=a.id, cycle=run.cycle, method=method,
                        metric=_clean(out.get('metric'), 200) or 'Share of people who respond positively',
                        min_sample=min_sample, kill_below_pct=round(kill, 2), persevere_at_pct=round(persevere, 2),
                        test_content=_clean_content(method, out.get('content')), status='draft', created_at=_now())
    db.session.add(rule)
    db.session.flush()
    a.status = 'testing'
    approval = SdvaApproval(sdva_run_id=run.id, kind=method, kill_rule_id=rule.id, status='pending',
                            payload={'assumption': a.statement, 'method': method, 'metric': rule.metric,
                                     'min_sample': rule.min_sample, 'kill_below_pct': rule.kill_below_pct,
                                     'persevere_at_pct': rule.persevere_at_pct, 'content': rule.test_content},
                            created_at=_now())
    db.session.add(approval)
    run.step, run.status = 'test', 'awaiting_approval'
    db.session.commit()
    _note(run, 'gate', 'Approval needed: %s test of "%s". Kill below %.1f%%, pass at %.1f%%, minimum sample %d.'
          % (METHOD_LABELS[method], a.statement[:160], rule.kill_below_pct, rule.persevere_at_pct,
             rule.min_sample), agent_key='sdva_gate', approval_id=approval.id, kill_rule_id=rule.id)
    return False


# ---------------------------------------------------------------------------
# Approval gates
# ---------------------------------------------------------------------------

def site_url(path: str) -> str:
    try:
        from flask import request
        return request.url_root.rstrip('/') + path
    except Exception:
        from flask import current_app
        return (current_app.config.get('SITE_URL') or 'https://simisi.io').rstrip('/') + path


def landing_url(rule) -> str:
    return site_url('/try/%s' % rule.public_token) if rule.public_token else ''


def decide(approval, approve: bool, admin, note: str = '', publish: dict = None) -> dict:
    """Approve or reject a pending gate. Approving a test locks its kill rule
    and starts the test; approving publish lists the venture."""
    from app.models.sdva import SdvaApproval, SdvaAssumption, SdvaKillRule
    db = _db()
    run = get_run(approval.sdva_run_id)
    if approval.status != 'pending':
        raise SdvaError('This approval was already decided.')
    if approval.kind == 'publish' and approve:
        do_publish(run, admin, **(publish or {}))      # raises before the approval is marked
    n = (SdvaApproval.query.filter_by(id=approval.id, status='pending')
         .update({'status': 'approved' if approve else 'rejected', 'decided_by': getattr(admin, 'id', None),
                  'decided_at': _now(), 'note': _clean(note, 1000) or None}, synchronize_session=False))
    if n != 1:
        db.session.rollback()
        raise SdvaError('This approval was already decided.')
    if approval.kind == 'publish':
        db.session.commit()
        if not approve:
            _finish(run, 'incomplete', run.verdict or 'persevere',
                    'Publishing was rejected by an admin%s.' % (': ' + _clean(note, 300) if note else ''))
        _note(run, 'gate', 'Publish %s by an admin.' % ('approved' if approve else 'rejected'),
              agent_key='sdva_gate', actor=admin, approval_id=approval.id)
        _audit('sdva_publish_%s' % ('approved' if approve else 'rejected'), admin, run, approval=approval.id)
        return {'ok': True}
    rule = db.session.get(SdvaKillRule, approval.kill_rule_id)
    a = db.session.get(SdvaAssumption, rule.assumption_id)
    now = _now()
    out = {'ok': True}
    if approve:
        rule.status, rule.locked_at, rule.test_started_at = 'locked', now, now
        if rule.method == 'landing_page':
            rule.public_token = secrets.token_urlsafe(18)
        run.status = 'testing'
        db.session.commit()
        out['landing_url'] = landing_url(rule)
        _note(run, 'gate', 'Approved: %s test. Kill rule locked (kill below %.1f%%, pass at %.1f%%, n >= %d).%s'
              % (METHOD_LABELS[rule.method], rule.kill_below_pct, rule.persevere_at_pct, rule.min_sample,
                 (' Live at ' + out['landing_url']) if out.get('landing_url') else
                 ' The admin runs it and records the results.'),
              agent_key='sdva_gate', actor=admin, approval_id=approval.id, kill_rule_id=rule.id)
    else:
        rule.status = 'void'
        a.status = 'untested'
        run.status, run.step = 'running', 'kill_rules'
        db.session.commit()
        _note(run, 'gate', 'Rejected: %s test%s. SDVA designs another test.'
              % (METHOD_LABELS[rule.method], (' (' + _clean(note, 200) + ')') if note else ''),
              agent_key='sdva_gate', actor=admin, approval_id=approval.id)
    _audit('sdva_gate_%s' % ('approved' if approve else 'rejected'), admin, run, approval=approval.id,
           kind=approval.kind, payload=approval.payload)
    if not approve:
        spawn(run.id)
    return out


# ---------------------------------------------------------------------------
# Evidence ledger (append-only) and tests
# ---------------------------------------------------------------------------

def current_evidence(run, assumption_id: str = None, kill_rule_id: str = None) -> list:
    """Ledger rows not superseded by a later correction."""
    from app.models.sdva import SdvaEvidence
    rows = SdvaEvidence.query.filter_by(sdva_run_id=run.id).order_by(SdvaEvidence.created_at).all()
    replaced = {r.supersedes_id for r in rows if r.supersedes_id}
    out = [r for r in rows if r.id not in replaced]
    if assumption_id:
        out = [r for r in out if r.assumption_id == assumption_id]
    if kill_rule_id:
        out = [r for r in out if r.kill_rule_id == kill_rule_id]
    return out


def _parse_date(raw) -> date:
    if isinstance(raw, date):
        return raw
    try:
        return datetime.strptime(str(raw or '').strip(), '%Y-%m-%d').date()
    except ValueError:
        return datetime.utcnow().date()


def record_evidence(run, admin, kill_rule_id: str, sample_size, successes, result: str, source: str,
                    observed_on=None, supersedes_id: str = None, close: bool = True):
    """An admin-gathered ledger entry (aggregates only; no personal data). With
    close, the test ends and the run goes on to the verdict."""
    from app.models.sdva import SdvaEvidence, SdvaKillRule
    db = _db()
    rule = db.session.get(SdvaKillRule, kill_rule_id or '-')
    if rule is None or rule.sdva_run_id != run.id or rule.status not in ('locked', 'evaluated'):
        raise SdvaError('Pick a test whose kill rule is locked.', 400)
    try:
        n, k = int(sample_size), int(successes)
    except (TypeError, ValueError):
        raise SdvaError('Sample size and successes must be whole numbers.', 400)
    if n < 1 or k < 0 or k > n:
        raise SdvaError('Successes must be between 0 and the sample size, and the sample at least 1.', 400)
    result, source = _clean(result, 2000), _clean(source, 500)
    if not result or not source:
        raise SdvaError('Describe the result and where it came from (a link or a description).', 400)
    if supersedes_id:
        old = db.session.get(SdvaEvidence, supersedes_id)
        if old is None or old.sdva_run_id != run.id:
            raise SdvaError('The entry being corrected is not in this run.', 400)
    row = SdvaEvidence(sdva_run_id=run.id, assumption_id=rule.assumption_id, kill_rule_id=rule.id,
                       method=rule.method, sample_size=n, successes=k, result=result, source=source,
                       observed_on=_parse_date(observed_on), gathered_by='admin', recorded_by=getattr(admin, 'id', None),
                       supersedes_id=supersedes_id or None, created_at=_now())
    db.session.add(row)
    db.session.commit()
    _note(run, 'evidence', '%s: %d of %d (%.1f%%) recorded by an admin%s.'
          % (METHOD_LABELS[rule.method], k, n, row.rate_pct, ' (correction)' if supersedes_id else ''),
          agent_key='sdva_evidence', actor=admin, evidence_id=row.id)
    _audit('sdva_evidence_recorded', admin, run, evidence=row.id, sample=n, successes=k,
           supersedes=supersedes_id or None)
    if close and rule.test_closed_at is None and run.status == 'testing':
        rule.test_closed_at = _now()
        run.status, run.step = 'running', 'verdict'
        db.session.commit()
        log(run, 'status', 'Test closed; giving the verdict.', actor_user_id=getattr(admin, 'id', None))
        spawn(run.id)
    return row


def rule_for_token(token: str):
    from app.models.sdva import SdvaKillRule
    if not token:
        return None
    rule = SdvaKillRule.query.filter_by(public_token=token).first()
    if rule is None or rule.method != 'landing_page' or rule.status not in ('locked', 'evaluated'):
        return None
    return rule


def landing_open(rule) -> bool:
    if rule is None or rule.test_closed_at is not None:
        return False
    run = get_run(rule.sdva_run_id)
    return run is not None and run.status == 'testing'


def landing_counts(rule) -> dict:
    from app.models.sdva import SdvaTestEvent
    db = _db()
    visitors = (db.session.query(SdvaTestEvent.visitor_hash).filter_by(kill_rule_id=rule.id, kind='visit')
                .distinct().count())
    signups = (db.session.query(SdvaTestEvent.visitor_hash).filter_by(kill_rule_id=rule.id, kind='signup')
               .distinct().count())
    return {'visitors': visitors, 'signups': min(signups, visitors) if visitors else signups}


def landing_visit(rule, visitor_hash: str) -> None:
    from app.models.sdva import SdvaTestEvent
    db = _db()
    if not landing_open(rule):
        return
    if SdvaTestEvent.query.filter_by(kill_rule_id=rule.id, kind='visit', visitor_hash=visitor_hash).first():
        return
    db.session.add(SdvaTestEvent(sdva_run_id=rule.sdva_run_id, kill_rule_id=rule.id, kind='visit',
                                 visitor_hash=visitor_hash, created_at=_now()))
    db.session.commit()
    _maybe_close_landing(rule)


_EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$')


def landing_signup(rule, visitor_hash: str, email: str) -> bool:
    """Record a sign-up (one per visitor). False for a bad email or a closed test."""
    from app.models.sdva import SdvaTestEvent
    db = _db()
    email = (email or '').strip().lower()[:255]
    if not landing_open(rule) or not _EMAIL_RE.match(email):
        return False
    landing_visit(rule, visitor_hash)
    if SdvaTestEvent.query.filter_by(kill_rule_id=rule.id, kind='signup', visitor_hash=visitor_hash).first():
        return True
    if SdvaTestEvent.query.filter_by(kill_rule_id=rule.id, kind='signup', email=email).first():
        return True
    db.session.add(SdvaTestEvent(sdva_run_id=rule.sdva_run_id, kill_rule_id=rule.id, kind='signup',
                                 visitor_hash=visitor_hash, email=email, created_at=_now()))
    db.session.commit()
    return True


def _maybe_close_landing(rule) -> None:
    if landing_counts(rule)['visitors'] >= int(rule.min_sample):
        close_landing(rule, reason='the minimum sample was reached')


def close_landing(rule, actor=None, reason: str = 'closed') -> bool:
    """Close a landing-page test: its counts become a ledger entry (gathered by
    SDVA from real visitors) and the run goes on to the verdict."""
    from app.models.sdva import SdvaEvidence, SdvaKillRule
    db = _db()
    n = (SdvaKillRule.query.filter(SdvaKillRule.id == rule.id, SdvaKillRule.test_closed_at.is_(None))
         .update({'test_closed_at': _now()}, synchronize_session=False))
    db.session.commit()
    if n != 1:
        return False
    run = get_run(rule.sdva_run_id)
    c = landing_counts(rule)
    if c['visitors'] > 0:
        row = SdvaEvidence(sdva_run_id=run.id, assumption_id=rule.assumption_id, kill_rule_id=rule.id,
                           method='landing_page', sample_size=c['visitors'], successes=c['signups'],
                           result='%d of %d unique visitors left their email (%.1f%%).'
                                  % (c['signups'], c['visitors'], 100.0 * c['signups'] / c['visitors']),
                           source='%s (SimiSI concept-test page; unique visitors counted by hashed address)'
                                  % landing_url(rule),
                           observed_on=datetime.utcnow().date(), gathered_by='sdva', recorded_by=None,
                           created_at=_now())
        db.session.add(row)
        db.session.commit()
        _note(run, 'evidence', 'Landing page closed (%s): %d of %d visitors signed up.'
              % (reason, c['signups'], c['visitors']), agent_key='sdva_evidence', actor=actor,
              evidence_id=row.id)
    else:
        _note(run, 'evidence', 'Landing page closed (%s) with no visitors; nothing recorded.' % reason,
              agent_key='sdva_evidence', actor=actor)
    if run.status == 'testing':
        run.status, run.step = 'running', 'verdict'
        db.session.commit()
        spawn(run.id)
    return True


def close_expired_tests() -> int:
    """cron: close landing tests open longer than the test window."""
    from app.models.sdva import SdvaKillRule
    cutoff = _now() - timedelta(days=int(_cfg('sdva_landing_days')))
    n = 0
    for r in SdvaKillRule.query.filter(SdvaKillRule.method == 'landing_page', SdvaKillRule.status == 'locked',
                                       SdvaKillRule.test_closed_at.is_(None),
                                       SdvaKillRule.test_started_at < cutoff).all():
        if close_landing(r, reason='the test window ended'):
            n += 1
    return n


def purge_personal_data() -> int:
    """cron: delete landing-page events (sign-up emails) past the retention period."""
    from app.models.sdva import SdvaTestEvent
    cutoff = _now() - timedelta(days=int(_cfg('sdva_retention_days')))
    n = SdvaTestEvent.query.filter(SdvaTestEvent.created_at < cutoff).delete(synchronize_session=False)
    _db().session.commit()
    if n:
        from app.models.audit_log import AuditLog
        AuditLog.log('sdva_personal_data_purged', metadata={'rows': n, 'before': cutoff.isoformat()})
        _db().session.commit()
    return n


# ---------------------------------------------------------------------------
# Evidence tiers
# ---------------------------------------------------------------------------

def _assumption_sample(run, a) -> tuple:
    rows = current_evidence(run, assumption_id=a.id)
    return sum(r.sample_size for r in rows), sum(r.successes for r in rows)


def compute_tier(run) -> str:
    """Assumptions only -> Early signal (a top-ranked assumption passed on a
    real sample) -> Validated (every top-ranked assumption passed, willingness
    to pay included), with the sample sizes from the settings."""
    from app.models.sdva import SdvaAssumption
    top_n = int(_cfg('sdva_top_assumptions'))
    early_n, valid_n = int(_cfg('sdva_early_signal_sample')), int(_cfg('sdva_validated_sample'))
    rows = (SdvaAssumption.query.filter_by(sdva_run_id=run.id, cycle=run.cycle)
            .order_by(SdvaAssumption.risk_rank).all())
    top = rows[:top_n]
    passed = [(a, _assumption_sample(run, a)[0]) for a in rows if a.status == 'passed']
    if not passed:
        return 'assumptions'
    top_ids = {a.id for a in top}
    wtp_ok = any(a.is_wtp and n >= valid_n for a, n in passed)
    if top and all(a.status == 'passed' and _assumption_sample(run, a)[0] >= valid_n for a in top) and wtp_ok:
        return 'validated'
    if any(a.id in top_ids and n >= early_n for a, n in passed):
        return 'early_signal'
    return 'assumptions'


def tier_report(run) -> dict:
    """Why the run is at its tier: each rule, met or not, and the assumption
    that decides it, so an admin knows what evidence is still missing."""
    from app.models.sdva import SdvaAssumption
    top_n = int(_cfg('sdva_top_assumptions'))
    early_n, valid_n = int(_cfg('sdva_early_signal_sample')), int(_cfg('sdva_validated_sample'))
    rows = (SdvaAssumption.query.filter_by(sdva_run_id=run.id, cycle=run.cycle)
            .order_by(SdvaAssumption.risk_rank).all())
    items = []
    for i, a in enumerate(rows):
        n, k = _assumption_sample(run, a)
        items.append({'id': a.id, 'rank': a.risk_rank, 'statement': a.statement, 'status': a.status,
                      'top': i < top_n, 'is_wtp': bool(a.is_wtp), 'sample': n, 'successes': k,
                      'rate': round(100.0 * k / n, 1) if n else None})
    top = [x for x in items if x['top']]
    early_ok = any(x['status'] == 'passed' and x['sample'] >= early_n for x in top)
    if early_ok:
        x = next(x for x in top if x['status'] == 'passed' and x['sample'] >= early_n)
        early_why = 'Assumption #%d passed on a sample of %d.' % (x['rank'], x['sample'])
    else:
        why = []
        for x in items:
            if x['status'] == 'passed' and not x['top']:
                why.append('#%d passed on %d, but only the top %d count.' % (x['rank'], x['sample'], top_n))
            elif x['status'] == 'passed' and x['sample'] < early_n:
                why.append('#%d passed on %d; the sample needs at least %d.' % (x['rank'], x['sample'], early_n))
        early_why = ' '.join(why) or 'No top-%d assumption has passed a test yet.' % top_n
    wtp = [x for x in items if x['is_wtp']]
    valid_ok = bool(top) and all(x['status'] == 'passed' and x['sample'] >= valid_n for x in top) and \
        any(x['status'] == 'passed' and x['sample'] >= valid_n for x in wtp)
    missing = ['#%d (%s, sample %d)' % (x['rank'], x['status'], x['sample']) for x in top
               if not (x['status'] == 'passed' and x['sample'] >= valid_n)]
    valid_why = 'Every top-%d assumption passed on %d or more, willingness to pay included.' % (top_n, valid_n) \
        if valid_ok else ('Still needed: %s.' % ', '.join(missing) if missing else
                          'A willingness-to-pay assumption must pass on %d or more.' % valid_n)
    return {'tier': compute_tier(run), 'needed': _cfg('sdva_min_publish_tier'),
            'needed_label': TIER_LABELS[_cfg('sdva_min_publish_tier')],
            'rules': [{'tier': 'early_signal', 'label': TIER_LABELS['early_signal'], 'met': early_ok,
                       'rule': 'A top-%d assumption passes its test on a sample of %d or more.' % (top_n, early_n),
                       'why': early_why},
                      {'tier': 'validated', 'label': TIER_LABELS['validated'], 'met': valid_ok,
                       'rule': 'Every top-%d assumption passes on %d or more, willingness to pay included.'
                               % (top_n, valid_n), 'why': valid_why}],
            'assumptions': items}


REOPEN_MODES = {'test': 'kill_rules', 'verdict': 'verdict'}


def reopen(run, admin, mode: str, reason: str, assumption_id: str = None, method: str = None,
           add_budget_usd=None):
    """Rerun the evidence sections of a run that ended Incomplete: a new test
    (design, approval, run, verdict, publish gate) or a fresh verdict from the
    evidence already recorded. Earlier evidence and documents stay."""
    from app.models.sdva import SdvaAssumption
    if run.status != 'incomplete':
        raise SdvaError('Only a run that ended Incomplete can be reopened.')
    if mode not in REOPEN_MODES:
        raise SdvaError('Choose what to rerun: a new test, or the verdict.', 400)
    reason = _clean(reason, 1000)
    if not reason:
        raise SdvaError('Give a reason; it is logged.', 400)
    venture = venture_of(run)
    if venture is None or venture.owner_user_id is not None:
        raise SdvaError('This venture is not SimiSI\'s to rerun.')
    if executing_count() >= int(_cfg('sdva_max_concurrent')):
        raise SdvaError('Too many runs are executing; the limit is %d.' % int(_cfg('sdva_max_concurrent')))
    try:
        add = float(add_budget_usd or 0)
    except (TypeError, ValueError):
        raise SdvaError('Extra budget must be a number.', 400)
    cap = float(_cfg('sdva_budget_usd'))
    if not (0 <= add <= cap):
        raise SdvaError('Extra budget must be between $0 and $%.2f.' % cap, 400)
    budget = float(run.budget_usd or 0) + add
    if float(run.spent_usd or 0) >= budget - 0.01:
        raise SdvaError('The budget is spent. Add extra budget to rerun.', 400)
    chosen = None
    if mode == 'test':
        a = _db().session.get(SdvaAssumption, assumption_id or '-')
        if a is None or a.sdva_run_id != run.id or a.cycle != run.cycle:
            raise SdvaError('Pick an assumption from this cycle.', 400)
        allowed = [m for m in METHOD_COST_ORDER if m in _cfg('sdva_methods')]
        if method not in allowed:
            raise SdvaError('Pick one of the allowed methods: %s.' % ', '.join(METHOD_LABELS[m] for m in allowed), 400)
        chosen = {'assumption_id': a.id, 'method': method}
        run.discovery = dict(run.discovery or {}, next_test=chosen)
    run.budget_usd = budget
    run.status, run.step = 'running', REOPEN_MODES[mode]
    run.finished_at = run.verdict = run.verdict_reason = run.error = run.worker_token = None
    _db().session.commit()
    what = ('a new %s test of assumption #%d' % (METHOD_LABELS[method], a.risk_rank)) if mode == 'test' \
        else 'the verdict from the evidence recorded'
    _note(run, 'override', 'Reopened by an admin to rerun %s%s. Reason: %s'
          % (what, (' (+$%.2f budget)' % add) if add else '', reason), agent_key='sdva_control', actor=admin)
    _audit('sdva_run_reopened', admin, run, mode=mode, reason=reason, add_budget_usd=add, next_test=chosen)
    spawn(run.id)
    return get_run(run.id)


# ---------------------------------------------------------------------------
# 7. Verdict (from the locked rule and the evidence; the model only explains)
# ---------------------------------------------------------------------------

def _verdict_tool() -> dict:
    return {'name': 'explain_verdict', 'description': 'Explain the verdict in plain words.',
            'input_schema': {'type': 'object', 'properties': {'explanation': {
                'type': 'string', 'description': 'Three sentences at most. Cite only the evidence given.'}},
                'required': ['explanation']}}


def judge(rule, rows) -> tuple:
    """(outcome, rate_pct, sample): outcome is pass | pivot | kill | short."""
    n = sum(r.sample_size for r in rows)
    k = sum(r.successes for r in rows)
    rate = 100.0 * k / n if n else 0.0
    if n < int(rule.min_sample):
        return 'short', rate, n
    if rate < float(rule.kill_below_pct):
        return 'kill', rate, n
    if rate < float(rule.persevere_at_pct):
        return 'pivot', rate, n
    return 'pass', rate, n


def _explain(run, verdict: str, facts: str) -> str:
    try:
        out = call(run, 'verdict', SYSTEM_BASE, 'Verdict: %s.\nEvidence and locked rule:\n%s\n\nExplain the '
                                                'verdict. Call explain_verdict.' % (verdict, facts),
                   _verdict_tool(), max_tokens=400, what='Explain the verdict')
        return _clean(out.get('explanation'), 1500) or facts
    except BudgetExhausted:
        return facts


def _step_verdict(run) -> bool:
    from app.models.sdva import SdvaAssumption, SdvaKillRule
    db = _db()
    log(run, 'step_start', STEP_LABELS['verdict'])
    rule = (SdvaKillRule.query.filter_by(sdva_run_id=run.id, status='locked')
            .filter(SdvaKillRule.test_closed_at.isnot(None)).order_by(SdvaKillRule.created_at.desc()).first())
    if rule is None:
        return _verdict_from_tier(run, 'every test in this cycle is done')
    a = db.session.get(SdvaAssumption, rule.assumption_id)
    rows = current_evidence(run, kill_rule_id=rule.id)
    outcome, rate, n = judge(rule, rows)
    all_rows = current_evidence(run, assumption_id=a.id)
    a.alpha = 1.0 + sum(r.successes for r in all_rows)          # Bayesian update from evidence only
    a.beta = 1.0 + sum(r.sample_size - r.successes for r in all_rows)
    a.status = {'pass': 'passed', 'kill': 'failed', 'pivot': 'failed', 'short': 'inconclusive'}[outcome]
    rule.status = 'evaluated'
    run.evidence_tier = compute_tier(run)
    db.session.commit()
    facts = ('Assumption: %s\nMethod: %s. Locked rule: kill below %.1f%%, pass at %.1f%%, minimum sample %d.\n'
             'Result: %.1f%% on a sample of %d. Confidence the assumption holds: %.0f%%.'
             % (a.statement, METHOD_LABELS[rule.method], rule.kill_below_pct, rule.persevere_at_pct,
                rule.min_sample, rate, n, 100 * a.confidence))
    _note(run, 'decision', 'Test result: %s (%.1f%% of %d; rule: kill < %.1f%%, pass >= %.1f%%). Tier: %s.'
          % ({'pass': 'passed', 'kill': 'below the kill line', 'pivot': 'between the lines',
              'short': 'sample too small'}[outcome], rate, n, rule.kill_below_pct, rule.persevere_at_pct,
             TIER_LABELS[run.evidence_tier]), agent_key='sdva_verdict', outcome=outcome)
    if outcome == 'kill':
        return _apply_verdict(run, 'kill', _explain(run, 'kill', facts))
    if outcome == 'pivot':
        return _apply_verdict(run, 'pivot', _explain(run, 'pivot', facts))
    if outcome == 'short':
        nxt, _m = next_test(run)
        if nxt is not None:
            _note(run, 'decision', 'Sample too small to judge; testing again with the next cheapest method.',
                  agent_key='sdva_verdict')
            _goto(run, 'kill_rules')
            return True
        return _verdict_from_tier(run, facts)
    # passed
    if TIER_RANK[run.evidence_tier] >= TIER_RANK[_cfg('sdva_min_publish_tier')]:
        return _apply_verdict(run, 'persevere', _explain(run, 'persevere', facts))
    nxt, _m = next_test(run)
    if nxt is not None:
        _note(run, 'decision', 'Assumption passed; testing the next riskiest assumption (tier %s, %s needed).'
              % (TIER_LABELS[run.evidence_tier], TIER_LABELS[_cfg('sdva_min_publish_tier')]),
              agent_key='sdva_verdict')
        _goto(run, 'kill_rules')
        return True
    return _verdict_from_tier(run, facts)


def _verdict_from_tier(run, facts: str) -> bool:
    run.evidence_tier = compute_tier(run)
    _db().session.commit()
    if TIER_RANK[run.evidence_tier] >= TIER_RANK[_cfg('sdva_min_publish_tier')]:
        return _apply_verdict(run, 'persevere', _explain(run, 'persevere', facts))
    _finish(run, 'incomplete', 'incomplete', 'Not enough evidence to publish (tier: %s). %s'
            % (TIER_LABELS[run.evidence_tier], facts))
    _note(run, 'decision', 'Verdict: incomplete. %s' % run.verdict_reason[:600], agent_key='sdva_verdict')
    return False


def _apply_verdict(run, verdict: str, reason: str, admin=None) -> bool:
    db = _db()
    run.verdict, run.verdict_reason = verdict, reason[:4000]
    db.session.commit()
    if verdict == 'kill':
        _finish(run, 'killed')
        _note(run, 'decision', 'Verdict: kill. %s The idea is archived and will not be proposed again.'
              % reason[:600], agent_key='sdva_verdict', actor=admin)
        return False
    if verdict == 'pivot':
        if run.cycle > int(_cfg('sdva_max_pivots')):
            run.verdict_reason = 'Pivot limit reached (%d). %s' % (int(_cfg('sdva_max_pivots')), reason)
            run.verdict = 'kill'
            db.session.commit()
            _finish(run, 'killed')
            _note(run, 'decision', 'Verdict: kill (pivot limit reached). %s' % reason[:600],
                  agent_key='sdva_verdict', actor=admin)
            return False
        run.cycle += 1
        run.step, run.status = 'assumptions', 'running'
        db.session.commit()
        _note(run, 'decision', 'Verdict: pivot (cycle %d). %s' % (run.cycle, reason[:600]),
              agent_key='sdva_verdict', actor=admin)
        return True
    run.step, run.status = 'publish', 'running'
    db.session.commit()
    _note(run, 'decision', 'Verdict: persevere. %s' % reason[:600], agent_key='sdva_verdict', actor=admin)
    return True


def override_verdict(run, admin, verdict: str, reason: str):
    """Admin override of the verdict, logged with the reason."""
    reason = _clean(reason, 1000)
    if verdict not in VERDICTS:
        raise SdvaError('Choose kill, pivot or persevere.', 400)
    if not reason:
        raise SdvaError('Give a reason for the override.', 400)
    if run.status in ('killed', 'published', 'cancelled'):
        raise SdvaError('This run has finished.')
    if verdict == 'persevere':
        run.evidence_tier = compute_tier(run)
        if TIER_RANK[run.evidence_tier] < TIER_RANK[_cfg('sdva_min_publish_tier')]:
            raise SdvaError('Persevere leads to publishing, which needs the %s tier; this idea is at %s.'
                            % (TIER_LABELS[_cfg('sdva_min_publish_tier')], TIER_LABELS[run.evidence_tier]))
    before = run.verdict
    _note(run, 'override', 'Admin override: verdict %s (was %s). Reason: %s' % (verdict, before or 'none', reason),
          agent_key='sdva_override', actor=admin)
    _audit('sdva_verdict_override', admin, run, verdict=verdict, before=before, reason=reason)
    from app.models.sdva import SdvaApproval
    for ap in SdvaApproval.query.filter_by(sdva_run_id=run.id, status='pending').all():
        ap.status, ap.decided_by, ap.decided_at, ap.note = 'void', getattr(admin, 'id', None), _now(), 'override'
    run.finished_at = None
    _db().session.commit()
    if _apply_verdict(run, verdict, 'Admin override: %s' % reason, admin=admin):
        spawn(run.id)
    return run


def override_kill_rule(rule, admin, reason: str, min_sample=None, kill_below_pct=None, persevere_at_pct=None):
    """A locked kill rule changes only through a logged admin override."""
    reason = _clean(reason, 1000)
    if not reason:
        raise SdvaError('Give a reason for changing a locked kill rule.', 400)
    if rule.status != 'locked':
        raise SdvaError('Only a locked rule needs an override; this one is %s.' % rule.status)
    before = {'min_sample': rule.min_sample, 'kill_below_pct': rule.kill_below_pct,
              'persevere_at_pct': rule.persevere_at_pct}
    try:
        ms = int(min_sample) if min_sample not in (None, '') else rule.min_sample
        kb = float(kill_below_pct) if kill_below_pct not in (None, '') else rule.kill_below_pct
        pa = float(persevere_at_pct) if persevere_at_pct not in (None, '') else rule.persevere_at_pct
    except (TypeError, ValueError):
        raise SdvaError('Thresholds must be numbers.', 400)
    if ms < 1 or not (0 <= kb < pa <= 100):
        raise SdvaError('Need sample >= 1 and 0 <= kill line < pass line <= 100.', 400)
    rule.min_sample, rule.kill_below_pct, rule.persevere_at_pct = ms, round(kb, 2), round(pa, 2)
    _db().session.commit()
    after = {'min_sample': ms, 'kill_below_pct': rule.kill_below_pct, 'persevere_at_pct': rule.persevere_at_pct}
    run = get_run(rule.sdva_run_id)
    _note(run, 'override', 'Admin override of a locked kill rule: %s -> %s. Reason: %s'
          % (json.dumps(before), json.dumps(after), reason), agent_key='sdva_override', actor=admin,
          kill_rule_id=rule.id, before=before, after=after)
    _audit('sdva_kill_rule_override', admin, run, kill_rule=rule.id, before=before, after=after, reason=reason)
    return rule


def on_budget_exhausted(run, message: str) -> None:
    """Out of budget: a verdict from the evidence so far, else Incomplete."""
    db = _db()
    run = get_run(run.id)
    _note(run, 'budget', 'Budget exhausted: %s.' % message, agent_key='sdva_budget')
    if current_evidence(run):
        run.evidence_tier = compute_tier(run)
        db.session.commit()
        if TIER_RANK[run.evidence_tier] >= TIER_RANK[_cfg('sdva_min_publish_tier')]:
            run.verdict, run.verdict_reason = 'persevere', ('Budget exhausted; the evidence so far reaches the %s '
                                                            'tier.' % TIER_LABELS[run.evidence_tier])
            run.step, run.status = 'publish', 'running'
            db.session.commit()
            _note(run, 'decision', 'Verdict from the evidence so far: persevere.', agent_key='sdva_verdict')
            return
        from app.models.sdva import SdvaAssumption
        if SdvaAssumption.query.filter_by(sdva_run_id=run.id, cycle=run.cycle, status='failed').count():
            _finish(run, 'killed', 'kill', 'Budget exhausted; the evidence so far failed the locked kill rule.')
            _note(run, 'decision', 'Verdict from the evidence so far: kill.', agent_key='sdva_verdict')
            return
    _finish(run, 'incomplete', 'incomplete', 'Budget exhausted before the evidence was enough for a verdict.')
    _note(run, 'decision', 'Verdict: incomplete (budget exhausted). Not published.', agent_key='sdva_verdict')


# ---------------------------------------------------------------------------
# 8. Publish and list (admin approval)
# ---------------------------------------------------------------------------

def _fill_page(run, page) -> None:
    forces = run.forces or {}
    values = {
        'one_liner': run.idea_summary,
        'problem': run.idea_problem,
        'customer': run.idea_customer,
        'solution': run.idea_summary,
        'competition': (forces.get('competitors') or {}).get('assessment'),
        'why_now': (forces.get('global_environment') or {}).get('assessment'),
    }
    limits = {'one_liner': 300}
    stated = set(page.founder_stated or [])
    for k, v in values.items():
        if v:
            setattr(page, k, _clean(v, limits.get(k, 4000)))
            stated.add(k)
    page.founder_stated = sorted(stated)          # all of it is a hypothesis until a test shows otherwise
    page.name = (run.idea_title or page.name)[:200]
    page.stage = 'idea'
    page.origin = 'sdva'


def _step_publish(run) -> bool:
    from app.models.sdva import SdvaApproval
    from app.services import startup_page_service as sps
    db = _db()
    log(run, 'step_start', STEP_LABELS['publish'])
    run.evidence_tier = compute_tier(run)
    if TIER_RANK[run.evidence_tier] < TIER_RANK[_cfg('sdva_min_publish_tier')]:
        db.session.commit()
        return _verdict_from_tier(run, 'Publishing needs the %s tier.' % TIER_LABELS[_cfg('sdva_min_publish_tier')])
    venture = venture_of(run)
    page = sps.ensure_page(venture)
    _fill_page(run, page)
    sps.run_name_check(page)
    db.session.commit()
    try:
        ensure_logo(page)
    except Exception as exc:                 # a logo never blocks publishing
        db.session.rollback()
        logger.warning('sdva logo not generated for %s: %s', page.id, exc)
    ap = SdvaApproval(sdva_run_id=run.id, kind='publish', status='pending', created_at=_now(),
                      payload={'name': page.name, 'slug': page.slug, 'tier': run.evidence_tier,
                               'visibility': 'listed', 'price_cents': int(_cfg('sdva_default_price_cents')),
                               'stake_pct': float(_cfg('sdva_default_stake_pct')), 'name_check': page.name_check})
    db.session.add(ap)
    run.status = 'awaiting_approval'
    db.session.commit()
    _note(run, 'gate', 'Approval needed: publish "%s" (%s) at /startup/%s.'
          % (page.name, TIER_LABELS[run.evidence_tier], page.slug), agent_key='sdva_gate', approval_id=ap.id)
    return False


LOGO_DIR = 'startup_logos'


def logo_file(page):
    """Absolute path of the page's logo file, or None."""
    import os
    from flask import current_app
    if page is None or not page.logo_path:
        return None
    path = os.path.join(current_app.config.get('UPLOAD_FOLDER', 'uploads'), page.logo_path)
    return path if os.path.isfile(path) else None


def ensure_logo(page, variant: int = 0, force: bool = False, actor=None) -> bool:
    """Give an SDVA page SimiSI still owns a generated logo. Never touches a
    logo once the venture is sold (the buyer's own upload may be there), and
    keeps an existing logo unless ``force``. True when a logo was written."""
    import os
    from flask import current_app
    from app.services import venture_logo
    if page is None or not owned_by_simisi(page):
        return False
    if page.logo_path and logo_file(page) and not force:
        return False
    root = current_app.config.get('UPLOAD_FOLDER', 'uploads')
    os.makedirs(os.path.join(root, LOGO_DIR), exist_ok=True)
    rel = '%s/%s.png' % (LOGO_DIR, page.id)
    with open(os.path.join(root, rel), 'wb') as fh:
        fh.write(venture_logo.render(page.name or '', variant))
    page.logo_path, page.updated_at = rel, _now()
    from app.services import startup_page_service as sps
    sps._log(page, 'logo', 'Logo generated (SDVA, design %s)' % venture_logo.design(page.name or '', variant)['motif'],
             actor)
    _db().session.commit()
    return True


def regenerate_logo(run, admin) -> None:
    from app.services import startup_page_service as sps
    venture = venture_of(run)
    if venture is None:
        raise SdvaError('This run has no venture yet.')
    page = sps.ensure_page(venture)
    if not owned_by_simisi(page):
        raise SdvaError('This venture has been sold; its logo belongs to the buyer.')
    # About 1 in 100 variants draws the same design as the current logo; pick
    # again until it differs, so "New logo" always changes the picture.
    from app.services import venture_logo
    path = logo_file(page)
    try:
        current = open(path, 'rb').read() if path else None
    except OSError:
        current = None
    variant = 1 + secrets.randbelow(10000)
    for _ in range(20):
        if current is None or venture_logo.render(page.name or '', variant) != current:
            break
        variant = 1 + secrets.randbelow(10000)
    ensure_logo(page, variant=variant, force=True, actor=admin)
    _note(run, 'decision', 'New logo generated for "%s".' % page.name, agent_key='sdva_logo', actor=admin)


def backfill_logos() -> int:
    """Cron: a logo for every SDVA page SimiSI owns that has none."""
    from app.models.founder import StartupPage
    n = 0
    for page in StartupPage.query.filter(StartupPage.origin == 'sdva').all():
        try:
            if ensure_logo(page):
                n += 1
        except Exception as exc:
            _db().session.rollback()
            logger.warning('sdva logo backfill failed for page %s: %s', page.id, exc)
    return n


def do_publish(run, admin, visibility: str = 'listed', price_cents=None, stake_pct=None, name: str = None):
    """List the venture: the page goes live (listed) or stays admin-only
    (unlisted). Never publishes an Assumptions-only venture."""
    from app.models.sdva import SdvaListing
    from app.services import startup_page_service as sps
    db = _db()
    run.evidence_tier = compute_tier(run)
    if TIER_RANK[run.evidence_tier] < max(1, TIER_RANK[_cfg('sdva_min_publish_tier')]):
        raise SdvaError('This venture is at the %s tier; publishing needs %s.'
                        % (TIER_LABELS[run.evidence_tier], TIER_LABELS[_cfg('sdva_min_publish_tier')]))
    if visibility not in ('listed', 'unlisted'):
        raise SdvaError('Visibility must be listed or unlisted.', 400)
    # Every unsold venture sells at the Admin sale price and stake (Settings ->
    # Sale); price_cents / stake_pct arguments are accepted and ignored.
    price, stake = int(_cfg('sdva_default_price_cents')), float(_cfg('sdva_default_stake_pct'))
    venture = venture_of(run)
    page = sps.ensure_page(venture)
    if name and _clean(name, 200) and _clean(name, 200) != page.name:
        page.name = _clean(name, 200)
    sps.run_name_check(page)
    if page.name_check != 'clear':
        db.session.commit()
        raise SdvaError(sps.name_check_message(page) or 'The name needs a review before it can be published.')
    missing = sps.missing_for_publish(page)
    if missing:
        raise SdvaError('Fill in %s before publishing.' % ', '.join(missing))
    now = _now()
    listing = SdvaListing.query.filter_by(sdva_run_id=run.id).first()
    if listing is None:
        listing = SdvaListing(sdva_run_id=run.id, venture_id=venture.id, startup_page_id=page.id, created_at=now)
        db.session.add(listing)
    listing.visibility, listing.status = visibility, 'for_sale'
    listing.price_cents, listing.stake_pct, listing.evidence_tier = price, round(stake, 2), run.evidence_tier
    page.origin = 'sdva'
    _set_visibility(page, listing, visibility, admin)
    run.status, run.step, run.finished_at = 'published', 'done', now
    run.verdict = run.verdict or 'persevere'
    db.session.commit()
    _note(run, 'decision', 'Published %s at /startup/%s: %s for a %.1f%% SimiSI stake, tier %s.'
          % (visibility, page.slug, money(price), stake, TIER_LABELS[run.evidence_tier]),
          agent_key='sdva_publish', actor=admin, listing_id=listing.id)
    return listing


def _set_visibility(page, listing, visibility: str, admin) -> None:
    now = _now()
    listing.visibility = visibility
    if visibility == 'listed':
        page.status = 'published'
        page.published_at = page.published_at or now
        page.publish_approved_by = getattr(admin, 'id', None)
        page.show_in_directory = True
        listing.listed_at = listing.listed_at or now
    else:
        page.status = 'draft'            # unlisted: visible to admins only (the admin preview)
        page.show_in_directory = False
    page.updated_at = now


def update_listing(listing, admin, visibility: str = None, price_cents=None, stake_pct=None,
                   withdraw: bool = False):
    from app.models.founder import StartupPage
    db = _db()
    if listing.status == 'sold':
        raise SdvaError('This venture has been sold.')
    page = db.session.get(StartupPage, listing.startup_page_id)
    run = get_run(listing.sdva_run_id)
    changes = {}
    if withdraw:
        listing.status = 'withdrawn'
        page.status, page.show_in_directory = 'unpublished', False
        changes['status'] = 'withdrawn'
    else:
        if visibility:
            if visibility not in ('listed', 'unlisted'):
                raise SdvaError('Visibility must be listed or unlisted.', 400)
            if listing.status == 'withdrawn':
                listing.status = 'for_sale'
            _set_visibility(page, listing, visibility, admin)
            changes['visibility'] = visibility
        if price_cents not in (None, '') or stake_pct not in (None, ''):
            raise SdvaError('The price and stake of every unsold venture come from Settings -> Sale.', 400)
    db.session.commit()
    _note(run, 'decision', 'Listing changed: %s.' % json.dumps(changes), agent_key='sdva_listing', actor=admin)
    _audit('sdva_listing_changed', admin, run, listing=listing.id, changes=changes)
    return listing


# ---------------------------------------------------------------------------
# Public labels (startup page and /startups)
# ---------------------------------------------------------------------------

def listing_for_venture(venture_id: str):
    from app.models.sdva import SdvaListing
    return SdvaListing.query.filter_by(venture_id=venture_id).first() if venture_id else None


def sale_price_cents(listing) -> int:
    """What the venture sells for: the Admin sale price while unsold, what
    was paid once sold (past orders never change)."""
    if listing is not None and listing.status == 'sold':
        return int(listing.price_cents)
    return int(_cfg('sdva_default_price_cents'))


def sale_stake_pct(listing) -> float:
    """SimiSI's retained stake: the Admin setting while unsold, the agreed one once sold."""
    if listing is not None and listing.status == 'sold':
        return float(listing.stake_pct)
    return float(_cfg('sdva_default_stake_pct'))


def ledger_summary(run) -> list:
    from app.models.sdva import SdvaAssumption
    db = _db()
    out = []
    for e in current_evidence(run):
        a = db.session.get(SdvaAssumption, e.assumption_id)
        src = e.source or ''
        url = re.match(r'(https?://\S+)', src)
        out.append({'assumption': a.statement if a else '', 'method': METHOD_LABELS.get(e.method, e.method),
                    'sample': e.sample_size, 'successes': e.successes, 'rate': round(e.rate_pct, 1),
                    'result': e.result, 'source': src, 'source_url': url.group(1) if url else None,
                    'date': e.observed_on.isoformat() if e.observed_on else '',
                    'gathered_by': 'SDVA' if e.gathered_by == 'sdva' else 'SimiSI admin'})
    return out


def page_labels(page):
    """The SDVA labels and sections for a startup page, or None for a human venture."""
    if page is None or getattr(page, 'origin', 'human') != 'sdva':
        return None
    try:
        from app.models.sdva import SdvaRun
        from app.services import legal_text
        listing = listing_for_venture(page.venture_id)
        run = SdvaRun.query.filter_by(venture_id=page.venture_id).first()
        if run is None:
            return None
        sold = listing is not None and listing.status == 'sold'
        tier = (listing.evidence_tier if listing else run.evidence_tier) or 'assumptions'
        venture = venture_of(run)
        artifacts = []
        if not sold and venture is not None:
            from app.services import founder_evaluation_service as fes
            from app.services.founder_intake_service import artifact_text
            labels = dict(ARTIFACT_KINDS)
            full = _viewer_is_member()
            for a in fes.current_artifacts(venture):
                if a.kind in labels:
                    text = artifact_text(a) or ''
                    # Signed-out visitors see what exists, not what it says.
                    artifacts.append({'label': labels[a.kind], 'text': text if full else '',
                                      'words': len(text.split())})
        member = _viewer_is_member()
        if sold:
            roles = []
        elif member:
            roles = _roles_with_members(run.human_roles or [])
        else:
            roles = list(run.human_roles or [])      # replaced by filler below; no member matching
        forces = [] if sold else [dict(v, key=k) for k, v in (run.forces or {}).items()]
        if not member:
            # Signed-out visitors see that these sections exist, not what they say:
            # the real text never reaches the page, only neutral filler drawn faded.
            forces = [_locked_force(f) for f in forces]
            roles = [_locked_role(r) for r in roles]
            artifacts = [dict(a, label=_filler(len(a['label'].split()))) for a in artifacts]
        return {
            'docs_locked': not member,
            'sections_locked': not member,
            'sold': sold,
            'for_sale': listing is not None and listing.status == 'for_sale',
            'badge': not sold,
            'founder_label': None if sold else 'SimiSI',
            'tier': tier, 'tier_label': TIER_LABELS.get(tier, tier),
            'market': market_label(run.location),
            'price': money(sale_price_cents(listing)) if listing else '',
            'stake_pct': ('%g' % sale_stake_pct(listing)) if listing else '',
            'listing_id': listing.id if listing else None,
            'roles': roles,
            'ledger': [] if sold else ledger_summary(run),
            'forces': forces,
            'artifacts': artifacts,
            'disclaimer': legal_text.get('sdva_page_disclaimer_sold' if sold else 'sdva_page_disclaimer'),
        }
    except Exception as exc:
        logger.warning('sdva page labels failed for %s: %s', getattr(page, 'id', '?'), exc)
        return None


# Filler for sections a signed-out visitor may not read. Says what it is if
# anyone reads the source; never derived from the hidden text beyond its length.
_FILLER = 'members only sign up free to read this section'.split()
LOCKED_WORDS_MAX = 40


def _filler(n_words: int) -> str:
    n = max(1, min(int(n_words or 1), LOCKED_WORDS_MAX))
    return ' '.join(_FILLER[i % len(_FILLER)] for i in range(n))


def _locked_force(f: dict) -> dict:
    return {'key': '', 'label': _filler(2), 'risk': _filler(1),
            'assessment': _filler(len(str(f.get('assessment') or '').split()))}


def _locked_role(r: dict) -> dict:
    return {'title': _filler(len(str(r.get('title') or '').split()) or 2), 'layer': '',
            'why': _filler(len(str(r.get('why') or '').split())), 'members': []}


def _viewer_is_member() -> bool:
    """A signed-in SimiSI account is viewing (outside a request: no)."""
    try:
        from flask_login import current_user
        return bool(current_user and current_user.is_authenticated)
    except Exception:
        return False


def _roles_with_members(roles: list) -> list:
    """Each recommended role with up to 4 members whose public profiles fit it
    (role_match: opted-in /explore members only). Never breaks the page."""
    try:
        from app.services import role_match
        pool = role_match.member_pool()
        return [dict(r, members=role_match.match(r.get('title') or '', r.get('why') or '', pool=pool))
                for r in roles if isinstance(r, dict)]
    except Exception as exc:
        logger.warning('sdva role matches failed: %s', exc)
        return [dict(r, members=[]) for r in roles if isinstance(r, dict)]


def card_labels(page):
    if page is None or getattr(page, 'origin', 'human') != 'sdva':
        return None
    listing = listing_for_venture(page.venture_id)
    if listing is None:
        return None
    sold = listing.status == 'sold'
    from app.models.sdva import SdvaRun
    run = SdvaRun.query.filter_by(venture_id=page.venture_id).first()
    return {'sold': sold, 'badge': not sold, 'tier': listing.evidence_tier,
            'market': market_label(run.location) if run else '',
            'location': (run.location if run else None) or None,
            'tier_label': TIER_LABELS.get(listing.evidence_tier, listing.evidence_tier),
            'tier_rank': TIER_RANK.get(listing.evidence_tier, 0),
            'price': money(sale_price_cents(listing)), 'stake_pct': '%g' % sale_stake_pct(listing),
            'for_sale': listing.status == 'for_sale'}


def owned_by_simisi(page) -> bool:
    """An SDVA venture SimiSI still owns: no investor promotion, no intro requests."""
    if page is None or getattr(page, 'origin', 'human') != 'sdva':
        return False
    from app.models.founder import FounderVenture
    v = _db().session.get(FounderVenture, page.venture_id)
    return v is not None and v.owner_user_id is None


# ---------------------------------------------------------------------------
# Sale: agreement, checkout, fulfilment and transfer
# ---------------------------------------------------------------------------

PURCHASE_PRODUCT = 'sdva_purchase'


def agreement_version() -> str:
    try:
        from app.models.compliance import LegalText
        row = LegalText.query.filter_by(key='sdva_transfer_agreement').first()
        return 'sdva_transfer_agreement@v%d' % (row.version if row else 1)
    except Exception:
        return 'sdva_transfer_agreement@v1'


def refund_policy_text() -> str:
    from app.services import legal_text
    if _cfg('sdva_refund_policy') == 'window':
        return legal_text.get('sdva_refund_window', refund_days=int(_cfg('sdva_refund_days')))
    return legal_text.get('sdva_refund_none')


def agreement_text(listing) -> str:
    from app.models.founder import FounderVenture
    from app.services import legal_text
    v = _db().session.get(FounderVenture, listing.venture_id)
    return legal_text.get('sdva_transfer_agreement', venture_name=v.name if v else '', price=money(sale_price_cents(listing)),
                          stake_pct='%g' % sale_stake_pct(listing),
                          instrument=_cfg('sdva_stake_instrument') or 'to be chosen by counsel',
                          refund_policy=refund_policy_text())


def buyable(listing) -> bool:
    from app.models.founder import StartupPage
    from app.services import startup_page_service as sps
    if listing is None or listing.status != 'for_sale' or listing.visibility != 'listed':
        return False
    return sps.is_public(_db().session.get(StartupPage, listing.startup_page_id))


def held_by_other(listing, user):
    """The open checkout of another buyer that holds this venture, or None.
    A hold lasts sdva_checkout_hold_minutes, the life of its Stripe checkout."""
    from app.models.sdva import SdvaTransfer
    since = _now() - timedelta(minutes=int(_cfg('sdva_checkout_hold_minutes')))
    q = SdvaTransfer.query.filter(SdvaTransfer.listing_id == listing.id, SdvaTransfer.status == 'accepted',
                                  SdvaTransfer.stripe_checkout_id.isnot(None), SdvaTransfer.created_at > since)
    if getattr(user, 'id', None):
        q = q.filter(SdvaTransfer.buyer_user_id != user.id)
    return q.order_by(SdvaTransfer.created_at.desc()).first()


def buy_refusal(listing, user):
    """Why this user cannot buy now, or None. A free SimiSI account is enough:
    buying never needs (or charges) the Founder Track fee or switch."""
    from app.services import sdva_config
    if not buyable(listing):
        return 'This venture is not for sale.'
    if not sdva_config.sales_open():
        return 'Sales of SDVA ventures open once SimiSI completes its incorporation and legal review.'
    if not getattr(user, 'is_authenticated', False):
        return 'Sign in to buy this venture.'
    if not getattr(user, 'email_verified', True):
        return 'Verify your email address first.'
    hold = held_by_other(listing, user)
    if hold is not None:
        free_at = hold.created_at + timedelta(minutes=int(_cfg('sdva_checkout_hold_minutes')))
        mins = max(1, int((free_at - _now()).total_seconds() // 60) + 1)
        return ('Another buyer is checking out this venture. If they do not finish, it is available again in '
                'about %d minute%s.' % (mins, '' if mins == 1 else 's'))
    return None


def start_purchase(listing, user, accepted: bool, success_url: str, cancel_url: str, ref: dict = None) -> str:
    """Record the electronic acceptance, then open a Stripe checkout for the
    sale price only (never the Founder Track fee). Returns its URL. ref: the
    /ventures pick date and list position, carried for analytics."""
    from app.models.audit_log import AuditLog
    from app.models.sdva import SdvaTransfer
    from app.services import stripe_service
    from app.models.sdva import SdvaListing
    db = _db()
    if not accepted:
        raise SdvaError('Accept the transfer agreement to continue.', 400)
    # Lock the listing so two buyers cannot both open a checkout (the hold).
    listing = db.session.query(SdvaListing).filter(SdvaListing.id == listing.id).with_for_update().first()
    why = buy_refusal(listing, user)
    if why:
        db.session.rollback()
        raise SdvaError(why)
    now = _now()
    price, stake = sale_price_cents(listing), sale_stake_pct(listing)
    t = SdvaTransfer(listing_id=listing.id, venture_id=listing.venture_id, buyer_user_id=user.id,
                     agreement_version=agreement_version(), accepted_at=now, amount_cents=price,
                     stake_pct=stake, status='accepted',
                     stake_instrument=_cfg('sdva_stake_instrument') or None, created_at=now, updated_at=now)
    db.session.add(t)
    db.session.flush()
    AuditLog.log('sdva_agreement_accepted', user_id=user.id, resource_id=listing.venture_id,
                 metadata={'listing': listing.id, 'transfer': t.id, 'agreement_version': t.agreement_version,
                           'accepted_at': now.isoformat(), 'amount_cents': t.amount_cents, 'stake_pct': t.stake_pct})
    # Mark the hold before the lock is released; the checkout id replaces it below.
    t.stripe_checkout_id = 'pending'
    db.session.commit()
    from app.models.founder import FounderVenture
    v = db.session.get(FounderVenture, listing.venture_id)
    s = stripe_service._stripe()
    hold_minutes = int(_cfg('sdva_checkout_hold_minutes'))
    try:
        session = s.checkout.Session.create(
            payment_method_types=['card'], mode='payment', client_reference_id=t.id,
            expires_at=int((now + timedelta(minutes=hold_minutes)).replace(tzinfo=timezone.utc).timestamp()),
            line_items=[{'price_data': {'currency': 'usd', 'unit_amount': price,
                                        'product_data': {'name': 'SimiSI venture transfer: ' + (v.name or '')[:80]}},
                         'quantity': 1}],
            success_url=success_url, cancel_url=cancel_url, customer_email=getattr(user, 'email', None),
            metadata={'product': PURCHASE_PRODUCT, 'listing_id': listing.id, 'transfer_id': t.id, 'user_id': user.id,
                      'venture_id': listing.venture_id, 'amount_cents': str(price),
                      'ventures_pick_date': str((ref or {}).get('pick_date') or ''),
                      'ventures_position': str((ref or {}).get('position') or '')})
    except Exception:
        t.status, t.stripe_checkout_id = 'abandoned', None      # release the hold
        db.session.commit()
        raise
    t.stripe_checkout_id = getattr(session, 'id', None) or (session.get('id') if isinstance(session, dict) else None)
    db.session.commit()
    from app.services import ventures_service
    ventures_service.track('ventures_checkout', {'venture_id': listing.venture_id, 'transfer': t.id,
                                                 'amount_cents': price, 'pick_date': (ref or {}).get('pick_date'),
                                                 'position': (ref or {}).get('position')}, user)
    return getattr(session, 'url', None) or (session.get('url') if isinstance(session, dict) else None)


def _g(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    try:
        return obj[key]
    except Exception:
        return getattr(obj, key, default)


def fulfil(session) -> bool:
    """The paid checkout: transfer the venture to its one buyer. Idempotent.
    A second buyer's payment is recorded as a payment problem for a refund."""
    from app.models.audit_log import AuditLog
    from app.models.sdva import SdvaListing, SdvaTransfer
    from app.models.user import User
    db = _db()
    meta = _g(session, 'metadata', {}) or {}
    if _g(meta, 'product') != PURCHASE_PRODUCT or _g(session, 'payment_status') != 'paid':
        return False
    t = db.session.get(SdvaTransfer, _g(meta, 'transfer_id') or '-')
    if t is None:
        logger.error('sdva checkout %s names an unknown transfer', _g(session, 'id'))
        return False
    pi = _g(session, 'payment_intent')
    pi = _g(pi, 'id') if pi is not None and not isinstance(pi, str) else pi
    if t.status == 'transferred' or (pi and t.stripe_payment_id == pi):
        return False
    try:
        amount = int(_g(session, 'amount_total') or 0)
    except (TypeError, ValueError):
        amount = 0

    def problem(why):
        t.status, t.stripe_payment_id, t.note = 'payment_problem', pi, why[:1000]
        AuditLog.log('sdva_payment_problem', user_id=t.buyer_user_id, resource_id=t.venture_id,
                     metadata={'transfer': t.id, 'payment_intent': pi, 'why': why, 'amount_cents': amount})
        db.session.commit()
        logger.error('sdva payment problem on transfer %s: %s', t.id, why)
        return False

    if _g(meta, 'listing_id') != t.listing_id or amount != int(t.amount_cents) or _g(meta, 'user_id') != t.buyer_user_id:
        return problem('the payment does not match the accepted agreement')
    listing = db.session.query(SdvaListing).filter(SdvaListing.id == t.listing_id).with_for_update().first()
    if listing is None or listing.status != 'for_sale':
        return problem('the venture was already sold or withdrawn; refund this payment')
    user = db.session.get(User, t.buyer_user_id)
    if user is None:
        return problem('the buyer account no longer exists')
    transfer_venture(listing, t, user, pi)
    from app.services import ventures_service
    ventures_service.track('ventures_purchase', {'venture_id': t.venture_id, 'transfer': t.id,
                                                 'amount_cents': t.amount_cents,
                                                 'pick_date': _g(meta, 'ventures_pick_date') or None,
                                                 'position': _g(meta, 'ventures_position') or None}, user)
    return True


def transfer_venture(listing, t, user, payment_intent_id) -> None:
    """Ownership moves to the buyer as on a paid concierge venture: owner
    member, decision rights, paid, active. The page, artifacts, team, plan,
    ledger and aggregate results go with it; test sign-ups (personal data)
    never do."""
    from app.models.audit_log import AuditLog
    from app.models.founder import DecisionRight, FounderVenture, StartupPage, VenturePlanStep, VentureMember
    from app.services import founder_ventures
    db = _db()
    now = _now()
    venture = db.session.query(FounderVenture).filter(FounderVenture.id == listing.venture_id).with_for_update().first()
    venture.owner_user_id = user.id
    venture.status, venture.track = 'active', 'sdva'
    venture.paid_at = venture.paid_at or now
    venture.amount_cents, venture.payment_intent_id = t.amount_cents, payment_intent_id
    venture.updated_at = now
    owner = VentureMember.query.filter_by(venture_id=venture.id, user_id=user.id).first()
    if owner is None:
        owner = VentureMember(venture_id=venture.id, user_id=user.id, role='owner', status='active', joined_at=now,
                              title='Founder', team_role='founder')
        db.session.add(owner)
    db.session.flush()
    if DecisionRight.query.filter_by(venture_id=venture.id).count() == 0:
        for dt in DecisionRight.DECISION_TYPES:
            db.session.add(DecisionRight(venture_id=venture.id, decision_type=dt, holder_member_id=owner.id))
    VenturePlanStep.query.filter_by(venture_id=venture.id, owner_member_id=None).update(
        {'owner_member_id': owner.id}, synchronize_session=False)
    listing.status, listing.sold_at = 'sold', now
    listing.price_cents, listing.stake_pct = int(t.amount_cents), float(t.stake_pct)   # what was agreed and paid
    page = db.session.get(StartupPage, listing.startup_page_id)
    if page is not None and page.status != 'unpublished':
        # Off /startups the moment it is sold; the buyer republishes it when
        # ready (they hold the publish right) and opts back into the directory.
        from app.services import startup_page_service as sps
        was = page.status
        page.status, page.show_in_directory, page.updated_at = 'unpublished', False, now
        sps._log(page, 'unpublished', 'sold to the buyer (SDVA sale), was %s' % was, user)
    t.status, t.transferred_at, t.stripe_payment_id = 'transferred', now, payment_intent_id
    founder_ventures.log_event(venture.id, 'paid', 'sdva_purchase %s cents (transfer %s)' % (t.amount_cents, t.id),
                               user_id=user.id)
    AuditLog.log('sdva_ownership_transferred', user_id=user.id, resource_id=venture.id,
                 metadata={'transfer': t.id, 'listing': listing.id, 'to_user': user.id, 'from': 'SimiSI',
                           'payment_intent': payment_intent_id, 'amount_cents': t.amount_cents,
                           'stake_pct': t.stake_pct, 'agreement_version': t.agreement_version, 'at': now.isoformat()})
    db.session.commit()
    run = get_run(listing.sdva_run_id)
    if run is not None:
        _note(run, 'decision', 'Sold for %s; ownership transferred to the buyer (SimiSI keeps %g%%).'
              % (money(t.amount_cents), t.stake_pct), agent_key='sdva_sale', transfer_id=t.id)
    try:
        from app.services import concierge_service
        concierge_service._grant_track(user)
    except Exception as exc:
        logger.warning('sdva: could not allow the Founder Track for %s: %s', user.id, exc)
    try:
        from app.services import founder_orchestrator as fo
        fo.build_plan(venture, user)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        logger.info('sdva plan not rebuilt for %s: %s', venture.id, exc)


def update_transfer(t, admin, incorporation_status: str = None, stake_instrument: str = None,
                    stake_issued_on: str = None, note: str = None):
    from app.models.sdva import SdvaTransfer
    changes = {}
    if incorporation_status:
        if incorporation_status not in SdvaTransfer.INCORPORATION:
            raise SdvaError('Incorporation status is pending or incorporated.', 400)
        t.incorporation_status = changes['incorporation_status'] = incorporation_status
    if stake_instrument is not None:
        t.stake_instrument = changes['stake_instrument'] = _clean(stake_instrument, 200) or None
    if stake_issued_on is not None:
        if stake_issued_on:
            t.stake_issued_at = datetime.combine(_parse_date(stake_issued_on), datetime.min.time())
            changes['stake_issued_at'] = t.stake_issued_at.date().isoformat()
        else:
            t.stake_issued_at = changes['stake_issued_at'] = None
    if note is not None:
        t.note = _clean(note, 1000) or None
    t.updated_at = _now()
    _db().session.commit()
    from app.models.audit_log import AuditLog
    AuditLog.log('sdva_transfer_updated', user_id=getattr(admin, 'id', None), resource_id=t.venture_id,
                 metadata={'transfer': t.id, 'changes': changes})
    _db().session.commit()
    return t


def portfolio() -> list:
    from app.models.founder import FounderVenture, StartupPage
    from app.models.sdva import SdvaListing, SdvaTransfer
    from app.models.user import User
    db = _db()
    out = []
    for listing in SdvaListing.query.order_by(SdvaListing.created_at.desc()).all():
        v = db.session.get(FounderVenture, listing.venture_id)
        page = db.session.get(StartupPage, listing.startup_page_id)
        t = (SdvaTransfer.query.filter_by(listing_id=listing.id, status='transferred').first()
             if listing.status == 'sold' else None)
        problems = SdvaTransfer.query.filter_by(listing_id=listing.id, status='payment_problem').count()
        buyer = db.session.get(User, t.buyer_user_id) if t else None
        out.append({'listing': listing, 'venture': v, 'page': page, 'transfer': t,
                    'buyer': (getattr(buyer, 'full_name', None) or getattr(buyer, 'email', '')) if buyer else '',
                    'tier_label': TIER_LABELS.get(listing.evidence_tier, listing.evidence_tier),
                    'price': money(sale_price_cents(listing)),
                    'stake_pct': sale_stake_pct(listing), 'payment_problems': problems})
    return out


# ---------------------------------------------------------------------------
# Views for the admin page
# ---------------------------------------------------------------------------

def runs(limit: int = 100) -> list:
    from app.models.sdva import SdvaRun
    return SdvaRun.query.order_by(SdvaRun.created_at.desc()).limit(limit).all()


def _iso(d):
    return d.isoformat() + 'Z' if isinstance(d, datetime) else (d.isoformat() if d else None)


def event_dict(e) -> dict:
    return {'seq': e.seq, 'step': e.step, 'step_label': STEP_LABELS.get(e.step, e.step), 'kind': e.kind,
            'model': e.model, 'tokens_in': e.tokens_in, 'tokens_out': e.tokens_out,
            'cost_usd': float(e.cost_usd) if e.cost_usd is not None else None, 'summary': e.summary,
            'data': e.data, 'at': _iso(e.created_at)}


def events(run, after_seq: int = 0) -> list:
    from app.models.sdva import SdvaStepLog
    return [event_dict(e) for e in SdvaStepLog.query.filter(SdvaStepLog.sdva_run_id == run.id,
                                                             SdvaStepLog.seq > int(after_seq or 0))
            .order_by(SdvaStepLog.seq).all()]


WORKING_FRESH_SECONDS = 3 * HEARTBEAT_SECONDS


def activity(run) -> dict:
    """Is a worker alive on this run right now (fresh heartbeat), and how long
    since the last log entry. Drives the live view's progress bar."""
    from sqlalchemy import func
    from app.models.sdva import SdvaStepLog
    now = _now()
    hb_age = (now - run.heartbeat_at).total_seconds() if run.heartbeat_at else None
    working = bool(run.status == 'running' and run.worker_token and hb_age is not None
                   and hb_age < WORKING_FRESH_SECONDS)
    last = (_db().session.query(func.max(SdvaStepLog.created_at))
            .filter(SdvaStepLog.sdva_run_id == run.id).scalar())
    return {'working': working, 'idle_s': max(0, int((now - last).total_seconds())) if last else None,
            'stale_minutes': HEARTBEAT_STALE_MINUTES}


def state_dict(run) -> dict:
    cap, spent = float(run.budget_usd or 0), float(run.spent_usd or 0)
    try:
        cur = TIMELINE.index(run.step) if run.step in TIMELINE else len(TIMELINE)
    except ValueError:
        cur = len(TIMELINE)
    timeline = [{'key': k, 'label': STEP_LABELS[k],
                 'state': 'done' if i < cur or run.step == 'done' else ('current' if i == cur else 'pending')}
                for i, k in enumerate(TIMELINE)]
    return {'id': run.id, 'status': run.status, 'status_label': STATUS_LABELS.get(run.status, run.status),
            'step': run.step, 'step_label': STEP_LABELS.get(run.step, run.step), 'cycle': run.cycle,
            'timeline': timeline, 'error': run.error, 'activity': activity(run),
            'budget': {'cap': cap, 'spent': round(spent, 6), 'pct': round(100 * spent / cap, 1) if cap else 0,
                       'warn_pct': int(_cfg('sdva_warn_pct')), 'warned': run.warned_at is not None},
            'verdict': run.verdict, 'verdict_reason': run.verdict_reason,
            'tier': run.evidence_tier, 'tier_label': TIER_LABELS.get(run.evidence_tier, run.evidence_tier)}


def snapshot(run) -> dict:
    """Everything the live view needs; the SSE stream sends what changes."""
    from app.models.sdva import SdvaApproval, SdvaAssumption, SdvaEvidence, SdvaKillRule
    from app.services import founder_evaluation_service as fes
    venture = venture_of(run)
    arts = []
    if venture is not None:
        labels = dict(ARTIFACT_KINDS)
        for a in fes.current_artifacts(venture):
            arts.append({'kind': a.kind, 'label': labels.get(a.kind, a.kind), 'version': a.version,
                         'chars': a.char_count, 'at': _iso(a.created_at)})
    rules = []
    for r in SdvaKillRule.query.filter_by(sdva_run_id=run.id).order_by(SdvaKillRule.created_at).all():
        d = {'id': r.id, 'assumption_id': r.assumption_id, 'cycle': r.cycle, 'method': r.method,
             'method_label': METHOD_LABELS[r.method], 'metric': r.metric, 'min_sample': r.min_sample,
             'kill_below_pct': r.kill_below_pct, 'persevere_at_pct': r.persevere_at_pct, 'status': r.status,
             'content': r.test_content, 'locked_at': _iso(r.locked_at), 'closed_at': _iso(r.test_closed_at),
             'landing_url': landing_url(r) if r.public_token else None}
        if r.method == 'landing_page' and r.status in ('locked', 'evaluated'):
            d['counts'] = landing_counts(r)
        rules.append(d)
    all_ev = SdvaEvidence.query.filter_by(sdva_run_id=run.id).order_by(SdvaEvidence.created_at).all()
    replaced = {e.supersedes_id for e in all_ev if e.supersedes_id}
    listing = listing_for_venture(run.venture_id)
    from app.models.founder import StartupPage
    page = StartupPage.query.filter_by(venture_id=run.venture_id).first() if run.venture_id else None
    return {
        'run': dict(state_dict(run), area=run.area, area_mode=run.area_mode, area_requested=run.area_requested,
                    location=run.location, location_mode=run.location_mode, market=market_label(run.location),
                    location_requested=run.location_requested,
                    idea_title=run.idea_title, idea_summary=run.idea_summary, idea_problem=run.idea_problem,
                    idea_customer=run.idea_customer, venture_id=run.venture_id, created_at=_iso(run.created_at),
                    finished_at=_iso(run.finished_at), discovery=run.discovery, forces=run.forces,
                    human_roles=run.human_roles),
        'events': events(run),
        'artifacts': arts,
        'assumptions': [{'id': a.id, 'cycle': a.cycle, 'category': a.category, 'statement': a.statement,
                         'importance': a.importance, 'uncertainty': a.uncertainty, 'risk_rank': a.risk_rank,
                         'is_wtp': a.is_wtp, 'status': a.status, 'confidence': round(a.confidence, 3)}
                        for a in SdvaAssumption.query.filter_by(sdva_run_id=run.id)
                        .order_by(SdvaAssumption.cycle, SdvaAssumption.risk_rank).all()],
        'kill_rules': rules,
        'evidence': [{'id': e.id, 'assumption_id': e.assumption_id, 'kill_rule_id': e.kill_rule_id,
                      'method': METHOD_LABELS.get(e.method, e.method), 'sample': e.sample_size,
                      'successes': e.successes, 'rate': round(e.rate_pct, 1), 'result': e.result, 'source': e.source,
                      'date': e.observed_on.isoformat() if e.observed_on else None, 'gathered_by': e.gathered_by,
                      'supersedes_id': e.supersedes_id, 'superseded': e.id in replaced, 'at': _iso(e.created_at)}
                     for e in all_ev],
        'approvals': [{'id': a.id, 'kind': a.kind, 'kill_rule_id': a.kill_rule_id, 'payload': a.payload,
                       'status': a.status, 'note': a.note, 'decided_at': _iso(a.decided_at),
                       'at': _iso(a.created_at)}
                      for a in SdvaApproval.query.filter_by(sdva_run_id=run.id).order_by(SdvaApproval.created_at)],
        'listing': ({'id': listing.id, 'visibility': listing.visibility, 'status': listing.status,
                     'price_cents': sale_price_cents(listing), 'price': money(sale_price_cents(listing)),
                     'stake_pct': sale_stake_pct(listing), 'tier': listing.evidence_tier} if listing else None),
        'tier_report': tier_report(run),
        'methods': [{'key': m, 'label': METHOD_LABELS[m]} for m in METHOD_COST_ORDER if m in _cfg('sdva_methods')],
        'max_extra_budget': float(_cfg('sdva_budget_usd')),
        'reopenable': run.status == 'incomplete' and venture is not None and venture.owner_user_id is None,
        'page': ({'slug': page.slug, 'status': page.status, 'name_check': page.name_check,
                  'logo': bool(logo_file(page)), 'logo_v': int(page.updated_at.timestamp()) if page.updated_at else 0,
                  'owned_by_simisi': owned_by_simisi(page)} if page else None),
    }


STEP_FUNCS = {
    'discover': _step_discover,
    'draft': _step_draft,
    'evaluate': _step_evaluate,
    'assumptions': _step_assumptions,
    'team': _step_team,
    'kill_rules': _step_kill_rules,
    'verdict': _step_verdict,
    'publish': _step_publish,
}


def stream(run_id: str, after_seq: int = 0, max_seconds: int = 300, poll_seconds: float = 2.0, sleep=None):
    """SSE generator: new step-log rows ('log') and state changes ('state')."""
    import time
    from app.blueprints.simulations.sse import sse_event, sse_keepalive
    db = _db()
    sleep = sleep or time.sleep
    last, last_state = int(after_seq or 0), None
    start_t = time.time()
    while time.time() - start_t < max_seconds:
        try:
            db.session.rollback()          # a fresh snapshot each poll (MySQL REPEATABLE READ)
            run = get_run(run_id)
            if run is None:
                return
            for e in events(run, last):
                last = e['seq']
                yield sse_event('log', e)
            st = state_dict(run)
            if st != last_state:
                last_state = st
                yield sse_event('state', st)
        except Exception as exc:
            logger.error('sdva stream poll failed for %s: %s', run_id, exc)
        try:
            yield sse_keepalive()
        except GeneratorExit:
            return
        sleep(poll_seconds)


def visitor_hash(req) -> str:
    try:
        from app.services import startup_page_service as sps
        return sps.visitor_hash(req)
    except Exception:
        raw = '%s|%s' % (req.headers.get('X-Forwarded-For', req.remote_addr or ''), req.headers.get('User-Agent', ''))
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()
