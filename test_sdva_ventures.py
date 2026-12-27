"""SDVA buyers page and daily five (docs/sdva-ventures-claude-code.md).

Schema and migration 093, the new settings, the daily picks job (random,
unsold SimiSI-owned only, saved before research, same picks on a rerun, the
spend cap, sources that must be opened and quoted, no_data rather than a weak
figure, failures that never touch the page), /ventures (first venture shown
on load with and without JavaScript, ?venture= links, unknown and sold slugs,
Today's five only for today, all sold, one-query list, escaping, no interview
results or evidence rungs), the Admin price driving every page and checkout,
the purchase with a free account and no Founder Track fee, the checkout hold,
webhook-only ownership and duplicate webhooks, the workspace covering only
the bought venture, the admin review screen, analytics, navigation and the
sitemap. In-memory SQLite; network blocked; Claude and Stripe faked.

    python test_sdva_ventures.py
"""
import io
import os
import re
import sys
from datetime import date, datetime, timedelta
from types import SimpleNamespace

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []
NEW_PY = ['app/services/sdva_picks_service.py', 'app/services/ventures_service.py',
          'app/blueprints/ventures/__init__.py', 'app/blueprints/ventures/routes.py']


def check(label, cond, detail=None):
    (PASS if cond else FAIL).append(label)
    line = '  %s %s%s' % ('ok  ' if cond else 'FAIL', label, '' if cond or detail is None else '  -- %r' % (detail,))
    enc = sys.stdout.encoding or 'ascii'
    print(line.encode(enc, 'replace').decode(enc))


def sql_columns(path):
    out = {}
    txt = io.open(path, encoding='utf-8').read()
    for m in re.finditer(r'CREATE TABLE (\w+) \((.*?)\n\) ENGINE', txt, re.S):
        cols = {}
        for line in m.group(2).splitlines():
            line = line.strip()
            mm = re.match(r'(\w+)\s+([A-Z]+)', line)
            if not mm or mm.group(1) in ('UNIQUE', 'KEY', 'CONSTRAINT', 'PRIMARY', 'COMMENT', 'FOREIGN'):
                continue
            cols[mm.group(1)] = 'NOT NULL' in line or 'PRIMARY KEY' in line
        out[m.group(1)] = cols
    return out


# ---------------------------------------------------------------------------
# Fake Claude: research answers per venture, from a script the test sets
# ---------------------------------------------------------------------------

class FakeClaude(object):
    def __init__(self):
        self.messages = self
        self.calls = []
        self.script = {}          # venture name -> dict(report, doc, check, raise)
        self.default = None

    def _usage(self, searches=0):
        return SimpleNamespace(input_tokens=2000, output_tokens=300, cache_read_input_tokens=0,
                               cache_creation_input_tokens=0,
                               server_tool_use=SimpleNamespace(web_search_requests=searches))

    def create(self, **kw):
        self.calls.append(kw)
        user = kw['messages'][0]['content']
        if kw.get('tool_choice', {}).get('name') == 'check':
            name = next((n for n, sc in self.script.items() if sc.get('quote_marker', '\0') in user), None)
            ok = self.script.get(name, {}).get('check', True) if name else True
            return SimpleNamespace(stop_reason='tool_use', usage=self._usage(),
                                   content=[SimpleNamespace(type='tool_use', name='check',
                                                            input={'supports': ok, 'reason': 'test'})])
        name = re.search(r'Venture: (.+)', user).group(1).strip()
        sc = self.script.get(name, self.default) or {'report': {'found': False, 'hard_part': 'Unclear demand.'}}
        if sc.get('raise'):
            raise RuntimeError('api down')
        url = (sc.get('report') or {}).get('source_url') or 'https://example.org/none'
        blocks = [{'type': 'web_search_tool_result', 'content': [{'url': url, 'title': 't', 'page_age': '2026'}]}]
        if sc.get('doc') is not None:
            blocks.append({'type': 'web_fetch_tool_result', 'content': {
                'type': 'web_fetch_result', 'url': url,
                'content': {'type': 'document', 'source': {'type': 'text', 'media_type': 'text/plain',
                                                           'data': sc['doc']}}}})
        blocks.append({'type': 'tool_use', 'name': 'market_fact', 'input': sc['report']})
        return SimpleNamespace(stop_reason='tool_use', usage=self._usage(2), content=blocks)


def main():
    import requests
    requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))

    print('\n1. New files are Python 3.9 safe; migration 093 matches the models')
    missing = [f for f in NEW_PY if 'from __future__ import annotations' not in
               io.open(os.path.join(ROOT, f), encoding='utf-8').read()]
    check('every new .py file has "from __future__ import annotations"', not missing, missing)

    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    import tempfile
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', WTF_CSRF_ENABLED=False, SERVER_NAME='simisi.test',
                      STRIPE_SECRET_KEY='sk_test_x', UPLOAD_FOLDER=tempfile.mkdtemp(prefix='ventures_test_'))
    with app.app_context():
        from app.models import user_event as _ue  # noqa: F401  (analytics table)
        db.create_all()
        run_all(app, db)
    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    for label in FAIL:
        print('FAILED: ' + label)
    return 1 if FAIL else 0


def run_all(app, db):
    from flask import g
    from app.models.user import User
    from utils.id_gen import generate_id
    from app.services import founder_feature as ff
    from app.services import sdva_picks_service as sps
    from app.services import sdva_service as ss
    now = datetime.utcnow()

    def user(email, admin=False):
        u = User(id=generate_id(), email=email, full_name=email.split('@')[0].title(), password_hash='x',
                 is_admin=admin, email_verified=True, onboarding_completed_at=now)
        db.session.add(u)
        db.session.commit()
        return u

    admin = user('v-admin@x.com', admin=True)
    buyer = user('v-buyer@x.com')
    buyer2 = user('v-buyer2@x.com')
    founder = user('v-founder@x.com')
    client = app.test_client()
    for verb in ('get', 'post'):
        orig = getattr(client, verb)
        setattr(client, verb, (lambda o: lambda *a, **k: (g.pop('_login_user', None), o(*a, **k))[1])(orig))

    def login(uid):
        with client.session_transaction() as s:
            if uid:
                s['_user_id'], s['_fresh'] = uid, True
            else:
                s.pop('_user_id', None)

    fake = FakeClaude()
    sps.AI_CLIENT = fake
    sps.RUN_INLINE = True
    ff.set_mode(ff.TRACK, 'allowlist', admin.id)       # pages public; the Founder Track itself not open to all
    ctx = SimpleNamespace(app=app, db=db, admin=admin, buyer=buyer, buyer2=buyer2, founder=founder,
                          client=client, login=login, fake=fake, sps=sps, ss=ss)
    schema(ctx)
    settings(ctx)
    fixtures(ctx)
    picks(ctx)
    research(ctx)
    page(ctx)
    filters(ctx)
    prices(ctx)
    purchase(ctx)
    admin_screen(ctx)
    site(ctx)
    evidence_untouched(ctx)


