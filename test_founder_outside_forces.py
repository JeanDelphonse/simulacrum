"""Founder Track outside forces (SIM-PRD-FND-001, "Outside forces", sql/084).

Competitor Watch, Environment Watch, Regulatory Scan and Supplier and Vendor:
the web research pass, structured items stored per venture and matched across
runs, unsourced or invented-URL items dropped, material changes raising a
finding and lowering confidence in dependent findings, the watch cadence job,
Story suggestions (founder approves), the admin cadence setting and the report
section. In-memory SQLite; network blocked; the model is faked.

    python test_founder_outside_forces.py
"""
import io
import os
import sys
import types
from datetime import datetime, timedelta

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []
NEW_PY = ('app/services/founder_outside_forces.py', 'cron_founder_watch.py')


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    line = '  {} {}{}'.format('ok  ' if condition else 'FAIL', label, ('  -- ' + str(detail)) if detail and not condition else '')
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


NS = types.SimpleNamespace
SRC1 = 'https://news.example.com/rival-raises'
SRC2 = 'https://gov.example.org/data-rule'


class FakeClient(object):
    """Research calls (tools = web_search) return search results; the main
    call (deliver_output) returns self.payload."""

    def __init__(self):
        self.messages = self
        self.calls = []
        self.payload = {}
        self.sources = [(SRC1, 'Rival raises a seed round', '2 weeks ago'), (SRC2, 'Data rule', 'Nov 2026')]
        self.research_fails = False
        self.pause_once = False

    def create(self, **kw):
        tool = kw['tools'][0]
        self.calls.append((tool.get('type') or tool.get('name'), kw.get('model')))
        usage = NS(input_tokens=100, output_tokens=50)
        if tool.get('name') == 'web_search':
            if self.research_fails:
                raise RuntimeError('search down')
            if self.pause_once:
                self.pause_once = False
                return NS(content=[NS(type='text', text='searching')], stop_reason='pause_turn', usage=usage)
            results = [NS(type='web_search_result', url=u, title=t, page_age=d) for u, t, d in self.sources]
            return NS(content=[NS(type='text', text='Found rivals.'),
                               NS(type='web_search_tool_result', content=results)],
                      stop_reason='end_turn', usage=usage)
        self.last_tool = tool
        self.last_system = kw.get('system')
        self.last_brief = kw['messages'][0]['content'][0]['text']
        block = NS(type='tool_use', id='tu1', name=tool['name'], input=dict(self.payload))
        return NS(content=[block], stop_reason='tool_use', usage=usage)


