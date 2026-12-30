"""GCC: a failed or stopped agent run says why.

- run_failure.reason maps raw errors to plain sentences; a queue entry with no agent
  run "never started" (the server restarted before its turn).
- Activity's "Agents in this cycle" shows the reason under the status; the raw error
  is shown to admins only.
- The cycle details "Did not finish" list carries the same reason.
Run: python test_run_failure.py
"""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('FLASK_ENV', 'testing')

PASS, FAIL = [], []


def check(label, cond, detail=''):
    (PASS if cond else FAIL).append(label)
    print(('  ok   ' if cond else '  FAIL ') + label + ('' if cond else '  -- %s' % (detail,)))


def main():
    from app import create_app
    from app.extensions import db
    from flask import g
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False, PROPAGATE_EXCEPTIONS=True)
    with app.app_context():
        from app.models.agent_action import AgentAction
        from app.models.layer6 import Layer6ActionQueue, Layer6Config, Layer6Cycle
        from app.models.simulation import Simulation
        from app.models.user import User
        from app.services import run_failure as rf
        from app.services.layer6 import STALE_RUN_MESSAGE
        db.create_all()

        print('\n[1] Raw errors become plain reasons')
        cases = {
            "Error code: 400 - {'type': 'error', 'error': {'message': 'Your credit balance is too low'}}": 'account issue on our side',
            'Error code: 529 - overloaded_error': 'busy',
            'Request timed out.': 'took too long',
            'Expecting value: line 1 column 1 (char 0)': 'incomplete',
            STALE_RUN_MESSAGE: 'Interrupted',
            'Timed out — marked failed by stale cleanup': 'Interrupted',
            'Stopped by user': 'You stopped it',
            "HTTPSConnectionPool(host='x'): Max retries exceeded": "couldn't reach",
            'KeyError: prospects': 'Something unexpected',
            '': 'Something unexpected',
        }
        for raw, want in cases.items():
            got = rf.reason(raw)
            check('%r -> %s' % (raw[:40], want), want in got, got)
        check('no agent run means it never started', 'Never started' in rf.reason(None, started=False))
        check('admin detail is trimmed', len(rf.detail('x' * 1000)) == 300)

        print('\n[2] Activity shows the reason; admins also see the raw error')
        now = datetime.utcnow()
        owner = User(id=generate_id(), email='rhea@simisi.example', full_name='Rhea Example', password_hash='x')
        db.session.add(owner)
        sim = Simulation(id=generate_id(), user_id=owner.id, name='Runs', status='complete')
        db.session.add(sim)
        db.session.add(Layer6Config(simulation_id=sim.id, cadence='daily', is_active=True, active_cycle_limit=30))
        cyc = Layer6Cycle(id=generate_id(), simulation_id=sim.id, cycle_number=1, phase='explore',
                          actions_scored=3, actions_dispatched=3, orchestrator_reasoning='Fictional.',
                          cycle_started_at=now - timedelta(hours=2), cycle_completed_at=now - timedelta(hours=1))
        db.session.add(cyc)
        db.session.flush()
        raw = "Error code: 400 - Your credit balance is too low (req_fictional123)"
        a_fail = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='rate_card',
                             status='failed', error_message=raw, created_at=now - timedelta(hours=2))
        a_stop = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='booking_page',
                             status='cancelled', error_message='Stopped by user', created_at=now - timedelta(hours=2))
        db.session.add_all([a_fail, a_stop])
        db.session.flush()
        for at, st, aid in (('rate_card', 'failed', a_fail.id), ('booking_page', 'failed', a_stop.id),
                            ('cold_email_campaign', 'failed', None)):
            db.session.add(Layer6ActionQueue(simulation_id=sim.id, cycle_id=cyc.id, source_layer=1, action_type=at,
                                             priority_score=0.5, status=st, agent_action_id=aid,
                                             dispatched_at=now - timedelta(hours=2)))
        db.session.commit()

        client = app.test_client()

        def login(uid):
            g.pop('_login_user', None)
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        login(owner.id)
        r = client.get('/simulations/%s/gcc?tab=activity' % sim.id)
        html = r.get_data(as_text=True)
        check('Activity loads', r.status_code == 200, (r.status_code, html[:1500]))
        check('credit failure explained in plain words', 'account issue on our side' in html)
        check('stopped run says the member stopped it', 'You stopped it.' in html)
        check('entry with no agent run says it never started', 'Never started' in html)
        check('members do not see the raw error', 'req_fictional123' not in html and 'Admin:' not in html)
        check('reason is announced to screen readers with a label', '<span class="gcc-sr">Why: </span>' in html)

        d = client.get('/api/simulations/%s/layer6/cycles/%s/activity' % (sim.id, cyc.id)).get_json()
        reasons = {a['action_type']: a.get('fail_reason') for a in d['agents']}
        check('"Did not finish" data carries each reason',
              'account issue' in (reasons.get('rate_card') or '')
              and 'Never started' in (reasons.get('cold_email_campaign') or ''), reasons)
        check('raw error not in the member JSON', 'req_fictional123' not in str(reasons))

        # The GCC is owner-only, so an admin sees the raw error on their own simulation.
        owner.is_admin = True
        db.session.commit()
        login(owner.id)
        html = client.get('/simulations/%s/gcc?tab=activity' % sim.id).get_data(as_text=True)
        check('an admin owner sees the raw error too', 'Admin: ' in html and 'req_fictional123' in html)
        owner.is_admin = False
        db.session.commit()
        login(owner.id)
        html = client.get('/simulations/%s/gcc?tab=agents&view=table' % sim.id).get_data(as_text=True)
        check('Agents table shows the reason as well', 'account issue on our side' in html)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED:\n  ' + '\n  '.join(FAIL))
        sys.exit(1)


if __name__ == '__main__':
    main()