def schema(ctx):
    from app.models.sdva import SdvaDailyPick, SdvaPickRun
    cols = sql_columns(os.path.join(ROOT, 'sql/093_sdva_daily_picks.sql'))
    ok, bad = True, []
    for model in (SdvaPickRun, SdvaDailyPick):
        sql = cols.get(model.__tablename__, {})
        for c in model.__table__.columns:
            if c.name not in sql or sql[c.name] != (not c.nullable):
                ok = False
                bad.append('%s.%s' % (model.__tablename__, c.name))
        bad += ['%s.%s (extra)' % (model.__tablename__, n) for n in sql if n not in model.__table__.columns]
    check('093 creates both tables with the models\' columns and NULL rules', ok and not [b for b in bad if 'extra' in b], bad)
    txt = io.open(os.path.join(ROOT, 'sql/093_sdva_daily_picks.sql'), encoding='utf-8').read()
    check('unique (pick_date, position) and (pick_date, venture_id); venture foreign key',
          'UNIQUE KEY uq_sdva_daily_pick_position (pick_date, position)' in txt
          and 'UNIQUE KEY uq_sdva_daily_pick_venture (pick_date, venture_id)' in txt
          and 'REFERENCES founder_venture(id)' in txt)
    from utils.id_gen import generate_pk
    check('primary keys come from generate_pk (9 uppercase alphanumerics)',
          SdvaDailyPick.__table__.c.id.default.arg.__name__ == generate_pk.__name__)


def settings(ctx):
    from app.services import sdva_config as sc
    print('\n2. Settings')
    check('starting values: $499, 10%, 5 a day, 21:00 America/Los_Angeles, 12 months, spend blank, review on',
          sc.get('sdva_default_price_cents') == 49900 and sc.get('sdva_default_stake_pct') == 10.0
          and sc.get('sdva_picks_per_day') == 5 and sc.get('sdva_picks_run_at') == '21:00'
          and sc.get('sdva_picks_tz') == 'America/Los_Angeles' and sc.get('sdva_picks_max_source_months') == 12
          and sc.get('sdva_picks_max_usd') == '' and sc.get('sdva_picks_publish_unreviewed') == 'off')
    errs = []
    for k, v in (('sdva_picks_run_at', '25:00'), ('sdva_picks_tz', 'Mars/Olympus'), ('sdva_picks_max_usd', 'x'),
                 ('sdva_checkout_hold_minutes', 10)):
        try:
            sc.set(k, v, ctx.admin.id)
            errs.append(k)
        except sc.SdvaConfigError:
            pass
    check('bad time, zone, spend and a hold shorter than Stripe allows are refused', not errs, errs)
    out = ctx.sps.run_due()
    check('with no spend cap the job does not run at all', 'off' in (out.get('skipped') or '')
          and ctx.sps.picks_for(ctx.sps.local_today()) == [])
    sc.set('sdva_picks_max_usd', '5', ctx.admin.id)
    check('the spend cap reads back as a number', sc.get('sdva_picks_max_usd') == 5.0)
    rows = {r['key'] for g_ in sc.spec_rows() for r in g_['rows']}
    check('the new settings appear on the Settings tab', {'sdva_picks_per_day', 'sdva_picks_run_at', 'sdva_picks_tz',
          'sdva_picks_max_source_months', 'sdva_picks_max_usd', 'sdva_picks_publish_unreviewed',
          'sdva_checkout_hold_minutes'} <= rows)


NAMES = ['Aster', 'Beacon', 'Cobalt', 'Dune', 'Ember', 'Fable Works', 'Garnet', 'Harbor']


def fixtures(ctx):
    db = ctx.db
    from app.models.founder import FounderVenture, StartupPage
    from app.models.sdva import SdvaListing, SdvaRun
    ctx.v = {}

    def sdva(name, owner=None, status='for_sale', visibility='listed', page_status='published'):
        v = FounderVenture(owner_user_id=owner, name=name, stage='idea', status='active', track='sdva')
        db.session.add(v)
        db.session.flush()
        slug = name.lower().replace(' ', '-')
        p = StartupPage(venture_id=v.id, slug=slug, status=page_status, name=name, origin='sdva',
                        one_liner='%s helps small teams do one thing' % name, problem='A problem.',
                        name_check='clear', show_in_directory=True, published_at=datetime.utcnow(),
                        founder_stated=['problem'], traction=[], stage='idea')
        db.session.add(p)
        db.session.flush()
        r = SdvaRun(venture_id=v.id, status='published', step='done', area='Operations and logistics',
                    human_roles=[{'title': 'A former operations manager', 'layer': 1, 'why': 'x'}],
                    evidence_tier='early_signal')
        db.session.add(r)
        db.session.flush()
        l = SdvaListing(sdva_run_id=r.id, venture_id=v.id, startup_page_id=p.id, visibility=visibility,
                        status=status, evidence_tier='early_signal', price_cents=4995, stake_pct=10.0,
                        listed_at=datetime.utcnow())
        db.session.add(l)
        db.session.commit()
        ctx.v[name] = SimpleNamespace(venture=v, page=p, run=r, listing=l)
        return ctx.v[name]

    for n in NAMES:
        sdva(n)
    sdva('Sold Co', owner=ctx.founder.id, status='sold')
    sdva('Hidden Co', visibility='unlisted', page_status='draft')
    human = FounderVenture(owner_user_id=ctx.founder.id, name='Human Co', stage='idea', status='active')
    db.session.add(human)
    db.session.flush()
    db.session.add(StartupPage(venture_id=human.id, slug='human-co', status='published', name='Human Co',
                               one_liner='By hand', name_check='clear', show_in_directory=True,
                               published_at=datetime.utcnow(), founder_stated=[], traction=[]))
    db.session.commit()
    ctx.human = human


