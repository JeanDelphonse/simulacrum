"""
cron_sdva.py — Self-Directed Venture Agent upkeep (SIM-PRD-SDVA-001), run by
cron every 10 minutes.

1. Resumes runs whose worker thread died (Passenger recycled the process):
   a 'running' run with no heartbeat for 5 minutes continues from its step,
   so a run survives a closed browser and a restarted app.
2. Closes concept-test landing pages open longer than the test window
   (sdva_landing_days); their counts become a ledger entry and the run goes
   on to the verdict.
3. Deletes landing-page events (sign-up emails) older than the retention
   period (sdva_retention_days). They are never transferred to a buyer.

Idempotent; a lock file stops two runs from overlapping.

cPanel cron command (same interpreter as cron_mail.py), every 10 minutes:
  */10 * * * * /home/dburriyy6pdz/virtualenv/public_html/simisi/3.9/bin/python \
    /home/dburriyy6pdz/public_html/simisi/cron_sdva.py >> \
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
    format='[%(asctime)s] %(levelname)s cron_sdva %(message)s',
)
log = logging.getLogger(__name__)

LOCK_PATH = os.path.join(APP_ROOT, '.cron_sdva.lock')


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
    status = 0
    with app.app_context():
        from app.services import sdva_service as ss
        ss.RUN_INLINE = True        # continue runs in this process, not in threads it would not wait for
        for label, fn in (('closed landing tests', ss.close_expired_tests),
                          ('resumed runs', ss.resume_stale),
                          ('purged personal data rows', ss.purge_personal_data),
                          ('generated logos', ss.backfill_logos)):
            try:
                n = fn()
                if n:
                    log.info('%s: %s', label, n)
            except Exception as exc:
                status = 1
                log.error('%s failed: %s', label, exc, exc_info=True)
                from app.extensions import db
                db.session.rollback()
    return status


if __name__ == '__main__':
    sys.exit(main())
