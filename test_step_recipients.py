"""Scheduled email steps always have a recipient (fix for "Unknown contact" in GCC Activity).

- create_steps_from_artifact matches a prospect to the CRM by email when the artifact
  has no crm_contact_id, and creates no per-person step when nobody matches.
- An older step with no person shows "No recipient" and cannot be edited, only stopped.
- repair_orphan_steps.py: dry run changes nothing; --stop cancels; --rebuild schedules
  follow-ups for matched contacts, without a second first email for anyone already emailed.
Run: python test_step_recipients.py
"""
import json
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
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')
    with app.app_context(), app.test_request_context('/'):
        from app.models.action_step import ActionStep
        from app.models.agent_action import AgentAction
        from app.models.contact import Contact
        from app.models.outreach_email import EmailLog
        from app.models.simulation import Simulation
        from app.models.user import User
        from app.services import action_step_service as svc, step_edit_service
        import repair_orphan_steps
        db.create_all()
        now = datetime.utcnow()
        u = User(id=generate_id(), email='rhea@simisi.example', full_name='Rhea Example', password_hash='x')
        db.session.add(u)
        sim = Simulation(id=generate_id(), user_id=u.id, name='Steps', status='complete')
        db.session.add(sim)
        dana = Contact(id=generate_id(), user_id=u.id, first_name='Dana', last_name='Reyes',
                       email='dana@acme.example', company_name='Acme Example')
        db.session.add(dana)
        db.session.commit()

        def run(prospects):
            a = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='cold_email_campaign',
                            status='complete', created_at=now)
            a.artifact = json.dumps({'prospects': prospects})
            db.session.add(a)
            db.session.commit()
            return a

        seq = [{'subject': 'Hello Dana', 'body': 'Hi'}, {'subject': 'Following up', 'body': 'Again'},
               {'subject': 'Last note', 'body': 'Bye'}]

        print('\n[1] A prospect without crm_contact_id is matched to the CRM by email')
        a1 = run([{'first_name': 'Dana', 'last_name': 'Reyes', 'email': 'DANA@acme.example', 'sequence': seq}])
        n = svc.create_steps_from_artifact(a1.id, sim.id, 'cold_email_campaign', a1.artifact)
        steps = ActionStep.query.filter_by(agent_action_id=a1.id).all()
        check('three steps, all for Dana', n == 3 and all(svc._step_contact_id(s) == dana.id for s in steps),
              [(s.step_number, svc._step_contact_id(s)) for s in steps])
        check('subjects come from her sequence', sorted(s.subject for s in steps) == sorted(x['subject'] for x in seq))

        print('\n[2] Nobody matches: no per-person step is created (no orphans)')
        a2 = run([{'first_name': 'Sam', 'last_name': 'Nobody', 'email': 'sam@nowhere.example', 'sequence': seq}])
        n2 = svc.create_steps_from_artifact(a2.id, sim.id, 'cold_email_campaign', a2.artifact)
        check('zero steps', n2 == 0 and ActionStep.query.filter_by(agent_action_id=a2.id).count() == 0, n2)

        print('\n[3] An older step with no person says so and cannot be edited')
        a3 = run([{'first_name': 'Dana', 'last_name': 'Reyes', 'email': 'dana@acme.example', 'sequence': seq}])
        orph = []
        for k, days in ((1, 0), (2, 3), (3, 7)):
            s = ActionStep(id=generate_id(), agent_action_id=a3.id, simulation_id=sim.id, step_number=k,
                           total_steps=3, action_type='cold_email_campaign',
                           step_type='email_send' if k == 1 else 'email_followup',
                           scheduled_for=now + timedelta(days=days), condition_type=None if k == 1 else 'no_reply')
            s.payload = {}
            db.session.add(s)
            orph.append(s)
        db.session.commit()
        row = step_edit_service.step_row(orph[1], {})
        check('"No recipient", not "Unknown contact"', row['no_recipient'] is True and row['to_name'] == ''
              and 'No one is attached' in (row['wont_send'] or ''), row)
        ok, msg = step_edit_service.apply_edit(orph[1], {'subject': 'x'}, u.id)
        check('editing it is refused with a plain reason', not ok and 'cannot send' in msg, msg)
        ok, _ = step_edit_service.cancel(orph[0], u.id)
        db.session.rollback()
        check('it can still be stopped', ok)

        print('\n[4] repair_orphan_steps.py')
        db.session.add(EmailLog(simulation_id=sim.id, contact_id=dana.id, action_id=a3.id, subject='Hello Dana',
                                from_email='simi@simisi.example', from_name='Rhea', to_email=dana.email))
        db.session.commit()
        lines = []
        res = repair_orphan_steps.repair(sim=sim.id, out=lambda *a: lines.append(' '.join(map(str, a))))
        check('dry run finds the three orphans and changes nothing',
              res['orphans'] == 3 and res['stopped'] == 0
              and ActionStep.query.filter_by(agent_action_id=a3.id, status='scheduled').count() == 3, res)
        check('dry run names who a rebuild would schedule for', any('Dana Reyes' in l for l in lines), lines)
        res = repair_orphan_steps.repair(sim=sim.id, stop=True, rebuild=True, out=lambda *a: None)
        live = ActionStep.query.filter(ActionStep.agent_action_id == a3.id, ActionStep.status == 'scheduled').all()
        check('stop cancels the orphans', res['stopped'] == 3 and ActionStep.query.filter_by(
            agent_action_id=a3.id, status='cancelled').count() == 3, res)
        check('rebuild schedules the follow-ups for Dana only, not a second first email',
              res['rebuilt'] == 2 and sorted(s.step_number for s in live) == [2, 3]
              and all(svc._step_contact_id(s) == dana.id for s in live), [(s.step_number, svc._step_contact_id(s)) for s in live])
        res = repair_orphan_steps.repair(sim=sim.id, stop=True, rebuild=True, out=lambda *a: None)
        check('running it again finds nothing', res['orphans'] == 0, res)
        check('a rebuild never runs twice for the same person',
              ActionStep.query.filter(ActionStep.agent_action_id == a3.id, ActionStep.status == 'scheduled').count() == 2)

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED:\n  ' + '\n  '.join(FAIL))
        sys.exit(1)


if __name__ == '__main__':
    main()
