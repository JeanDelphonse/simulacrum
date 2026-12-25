"""
cron_ai_team.py — the AI team's work loop (/admin/ai-team), run by cron every
2 minutes.

Each call does what `flask ai-team-work` does (AITeam.work): it closes a run
whose worker died, queues any schedules that are due, then runs at most one
waiting job to the end. Nothing runs while AI team -> Settings is incomplete or
switched off, so the line is safe to install before the team is configured;
while runs are waiting, cron.log says why (or that a job is still running).
A run keeps going after the admin closes the browser: it lives in this process,
not in the web request.

A lock file stops two cron calls from overlapping, so one job runs at a time and
the monthly budget stays exact. A long job simply holds the lock; later calls
skip until it finishes.

cPanel cron command (same interpreter as cron_sdva.py), every 2 minutes:
  */2 * * * * /home/dburriyy6pdz/virtualenv/public_html/simisi/3.9/bin/python \
    /home/dburriyy6pdz/public_html/simisi/cron_ai_team.py >> \
    /home/dburriyy6pdz/public_html/simisi/cron.log 2>&1

Environment: the app's virtualenv python (bin/python) loads the cPanel app's
environment variables before running this script (the set_env_vars.py line in
cron.log), so keys stay in cPanel only. Do not create a .env.
"""
import os
import sys

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_ROOT)
# This process only runs AI team jobs; the web app's own scheduler stays in the web app.
os.environ.setdefault('SIMISI_NO_SCHEDULER', '1')

import logging
logging.basicConfig(
    filename=os.path.join(APP_ROOT, 'cron.log'),
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s cron_ai_team %(message)s',
)
log = logging.getLogger(__name__)

LOCK_PATH = os.path.join(APP_ROOT, '.cron_ai_team.lock')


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
            log.info('previous run still going; skipping')
            return 0
    from app import create_app
    app = create_app('production')
    with app.app_context():
        team = app.extensions['ai_team']
        try:
            n = team.work(max_jobs=1)
        except Exception as exc:
            log.error('work loop failed: %s', exc, exc_info=True)
            return 1
        if n:
            log.info('%s job(s) run', n)
        else:
            # Say why queued runs are not starting, so "Waiting" is explainable from cron.log.
            waiting = team.m.Run.query.filter_by(status='queued').count()
            problem = team.not_ready()
            if waiting and problem:
                log.warning('%s run(s) waiting, not started: %s', waiting, problem)
            elif waiting and team.m.Run.query.filter_by(status='running').first():
                log.info('%s run(s) waiting behind a running job', waiting)
    return 0


if __name__ == '__main__':
    sys.exit(main())