def picks(ctx):
    db, sps = ctx.db, ctx.sps
    import random
    from app.models.sdva import SdvaDailyPick, SdvaPickRun
    print('\n3. Daily picks: random, unsold, SimiSI-owned, saved first, stable on a rerun')
    eligible = {v.name for (_l, _p, v, _r) in sps.eligible_rows()}
    check('only published, listed, unsold SDVA ventures SimiSI owns can be picked', eligible == set(NAMES), eligible)
    tomorrow = sps.local_today() + timedelta(days=1)
    ctx.fake.default = {'report': {'found': False, 'hard_part': 'Demand is unproven.'}}
    out = sps.run_for(tomorrow, rng=random.Random(3))
    got = sps.picks_for(tomorrow)
    ids = [p.venture_id for p in got]
    check('five different ventures, positions 1-5', len(got) == 5 and len(set(ids)) == 5
          and [p.position for p in got] == [1, 2, 3, 4, 5], out)
    names = {db.session.get(__import__('app.models.founder', fromlist=['FounderVenture']).FounderVenture, i).name
             for i in ids}
    check('no sold, founder-owned or unlisted venture is picked', names <= set(NAMES), names)
    again = sps.run_for(tomorrow, rng=random.Random(99))
    check('running twice on one day keeps the same picks and does no new research',
          [p.venture_id for p in sps.picks_for(tomorrow)] == ids and again['status'] == 'done'
          and SdvaPickRun.query.filter_by(pick_date=tomorrow).count() == 1)
    run = SdvaPickRun.query.filter_by(pick_date=tomorrow).first()
    run.status = 'researching'
    p1 = sps.picks_for(tomorrow)[0]
    p1.researched_at = None
    db.session.commit()
    n_calls = len(ctx.fake.calls)
    sps.run_for(tomorrow, rng=random.Random(5))
    check('an interrupted run resumes with the same picks and researches only what is left',
          [p.venture_id for p in sps.picks_for(tomorrow)] == ids and len(ctx.fake.calls) - n_calls == 1)
    from app.services import sdva_config as sc
    sc.set('sdva_picks_per_day', 20, ctx.admin.id)
    d2 = tomorrow + timedelta(days=5)
    sps.ensure_picks(d2, rng=random.Random(1))
    check('fewer ventures than the setting: all of them are used, once each', len(sps.picks_for(d2)) == len(NAMES))
    sc.set('sdva_picks_per_day', 5, ctx.admin.id)
    SdvaDailyPick.query.filter_by(pick_date=d2).delete()
    db.session.commit()
    # Due dates: after the run time it is tomorrow; a missing today is caught up.
    from zoneinfo import ZoneInfo
    la = ZoneInfo('America/Los_Angeles')
    at_2130 = datetime(2026, 12, 20, 21, 30, tzinfo=la).astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
    at_1000 = datetime(2026, 12, 20, 10, 0, tzinfo=la).astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
    check('after 21:00 Pacific the due date is the next Pacific day (and today if it has none)',
          sps.due_dates(at_2130) == [date(2026, 12, 20), date(2026, 12, 21)])
    check('before 21:00 only a missing today is due', sps.due_dates(at_1000) == [date(2026, 12, 20)])
    d20 = date(2026, 12, 20)
    stuck = SdvaPickRun(pick_date=d20, status='failed', error='boom', started_at=datetime.utcnow())
    db.session.add(stuck)
    db.session.commit()
    check('a day whose run failed is due again (it used to be skipped forever)',
          sps.due_dates(at_1000) == [d20])
    stuck.status = 'researching'
    db.session.commit()
    check('a day whose run was cut off mid-way is due again', sps.due_dates(at_1000) == [d20])
    stuck.status = 'done'
    db.session.commit()
    check('a finished day is never redone', sps.due_dates(at_1000) == []
          and sps.due_dates(at_2130) == [date(2026, 12, 21)])
    db.session.delete(stuck)
    db.session.commit()
    t1 = sps.acquire_lock()
    t2 = sps.acquire_lock()
    check('only one daily picks run at a time: a second run cannot take the lock', t1 and t2 is None)
    blocked = sps.run_due()
    check('a run that finds the lock taken does nothing and says why',
          'in progress' in (blocked.get('skipped') or '') or blocked == {'ran': [], 'skipped': None, 'failed': []}, blocked)
    sps.release_lock(t1)
    t3 = sps.acquire_lock()
    check('released: the next run can take it', t3 is not None)
    check('a crashed run frees the lock once it expires',
          sps.acquire_lock(now=datetime.utcnow() + timedelta(minutes=sps.LOCK_MINUTES + 1)) is not None)
    sps.release_lock(t3)
    from app.models.platform_settings import PlatformSetting as _PS
    _PS.query.filter_by(key=sps.LOCK_KEY).update({'value': ''})
    db.session.commit()
    import inspect
    from app import scheduler as _sched
    src_s = inspect.getsource(_sched.start_scheduler)
    check('the app runs the daily picks itself every 15 minutes (no cron line needed)',
          "id='sdva-daily-picks'" in src_s and '_sdva_picks_job' in src_s
          and 'run_due' in inspect.getsource(_sched._sdva_picks_job))
    import cron_sdva_picks as _cron
    src = open(_cron.__file__, encoding='utf-8').read()
    check('the cron log says why it skipped (no spend cap) instead of staying silent',
          "daily picks skipped" in src)


