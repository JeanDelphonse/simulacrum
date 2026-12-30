"""Dashboard v2 view-model (DASHBOARD_V2_PLAN.md).

build_dashboard(user) returns plain dicts for /dashboard: the greeting, the
"Pick up where you left off" card, the simulation rows, the Founder Track card
and the career-source card. Stored data only, no model call. Wording comes from
legal_text (dash_*), numbers and rules from sim_page_config (dash_*).
"""
from __future__ import annotations

import logging
import re
import zlib
from datetime import datetime

logger = logging.getLogger(__name__)

LAYER_COUNT = 5
MONO_COLOURS = 5            # dashboard.css .dash-mono--0 … --4

TEXT_KEYS = (
    'dash_meta_line', 'dash_new_sim', 'dash_bio_link', 'dash_bio_unpublished', 'dash_pickup_eyebrow', 'dash_name_suffix',
    'dash_pickup_first_today', 'dash_pickup_ran', 'dash_pickup_drafts_one', 'dash_pickup_drafts_many',
    'dash_pickup_needs_one', 'dash_pickup_needs_many', 'dash_pickup_ready', 'dash_pickup_gcc',
    'dash_pickup_view', 'dash_sims_title', 'dash_sims_empty', 'dash_founder_eyebrow',
    'dash_founder_headline', 'dash_founder_line', 'dash_founder_start', 'dash_founder_continue',
    'dash_venture_eyebrow', 'dash_venture_headline', 'dash_venture_line', 'dash_venture_button',
    'dash_sources_title', 'dash_sources_writes', 'dash_sources_note', 'dash_sources_empty',
)

STATUS_WORDS = {'complete': 'Complete', 'pending': 'Pending', 'processing': 'Generating',
                'streaming': 'Generating', 'error': 'Failed', 'refunded': 'Refunded'}


# ---------------------------------------------------------------------------
# Small pure helpers (unit-tested directly)
# ---------------------------------------------------------------------------

def fmt_date(dt) -> str:
    return '%s %d, %d' % (dt.strftime('%b'), dt.day, dt.year) if dt else ''


def trim_name(name: str, suffix: str) -> str:
    """The simulation name without the admin-set trailing words (case-insensitive)."""
    name = (name or '').strip()
    suf = (suffix or '').strip()
    if suf and name.lower().endswith(suf.lower()) and len(name) > len(suf):
        name = name[:-len(suf)].rstrip(' -–—·:,')
    return name or 'Untitled simulation'


def monogram(name: str) -> str:
    """Up to two initials from the words that start with a letter or digit."""
    words = [w for w in re.split(r'[\s/&()\-–—,:]+', name or '') if w and w[0].isalnum()]
    letters = ''.join(w[0] for w in words[:2]).upper()
    return letters or '?'


def mono_colour(sim_id: str) -> int:
    """A stable colour index for a simulation: same id → same colour, on every page load."""
    return zlib.crc32((sim_id or '').encode('utf-8')) % MONO_COLOURS


def first_name(user) -> str:
    full = (getattr(user, 'full_name', None) or '').strip()
    if full:
        return full.split()[0]
    return (getattr(user, 'email', None) or '').split('@')[0]


def money(cents) -> str:
    return '${:,.0f}'.format((cents or 0) / 100.0)


def when_words(dt, now: datetime) -> str:
    """'today', 'yesterday', 'N days ago' (under a week) or 'on Mon D' (UTC dates)."""
    days = (now.date() - dt.date()).days
    if days <= 0:
        return 'today'
    if days == 1:
        return 'yesterday'
    if days < 7:
        return '%d days ago' % days
    return 'on %s %d' % (dt.strftime('%b'), dt.day)


def break_after_underscores(label: str) -> list:
    """['Rhea_', 'Example_', 'Resume.pdf']: the template puts <wbr> between parts."""
    return [p for p in re.split(r'(?<=_)', label or '') if p]


def file_tile(resume) -> str:
    if getattr(resume, 'source', '') == 'linkedin':
        return 'IN'
    ft = (getattr(resume, 'file_type', None) or '').upper()
    return ft[:4] or 'DOC'


# ---------------------------------------------------------------------------
# Grouped facts (one query each, for every simulation)
# ---------------------------------------------------------------------------

