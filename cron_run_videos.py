"""
cron_run_videos.py — Run Videos upkeep (SIM-PRD-RUNVIDEO-001 Phase 3), run by
cron every 10 minutes.

1. Sweep: expires videos past their retention, puts stuck renders back in the
   queue (or fails them past the retry limit), deletes video files with no row.
2. Automatic videos (Admin > Run Videos > "Make videos automatically"): scripts
   each cycle that finished recently and has no video row yet, then queues a
   standard-voice video when its activity score reaches the threshold; below
   it the cycle keeps its storyboard as a quiet-cycle recap. Member and platform
   caps apply exactly as for a member's click. Nothing is ever rendered in a
   member's own voice without their Generate click.

Rendering itself happens off cPanel (worker/, Cloud Run Jobs); this script only
decides what to make. Idempotent; a lock file stops two runs from overlapping.

cPanel cron command (same interpreter as cron_sdva.py), every 10 minutes:
  */10 * * * * /home/dburriyy6pdz/virtualenv/public_html/simisi/3.9/bin/python \
    /home/dburriyy6pdz/public_html/simisi/cron_run_videos.py >> \
    /home/dburriyy6pdz/public_html/simisi/cron.log 2>&1

Environment: the app's virtualenv python (bin/python) loads the cPanel app's
environment variables before running this script, so keys stay in cPanel only.
Do not create a .env.
"""
import os
import sys

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_ROOT)

import logging
logging.basicConfig(
    filename=os.path.join(APP_ROOT, 'cron.log'),
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s cron_run_videos %(message)s',
)
log = logging.getLogger(__name__)

LOCK_PATH = os.path.join(APP_ROOT, '.cron_run_videos.lock')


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
        from app.extensions import db
        from app.services import run_video_service as svc
        if not svc.rv_enabled():
            return 0
        for label, fn in (('sweep', svc.sweep), ('automatic videos', svc.auto_run)):
            try:
                out = fn()
                if out and any(out.values()):
                    log.info('%s: %s', label, out)
            except Exception as exc:
                status = 1
                log.error('%s failed: %s', label, exc, exc_info=True)
                db.session.rollback()
    return status


if __name__ == '__main__':
    sys.exit(main())