def research(ctx):
    db, sps = ctx.db, ctx.sps
    import random
    from app.models.sdva import SdvaPickRun
    print('\n4. Research: opened, quoted, dated sources only; no_data otherwise; spend cap; failures')
    today = sps.local_today()
    recent = (today - timedelta(days=40)).isoformat()
    old = (today - timedelta(days=500)).isoformat()

    def good(name, stat='655,000', url=None, date_=recent, doc=None, check_ok=True, why=None, hard='Hard part.'):
        url = url or 'https://ifr.example/report-%s' % name.lower().replace(' ', '-')
        quote = 'Installations reached %s units worldwide in 2026 (%s).' % (stat, name)
        return {'report': {'found': True, 'stat': stat, 'why': why or 'Units installed worldwide in 2026.',
                           'quote': quote, 'source_name': 'Federation report', 'source_url': url,
                           'source_date': date_, 'hard_part': hard},
                'doc': doc if doc is not None else 'Intro. ' + quote + ' More text.', 'check': check_ok,
                'quote_marker': '(%s)' % name}

    ctx.fake.script = {
        'Aster': good('Aster'),
        'Beacon': dict(good('Beacon'), doc='The page says something else entirely.'),
        'Cobalt': good('Cobalt', date_=old),
        'Dune': good('Dune', check_ok=False),
        'Ember': {'raise': True},
        'Fable Works': {'report': {'found': False, 'hard_part': 'No public data on this niche.'}},
        'Garnet': dict(good('Garnet'), doc=None),
        'Harbor': good('Harbor', stat='<script>alert(1)</script> 12%', hard='<b>bold</b> risk',
                       why='Share of firms <img src=x onerror=alert(1)>.'),
    }
    # The sentence must contain the figure: make Harbor's quote carry "12" so it passes.
    hq = 'Installations reached <script>alert(1)</script> 12% units worldwide in 2026 (Harbor).'
    ctx.fake.script['Harbor']['report']['quote'] = hq
    ctx.fake.script['Harbor']['doc'] = 'x ' + hq
    sps.ensure_picks(today, rng=random.Random(0))
    # Force every name into today's picks so each script runs: per_day 8 for this date.
    from app.models.sdva import SdvaDailyPick
    SdvaDailyPick.query.filter_by(pick_date=today).delete()
    db.session.commit()
    from app.services import sdva_config as sc
    sc.set('sdva_picks_per_day', 8, ctx.admin.id)
    out = sps.run_for(today, rng=random.Random(0))
    sc.set('sdva_picks_per_day', 5, ctx.admin.id)
    by = {ctx.db.session.get(__import__('app.models.founder', fromlist=['FounderVenture']).FounderVenture,
                             p.venture_id).name: p for p in sps.picks_for(today)}
    check('the run finishes and logs its cost', out.get('status') == 'done'
          and SdvaPickRun.query.filter_by(pick_date=today).first().spent_usd > 0, out)
    a = by['Aster']
    check('a figure found in the opened source, quoted and recent, is kept as a draft with its source',
          a.status == 'draft' and a.stat == '655,000' and a.source_url.startswith('https://ifr.example')
          and a.source_date is not None and a.source_name == 'Federation report' and a.hard_part == 'Hard part.')
    check('quote not in the source -> no_data, figure empty',
          by['Beacon'].status == 'no_data' and by['Beacon'].stat is None and 'does not appear' in by['Beacon'].note)
    check('source older than the maximum age -> no_data', by['Cobalt'].status == 'no_data'
          and 'older than' in by['Cobalt'].note)
    check('second check disagrees -> no_data', by['Dune'].status == 'no_data' and by['Dune'].stat is None)
    check('an API failure marks the pick failed; the run still finishes', by['Ember'].status == 'failed')
    check('nothing found -> no_data (a weak figure is never used)', by['Fable Works'].status == 'no_data')
    check('a source that was never opened -> no_data', by['Garnet'].status == 'no_data'
          and 'not opened' in by['Garnet'].note)
    check('best run by is saved from the venture\'s human roles', a.best_run_by == 'A former operations manager')
    check('every call treats web content as data and uses web search and fetch',
          all('data' in c.get('system', 'data') for c in ctx.fake.calls)
          and any(t.get('name') == 'web_fetch' for c in ctx.fake.calls for t in c.get('tools', [])))
    v = sps.verify({'found': True, 'stat': '5%', 'why': 'w', 'quote': 'up 5% in 2026', 'source_url':
                    'javascript:alert(1)', 'source_date': recent}, {}, set(), today, 12)
    check('a non-web source address is refused', not v['ok'])
    # Spend cap: a tiny cap stops research and marks the rest no_data.
    sc.set('sdva_picks_max_usd', '0.01', ctx.admin.id)
    d3 = today + timedelta(days=9)
    n = len(ctx.fake.calls)
    sps.run_for(d3, rng=random.Random(2))
    check('at the spend cap research stops and the remaining picks are no_data',
          len(ctx.fake.calls) == n and all(p.status == 'no_data' and 'Spend limit' in p.note for p in sps.picks_for(d3)))
    sc.set('sdva_picks_max_usd', '5', ctx.admin.id)
    ctx.by_today = by


