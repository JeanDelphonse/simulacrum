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

Without a terminal, use cPanel -> Setup Python App -> "Execute python script":
  cron_ai_team.py --check   read-only status: database type, whether the Claude
                            key arrives, runs waiting/running, what blocks them,
                            and the worker's last cron.log line. Starts nothing.
  cron_ai_team.py --run     start the next waiting job now and print the outcome
                            (spends tokens; the box waits until the job ends).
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


def _lock(fcntl):
    """Open and try the lock file. Returns (file, got_it)."""
    lock = open(LOCK_PATH, 'w')
    if fcntl is None:
        return lock, True
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock, True
    except OSError:
        return lock, False


def _last_log_line():
    """The worker's most recent line in cron.log, or None."""
    path = os.path.join(APP_ROOT, 'cron.log')
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 2_000_000))
            # Only the worker's own messages, not the app start-up lines every call writes under the same name.
            own = ('job(s) run', 'waiting', 'previous run still going', 'work loop failed')
            lines = [ln for ln in f.read().decode('utf-8', 'replace').splitlines()
                     if ' cron_ai_team ' in ln and any(k in ln for k in own)]
        return lines[-1] if lines else None
    except OSError:
        return None


def check():
    """--check: read-only status for cPanel's "Execute python script" box. Starts nothing; prints no secrets."""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    from app import create_app
    app = create_app('production')
    uri = app.config.get('SQLALCHEMY_DATABASE_URI') or ''
    print('Database type:', uri.split(':')[0] or 'not set',
          '(should be mysql; sqlite means DATABASE_URL did not reach this process)')
    print('ANTHROPIC_API_KEY reaches this process:', 'yes' if os.environ.get('ANTHROPIC_API_KEY') else 'NO')
    lock, got = _lock(fcntl)
    lock.close()
    print('A job is running in another process right now:', 'no' if got else 'yes')
    with app.app_context():
        team = app.extensions['ai_team']
        try:
            R = team.m.Run
            waiting = R.query.filter_by(status='queued').count()
            running = R.query.filter_by(status='running').count()
            oldest = R.query.filter_by(status='queued').order_by(R.created_at).first()
            print('Runs waiting:', waiting, '| running:', running,
                  '| oldest waiting since:', oldest.created_at.strftime('%b %d %H:%M UTC') if oldest else '-')
            print('Blocked by:', team.not_ready() or 'nothing - READY')
        except Exception as exc:
            print('Cannot read the AI team tables:', type(exc).__name__, str(exc).splitlines()[0][:200])
            return 1
    print('Last worker line in cron.log:', _last_log_line() or 'none found')
    return 0


def main(verbose=False):
    def say(level, msg, *args):
        getattr(log, level)(msg, *args)
        if verbose:
            print(msg % args)
    try:
        import fcntl
    except ImportError:          # Windows dev: no overlap protection needed
        fcntl = None
    lock, got = _lock(fcntl)
    if not got:
        say('info', 'previous run still going; skipping')
        return 0
    from app import create_app
    app = create_app('production')
    with app.app_context():
        team = app.extensions['ai_team']
        try:
            n = team.work(max_jobs=1)
        except Exception as exc:
            log.error('work loop failed: %s', exc, exc_info=True)
            if verbose:
                print('work loop failed: %s: %s' % (type(exc).__name__, exc))
            return 1
        if n:
            last = team.m.Run.query.filter(team.m.Run.finished_at.isnot(None)).order_by(team.m.Run.finished_at.desc()).first()
            say('info', '%s job(s) run', n)
            if verbose and last:
                print('Last finished run: %s / %s -> %s, $%.4f%s' % (last.agent, last.task, last.status, last.cost_usd,
                                                                     ', ' + last.error if last.error else ''))
        else:
            # Say why queued runs are not starting, so "Waiting" is explainable from cron.log.
            waiting = team.m.Run.query.filter_by(status='queued').count()
            problem = team.not_ready()
            if waiting and problem:
                say('warning', '%s run(s) waiting, not started: %s', waiting, problem)
            elif waiting and team.m.Run.query.filter_by(status='running').first():
                say('info', '%s run(s) waiting behind a running job', waiting)
            elif verbose:
                print('Nothing to run: %s run(s) waiting.' % waiting)
    return 0


if __name__ == '__main__':
    if '--check' in sys.argv:
        sys.exit(check())
    sys.exit(main(verbose='--run' in sys.argv))
