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

        print('\n[5] Consulting Outreach: its one written email per person')
        from app.models.artifact import ArtifactVersion
        maria = Contact(id=generate_id(), user_id=u.id, first_name='Maria', last_name='Chen',
                        email='maria@techventures.example', company_name='TechVentures Example')
        rachel = Contact(id=generate_id(), user_id=u.id, first_name='Rachel', last_name='Torres',
                         email='rachel@bank.example', company_name='Bank Example')
        db.session.add_all([maria, rachel])
        db.session.commit()
        co = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='consulting_outreach',
                         status='complete', created_at=now)
        co.artifact = json.dumps({'agent': 'consulting_outreach', 'prospects': [
            {'first_name': 'Maria', 'last_name': 'Chen', 'email': maria.email, 'crm_contact_id': maria.id,
             'email_draft': {'subject': 'Data governance for CTOs', 'body': 'Hi Maria,\n\nA short note.'}},
            {'first_name': 'Rachel', 'last_name': 'Torres', 'email': rachel.email, 'crm_contact_id': rachel.id,
             'email_draft': {'subject': 'Your governance lead search', 'body': 'Hi Rachel,\n\nA thought.'}}]})
        db.session.add(co)
        db.session.add(EmailLog(simulation_id=sim.id, contact_id=maria.id, action_id=co.id,
                                subject='Data governance for CTOs', from_email='simi@simisi.example',
                                from_name='Rhea', to_email=maria.email, sent_at=now))
        db.session.commit()
        svc.create_steps_from_artifact(co.id, sim.id, 'consulting_outreach', co.artifact)
        cs = ActionStep.query.filter_by(agent_action_id=co.id).all()
        mine = lambda c, n: next((x for x in cs if svc._step_contact_id(x) == c.id and x.step_number == n), None)
        check('no repeat first email for someone the agent already emailed', mine(maria, 1) is None and mine(maria, 2))
        r1 = mine(rachel, 1)
        check('first email carries the written subject and message',
              r1 is not None and r1.subject == 'Your governance lead search'
              and 'A thought.' in r1.payload.get('html_body', ''), r1 and (r1.subject, r1.payload))
        check('a follow-up gets "Re: <subject>"', mine(rachel, 2).subject == 'Re: Your governance lead search')

        print('\n[6] Steps made before this fix (empty subject and message)')
        old = {}
        for c, n, typ in ((maria, 1, 'email_send'), (maria, 2, 'email_followup')):
            x = ActionStep(id=generate_id(), agent_action_id=co.id, simulation_id=sim.id, step_number=n, total_steps=3,
                           action_type='consulting_outreach', step_type=typ, subject='',
                           scheduled_for=now + timedelta(days=n - 1), condition_ref=c.id,
                           condition_type=None if n == 1 else 'no_reply')
            x.payload = {'contact_id': c.id, 'first_name': c.first_name, 'last_name': c.last_name}
            db.session.add(x)
            old[n] = x
        db.session.commit()
        row1 = step_edit_service.step_row(old[1], {maria.id: maria})
        check('a first email the agent already sent says so, and cannot be edited',
              row1['already_sent'] and 'Already sent on' in row1['wont_send']
              and row1['subject'] == 'Data governance for CTOs', row1)
        ok, msg = step_edit_service.apply_edit(old[1], {'subject': 'A new one'}, u.id)
        check('editing that repeat is refused (a new subject would send a second email)', not ok and 'already went out' in msg, msg)
        d2 = step_edit_service.detail(old[2])
        row2 = step_edit_service.step_row(old[2], {maria.id: maria})
        check('a follow-up the agent never wrote: subject shown, message empty, said plainly',
              d2['subject'] == 'Re: Data governance for CTOs' and d2['body'] == ''
              and row2['no_message'] and "didn't write this message" in row2['wont_send'], (d2['subject'], row2['wont_send']))
        ok, msg = step_edit_service.apply_edit(old[2], {'body': 'Hi Maria,\n\nFollowing up on my note.'}, u.id)
        db.session.commit()
        check('writing the message keeps the shown subject', ok and old[2].subject == 'Re: Data governance for CTOs', msg)
        import app.services.outreach_email_service as oes
        sent, real = {}, oes.send_outreach_email
        oes.send_outreach_email = lambda **k: (sent.update(k), {'status': 'sent'})[1]
        try:
            svc._execute_email_step(old[2], old[2].payload, 'simi@simisi.example', 'Rhea')
        finally:
            oes.send_outreach_email = real
        check('it sends with that subject and the written message',
              sent.get('subject') == 'Re: Data governance for CTOs' and 'Following up on my note.' in sent.get('html_body', ''), sent)
        av = ArtifactVersion(action_id=co.id, simulation_id=sim.id, layer_number=1, action_type='consulting_outreach',
                             version_number=2, is_current=True, content=json.dumps({'prospects': [
                                 {'crm_contact_id': rachel.id, 'email': rachel.email,
                                  'email_draft': {'subject': 'Edited on the artifact page', 'body': 'New text'}}]}))
        db.session.add(av)
        db.session.commit()
        check('send-time content reads the current artifact version (page edits count)',
              svc._lookup_cold_email_content(co.id, rachel.id, 1) == ('Edited on the artifact page', 'New text'))

        print('\n[7] Consulting Outreach writes its follow-ups')
        import types
        import app.services.consulting_outreach_service as cos
        seen = {}

        class _Msgs:
            def __init__(self, text):
                self.text = text

            def create(self, **kw):
                seen.update(kw)
                return types.SimpleNamespace(content=[types.SimpleNamespace(text=self.text)])

        def _gen(text):
            import anthropic
            real_cls = anthropic.Anthropic
            anthropic.Anthropic = lambda **k: types.SimpleNamespace(messages=_Msgs(text))
            try:
                pr = types.SimpleNamespace(first_name='Sam', last_name='Okafor', job_title='COO',
                                           company_name='Okafor Example', display_name='Sam Okafor')
                return cos._generate_one_email(pr, {}, {'first_name': 'Rhea', 'positioning': 'Ops advisor'},
                                               'k', 'model')
            finally:
                anthropic.Anthropic = real_cls

        out = _gen(json.dumps({'subject': 'Your ops hiring', 'body': 'Hi Sam,\n\nFirst.',
                               'personalization_signal_used': 'x', 'signal_category': 'hiring_signals',
                               'followups': [{'body': 'Hi Sam,\n\nSecond angle.'}, {'body': 'Hi Sam,\n\nLast note.'},
                                             {'body': 'one too many'}]}))
        prompt = seen['messages'][0]['content']
        n_ups = len(cos._followup_steps())
        check('the prompt asks for one follow-up per scheduled follow-up step, with timing',
              n_ups == 2 and 'Also write 2 short follow-up' in prompt and 'Follow-up 2: about 5 days' in prompt
              and '"followups": [{"body": "..."}, {"body": "..."}]' in prompt, prompt[-900:])
        check('the prompt forbids invented facts in follow-ups', 'Never invent facts' in prompt)
        check('the call has room for the follow-ups', seen['max_tokens'] > 700, seen.get('max_tokens'))
        check('extra follow-ups are dropped, the rest kept in order',
              [f['body'] for f in out['followups']] == ['Hi Sam,\n\nSecond angle.', 'Hi Sam,\n\nLast note.'], out)
        check('a reply without follow-ups still works (empty list)',
              _gen(json.dumps({'subject': 's', 'body': 'b'}))['followups'] == [])
        check('a failed call falls back with no follow-ups', _gen('not json')['followups'] == [])
        check('a blank follow-up stops the list (keeps step numbers aligned)',
              cos._clean_followups([{'body': 'a'}, {'body': ' '}, {'body': 'c'}], 2) == [{'body': 'a'}])

        sam = Contact(id=generate_id(), user_id=u.id, first_name='Sam', last_name='Okafor',
                      email='sam@okafor.example', company_name='Okafor Example')
        db.session.add(sam)
        db.session.commit()
        co2 = AgentAction(id=generate_id(), simulation_id=sim.id, layer_number=1, action_type='consulting_outreach',
                          status='complete', created_at=now)
        co2.artifact = json.dumps({'agent': 'consulting_outreach', 'prospects': [
            {'first_name': 'Sam', 'last_name': 'Okafor', 'email': sam.email, 'crm_contact_id': sam.id,
             'email_draft': dict(out)}]})
        db.session.add(co2)
        db.session.commit()
        svc.create_steps_from_artifact(co2.id, sim.id, 'consulting_outreach', co2.artifact)
        ss = {x.step_number: x for x in ActionStep.query.filter_by(agent_action_id=co2.id).all()}
        check('follow-up steps carry the written messages',
              'Second angle.' in ss[2].payload.get('html_body', '') and 'Last note.' in ss[3].payload.get('html_body', '')
              and ss[3].subject == 'Re: Your ops hiring', {k: v.payload for k, v in ss.items()})
        r3 = step_edit_service.step_row(ss[3], {sam.id: sam})
        check('Coming up shows them as written (no "didn\'t write" note)', not r3.get('no_message'), r3)
        check('the editor opens with the follow-up text', 'Last note.' in step_edit_service.detail(ss[3])['body'])
        check('send-time lookup finds a follow-up by step number',
              svc._lookup_cold_email_content(co2.id, sam.id, 2) == ('Re: Your ops hiring', 'Hi Sam,\n\nSecond angle.'))
        sent = {}
        oes.send_outreach_email = lambda **k: (sent.update(k), {'status': 'sent'})[1]
        try:
            svc._execute_email_step(ss[2], ss[2].payload, 'simi@simisi.example', 'Rhea')
        finally:
            oes.send_outreach_email = real
        check('the runner sends the written follow-up',
              sent.get('subject') == 'Re: Your ops hiring' and 'Second angle.' in sent.get('html_body', ''), sent)
        from app.services import artifact_actions
        md = artifact_actions.to_markdown(co2.artifact)
        check('exports and read-only views list the follow-ups', 'Last note.' in md and 'Re: Your ops hiring' in md, md[-400:])

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    if FAIL:
        print('FAILED:\n  ' + '\n  '.join(FAIL))
        sys.exit(1)


if __name__ == '__main__':
    main()