def page(ctx):
    db, sps, client = ctx.db, ctx.sps, ctx.client
    from app.models.sdva import SdvaDailyPick
    from app.services import sdva_config as sc, ventures_service as vs
    print('\n5. /ventures')
    client_login = ctx.login
    client_login(None)
    by = ctx.by_today
    r = client.get('/ventures')
    body = r.get_data(as_text=True)
    check('loads for signed-out visitors', r.status_code == 200, r.status_code)
    rows = re.findall(r'<a class="vx-(?:row|pick)" href="([^"]+)" data-slug="([^"]+)"', body)
    first = rows[0][1] if rows else None
    check('Today\'s group first, in pick order, then the rest A-Z; each venture once',
          "Today's eight" in body and len(rows) == len(NAMES) and len({s for _h, s in rows}) == len(NAMES))
    picks_html = re.findall(r'<a class="vx-pick"[^>]*data-slug="([^"]+)" data-pos="(\d+)"', body)
    list_html = re.findall(r'<a class="vx-row"[^>]*data-slug="([^"]+)"', body)
    check('today\'s ventures are cards in a row below the search, in pick order, and not repeated in the list',
          [int(n) for _s, n in picks_html] == list(range(1, len(picks_html) + 1)) and len(picks_html) == len(NAMES)
          and not set(list_html) & {s for s, _n in picks_html}
          and body.index('id="vxFilters"') < body.index('class="vx-today"') < body.index('id="vxBrowse"'),
          (picks_html, list_html))
    check('when every venture is in today\'s cards, the details panel takes the full width (no empty list)',
          'class="vx-browse solo"' in body and 'class="vx-list"' not in body)
    today_slugs = [p.venture_id for p in sps.picks_for(sps.local_today())]
    def selected(html):
        return re.findall(r'<a class="vx-(?:row|pick)"[^>]*data-slug="([^"]+)"[^>]*aria-current="true"', html)

    def showing(html):
        return re.findall(r'<article class="vx-detail" id="vd-([^"]+)" data-slug="[^"]+" data-name="[^"]*">', html)
    check('first load: the first venture is selected and its details are showing (no JS needed)',
          selected(body) == [first] and showing(body) == [first])
    check('every row is a real link to /ventures?venture=<slug>',
          all(h == '/ventures?venture=%s' % s for h, s in rows))
    r = client.get('/ventures?venture=dune')
    b2 = r.get_data(as_text=True)
    check('?venture=<slug> selects that venture (shareable)', selected(b2) == ['dune'] and showing(b2) == ['dune'])
    b3 = client.get('/ventures?venture=sold-co').get_data(as_text=True)
    b4 = client.get('/ventures?venture=no-such-thing').get_data(as_text=True)
    check('a sold or unknown slug falls back to the first venture with a short notice',
          'not for sale any more' in b3 and 'not for sale any more' in b4
          and selected(b3) == [first] and selected(b4) == [first])
    check('sold, founder-owned and unlisted ventures never appear',
          'Sold Co' not in body and 'Human Co' not in body and 'Hidden Co' not in body)
    check('a draft fact does not show while review is required', '655,000' not in body
          and 'No current market data to show yet' in body)
    sps.review(by['Aster'], ctx.admin, 'approve')
    sps.review(by['Harbor'], ctx.admin, 'approve')
    body = client.get('/ventures?venture=aster').get_data(as_text=True)
    check('an approved fact shows with its figure, sentence, source link and date, and the hard part',
          '655,000' in body and 'Units installed worldwide' in body and 'href="https://ifr.example/report-aster"' in body
          and 'Federation report' in body and 'The hard part' in body)
    hb = client.get('/ventures?venture=harbor').get_data(as_text=True)
    check('web text is escaped when rendered', '<script>alert(1)</script>' not in hb and '&lt;script&gt;' in hb
          and '<img src=x' not in hb and '<b>bold</b>' not in hb)
    sps.review(by['Harbor'], ctx.admin, 'reject')
    check('a rejected fact never shows', '&lt;script&gt;' not in client.get('/ventures?venture=harbor').get_data(as_text=True))
    # Publish without review: a checked draft shows; no_data never does.
    sc.set('sdva_picks_publish_unreviewed', 'on', ctx.admin.id)
    p_beacon = by['Beacon']
    show_ok = sps.shows_publicly(by['Aster']) and not sps.shows_publicly(p_beacon)
    a2 = SdvaDailyPick.query.get(by['Aster'].id)
    sps.review(a2, ctx.admin, 'save', {'why': 'Units installed worldwide in 2026, all industries.'})
    check('publish without review on: a checked draft shows; no_data never does; an edit needs approval again',
          show_ok and a2.status == 'draft' and sps.shows_publicly(a2))
    sc.set('sdva_picks_publish_unreviewed', 'off', ctx.admin.id)
    sps.review(a2, ctx.admin, 'approve')
    # Earlier pick, still within the source age, shows; an old set is never "today".
    for p in SdvaDailyPick.query.filter_by(pick_date=sps.local_today()).all():
        p.pick_date = sps.local_today() - timedelta(days=3)
    db.session.commit()
    body = client.get('/ventures?venture=aster').get_data(as_text=True)
    check('no picks for today: no "Today\'s" group, never an old set; the full list A-Z',
          "Today's" not in body and 'All ventures' in body and 'class="vx-pick"' not in body)
    check('approved research from an earlier pick shows while within the maximum source age', '655,000' in body)
    sc.set('sdva_picks_max_source_months', 1, ctx.admin.id)
    check('past the maximum source age it no longer shows',
          '655,000' not in client.get('/ventures?venture=aster').get_data(as_text=True))
    sc.set('sdva_picks_max_source_months', 12, ctx.admin.id)
    for p in SdvaDailyPick.query.filter_by(pick_date=sps.local_today() - timedelta(days=3)).all():
        p.pick_date = sps.local_today()
    db.session.commit()
    # One query for the list, whatever the number of ventures.
    from sqlalchemy import event
    stmts = []
    eng = db.engine

    def count(*a, **k):
        stmts.append(1)
    event.listen(eng, 'before_cursor_execute', count)
    try:
        vs.page_data(None)
    finally:
        event.remove(eng, 'before_cursor_execute', count)
    check('the page data takes a fixed handful of queries, not one per venture', len(stmts) <= 8, len(stmts))
    # The job or Claude failing never takes the page down.
    orig = sps.public_facts
    sps.public_facts = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('db hiccup'))
    try:
        r = client.get('/ventures')
    finally:
        sps.public_facts = orig
    check('the page loads when the research data cannot be read', r.status_code == 200
          and 'No current market data to show yet' in r.get_data(as_text=True))
    body = client.get('/ventures').get_data(as_text=True)
    check('title, description, social preview and canonical', '<title>Own a venture — SimiSI</title>' in body
          and 'name="description"' in body and 'og:title' in body and 'rel="canonical"' in body)
    check('approved copy: no Founder Track fee, buyer share, SimiSI stake, no customers or revenue, not an investment',
          'No Founder Track fee. You own 90%.' in body and 'SimiSI keeps a 10% stake' in body
          and 'Does it have customers or revenue?' in body and 'It is not an investment product.' in body)
    lower = re.sub(r'<[^>]+>', ' ', re.sub(r'(?s)<script.*?</script>|<style.*?</style>', ' ', body)).lower()
    check('no investment, returns, validated or proven language',
          not re.search(r'\b(returns?|validated|proven|invest in)\b', lower.replace('not an investment', '')))
    check('accessible list: labelled nav, aria-current, live region, 360px layout rule',
          ('ventures for sale"' in body.lower() or 'aria-labelledby="vx-h-today"' in body) and 'aria-live="polite"' in body
          and '@media (max-width: 820px)' in body and 'height: 300px' in body)
    # All sold
    from app.models.sdva import SdvaListing
    saved = [(l.id, l.status) for l in SdvaListing.query.all()]
    SdvaListing.query.update({'status': 'withdrawn'})
    db.session.commit()
    check('nothing for sale: "All sold for now"', 'All sold for now' in client.get('/ventures').get_data(as_text=True))
    for lid, st in saved:
        db.session.get(SdvaListing, lid).status = st
    db.session.commit()


