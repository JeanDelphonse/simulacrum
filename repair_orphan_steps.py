"""
repair_orphan_steps.py — find scheduled email steps that have no recipient and, if you
choose, stop them and/or rebuild the follow-ups for the real contacts.

Why they exist: when an agent run (usually Cold Email Campaign) matched no CRM contact
at the moment its steps were created, the follow-up emails were created as steps with
no person attached. They show as "No recipient" in GCC Activity and can never send.
New runs no longer create them (action_step_service.create_steps_from_artifact).

Dry run by default: prints each affected run, its orphan steps, and the contacts a
rebuild would schedule follow-ups for. Changes nothing.

    python repair_orphan_steps.py                     # dry run, every simulation
    python repair_orphan_steps.py --sim hfXDRJf8k     # dry run, one simulation
    python repair_orphan_steps.py --stop              # stop (cancel) the orphan steps
    python repair_orphan_steps.py --stop --rebuild    # stop them and schedule follow-ups
                                                      # for each matched contact

A rebuild only schedules steps; nothing sends until the member's email channel is
approved, and each step still checks its condition (for example "no reply yet"),
unsubscribes, bounces and the one-agent-per-recipient rule when it comes due.
Environment: run with the app's virtualenv python so the cPanel environment variables
load. Do not create a .env.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--sim', help='only this simulation id')
    ap.add_argument('--stop', action='store_true', help='cancel the orphan steps (default: dry run)')
    ap.add_argument('--rebuild', action='store_true', help='with --stop: schedule follow-ups for matched contacts')
    args = ap.parse_args(argv)
    if args.rebuild and not args.stop:
        print('--rebuild needs --stop (the orphans must be stopped first).')
        return 2

    from app import create_app
    app = create_app()
    with app.app_context():
        repair(args.sim, args.stop, args.rebuild)
    return 0


def repair(sim=None, stop=False, rebuild=False, out=print) -> dict:
    """The work, inside an app context. Returns counts (used by the tests)."""
    from datetime import datetime
    from app.extensions import db
    from app.models.action_step import ActionStep
    from app.models.agent_action import AgentAction
    from app.models.artifact import ArtifactVersion
    from app.services import action_step_service as svc

    q = ActionStep.query.filter(ActionStep.status.in_((ActionStep.STATUS_SCHEDULED, ActionStep.STATUS_SUSPENDED)),
                                ActionStep.step_type.in_(svc._EMAIL_STEPS))
    if sim:
        q = q.filter(ActionStep.simulation_id == sim)
    orphans = [s for s in q.order_by(ActionStep.simulation_id, ActionStep.scheduled_for).all()
               if not svc._step_contact_id(s)]
    if not orphans:
        out('No scheduled email steps without a recipient. Nothing to do.')
        return {'orphans': 0, 'stopped': 0, 'rebuilt': 0}

    by_run = {}
    for s in orphans:
        by_run.setdefault(s.agent_action_id, []).append(s)
    mode = 'STOP + REBUILD' if rebuild else 'STOP' if stop else 'DRY RUN'
    out('%s — %d orphan step(s) in %d run(s)\n' % (mode, len(orphans), len(by_run)))

    stopped = rebuilt = 0
    for aid, steps in by_run.items():
        action = AgentAction.query.get(aid)
        av = ArtifactVersion.query.filter_by(action_id=aid, is_current=True).first()
        raw = (av.content if av and av.content else None) or (action.artifact if action else None) or '{}'
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        matched = svc._extract_contacts(data, action.action_type if action else '', steps[0].simulation_id)
        matched = svc._drop_owned_by_other_runs(matched, steps[0].simulation_id,
                                                action.action_type if action else '', aid)
        out('sim %s · run %s (%s, %s)' % (steps[0].simulation_id, aid, action.action_type if action else '?',
                                           action.created_at.date() if action and action.created_at else '?'))
        for s in steps:
            out('   orphan step %s · step %d of %d · %s · %s' % (s.id, s.step_number, s.total_steps,
                                                                s.scheduled_for.strftime('%Y-%m-%d %H:%M'), s.status))
        out('   a rebuild would schedule follow-ups for %d contact(s)%s' % (
            len(matched), (': ' + ', '.join(sorted({'%s %s' % (m.get('first_name', ''), m.get('last_name', ''))
                                                    for m in matched.values()}))) if matched else ''))
        if stop:
            for s in steps:
                s.status = ActionStep.STATUS_CANCELLED
                s.skipped_at = datetime.utcnow()
                s.skip_reason = 'Had no recipient (repair)'
                stopped += 1
            db.session.commit()
        if rebuild and matched and action:
            n = svc.create_steps_from_artifact(aid, steps[0].simulation_id, action.action_type,
                                               json.dumps(data), parent_action_id=steps[0].parent_action_id,
                                               rebuild=True)
            rebuilt += n
            out('   rebuilt %d step(s)' % n)
        out()
    if stop:
        out('Stopped %d orphan step(s); rebuilt %d step(s).' % (stopped, rebuilt))
    else:
        out('Dry run: nothing changed. Add --stop (and optionally --rebuild) to apply.')
    return {'orphans': len(orphans), 'stopped': stopped, 'rebuilt': rebuilt}


if __name__ == '__main__':
    sys.exit(main())
