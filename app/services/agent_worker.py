"""Runs the agents a cycle dispatched, from cron instead of the web server.

Why: with no Redis/Celery on GoDaddy, a cycle used to run its agents one after
another in a daemon thread inside the Passenger web process. Passenger recycles
that process (deploys, restarts, idle reaping), and every agent still waiting
its turn died with it; recover_stale_dispatches later marked them failed
("Never started"). The queue itself (Layer6ActionQueue) is already in the
database, so only the runner had to move.

How:
- cron_agents.py calls run() every minute. A lock file stops two runs from
  overlapping. Each run records a heartbeat, recovers dead runs, then starts
  waiting entries in cycle and run order until its time budget is spent
  (sim_page_config agent_worker_budget_seconds).
- A cycle, an approved escalation and Retry / Start now only leave entries
  waiting (status dispatched, no agent run yet) when the worker is alive
  (heartbeat newer than agent_worker_alive_seconds). Otherwise hand_off()
  starts the old in-process thread, so nothing waits on a cron that isn't set up.
- layer6._execute_action_sync claims an entry atomically, so the worker, the
  fallback thread and a click never run the same entry twice.
- A run interrupted part-way is put back in the queue once
  (layer6.recover_stale_dispatches); a second interruption is a failure.
- Entries that waited longer than agent_worker_max_wait_hours are marked
  never started instead of being run late.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

HEARTBEAT_KEY = 'agent_worker_heartbeat'


def _setting(key):
    from app.services import sim_page_config
    return sim_page_config.get(key)


# ---------------------------------------------------------------------------
# Heartbeat
# ---------------------------------------------------------------------------

def beat(now: datetime | None = None) -> None:
    from app.models.platform_settings import PlatformSetting
    PlatformSetting.set(HEARTBEAT_KEY, (now or datetime.utcnow()).replace(microsecond=0).isoformat())


def last_seen() -> datetime | None:
    try:
        from app.models.platform_settings import PlatformSetting
        raw = PlatformSetting.get(HEARTBEAT_KEY, None)
        return datetime.fromisoformat(raw) if raw else None
    except Exception:
        return None


def is_alive(now: datetime | None = None) -> bool:
    seen = last_seen()
    if seen is None:
        return False
    return (now or datetime.utcnow()) - seen <= timedelta(seconds=int(_setting('agent_worker_alive_seconds')))


def max_wait() -> timedelta:
    return timedelta(hours=int(_setting('agent_worker_max_wait_hours')))


# ---------------------------------------------------------------------------
# Handing entries over (cycle dispatch, approvals, Retry)
# ---------------------------------------------------------------------------

def hand_off(entry_ids, app=None) -> str:
    """Make sure these dispatched entries get run. Returns 'worker' when cron_agents.py
    will pick them up, 'thread' when they run in this process (no live worker), or
    'none' when there is nothing to run."""
    ids = [i for i in (entry_ids or []) if i]
    if not ids:
        return 'none'
    if is_alive():
        logger.info('Agent worker: %d entr%s left for cron_agents.py', len(ids), 'y' if len(ids) == 1 else 'ies')
        return 'worker'
    if app is None:
        from flask import current_app
        app = current_app._get_current_object()
    import threading
    threading.Thread(target=_run_in_thread, args=(app, ids), daemon=True).start()
    logger.warning('Agent worker not seen recently: running %d entr%s in the web process',
                   len(ids), 'y' if len(ids) == 1 else 'ies')
    return 'thread'


def _run_in_thread(app, ids):
    # Sequential, not one thread per agent: heavy agents running at once exhaust the
    # shared-hosting MySQL connection limit ("MySQL server has gone away").
    from app.extensions import db
    from app.models.layer6 import Layer6ActionQueue
    from app.services.layer6 import _execute_action_sync
    for eid in ids:
        try:
            with app.app_context():
                fresh = db.session.get(Layer6ActionQueue, eid)
                if fresh and fresh.status == Layer6ActionQueue.STATUS_DISPATCHED and not fresh.agent_action_id:
                    _execute_action_sync(fresh)
        except Exception as ex:
            logger.error('Background action execution failed for entry %s: %s', eid, ex)
        finally:
            try:
                db.session.remove()
            except Exception:
                pass


def requeue(entry, now: datetime | None = None) -> None:
    """Put an entry back to waiting (no agent run yet). The caller commits."""
    from app.models.layer6 import Layer6ActionQueue
    entry.agent_action_id = None
    entry.status = Layer6ActionQueue.STATUS_DISPATCHED
    entry.dispatched_at = now or datetime.utcnow()
    entry.completed_at = None


# ---------------------------------------------------------------------------
# The worker
# ---------------------------------------------------------------------------

def waiting_entries(now: datetime | None = None, exclude=()) -> list:
    """Dispatched entries with no agent run, oldest cycle first, each cycle in run order."""
    from app.models.layer6 import Layer6ActionQueue
    from app.services.layer6 import _run_order_key
    now = now or datetime.utcnow()
    rows = Layer6ActionQueue.query.filter(
        Layer6ActionQueue.status == Layer6ActionQueue.STATUS_DISPATCHED,
        Layer6ActionQueue.agent_action_id.is_(None),
        Layer6ActionQueue.dispatched_at >= now - max_wait(),
    ).all()
    rows = [r for r in rows if r.id not in exclude]
    first = {}
    for r in rows:
        first[r.cycle_id] = min(first.get(r.cycle_id, r.created_at), r.created_at)
    return sorted(rows, key=lambda r: (first[r.cycle_id], _run_order_key(r.action_type), r.created_at))


def recover_all() -> int:
    """Recover dead or expired runs for every simulation that has a dispatched entry."""
    from app.extensions import db
    from app.models.layer6 import Layer6ActionQueue
    from app.services.layer6 import recover_stale_dispatches
    sims = [r[0] for r in db.session.query(Layer6ActionQueue.simulation_id).filter(
        Layer6ActionQueue.status == Layer6ActionQueue.STATUS_DISPATCHED).distinct().all()]
    n = 0
    for sid in sims:
        try:
            n += recover_stale_dispatches(sid)
        except Exception:
            db.session.rollback()
            logger.warning('Agent worker: recovery failed for %s', sid, exc_info=True)
    return n


def _fail_if_unclaimed(entry_id) -> None:
    """An entry that raised before any agent run was created would be picked up again
    every minute; mark it failed instead (the cron log has the error)."""
    from app.extensions import db
    from app.models.layer6 import Layer6ActionQueue
    e = db.session.get(Layer6ActionQueue, entry_id)
    if e is not None and e.status == Layer6ActionQueue.STATUS_DISPATCHED and not e.agent_action_id:
        e.status = Layer6ActionQueue.STATUS_FAILED
        db.session.commit()


def run(budget_seconds: int | None = None, clock=time.monotonic) -> dict:
    """One worker pass. Returns counts for the cron log."""
    from app.extensions import db
    from app.services.layer6 import _execute_action_sync
    budget = int(budget_seconds if budget_seconds is not None else _setting('agent_worker_budget_seconds'))
    start = clock()
    beat()
    summary = {'recovered': recover_all(), 'started': 0, 'left': 0}
    tried = set()
    while True:
        if clock() - start >= budget:
            summary['left'] = len(waiting_entries(exclude=tried))
            break
        queue = waiting_entries(exclude=tried)
        if not queue:
            break
        entry = queue[0]
        entry_id = entry.id
        tried.add(entry_id)       # never loop on an entry that fails before it is claimed
        try:
            _execute_action_sync(entry)
            summary['started'] += 1
        except Exception:
            logger.exception('Agent worker: entry %s failed', entry.id)
            try:
                db.session.rollback()
                _fail_if_unclaimed(entry_id)
            except Exception:
                db.session.rollback()
        finally:
            try:
                db.session.remove()
            except Exception:
                pass
        beat()
    return summary