def filters(ctx):
    db, client = ctx.db, ctx.client
    print('\n5b. /ventures market filter, keyword search, theme and footer')
    ctx.login(None)
    locs = {'Aster': 'United States > Texas > Austin', 'Beacon': 'United States > Texas > Dallas',
            'Cobalt': 'Canada > Ontario'}
    for n, loc in locs.items():
        ctx.v[n].run.location = loc
    ctx.v['Dune'].page.customer = 'Dental clinics with two to five chairs'
    db.session.commit()

    def slugs(html):
        return [s for _h, s in re.findall(r'<a class="vx-(?:row|pick)" href="([^"]+)" data-slug="([^"]+)"', html)]
    body = client.get('/ventures').get_data(as_text=True)
    check('the market list holds every level with counts, broadest first',
          'value="United States"' in body and 'United States (2)' in body and 'Texas (2)' in body
          and 'value="Canada &gt; Ontario"' in body and 'All markets' in body)
    b = client.get('/ventures?market=United+States+%3E+Texas').get_data(as_text=True)
    check('a market keeps only ventures in it (a state includes its cities)',
          sorted(slugs(b)) == ['aster', 'beacon'] and 'Showing 2 of 8 ventures' in b and 'Texas, United States' in b)
    check('row links keep the market filter', 'href="/ventures?venture=aster&amp;market=United+States+%3E+Texas"' in b
          or 'market=United%20States%20%3E%20Texas' in b, re.findall(r'href="(/ventures\?venture=aster[^"]*)"', b))
    check('a filtered page is not indexed', 'noindex, follow' in b)
    b = client.get('/ventures?market=Mars').get_data(as_text=True)
    check('an unknown market is ignored (full list)', len(slugs(b)) == len(NAMES) and 'class="vx-count"' not in b)
    b = client.get('/ventures?q=dental').get_data(as_text=True)
    check('keyword search looks past the name (customer text)', slugs(b) == ['dune'] and '“dental”' in b)
    b = client.get('/ventures?q=FABLE+works').get_data(as_text=True)
    check('every word must match, any case', slugs(b) == ['fable-works'])
    b = client.get('/ventures?q=fable+dental').get_data(as_text=True)
    check('no match: a clear message and a way back, not "All sold"',
          not slugs(b) and 'No ventures match' in b and 'Clear search' in b and 'All sold for now' not in b)
    check('no match: the same hint as /explore', 'Try another word, or look in all markets.' in b)
    # Live search (aligned with /explore): the results part on its own, and the list headings.
    r = client.get('/ventures?q=dental&fragment=results')
    fr = r.get_data(as_text=True)
    check('fragment: results root, no page chrome', '<div id="vxResults"' in fr and '<html' not in fr.lower() and 'id="vxFilters"' not in fr)
    check('fragment: not cached or indexed', r.headers.get('Cache-Control') == 'no-store' and r.headers.get('X-Robots-Tag') == 'noindex')
    check('fragment: announces the count', 'data-announce="1 venture matches"' in fr)
    check('fragment: carries q for back/forward', 'data-q="dental"' in fr)
    check('fragment: same ventures as the page', slugs(fr) == ['dune'])
    def list_heading(url):
        m = re.search(r'id="vxListH">([^<]*)<', client.get(url).get_data(as_text=True))
        return m.group(1) if m else None
    h0 = list_heading('/ventures')
    check('unfiltered: no count heading (old heading or no list, as before)', h0 in (None, 'More ventures', 'All ventures'), repr(h0))
    h1 = list_heading('/ventures?market=United+States+%3E+Texas')
    check('filtered list heading is a count, as on /explore', h1 is not None and re.fullmatch(r'\d+ (more )?match(es)?|No other matches', h1), h1)
    check('unfiltered page announces nothing', 'data-announce=""' in client.get('/ventures').get_data(as_text=True))
    b = client.get('/ventures?q=small+teams&market=Canada').get_data(as_text=True)
    check('search and market combine', slugs(b) == ['cobalt'])
    b = client.get('/ventures?q=%3Cscript%3Ealert(1)%3C/script%3E').get_data(as_text=True)
    check('the search text is escaped', '<script>alert(1)</script>' not in b)
    b = client.get('/ventures?venture=dune&market=Canada').get_data(as_text=True)
    check('a venture outside the filter: the first match shows, no "not for sale" notice',
          slugs(b) == ['cobalt'] and 'not for sale any more' not in b)
    body = client.get('/ventures').get_data(as_text=True)
    check('footer is the public footer the home page uses',
          '<footer class="pf">' in body)
    check('/founder theme: eyebrow, On this page bar, step cards, FAQ and final band',
          'class="vx-eyebrow"' in body and 'class="ss-subnav"' in body and 'vx-stepc' in body
          and 'class="vx-final"' in body and 'var(--alt)' in body and '--vx-teal' not in body)
    ctx.v['Aster'].page.logo_path = 'startup_logos/%s.png' % ctx.v['Aster'].page.id
    db.session.commit()
    body = client.get('/ventures').get_data(as_text=True)
    nav = body.split('id="vxPicker"', 1)[-1].split('class="vx-detail"', 1)[0]
    check('list rows show the venture logo as a thumbnail, from the public logo route',
          'class="vx-logo" src="/startup/aster/logo"' in nav and 'alt=""' in nav)
    check('a venture without a logo shows its first letter instead (and a failed logo falls back to it)',
          '<span class="vx-logo vx-logo-ph" aria-hidden="true">B</span>' in nav
          and 'onerror="vxLogoFail(this)"' in nav and 'function vxLogoFail' in body.split('</head>', 1)[0])
    ctx.v['Aster'].page.logo_path = None
    for n in locs:
        ctx.v[n].run.location = None
    ctx.v['Dune'].page.customer = None
    db.session.commit()