def _cycle_facts(sim_ids: list) -> dict:
    """{sim_id: {'count', 'last_number', 'last_at'}}; last_at = newest completed, else started."""
    if not sim_ids:
        return {}
    from sqlalchemy import func
    from app.extensions import db
    from app.models.layer6 import Layer6Cycle
    rows = db.session.query(
        Layer6Cycle.simulation_id, func.count(Layer6Cycle.id), func.max(Layer6Cycle.cycle_number),
        func.max(Layer6Cycle.cycle_completed_at), func.max(Layer6Cycle.cycle_started_at),
    ).filter(Layer6Cycle.simulation_id.in_(sim_ids)).group_by(Layer6Cycle.simulation_id).all()
    out = {}
    for sid, n, num, done, started in rows:
        last = max([d for d in (done, started) if d is not None], default=None)
        out[sid] = {'count': int(n or 0), 'last_number': num, 'last_at': last, 'last_completed': done}
    return out


def _layers_done(sim_ids: list) -> dict:
    """{sim_id: {layer numbers with at least one completed cycle action}}."""
    if not sim_ids:
        return {}
    from app.extensions import db
    from app.models.layer6 import Layer6ActionQueue
    rows = db.session.query(Layer6ActionQueue.simulation_id, Layer6ActionQueue.source_layer).filter(
        Layer6ActionQueue.simulation_id.in_(sim_ids),
        Layer6ActionQueue.status == Layer6ActionQueue.STATUS_COMPLETE,
    ).distinct().all()
    out = {}
    for sid, layer in rows:
        if layer:
            out.setdefault(sid, set()).add(int(layer))
    return out


def _layers_generated(sim_ids: list) -> dict:
    """{sim_id: number of SimulationLayer rows} for simulations still generating."""
    if not sim_ids:
        return {}
    from sqlalchemy import func
    from app.extensions import db
    from app.models.simulation import SimulationLayer
    rows = db.session.query(SimulationLayer.simulation_id, func.count(SimulationLayer.id)).filter(
        SimulationLayer.simulation_id.in_(sim_ids)).group_by(SimulationLayer.simulation_id).all()
    return {sid: int(n) for sid, n in rows}


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------

def pick_up_sim(sims: list, facts: dict, rule: str = 'latest_cycle'):
    """The complete simulation to pick up, or None when nothing is complete.

    latest_cycle: newest cycle time wins; ties and no-cycle cases fall back to
    the most recently created. latest_created: newest created, always."""
    done = [s for s in sims if s.status == 'complete']
    if not done:
        return None
    created = lambda s: s.created_at or datetime.min          # noqa: E731
    if rule == 'latest_cycle':
        with_cycles = [s for s in done if (facts.get(s.id) or {}).get('last_at')]
        if with_cycles:
            top = max(facts[s.id]['last_at'] for s in with_cycles)
            tied = [s for s in with_cycles if facts[s.id]['last_at'] == top]
            return max(tied, key=created)
    return max(done, key=created)


def pickup_line(fact: dict | None, needs: dict | None, text: dict, now: datetime) -> str:
    from app.services.legal_text import render
    needs = needs or {}
    counts = needs.get('counts') or {}
    if not fact or not fact.get('count'):
        return render(text['dash_pickup_ready'])
    when = when_words(fact['last_at'], now) if fact.get('last_at') else ''
    if fact.get('last_number') == 1 and when == 'today':
        line = render(text['dash_pickup_first_today'])
    else:
        line = render(text['dash_pickup_ran'], number=fact.get('last_number') or fact['count'], when=when)
    drafts = int(counts.get('drafts') or 0)
    other = int(needs.get('total') or 0) - drafts
    if drafts:
        line += ' ' + render(text['dash_pickup_drafts_one' if drafts == 1 else 'dash_pickup_drafts_many'],
                             count=drafts)
    elif other > 0:
        line += ' ' + render(text['dash_pickup_needs_one' if other == 1 else 'dash_pickup_needs_many'],
                             count=other)
    return line


def _needs_for(sim, user) -> dict:
    try:
        from app.services import gcc_page
        return gcc_page.needs_you(gcc_page.context(sim, user))
    except Exception:
        logger.warning('dashboard: needs-you count failed for %s', getattr(sim, 'id', None), exc_info=True)
        return {}


