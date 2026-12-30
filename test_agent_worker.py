"""Cron agent worker (agent_worker.py + cron_agents.py): cycle agents run outside the web server.

- hand_off leaves entries for a live worker, else falls back to the in-process thread
- _execute_action_sync claims an entry atomically (no double runs)
- run(): oldest cycle first, run order within a cycle, time budget, no retry loop on errors,
  entries past agent_worker_max_wait_hours are not started late
- recovery: with a live worker a never-started entry waits; an interrupted run is requeued
  once, then fails; without a worker the old behaviour holds
- Retry on a never-started entry, and Retry/Start now on a cycle run, requeue for the worker
Run: python test_agent_worker.py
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
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False)
    with app.app_context():
        from app.models.agent_action import AgentAction
        from app.models.layer6 import Layer6ActionQueue as Q, Layer6Config, Layer6Cycle
        from app.models.platform_settings import PlatformSetting
        from app.models.simulation import Simulation
        from app.models.user import User
        from app.services import agent_worker as aw, layer6 as l6
        db.create_all()
        db.engine.dispose = lambda *a, **k: None      # the test DB lives in memory (as test_compliance)
        now = datetime.utcnow()
        owner = User(id=generate_id(), email='rhea@simisi.example', full_name='Rhea Example', password_hash='x')
        other = User(id=generate_id(), email='sam@simisi.example', full_name='Sam Example', password_hash='x')
        db.session.add_all([owner, other])
        sim = Simulation(id=generate_id(), user_id=owner.id, name='Worker', status='complete')
        db.session.add(sim)
        db.session.add(Layer6Config(simulation_id=sim.id, cadence='daily', is_active=True, active_cycle_limit=30))
        db.session.commit()
        owner_id, other_id, sim_id = owner.id, other.id, sim.id

        def cycle(n, hours_ago):
            c = Layer6Cycle(id=generate_id(), simulation_id=sim_id, cycle_number=n, phase='explore',
                            actions_scored=1, actions_dispatched=1, orchestrator_reasoning='Fictional.',
                            cycle_started_at=now - timedelta(hours=hours_ago))
            db.session.add(c)
            db.session.flush()
            return c

        def entry(c, at, status='dispatched', dispatched_ago=timedelta(minutes=1), created_ago=None, aid=None):
            q = Q(id=generate_id(), simulation_id=sim_id, cycle_id=c.id, source_layer=1, action_type=at,
                  priority_score=0.5, status=status, agent_action_id=aid,
                  dispatched_at=now - dispatched_ago, created_at=now - (created_ago or dispatched_ago))
            db.session.add(q)
            db.session.commit()
            return q

        def worker(alive):
            if alive:
                aw.beat()
            else:
                PlatformSetting.query.filter_by(key=aw.HEARTBEAT_KEY).delete()
                db.session.commit()

        print('\n[1] hand_off: live worker vs fallback thread')
        started = []
        real_thread = aw._run_in_thread
        aw._run_in_thread = lambda app_, ids: started.append(list(ids))
        try:
            worker(False)
            how = aw.hand_off(['a1', 'a2'], app)
            import time as _t
            _t.sleep(0.2)
            check('no worker heartbeat: runs in a background thread, as before',
                  how == 'thread' and started == [['a1', 'a2']], (how, started))
            started.clear()
            worker(True)
            check('fresh heartbeat: left for cron_agents.py, no thread',
                  aw.hand_off(['a3'], app) == 'worker' and started == [], started)
            PlatformSetting.set(aw.HEARTBEAT_KEY, (now - timedelta(minutes=30)).isoformat())
            check('stale heartbeat (past agent_worker_alive_seconds) counts as no worker', not aw.is_alive())
            check('nothing to hand off', aw.hand_off([], app) == 'none')
        finally:
            aw._run_in_thread = real_thread

        print('\n[2] An entry is claimed once')
        import app.services.claude as claude_mod
        calls = []
        real_exec = claude_mod.execute_agent_action
        claude_mod.execute_agent_action = lambda **k: (calls.append(k['action_type']), 'Fictional output.')[1]
        try:
            c0 = cycle(1, 5)
            q0 = entry(c0, 'rate_card')
            l6._execute_action_sync(Q.query.get(q0.id))
            db.session.remove()
            n_after_first = AgentAction.query.count()
            l6._execute_action_sync(Q.query.get(q0.id))
            db.session.remove()
            q0 = Q.query.get(q0.id)
            check('first runner runs it and links its agent run',
                  calls == ['rate_card'] and q0.agent_action_id and q0.status == 'complete', (calls, q0.status))
            check('a second runner skips it and leaves no stray agent run',
                  calls == ['rate_card'] and AgentAction.query.count() == n_after_first)
        finally:
            claude_mod.execute_agent_action = real_exec

        print('\n[3] The worker run: order, budget, errors, age limit')
        order = []
        real_sync = l6._execute_action_sync

        def fake_sync(e):
            order.append(e.action_type)
            if e.action_type == 'saas_product_spec':
                raise RuntimeError('fictional failure before the claim')
            a = AgentAction(id=generate_id(), simulation_id=e.simulation_id, layer_number=1,
                            action_type=e.action_type, status='complete')
            db.session.add(a)
            db.session.flush()
            e.agent_action_id = a.id
            e.status = 'complete'
            db.session.commit()

        l6._execute_action_sync = fake_sync
        try:
            worker(True)
            older, newer = cycle(2, 4), cycle(3, 1)
            entry(newer, 'rate_card', created_ago=timedelta(minutes=5))
            entry(older, 'cold_email_campaign', created_ago=timedelta(hours=3))
            entry(older, 'saas_product_spec', created_ago=timedelta(hours=3))
            stale_id = entry(older, 'ebook_outline', dispatched_ago=timedelta(hours=30)).id
            s = aw.run(budget_seconds=600)
            first_old = [i for i, t in enumerate(order) if t in ('cold_email_campaign', 'saas_product_spec')]
            check('oldest cycle first', order and max(first_old) < order.index('rate_card'), order)
            check('an entry that errors before it starts runs once and is marked failed (no retry every minute)',
                  order.count('saas_product_spec') == 1
                  and Q.query.filter_by(action_type='saas_product_spec').first().status == 'failed', order)
            check('an entry past agent_worker_max_wait_hours is not started late', 'ebook_outline' not in order, order)
            check('recovery marks that one failed with no agent run (shown as never started)',
                  Q.query.get(stale_id).status == 'failed' and Q.query.get(stale_id).agent_action_id is None)
            check('summary counts what started', s['started'] >= 2 and s['left'] == 0, s)
            check('the run records a heartbeat', aw.is_alive())

            order.clear()
            c4 = cycle(4, 0)
            for at in ('rate_card', 'booking_page', 'role_search'):
                entry(c4, at)
            ticks = iter([0, 0, 1000, 1000, 1000, 1000])
            s = aw.run(budget_seconds=600, clock=lambda: next(ticks))
            check('past the time budget it starts no new agent and leaves the rest',
                  len(order) == 1 and s['left'] == 2, (order, s))
        finally:
            l6._execute_action_sync = real_sync

        print('\n[4] Recovery with and without a worker')
        Q.query.filter(Q.status == 'dispatched').update({'status': 'complete'})
        db.session.commit()
        c5 = cycle(5, 2)
        waiting = entry(c5, 'role_search', dispatched_ago=timedelta(hours=2))
        worker(True)
        l6.recover_stale_dispatches(sim_id)
        check('live worker: a never-started entry keeps waiting (no 45-minute failure)',
              Q.query.get(waiting.id).status == 'dispatched')
        worker(False)
        l6.recover_stale_dispatches(sim_id)
        check('no worker: it fails after STALE_WAITING_MINUTES, as before', Q.query.get(waiting.id).status == 'failed')

        worker(True)
        run1 = AgentAction(id=generate_id(), simulation_id=sim_id, layer_number=1, action_type='booking_page',
                           status='in_progress', created_at=now - timedelta(minutes=40))
        db.session.add(run1)
        db.session.flush()
        cut = entry(c5, 'booking_page', dispatched_ago=timedelta(minutes=41), aid=run1.id)
        l6.recover_stale_dispatches(sim_id)
        cut = Q.query.get(cut.id)
        check('a run interrupted part-way is put back in the queue once',
              cut.status == 'dispatched' and cut.agent_action_id is None
              and AgentAction.query.get(run1.id).error_message == l6.STALE_RUN_MESSAGE, (cut.status, cut.agent_action_id))
        run2 = AgentAction(id=generate_id(), simulation_id=sim_id, layer_number=1, action_type='booking_page',
                           status='in_progress', created_at=now - timedelta(minutes=35))
        db.session.add(run2)
        db.session.flush()
        cut.agent_action_id = run2.id
        db.session.commit()
        l6.recover_stale_dispatches(sim_id)
        check('interrupted a second time: it fails (no endless retries)', Q.query.get(cut.id).status == 'failed')

        print('\n[5] Retry buttons send cycle agents to the worker')
        client = app.test_client()

        def login(uid):
            g.pop('_login_user', None)
            with client.session_transaction() as s_:
                s_['_user_id'], s_['_fresh'] = uid, True

        never = entry(c5, 'speaking_proposals', status='failed')
        login(other_id)
        r = client.post('/api/simulations/%s/queue/%s/retry' % (sim_id, never.id))
        check("someone else's simulation: refused", r.status_code in (403, 404), r.status_code)
        login(owner_id)
        html = client.get('/simulations/%s/gcc?tab=activity' % sim_id).get_data(as_text=True)
        check('a never-started row offers Retry', 'data-run-act="requeue" data-action="%s"' % never.id in html)
        worker(True)
        r = client.post('/api/simulations/%s/queue/%s/retry' % (sim_id, never.id))
        never = Q.query.get(never.id)
        check('Retry puts it back in the queue for the worker',
              r.status_code == 200 and r.get_json()['runner'] == 'worker' and never.status == 'dispatched'
              and never.agent_action_id is None, (r.status_code, r.get_json()))
        r = client.post('/api/simulations/%s/queue/%s/retry' % (sim_id, never.id))
        check('a second click says it is already handled', r.status_code == 409, r.status_code)
        html = client.get('/simulations/%s/gcc?tab=activity' % sim_id).get_data(as_text=True)
        check('it now shows as waiting its turn', 'Waiting its turn' in html)

        import app.tasks.agent as agent_tasks
        delayed = []
        real_delay = agent_tasks.execute_agent_action_task.delay
        agent_tasks.execute_agent_action_task.delay = lambda *a: delayed.append(a)
        try:
            failed_run = AgentAction(id=generate_id(), simulation_id=sim_id, layer_number=1, action_type='rate_card',
                                     status='failed', error_message='Request timed out.', created_at=now)
            db.session.add(failed_run)
            db.session.flush()
            fe = entry(c5, 'rate_card', status='failed', aid=failed_run.id)
            r = client.post('/api/simulations/%s/agents/%s/restart' % (sim_id, failed_run.id))
            fe = Q.query.get(fe.id)
            check('Retry on a cycle run: requeued for the worker, not run inside the request',
                  r.status_code == 200 and r.get_json()['status'] == 'queued' and not delayed
                  and fe.status == 'dispatched' and fe.agent_action_id is None, (r.get_json(), delayed))
        finally:
            agent_tasks.execute_agent_action_task.delay = real_delay

        print('\n[6] Cycle dispatch no longer starts its own thread')
        import inspect
        src = inspect.getsource(l6.run_cycle) if hasattr(l6, 'run_cycle') else open(l6.__file__, encoding='utf-8').read()
        check('run_cycle hands entries to agent_worker', 'agent_worker.hand_off(' in src and '_bg_runner' not in src)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED:\n  ' + '\n  '.join(FAIL))
        sys.exit(1)


if __name__ == '__main__':
    main()