def prices(ctx):
    db, client = ctx.db, ctx.client
    from app.services import sdva_config as sc
    print('\n6. One Admin price everywhere; the $49.95 listings follow it')
    ctx.login(ctx.buyer.id)
    sc.set('sdva_default_price_cents', 61500, ctx.admin.id)
    sc.set('sdva_default_stake_pct', 15, ctx.admin.id)
    a = ctx.v['Aster']
    v = client.get('/ventures?venture=aster').get_data(as_text=True)
    p = client.get('/startup/aster').get_data(as_text=True)
    b = client.get('/founder/buy/%s' % a.listing.id).get_data(as_text=True)
    check('changing the price in Admin changes /ventures, the venture page and the buy page',
          '$615' in v and '85%' in v and '$615' in p and '15%' in p and '$615' in b and '15%' in b
          and '$49.95' not in v + p + b)
    check('a listing row still holding $49.95 does not matter while unsold',
          db.session.get(type(a.listing), a.listing.id).price_cents == 4995)
    check('the buy box says a free account is enough', 'Create a free account to buy. No Founder Track fee.' in p
          and 'needs a Founder Track account' not in p)
    sc.set('sdva_default_price_cents', 49900, ctx.admin.id)
    sc.set('sdva_default_stake_pct', 10, ctx.admin.id)
    sql = io.open(os.path.join(ROOT, 'sql/tools/sdva_price_cleanup.sql'), encoding='utf-8').read()
    live = [ln for ln in sql.splitlines() if ln.strip() and not ln.strip().startswith('--')]
    check('the price cleanup is a dry run until approved: its UPDATE is commented out and skips sold rows',
          not any(ln.lstrip().upper().startswith('UPDATE') for ln in live) and "status <> 'sold'" in sql)


def purchase(ctx):
    db, client, ss = ctx.db, ctx.client, ctx.ss
    from app.models.founder import FounderVenture
    from app.models.sdva import SdvaListing, SdvaTransfer
    from app.models.user_event import UserEvent
    from app.services import founder_feature as ff, founder_ventures, sdva_config as sc, stripe_service
    print('\n7. Purchase: a free account, the sale price only, one buyer, webhook-only')
    sc.set('sdva_incorporated_on', '2026-12-01', ctx.admin.id)
    sc.set('sdva_counsel_signoff_at', '2026-12-05', ctx.admin.id)
    a = ctx.v['Beacon']
    check('the buyer has no Founder Track access (allowlist, not on it)', not ff.is_enabled(ctx.buyer))
    created = []

    def fake_create(**kw):
        created.append(kw)
        return SimpleNamespace(id='cs_v_%d' % len(created), url='https://checkout.stripe.test/%d' % len(created))
    stripe_service._stripe = lambda: SimpleNamespace(checkout=SimpleNamespace(Session=SimpleNamespace(
        create=fake_create)))
    ctx.login(ctx.buyer.id)
    client.post('/ventures/event', json={'event': 'buy_click', 'venture': 'beacon'})
    r = client.post('/founder/buy/%s' % a.listing.id, data={'accept': 'yes'})
    t1 = SdvaTransfer.query.filter_by(buyer_user_id=ctx.buyer.id).first()
    li = created[0]['line_items'] if created else []
    check('a free account can buy: checkout opens without Founder Track access', r.status_code == 303 and t1 is not None)
    check('checkout charges the sale price only (one line, $499), never the Founder Track fee',
          len(li) == 1 and li[0]['price_data']['unit_amount'] == 49900 and t1.amount_cents == 49900
          and 'Founder Track' not in li[0]['price_data']['product_data']['name'])
    check('the agreement is accepted before payment and keeps SimiSI\'s stake',
          t1.accepted_at is not None and t1.stake_pct == 10.0)
    ctx.login(ctx.buyer2.id)
    r2 = client.post('/founder/buy/%s' % a.listing.id, data={'accept': 'yes'})
    check('simultaneous buyers: a second checkout is refused while the first is held',
          r2.status_code == 200 and len(created) == 1 and 'Another buyer' in r2.get_data(as_text=True))
    ctx.login(ctx.buyer.id)
    client.get('/founder/buy/%s/done?session_id=%s' % (a.listing.id, t1.stripe_checkout_id))
    check('the success page alone does not transfer anything',
          db.session.get(SdvaListing, a.listing.id).status == 'for_sale')
    sess = {'id': t1.stripe_checkout_id, 'payment_status': 'paid', 'payment_intent': 'pi_v1', 'amount_total': 49900,
            'metadata': dict(created[0]['metadata'])}
    ok1 = ss.fulfil(sess)
    ok2 = ss.fulfil(sess)
    v = db.session.get(FounderVenture, a.venture.id)
    check('the verified webhook grants ownership once; a repeated webhook does nothing',
          ok1 is True and ok2 is False and v.owner_user_id == ctx.buyer.id
          and SdvaTransfer.query.filter_by(listing_id=a.listing.id, status='transferred').count() == 1)
    check('the buyer gets the Founder Track workspace for that venture (paid, owner)',
          founder_ventures.is_paid(v) and ff.is_enabled(ctx.buyer))
    nv = FounderVenture(owner_user_id=ctx.buyer.id, name='Buyer Own Idea', stage='idea', status='active')
    db.session.add(nv)
    db.session.commit()
    from app.services import founder_config
    check('another venture still needs the normal Founder Track fee (not paid; price unchanged)',
          nv.paid_at is None and founder_config.pricing()['price_cents'] == founder_config.get('fnd_price_cents'))
    body = client.get('/ventures').get_data(as_text=True)
    check('a sold venture leaves /ventures', 'data-slug="beacon"' not in body)
    sold = db.session.get(SdvaListing, a.listing.id)
    check('the sold listing records what was paid', sold.price_cents == 49900 and sold.status == 'sold')
    ev = {e.event_type: e.event_data for e in UserEvent.query.filter(UserEvent.event_type.like('ventures_%')).all()}
    check('analytics: view, select/buy click, checkout and purchase, with pick date and list position',
          {'ventures_view', 'ventures_buy_click', 'ventures_checkout', 'ventures_purchase'} <= set(ev)
          and ev['ventures_buy_click'].get('position') and ev['ventures_checkout'].get('pick_date')
          and str(ev['ventures_purchase'].get('position')) == str(ev['ventures_buy_click'].get('position')), ev)


