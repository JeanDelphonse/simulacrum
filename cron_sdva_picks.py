"""
cron_sdva_picks.py — the /ventures daily picks (docs/sdva-ventures-claude-code.md
Step 4), run by cron every 15 minutes.

The job does its work only when it is due in the configured time zone
(Admin -> SDVA -> Settings -> Daily picks): once the daily run time has passed
it picks the NEXT day's ventures at random, saves them, then researches one
sourced market fact for each within the spend cap. If today has no picks yet
(a missed night or the first deploy) it makes today's too. With no "Maximum AI
spend per daily run" set it does nothing at all.

The app runs the same job itself every 15 minutes (app/scheduler.py,
sdva-daily-picks), so this cron line is optional: it keeps the picks coming
when the site has had no visitors and its workers are asleep. Both share one
database lock (sdva_picks_service.acquire_lock), so they never run at once.

Idempotent: a finished day is left alone and an interrupted one resumes with
the same picks. A lock file stops two cron runs from overlapping.

cPanel cron command (same interpreter as cron_sdva.py), every 15 minutes:
  */15 * * * * /home/dburriyy6pdz/virtualenv/public_html/simisi/3.9/bin/python \
    /home/dburriyy6pdz/public_html/simisi/cron_sdva_picks.py >> \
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
    format='[%(asctime)s] %(levelname)s cron_sdva_picks %(message)s',
)
log = logging.getLogger(__name__)

LOCK_PATH = os.path.join(APP_ROOT, '.cron_sdva_picks.lock')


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
        from app.services import sdva_picks_service as sps
        out = sps.run_due()
        if out.get('ran') or out.get('failed'):
            log.info('daily picks: ran %s, failed %s', out.get('ran'), out.get('failed'))
        elif out.get('skipped'):
            log.info('daily picks skipped: %s', out['skipped'])
        return 1 if out.get('failed') else 0


if __name__ == '__main__':
    sys.exit(main())