def build_pickup(sim, fact, needs, text, now) -> dict:
    from flask import url_for
    waiting = int((needs or {}).get('total') or 0)
    gcc = url_for('pages.gcc_view', sim_id=sim.id)
    return {
        'id': sim.id,
        'name': trim_name(sim.name, text['dash_name_suffix']),
        'line': pickup_line(fact, needs, text, now),
        'waiting': waiting,
        'gcc_href': gcc + '?tab=today#needs-you' if waiting else gcc,
        'view_href': url_for('pages.simulation_view', sim_id=sim.id),
    }


def build_row(sim, fact, done_layers, generated, text) -> dict:
    from flask import url_for
    fact = fact or {}
    name = trim_name(sim.name, text['dash_name_suffix'])
    complete = sim.status == 'complete'
    cycles = int(fact.get('count') or 0)
    row = {
        'id': sim.id, 'name': name, 'full_name': sim.name or '', 'status': sim.status,
        'status_word': STATUS_WORDS.get(sim.status, (sim.status or '').title()),
        'group': 'complete' if complete else 'pending',
        'mono': monogram(name), 'mono_colour': mono_colour(sim.id),
        'created': fmt_date(sim.created_at),
        'last_cycle': fmt_date(fact.get('last_at')) if cycles else '',
        'cycles': cycles,
        'layers': [{'n': n, 'done': n in (done_layers or set())} for n in range(1, LAYER_COUNT + 1)],
        'layers_done': len(done_layers or ()),
    }
    if complete:
        if cycles:
            row['action'] = {'kind': 'open', 'label': 'Open', 'href': url_for('pages.simulation_view', sim_id=sim.id)}
        else:
            row['action'] = {'kind': 'start', 'label': 'Start', 'href': url_for('pages.simulation_setup', sim_id=sim.id)}
    else:
        n = min(int(generated or 0), LAYER_COUNT)
        row['progress'] = {'done': n, 'of': LAYER_COUNT, 'pct': int(round(100.0 * n / LAYER_COUNT)),
                           'eta': None}             # no ETA is stored for a generating simulation
        row['live'] = sim.status in ('processing', 'streaming')
        row['action'] = {'kind': 'progress', 'label': row['status_word']}
        row['view_href'] = url_for('pages.simulation_view', sim_id=sim.id)
        row['remove_href'] = url_for('pages.simulation_delete', sim_id=sim.id)
    return row


def build_founder(user, enabled: bool, ventures: list, text: dict) -> dict | None:
    if not enabled:
        return None
    from flask import url_for
    try:
        from app.services.concierge_service import STAGE_LABELS
    except Exception:
        STAGE_LABELS = {}
    live = [v for v in (ventures or []) if getattr(v, 'status', '') != 'archived']
    card = {'href': url_for('founder.intro'), 'eyebrow': text['dash_founder_eyebrow'],
            'headline': text['dash_founder_headline'], 'line': text['dash_founder_line'], 'venture': None}
    if live:
        v = live[0]
        card['venture'] = {'name': v.name, 'stage': STAGE_LABELS.get(v.stage, (v.stage or '').title()),
                           'rung': int(v.rung or 1), 'status': v.status,
                           'paused': v.status == 'paused', 'more': len(live) - 1}
        card['button'] = text['dash_founder_continue']
    else:
        card['button'] = text['dash_founder_start']
    return card


def build_venture_card(text: dict) -> dict | None:
    """"Own a venture" (/ventures): shown under the same switch as the nav item
    (site_nav.startup_pages_public). No price on the card; /ventures states it."""
    try:
        from flask import url_for
        from app.services.site_nav import startup_pages_public
        if not startup_pages_public():
            return None
        return {'href': url_for('ventures.index'), 'eyebrow': text['dash_venture_eyebrow'],
                'headline': text['dash_venture_headline'], 'line': text['dash_venture_line'],
                'button': text['dash_venture_button']}
    except Exception:
        logger.warning('dashboard: venture card failed', exc_info=True)
        return None