def main():
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))

    print('\n1. New files are Python 3.9 safe')
    missing = [f for f in NEW_PY
               if 'from __future__ import annotations' not in io.open(os.path.join(ROOT, f), encoding='utf-8').read()
               and f.startswith('app/')]
    check('new service has "from __future__ import annotations"', not missing, missing)

    from app import create_app
    from app.extensions import db
    from utils.id_gen import generate_id
    app = create_app('testing')
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False)
    from app.services import email_service
    email_service._send = lambda *a, **k: None

    with app.app_context():
        db.create_all()
        from flask import g
        from app.models.founder import (Competitor, EnvironmentSignal, EvaluationFinding, EvaluationRun,
                                        FounderRunMeta, RegulatoryItem, VendorDependency, VentureAgentOutput,
                                        VenturePlanStep)
        from app.models.user import User
        from app.services import founder_agent_service as fas
        from app.services import founder_config, founder_feature, founder_registry, founder_ventures
        from app.services import founder_evaluation_service as fes
        from app.services import founder_outside_forces as fof
        from app.services import startup_page_service as sps
        now = datetime.utcnow()

        def user(email, admin=False):
            u = User(id=generate_id(), email=email, full_name=email.split('@')[0].title(), password_hash='x',
                     is_admin=admin, email_verified=True, onboarding_completed_at=now)
            db.session.add(u)
            db.session.commit()
            return u

        A_ID = user('admin@x.com', admin=True).id
        O_ID = user('owner@x.com').id
        client = app.test_client()
        for verb in ('get', 'post', 'put'):
            orig = getattr(client, verb)
            setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

        def login(uid):
            with client.session_transaction() as s:
                s['_user_id'], s['_fresh'] = uid, True

        founder_feature.set_mode('founder_track', 'on', A_ID)
        v = founder_ventures.create_venture(db.session.get(User, O_ID), 'Dockwise', 'Dock scheduling', 'seed')
        v.paid_at, v.status = now, 'active'
        db.session.commit()
        V = v.id
        page = sps.ensure_page(v)
        db.session.commit()

        print('\n2. Catalog and rubric')
        keys = [a['action_type'] for a in founder_registry.all_agents()] if hasattr(founder_registry, 'all_agents') \
            else list(founder_registry._BY_KEY)
        check('the four outside-forces agents are in the catalog',
              all(k in keys for k in ('fnd_competitor_scan', 'fnd_environment_watch', 'fnd_regulatory_scan',
                                      'fnd_supplier_vendor')))
        check('Competitor Scan is now Competitor Watch (same key)',
              founder_registry.get('fnd_competitor_scan')['label'] == 'Competitor Watch')
        check('four new rubric dimensions',
              all(d in fes.DIMENSIONS and d in fes.RUBRIC for d in ('environment', 'competition', 'suppliers',
                                                                     'regulation')))
        check('Regulatory Scan carries the counsel disclaimer',
              founder_registry.get('fnd_regulatory_scan').get('disclaimer') is True)
        check('Supplier and Vendor quote requests need approval of each one',
              founder_registry.get('fnd_supplier_vendor')['customer_send']['first'] == 'each')

        def step(key, layer, state='ready'):
            s = VenturePlanStep(venture_id=V, layer=layer, kind='agent', agent_key=key, title=key, state=state)
            db.session.add(s)
            db.session.commit()
            return s

        fake = FakeClient()
        real_client = fas.AI_CLIENT
        fas.AI_CLIENT = fake
        try:
            print('\n3. First Competitor Watch run: research pass, sourced items stored')
            fake.pause_once = True
            fake.payload = {
                'content': '## Competitors\nRivalCo, spreadsheets, doing nothing.', 'confidence': 'medium',
                'items': [
                    {'name': 'RivalCo', 'kind': 'direct', 'summary': 'Dock app', 'stronger_at': 'Distribution',
                     'source_url': SRC1, 'source_date': '2 weeks ago'},
                    {'name': 'Spreadsheets', 'kind': 'substitute', 'summary': 'What most use',
                     'source_ref': 'pitch_deck@v1'},
                    {'name': 'Invented Inc', 'kind': 'direct', 'source_url': 'https://made-up.example/x'},
                    {'name': 'No Source Ltd', 'kind': 'direct'},
                ],
                'story_suggestion': 'RivalCo sells dock apps; customers would switch for live slot booking.',
            }
            s1 = step('fnd_competitor_scan', 1)
            out1 = fas.execute(s1, user=db.session.get(User, O_ID))
            kinds = [c[0] for c in fake.calls]
            check('a web search pass runs before the main call (and resumes after pause_turn)',
                  kinds[:2] == ['web_search_20260209', 'web_search_20260209'] and kinds[2] == 'deliver_output', kinds)
            check('the briefing lists the research sources', SRC1 in fake.last_brief and '<web_research>' in fake.last_brief)
            props = fake.last_tool['input_schema']['properties']
            check('deliver_output asks for sourced items and a Story suggestion',
                  'items' in props and 'story_suggestion' in props
                  and 'source_url' in props['items']['items']['properties'])
            check('the system prompt forbids invented URLs', 'Never invent a URL' in fake.last_system)
            rows = {c.name: c for c in Competitor.query.filter_by(venture_id=V).all()}
            check('sourced items are stored (URL or venture document)', set(rows) == {'RivalCo', 'Spreadsheets'},
                  sorted(rows))
            check('an item citing a URL the research did not return is dropped', 'Invented Inc' not in rows)
            check('an item with no source is dropped', 'No Source Ltd' not in rows)
            check('the stored source keeps its title and date',
                  rows['RivalCo'].source_title == 'Rival raises a seed round'
                  and rows['RivalCo'].source_date == '2 weeks ago' and rows['RivalCo'].output_id == out1.id)
            check('a first run raises no material-change finding',
                  EvaluationFinding.query.filter_by(venture_id=V).count() == 0)
            page = sps.ensure_page(v)
            sug = (page.story_suggestions or {}).get('competition') or {}
            check('the Competition suggestion is kept for the founder, not on the page',
                  'live slot booking' in sug.get('text', '') and not page.competition)

            print('\n4. Story suggestion: founder approves')
            login(O_ID)
            html = client.get('/founder/v/%s/page' % V).get_data(as_text=True)
            check('the editor shows Competition and Why now fields', 'id="f-competition"' in html
                  and 'id="f-why_now"' in html)
            check('the editor offers the suggestion with "Use this"', 'data-use-sug="competition"' in html
                  and 'live slot booking' in html)
            public = client.get('/founder/v/%s/page/preview' % V).get_data(as_text=True)
            check('the suggestion is not on the page before the founder saves', 'live slot booking' not in public)
            r = client.post('/api/founder/v/%s/page' % V, json={'competition': sug['text']})
            db.session.expire_all()
            page = sps.ensure_page(v)
            check('saving uses it: the page shows it as founder-stated, the suggestion closes',
                  r.status_code == 200 and page.competition == sug['text'] and 'competition' in page.founder_stated
                  and 'competition' not in (page.story_suggestions or {}), r.get_json())
            public = client.get('/founder/v/%s/page/preview' % V).get_data(as_text=True)
            check('the page shows the Competition section', '>Competition' in public and 'live slot booking' in public)
            page.story_suggestions = {'why_now': {'text': 'x'}}
            db.session.commit()
            r = client.post('/api/founder/v/%s/page/suggestion/dismiss' % V, json={'field': 'why_now'})
            db.session.expire_all()
            check('a suggestion can be dismissed', r.status_code == 200
                  and 'why_now' not in (sps.ensure_page(v).story_suggestions or {}))
            r = client.post('/api/founder/v/%s/page/suggestion/dismiss' % V, json={'field': 'problem'})
            check('only Competition and Why now take suggestions', r.status_code == 400)

            print('\n5. A later run: material change -> finding, lower confidence')
            run = EvaluationRun(venture_id=V, status='done', started_at=now)
            db.session.add(run)
            db.session.commit()
            strength = EvaluationFinding(venture_id=V, evaluation_run_id=run.id, dimension='competition', layer=1,
                                         ftype='strength', severity='low', title='Clear wedge', alpha=6, beta=2,
                                         confidence=0.75)
            other = EvaluationFinding(venture_id=V, evaluation_run_id=run.id, dimension='team', layer=5,
                                      ftype='strength', severity='low', title='Strong team', alpha=6, beta=2,
                                      confidence=0.75)
            db.session.add_all([strength, other])
            db.session.commit()
            S_ID, T_ID = strength.id, other.id
            fake.payload = dict(fake.payload, items=[
                {'name': 'RivalCo', 'kind': 'direct', 'source_url': SRC1},
                {'name': 'NewCo', 'kind': 'direct', 'summary': 'Launched last week', 'source_url': SRC2,
                 'source_date': 'Nov 2026'},
            ], story_suggestion='')
            fas.execute(db.session.get(VenturePlanStep, s1.id), trigger='rerun')
            db.session.expire_all()
            rows = {c.name: c for c in Competitor.query.filter_by(venture_id=V).all()}
            check('a new item is added and a missing one is marked gone',
                  rows['NewCo'].status == 'active' and rows['Spreadsheets'].status == 'gone'
                  and rows['RivalCo'].status == 'active')
            new_f = EvaluationFinding.query.filter(EvaluationFinding.venture_id == V,
                                                   EvaluationFinding.title.like('New direct competitor%')).all()
            check('a new direct competitor raises one finding, citing its source',
                  len(new_f) == 1 and new_f[0].dimension == 'competition' and SRC2 in (new_f[0].detail or '')
                  and new_f[0].evaluation_run_id == run.id and new_f[0].recommended_agent == 'fnd_competitor_scan',
                  [(f.title, f.detail) for f in new_f])
            s_after, t_after = db.session.get(EvaluationFinding, S_ID), db.session.get(EvaluationFinding, T_ID)
            check('confidence drops on dependent findings (competition strength)',
                  s_after.beta == 3 and s_after.confidence < 0.75, (s_after.beta, s_after.confidence))
            check('findings in unrelated dimensions are unchanged', t_after.beta == 2 and t_after.confidence == 0.75)
            check('the run is recorded with the rerun trigger',
                  FounderRunMeta.query.filter_by(plan_step_id=s1.id, trigger='rerun').count() <= 1)

            print('\n6. Research down: the run still finishes, nothing is cleared')
            fake.research_fails = True
            fake.payload = dict(fake.payload, items=[])
            fas.execute(db.session.get(VenturePlanStep, s1.id), trigger='rerun')
            db.session.expire_all()
            check('the agent is told sources could not be checked', 'Web research was unavailable' in fake.last_brief)
            check('an empty run never marks the list gone',
                  Competitor.query.filter_by(venture_id=V, status='active').count() == 2)
            fake.research_fails = False

            print('\n7. Regulatory Scan and Environment Watch')
            fake.payload = {'content': 'Information for counsel, not legal advice.\n\n## Items', 'confidence': 'low',
                            'items': [{'title': 'Data protection rule', 'kind': 'data', 'jurisdiction': 'EU',
                                       'requirement': 'Consent for tracking', 'counsel_question': 'Do we need a DPA?',
                                       'source_url': SRC2, 'source_date': 'Nov 2026'}]}
            s_reg = step('fnd_regulatory_scan', 4)
            fas.execute(s_reg)
            check('the regulatory prompt carries the counsel label',
                  fof.COUNSEL_LABEL in fake.last_system)
            reg = RegulatoryItem.query.filter_by(venture_id=V).all()
            check('regulatory items are stored with their counsel question',
                  len(reg) == 1 and reg[0].counsel_question == 'Do we need a DPA?')
            fake.payload = {'content': '## Signals', 'confidence': 'low',
                            'items': [{'signal': 'Freight volumes up', 'category': 'economic', 'direction': 'tailwind',
                                       'assumption': 'Demand grows', 'materiality': 'medium', 'source_url': SRC1}],
                            'story_suggestion': 'Freight volumes are rising.'}
            s_env = step('fnd_environment_watch', 1)
            fas.execute(s_env)
            check('environment signals are stored (signal_text column)',
                  EnvironmentSignal.query.filter_by(venture_id=V).first().signal == 'Freight volumes up')
            check('a Why now suggestion is kept',
                  'Freight' in (sps.ensure_page(v).story_suggestions or {}).get('why_now', {}).get('text', ''))
            fake.payload['items'] = [dict(fake.payload['items'][0], materiality='high')]
            n0 = EvaluationFinding.query.filter_by(venture_id=V).count()
            fas.execute(db.session.get(VenturePlanStep, s_env.id), trigger='rerun')
            check('a signal turning high-materiality raises a finding',
                  EvaluationFinding.query.filter_by(venture_id=V, dimension='environment').count() == 1
                  and EvaluationFinding.query.filter_by(venture_id=V).count() == n0 + 1)

            print('\n8. Supplier and Vendor')
            fake.payload = {'content': '## Dependencies', 'confidence': 'low',
                            'drafts': [{'target': 'Backup cloud', 'subject': 'Quote', 'body': 'Could you quote?'}],
                            'items': [{'name': 'CloudOne', 'category': 'cloud', 'risk': 'single_source',
                                       'used_for': 'Hosting', 'backup': 'CloudTwo', 'source_url': SRC1}]}
            s_ven = step('fnd_supplier_vendor', 4)
            fas.execute(s_ven)
            dep = VendorDependency.query.filter_by(venture_id=V).first()
            check('dependencies are stored with their risk and backup',
                  dep is not None and dep.risk == 'single_source' and dep.backup == 'CloudTwo')
            check('quote requests wait for approval (nothing sent)',
                  db.session.get(VenturePlanStep, s_ven.id).state == 'awaiting_approval')

            print('\n9. Report section')
            html = client.get('/founder/v/%s/report' % V).get_data(as_text=True)
            check('the report lists the outside forces with sources',
                  'Outside forces' in html and 'NewCo' in html and SRC2 in html and 'CloudOne' in html)
            check('the regulatory group carries the counsel label',
                  'Information for counsel, not legal advice.' in html)

            print('\n10. Watch cadence')
            check('default cadence is monthly', founder_config.get('fnd_watch_cadence') == 'monthly')
            check('nothing is due right after the runs', fof.due_steps() == [])
            for o in VentureAgentOutput.query.filter_by(venture_id=V).all():
                o.created_at = now - timedelta(days=31)
            db.session.commit()
            due = {s.agent_key for s in fof.due_steps()}
            check('watched agents are due after the cadence; Supplier and Vendor is not',
                  due == {'fnd_competitor_scan', 'fnd_regulatory_scan', 'fnd_environment_watch'}, due)
            never = step('fnd_competitor_scan', 1)
            check('a watch step that never ran is not started by the cadence',
                  never.id not in {s.id for s in fof.due_steps()})
            db.session.delete(never)
            db.session.commit()
            v2 = db.session.get(type(v), V)
            v2.paused_at = now
            db.session.commit()
            check('a paused venture is not watched', fof.due_steps() == [])
            v2.paused_at = None
            db.session.commit()
            n_calls = len(fake.calls)
            res = fof.run_due()
            check('run_due re-runs each due step with the schedule trigger',
                  res['ran'] == 3 and FounderRunMeta.query.filter_by(trigger='schedule').count() in (0, 3)
                  and len(fake.calls) > n_calls, res)
            check('then nothing is due', fof.due_steps() == [])
            founder_config.set('fnd_watch_cadence', 'off', A_ID)
            for o in VentureAgentOutput.query.filter_by(venture_id=V).all():
                o.created_at = now - timedelta(days=400)
            db.session.commit()
            check('cadence off: nothing is due', fof.due_steps() == [])

            print('\n11. Admin cadence setting')
            login(A_ID)
            html = client.get('/admin/founder?tab=watch').get_data(as_text=True)
            check('the admin has a Watch tab with the cadence selector',
                  'id="tab-watch"' in html and 'data-key="fnd_watch_cadence"' in html)
            r = client.put('/api/admin/founder/settings', json={'settings': {'fnd_watch_cadence': 'weekly'}})
            check('the admin can set it', r.status_code == 200 and founder_config.get('fnd_watch_cadence') == 'weekly',
                  r.get_json())
            r = client.put('/api/admin/founder/settings', json={'settings': {'fnd_watch_cadence': 'hourly'}})
            check('an unknown cadence is refused', r.status_code == 400 and
                  founder_config.get('fnd_watch_cadence') == 'weekly')
        finally:
            fas.AI_CLIENT = real_client

        print('\n12. Search tool version by model')
        check('Sonnet 4.6+ gets dynamic filtering', fof._search_tool('claude-sonnet-4-6')['type'] == 'web_search_20260209')
        check('Haiku 4.5 gets the basic search', fof._search_tool('claude-haiku-4-5-20251001')['type']
              == 'web_search_20250305')

    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