def admin_screen(ctx):
    db, client, sps = ctx.db, ctx.client, ctx.sps
    print('\n8. Admin: review, rerun one pick, past days and cost')
    ctx.login(ctx.buyer2.id)
    check('non-admins cannot open the tab or the API', client.get('/admin/sdva?tab=picks').status_code in (302, 403)
          and client.post('/admin/sdva/api/pick/X', json={'action': 'approve'}).status_code == 403)
    ctx.login(ctx.admin.id)
    body = client.get('/admin/sdva?tab=picks').get_data(as_text=True)
    check('the tab lists days with run status and cost, picks with source links and actions',
          'Daily picks for /ventures' in body and 'spent $' in body and 'Open the source' in body
          and 'Rerun research' in body and 'Approve' in body)
    p = ctx.by_today['Fable Works']
    r = client.post('/admin/sdva/api/pick/%s' % p.id, json={'action': 'approve', 'fields': {}})
    check('approving needs a figure, sentence, source and date', r.status_code == 400)
    vid = p.venture_id
    ctx.fake.script['Fable Works'] = {'report': {'found': False, 'hard_part': 'Still nothing.'}}
    n = len(ctx.fake.calls)
    r = client.post('/admin/sdva/api/pick/%s' % p.id, json={'action': 'rerun'})
    db.session.expire_all()
    p = db.session.get(type(p), p.id)
    check('rerun researches one pick again without changing the venture',
          r.status_code == 200 and p.venture_id == vid and len(ctx.fake.calls) > n and p.researched_at is not None)
    r = client.post('/admin/sdva/api/pick/%s' % p.id, json={'action': 'save', 'fields': {
        'stat': '1,200', 'why': 'Firms in the niche (admin entered).', 'source_name': 'Trade body',
        'source_url': 'https://trade.example/x', 'source_date': (sps.local_today() - timedelta(days=10)).isoformat()}})
    r2 = client.post('/admin/sdva/api/pick/%s' % p.id, json={'action': 'approve'})
    check('an admin can edit and then approve a pick', r.status_code == 200 and r2.status_code == 200
          and db.session.get(type(p), p.id).status == 'approved')
    from app.models.audit_log import AuditLog
    check('reviews are in the audit log', AuditLog.query.filter_by(action='sdva_pick_approve').count() >= 1)


def site(ctx):
    client = ctx.client
    from app.services import founder_feature as ff, site_nav
    print('\n9. Navigation, sitemap, /startups')
    ctx.login(None)
    with ctx.app.test_request_context('/'):
        nav = site_nav.resolve()
    items = {it['id']: it['href'] for g_ in nav['groups'] for it in g_['items']}
    check('"Own a venture" is in the menu while the startup pages are public', items.get('own_venture') == '/ventures',
          items)
    sm = client.get('/sitemap.xml').get_data(as_text=True)
    check('sitemap lists /ventures', '/ventures</loc>' in sm)
    st = client.get('/startups').get_data(as_text=True)
    check('/startups no longer lists SDVA ventures SimiSI owns', 'Aster' not in st and 'Dune' not in st)
    check('/startups links to /ventures ("Own a venture")', 'href="/ventures">Own a venture</a>' in st.split('</header>', 1)[0])
    vb = client.get('/ventures').get_data(as_text=True)
    check('/ventures links to /startups ("Browse all startups")', 'href="/startups">Browse all startups</a>' in vb)
    def product_col(html):
        m = re.search(r'<h4>Product</h4>(.*?)</ul>', html, re.S)
        return m.group(1) if m else ''
    home = client.get('/').get_data(as_text=True)
    col = product_col(home)
    check('footer Product column links to /ventures and /startups (home page and /ventures)',
          'href="/ventures">Own a venture</a>' in col and 'href="/startups">Explore startups</a>' in col
          and 'href="/ventures"' in product_col(client.get('/ventures').get_data(as_text=True)), col)
    ff.set_mode(ff.TRACK, 'off', ctx.admin.id)
    with ctx.app.test_request_context('/'):
        nav = site_nav.resolve()
    check('with the startup pages off, /ventures is off and out of the menu',
          client.get('/ventures').status_code == 404
          and 'own_venture' not in {it['id'] for g_ in nav['groups'] for it in g_['items']})
    col = product_col(client.get('/').get_data(as_text=True))
    check('with the startup pages off, the footer drops both links', col and '/ventures' not in col
          and '/startups' not in col, col)
    ff.set_mode(ff.TRACK, 'allowlist', ctx.admin.id)


def evidence_untouched(ctx):
    db, client = ctx.db, ctx.client
    from app.models.sdva import SdvaEvidence, SdvaKillRule
    print('\n10. Interview results stay where they are and never show on /ventures')
    a = ctx.v['Dune']
    db.session.add(SdvaEvidence(sdva_run_id=a.run.id, assumption_id='X', method='interviews', sample_size=50,
                                successes=35, result='35 of 50 target buyers met the condition', source='Feedback',
                                observed_on=date(2026, 12, 12), gathered_by='admin', recorded_by=ctx.admin.id))
    db.session.commit()
    body = client.get('/ventures?venture=dune').get_data(as_text=True)
    check('no interview result, evidence rung or tier on /ventures',
          '35 of 50' not in body and 'Early signal' not in body and 'Evidence' not in body.split('id="included"')[0]
          and 'interview' not in body.lower())
    check('evidence rows are not edited or deleted by this release', SdvaEvidence.query.count() == 1)


if __name__ == '__main__':
    sys.exit(main())