def build_bio_link(user_id: str, text: dict) -> dict | None:
    """Link to the member's bio page at /u/<username>. The owner can preview it
    before it is published, so the link shows whenever a username exists."""
    try:
        from flask import url_for
        from app.models.bio_page import BioPage
        from app.models.profile import UserProfile
        prof = UserProfile.query.filter_by(user_id=user_id).first()
        if not prof or not prof.username:
            return None
        page = BioPage.query.filter_by(user_id=user_id).first()
        published = bool(page and page.status == BioPage.STATUS_PUBLISHED)
        return {'href': url_for('public.profile_page', username=prof.username), 'label': text['dash_bio_link'],
                'published': published, 'note': '' if published else text['dash_bio_unpublished']}
    except Exception:
        logger.warning('dashboard: bio link lookup failed', exc_info=True)
        return None


def build_sources(resumes: list, bio_src: dict, text: dict) -> dict:
    """The career-source card: the bio source first, then the others."""
    from flask import url_for
    bs = (bio_src or {}).get('source') or None
    ok = (bio_src or {}).get('ok') or {}
    rows = []
    for r in resumes or []:
        used = bool(bs and bs.get('id') == r.id)
        rows.append({
            'id': r.id, 'label': r.label, 'parts': break_after_underscores(r.label),
            'tile': file_tile(r), 'linkedin': r.source == 'linkedin',
            'verb': 'Imported' if r.source == 'linkedin' else 'Uploaded',
            'date': fmt_date(r.created_at), 'used': used, 'ok': bool(ok.get(r.id)),
            'href': url_for('pages.resume_detail', resume_id=r.id),
        })
    rows.sort(key=lambda x: not x['used'])          # stable: bio source first, others keep newest-first
    return {'rows': rows, 'count': len(rows), 'bio': bs, 'kind': (bio_src or {}).get('kind'),
            'warn': (bio_src or {}).get('note'), 'chosen': bool(bs and bs.get('chosen')),
            'title': text['dash_sources_title'], 'writes': text['dash_sources_writes'],
            'note': text['dash_sources_note'], 'empty': text['dash_sources_empty']}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def build_dashboard(user, simulations: list, resumes: list, bio_src: dict, founder_enabled: bool = False,
                    ventures: list | None = None, show_all: bool = False, now: datetime | None = None) -> dict:
    """Everything the new parts of /dashboard render, as plain data."""
    from app.services import legal_text, sim_page_config
    from app.services.legal_text import render
    now = now or datetime.utcnow()
    text = legal_text.bodies(TEXT_KEYS)
    settings = sim_page_config.all_settings()
    sims = list(simulations or [])
    ids = [s.id for s in sims]
    facts = _cycle_facts(ids)
    done = _layers_done([s.id for s in sims if s.status == 'complete'])
    generating = [s.id for s in sims if s.status != 'complete']
    generated = _layers_generated(generating)

    rows = [build_row(s, facts.get(s.id), done.get(s.id), generated.get(s.id), text) for s in sims]
    n_complete = sum(1 for r in rows if r['group'] == 'complete')
    cap = int(settings.get('dash_show_all_after') or 5)
    for i, r in enumerate(rows):
        r['extra'] = (not show_all) and i >= cap

    pick = pick_up_sim(sims, facts, settings.get('dash_pickup_rule') or 'latest_cycle')
    pickup = None
    if pick is not None:
        pickup = build_pickup(pick, facts.get(pick.id), _needs_for(pick, user), text, now)
        pickup['eyebrow'] = text['dash_pickup_eyebrow']
        pickup['gcc_label'] = text['dash_pickup_gcc']
        pickup['view_label'] = text['dash_pickup_view']

    count = int(getattr(user, 'simulation_count', 0) or 0)
    meta = render(text['dash_meta_line'], count=count, sims='simulation' if count == 1 else 'simulations',
                  amount=money(getattr(user, 'total_spend', 0)))
    return {
        'first_name': first_name(user),
        'meta_line': meta,
        'new_sim_label': text['dash_new_sim'],
        'bio': build_bio_link(getattr(user, 'id', None), text),
        'pickup': pickup,
        'sims': {'title': text['dash_sims_title'], 'empty': text['dash_sims_empty'], 'rows': rows,
                 'total': len(rows), 'complete': n_complete, 'pending': len(rows) - n_complete,
                 'cap': cap, 'hidden': sum(1 for r in rows if r['extra'])},
        'founder': build_founder(user, founder_enabled, ventures or [], text),
        'venture': build_venture_card(text),
        'sources': build_sources(resumes, bio_src, text),
    }
