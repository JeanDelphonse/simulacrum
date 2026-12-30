"""
cron_agents.py — runs the agents each GCC cycle dispatched, every minute.

Agents used to run in a background thread inside the Passenger web process,
and a Passenger restart or idle reap killed every agent still waiting its
turn ("Never started" in the GCC). This job runs them from the database queue
outside the web server instead (app/services/agent_worker.py):

1. Records a heartbeat. While it is fresh, cycles leave their agents for this
   job; if it goes stale (agent_worker_alive_seconds), the web app falls back
   to its old background thread, so nothing waits on a missing cron line.
2. Recovers dead runs: an agent interrupted part-way goes back in the queue
   once; a second interruption is a failure with its reason shown.
3. Starts waiting agents, oldest cycle first and in run order, until
   agent_worker_budget_seconds is spent; the rest wait for the next minute.

A lock file stops two runs from overlapping. A run that finds the lock taken
only records the heartbeat (the busy run is alive, just inside a long agent).

cPanel cron command (same interpreter as cron_generate.py), every minute:
  * * * * * /home/dburriyy6pdz/virtualenv/public_html/simisi/3.9/bin/python \
    /home/dburriyy6pdz/public_html/simisi/cron_agents.py >> \
    /home/dburriyy6pdz/public_html/simisi/cron.log 2>&1

Environment: the app's virtualenv python (bin/python) loads the cPanel app's
environment variables before running this script (the set_env_vars.py line in
cron.log), so keys stay in cPanel only. Do not create a .env.
"""
import os
import sys

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_ROOT)
os.environ.setdefault('SIMISI_NO_SCHEDULER', '1')   # don't start the web app's in-process jobs here

import logging
logging.basicConfig(
    filename=os.path.join(APP_ROOT, 'cron.log'),
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s cron_agents %(message)s',
)
log = logging.getLogger(__name__)

LOCK_PATH = os.path.join(APP_ROOT, '.cron_agents.lock')


def _app():
    from app import create_app
    return create_app('production')


def main():
    try:
        import fcntl
    except ImportError:          # Windows dev: no overlap protection needed
        fcntl = None
    lock = open(LOCK_PATH, 'w')
    if fcntl is not None:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            # The previous run is inside a long agent: it is alive, say so.
            with _app().app_context():
                from app.services import agent_worker
                agent_worker.beat()
            return 0
    app = _app()
    with app.app_context():
        from app.services import agent_worker
        try:
            s = agent_worker.run()
        except Exception as exc:
            log.error('agent worker failed: %s', exc, exc_info=True)
            from app.extensions import db
            db.session.rollback()
            return 1
        if s['recovered'] or s['started'] or s['left']:
            log.info('recovered %(recovered)d, started %(started)d, left for next run %(left)d', s)
    return 0


if __name__ == '__main__':
    sys.exit(main())
