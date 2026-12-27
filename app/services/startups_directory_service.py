"""/startups Directory view: the searchable startup list and the details panel.

Both views of /startups read startup_page_service.directory(), so they list the
same startups: published, name-cleared pages whose founders opted in, with SDVA
ventures SimiSI still owns left out (those are on /ventures). This module adds
what the Directory view needs on top of it:

  listing()   search, the featured row, the stage groups and the selection.
              Search covers only text an anonymous visitor can already read on
              the startup's own page (name, headline, stage, sectors, problem,
              solution, team names). Locked fields (the ask, use of funds,
              traction notes, the plan, investor-only analyses) are never read.
  detail()    the selected startup's panel, built from the same public context
              /startup/<slug> renders (public_context and, for redesigned pages,
              startup_page_v2_service.context with investor=False). Every number
              and claim keeps the label it has on that page.

Opening a startup here never records a visit: the page-view number founders and
investors see counts /startup/<slug> only.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

VIEWS = ('cards', 'directory')
DEFAULT_VIEW_KEY = 'startups_default_view'
Q_MAX = 100
Q_WORDS_MAX = 12
KEY_NUMBERS_MAX = 4
TEXT_MAX = 420          # problem / solution excerpt in the panel (the page has the full text)
FS = 'founder-stated'
_SLUG_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$')


# ── Request parameters ──────────────────────────────────────────────────────

def default_view() -> str:
    from app.models.platform_settings import PlatformSetting
    try:
        v = (PlatformSetting.get(DEFAULT_VIEW_KEY) or '').strip().lower()
    except Exception:
        v = ''
    return v if v in VIEWS else 'cards'


def clean_slug(raw):
    s = (raw or '').strip().lower()
    return s if _SLUG_RE.match(s) else None


def clean_view(raw, startup) -> str:
    v = (raw or '').strip().lower()
    if v in VIEWS:
        return v
    return 'directory' if startup else default_view()


def clean_q(raw) -> str:
    return re.sub(r'\s+', ' ', raw or '').strip()[:Q_MAX].strip()


# ── Text ────────────────────────────────────────────────────────────────────

def _plain(text) -> str:
    from app.services.explore_service import plain_text
    return plain_text(text)


def _mask(text) -> str:
    """Contact details masked, as the startup page masks them (force=True: the
    page masks whatever the bio setting says)."""
    if not text:
        return ''
    try:
        from app.services import contact_masking
        return contact_masking.mask_text(text, force=True)
    except Exception:
        return text


def _first_sentence(text) -> str:
    from app.services.startup_page_v2_service import _first_sentence as fs
    return fs(text)


# ── Batched lookups (constant query count for the whole list) ──────────────

def _v2_pages(pages) -> set:
    """Ids of pages that render the redesign, decided as founder_feature.page_v2
    decides it, in a fixed number of queries."""
    from app.services import founder_feature as ff
    try:
        m = ff.mode(ff.STARTUP_V2)
        if m == 'off' or not pages:
            return set()
        if m == 'on':
            return {p.id for p in pages}
        from app.models.founder import VentureMember
        from app.models.mail_crm import UserFeatureOverride
        from app.models.user import User
        vids = list({p.venture_id for p in pages})
        members = VentureMember.query.filter(VentureMember.venture_id.in_(vids),
                                             VentureMember.status == 'active').all()
        uids = list({mb.user_id for mb in members if mb.user_id})
        users = {u.id: u for u in User.query.filter(User.id.in_(uids or ['-'])).all()}
        states = {o.user_id: o.state for o in UserFeatureOverride.query.filter(
            UserFeatureOverride.user_id.in_(uids or ['-']), UserFeatureOverride.feature_key == ff.STARTUP_V2).all()}
        ok = set()
        for mb in members:
            u = users.get(mb.user_id)
            if u is None:
                continue
            if getattr(u, 'is_admin', False) or (states.get(u.id) or 'follow_global') == 'allowed':
                ok.add(mb.venture_id)
        return {p.id for p in pages if p.venture_id in ok}
    except Exception as exc:
        logger.error('startups directory: v2 switch failed closed: %s', exc)
        return set()


def _v2_rows(page_ids) -> dict:
    if not page_ids:
        return {}
    from app.models.founder import StartupPageV2
    try:
        return {r.startup_page_id: r for r in
                StartupPageV2.query.filter(StartupPageV2.startup_page_id.in_(list(page_ids))).all()}
    except Exception as exc:
        logger.warning('startups directory: v2 rows unavailable: %s', exc)
        return {}


def _team_names(pages) -> dict:
    """{venture_id: [names]} as the startup page names its team (_team)."""
    from app.models.founder import VentureMember
    from app.models.profile import UserProfile
    from app.models.user import User
    vids = list({p.venture_id for p in pages})
    if not vids:
        return {}
    members = VentureMember.query.filter(VentureMember.venture_id.in_(vids), VentureMember.status == 'active').all()
    uids = list({m.user_id for m in members if m.user_id})
    users = {u.id: u for u in User.query.filter(User.id.in_(uids or ['-'])).all()}
    profs = {p.user_id: p for p in UserProfile.query.filter(UserProfile.user_id.in_(uids or ['-'])).all()}
    out = {}
    for m in members:
        u = users.get(m.user_id)
        if u is None or getattr(u, 'deleted_at', None):
            continue
        prof = profs.get(u.id)
        name = (prof.display_name if prof is not None and prof.display_name else u.full_name) or ''
        if name:
            out.setdefault(m.venture_id, []).append(name)
    return out


# ── The list ────────────────────────────────────────────────────────────────

def _enrich(cards: list) -> None:
    """Adds headline, sectors, featured and the search text to each card."""
    pages = [c['page'] for c in cards]
    v2_ids = _v2_pages(pages)
    rows = _v2_rows(v2_ids)
    teams = _team_names(pages)
    for c in cards:
        page = c['page']
        v2 = page.id in v2_ids
        row = rows.get(page.id) if v2 else None
        sectors = [str(s) for s in ((row.sectors if row is not None else None) or []) if str(s).strip()]
        headline = _mask(_plain(page.one_liner))
        if v2:
            problem, solution = _first_sentence(page.problem), _first_sentence(page.solution)
        else:
            problem, solution = page.problem or '', page.solution or ''
        c.update({
            'v2': v2,
            'headline': headline,
            'sectors': sectors,
            'featured': bool(getattr(page, 'directory_featured', False)),
            'feature_order': int(getattr(page, 'directory_feature_order', 0) or 0),
            'haystack': ' '.join([page.name or '', headline, c.get('stage_label') or '', ' '.join(sectors),
                                  _mask(_plain(problem)), _mask(_plain(solution)),
                                  ' '.join(teams.get(page.venture_id, []))]).lower(),
        })


def matches(card: dict, words: list) -> bool:
    """Every word must appear somewhere. Plain substring tests, so % and _ are
    ordinary characters and nothing reaches SQL."""
    return all(w in card['haystack'] for w in words)


def listing(stage=None, origin=None, market=None, q='', startup=None) -> dict:
    """Everything the Directory view needs. The stage filter and the search
    narrow the results; the counts are for the whole page (origin and market
    still apply, as they do in Cards)."""
    from app.services import startup_page_service as sps
    data = sps.directory(None, origin, market)
    cards = [c for g in data['groups'] for c in g['cards']]
    _enrich(cards)
    words = [w for w in (q or '').lower().split() if w][:Q_WORDS_MAX]
    pool = [c for c in cards if (not stage or c['stage'] == stage) and matches(c, words)]
    in_pool = {id(c) for c in pool}
    featured = sorted([c for c in pool if c['featured']], key=lambda c: (c['feature_order'], (c['name'] or '').lower()))
    # Left list: today's stage groups and order, featured startups taken out.
    groups = []
    for g in data['groups']:
        if stage and g['key'] != stage:
            continue
        rest = [c for c in g['cards'] if not c['featured'] and id(c) in in_pool]
        if rest:
            groups.append({'key': g['key'], 'label': g['label'], 'cards': rest})
    ordered = featured + [c for g in groups for c in g['cards']]
    selected = None
    if startup:
        selected = next((c for c in ordered if c['slug'] == startup), None)
    if selected is None and ordered:
        selected = ordered[0]
    return {
        'cards': cards,
        'featured': featured, 'groups': groups, 'n_hits': len(ordered),
        'n_rest': sum(len(g['cards']) for g in groups),
        'counts': data['counts'], 'all_count': len(cards),
        'filtering': bool(words or stage),
        'selected': selected, 'markets': data['markets'], 'origin_counts': data['origin_counts'],
    }


def all_cards(data) -> list:
    """Every startup on the page (all stages, before search)."""
    return data.get('cards') or []


# ── The panel ───────────────────────────────────────────────────────────────

def _access(card) -> dict:
    """The unlock / open buttons, from the same checks the Cards view uses."""
    out = {'unlock_open': False, 'has_access': False}
    try:
        from app.services import startup_access_service as sas
        page = card['page']
        out['unlock_open'] = bool(sas.gate_open(page))
        if out['unlock_open']:
            out['has_access'] = (any(sas.has_access(page, e) for e in sas.session_emails())
                                 or sas.session_link_for(page) is not None)
    except Exception as exc:          # investor connection unavailable: public facts only
        logger.warning('startups directory: access check failed: %s', exc)
        out = {'unlock_open': False, 'has_access': False}
    return out


def detail(card) -> dict | None:
    """The selected startup's panel: only what /startup/<slug> shows a stranger."""
    if card is None:
        return None
    from app.services import startup_page_service as sps
    page = card['page']
    ctx = sps.public_context(page)
    stated = set(ctx.get('founder_stated') or [])
    out = {
        'slug': page.slug, 'name': page.name, 'logo': ctx['logo'], 'initial': card['initial'],
        'headline': _plain(ctx['one_liner']), 'headline_stated': ctx['one_liner_founder_stated'],
        'stage_label': ctx['stage_label'], 'sectors': list(card.get('sectors') or []),
        'rung': ctx['rung'], 'rung_label': next((s['title'] for s in ctx['ladder'] if s['n'] == ctx['rung']), ''),
        'rungs': [{'n': s['n'], 'reached': s['reached']} for s in ctx['ladder']],
        'sdva': card.get('sdva'),
    }
    numbers = []
    if card.get('v2'):
        from app.services import startup_page_v2_service as v2s
        v2 = v2s.context(page, investor=False)
        out['sectors'] = [str(s) for s in (v2.get('sectors') or []) if str(s).strip()]
        for k in v2.get('kpis') or []:
            numbers.append({'value': k['value'], 'label': k['label'], 'when': '', 'source': k['source']})
        ps = v2.get('problem_solution') or {}
        problem, solution = _plain(ps.get('problem')), _plain(ps.get('solution'))
    else:
        for m in ctx['metrics']:
            if str(m.get('value') or '').strip():
                numbers.append({'value': m.get('value'), 'label': m.get('label') or '',
                                'when': ('as of %s' % m['as_of']) if m.get('as_of') else '', 'source': FS})
        from app.services.explore_service import excerpt
        problem = excerpt(ctx['sections']['problem']['text'], TEXT_MAX)
        solution = excerpt(ctx['sections']['solution']['text'], TEXT_MAX)
    out['numbers'] = numbers[:KEY_NUMBERS_MAX]
    out['problem'] = {'text': problem, 'stated': 'problem' in stated} if problem else None
    out['solution'] = {'text': solution, 'stated': 'solution' in stated} if solution else None
    out['team'] = [{'name': t['name'], 'title': t['title'], 'url': t['url']} for t in ctx['team'] if t.get('name')]
    out.update(_access(card))
    return out
