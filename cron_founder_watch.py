"""
cron_founder_watch.py — Founder Track outside-forces watch, daily
(sql/084), run by cron once a day.

Re-runs Competitor Watch, Environment Watch and Regulatory Scan for each paid,
active venture whose last run is older than Admin -> Founder Track -> Watch
cadence (fnd_watch_cadence; 'off' does nothing). The same function also runs
in-process from app/scheduler.py; it is idempotent (a step that just ran is no
longer due), and cron is the guarantee because Passenger can stop an idle
process (and APScheduler with it). A lock file
stops two runs from overlapping.

cPanel cron command (same interpreter as cron_mail.py), daily at 06:40:
  40 6 * * * /home/dburriyy6pdz/virtualenv/public_html/simisi/3.9/bin/python \
    /home/dburriyy6pdz/public_html/simisi/cron_founder_watch.py >> \
    /home/dburriyy6pdz/public_html/simisi/cron.log 2>&1

Environment: the app's virtualenv python (bin/python) loads the cPanel app's
environment variables before running this script (the set_env_vars.py line in
cron.log), so keys stay in cPanel only. Do not create a .env.
"""
import os
import sys

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_ROOT)

import logging
logging.basicConfig(
    filename=os.path.join(APP_ROOT, 'cron.log'),
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s cron_founder_watch %(message)s',
)
log = logging.getLogger(__name__)

LOCK_PATH = os.path.join(APP_ROOT, '.cron_founder_watch.lock')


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
        from app.services import founder_outside_forces
        try:
            res = founder_outside_forces.run_due()
            log.info('founder watch: %s', res)
            if res.get('failed'):
                return 1
        except Exception as exc:
            log.error('founder watch failed: %s', exc, exc_info=True)
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
