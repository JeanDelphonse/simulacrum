"""/explore: one member list for the Cards and Directory views.

Both views read ``members()``, so they always show the same people. Who is
listed: a published bio page (``listed_bio_pages_query``: published, account not
deactivated, has a username), opted in to /explore, and not in Private Mode
(a private page shows strangers only a teaser, so nothing of it is listed).

Lookups are batched: a fixed number of queries however many members there are.
Search runs in Python over the loaded list (like /ventures), so every public
member is searched, ``%`` and ``_`` are plain characters, and no search text
reaches SQL. Contact details are masked before anything is searched or shown.

The details panel (``detail()``) is built for the selected member only, from the
same context, fact box and masking the bio page uses. It only reads: viewing a
member here never changes their view, chat or like counts.
"""
from __future__ import annotations

import re
from datetime import datetime

CATEGORIES = ['Technology', 'Finance', 'Marketing', 'Design',
              'Consulting', 'Healthcare', 'Legal', 'Education', 'Other']
VIEWS = ('cards', 'directory')
DEFAULT_VIEW_KEY = 'explore_default_view'
FEATURED_N = 4
Q_MAX = 100
EXCERPT_MAX = 240


# ── Settings ────────────────────────────────────────────────────────────────

def default_view() -> str:
    from app.models.platform_settings import PlatformSetting
    try:
        v = (PlatformSetting.get(DEFAULT_VIEW_KEY) or '').strip().lower()
    except Exception:
        v = ''
    return v if v in VIEWS else 'cards'


# ── Request parameters ──────────────────────────────────────────────────────

def clean_q(raw) -> str:
    return re.sub(r'\s+', ' ', raw or '').strip()[:Q_MAX].strip()


def clean_category(raw) -> str:
    c = (raw or '').strip().lower()
    return c if c in {x.lower() for x in CATEGORIES} else 'all'


def clean_view(raw, member) -> str:
    v = (raw or '').strip().lower()
    if v in VIEWS:
        return v
    return 'directory' if member else default_view()


# ── Text helpers ────────────────────────────────────────────────────────────

_MD_RULES = [
    (re.compile(r'<(script|style)\b.*?</\1\s*>', re.S | re.I), ' '),  # script/style with contents
    (re.compile(r'```.*?```', re.S), ' '),                 # fenced code
    (re.compile(r'<[^>]*>'), ' '),                          # any HTML tag
    (re.compile(r'!\[([^\]]*)\]\([^)]*\)'), r'\1'),         # images -> alt
    (re.compile(r'\[([^\]]+)\]\([^)]*\)'), r'\1'),          # links -> text
    (re.compile(r'^\s{0,3}#{1,6}\s*', re.M), ''),           # headings
    (re.compile(r'^\s{0,3}>\s?', re.M), ''),                # quotes
    (re.compile(r'^\s*(?:[-*+]|\d+[.)])\s+', re.M), ''),    # list markers
    (re.compile(r'^\s*(?:-{3,}|\*{3,}|_{3,})\s*$', re.M), ' '),  # rules
    (re.compile(r'(\*\*|__)(.+?)\1', re.S), r'\2'),         # bold
    (re.compile(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)', re.S), r'\1'),  # *italic*
    (re.compile(r'(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)', re.S), r'\1'),       # _italic_
    (re.compile(r'`([^`]*)`'), r'\1'),                      # inline code
]


def plain_text(text) -> str:
    """Markdown/HTML to plain text. The result is still escaped by the template."""
    s = str(text or '')
    for rx, rep in _MD_RULES:
        s = rx.sub(rep, s)
    s = s.replace('**', '').replace('__', '')
    return re.sub(r'\s+', ' ', s).strip()


def excerpt(text, limit: int = EXCERPT_MAX) -> str:
    """Cut at the end of a sentence if one ends late enough, else at a word."""
    s = plain_text(text)
    if len(s) <= limit:
        return s
    head = s[:limit + 1]
    ends = [m.end() for m in re.finditer(r'[.!?](?=\s)', head)]
    if ends and ends[-1] >= limit // 2:
        return head[:ends[-1]].strip()
    cut = head.rfind(' ')
    return (head[:cut] if cut > limit // 2 else s[:limit]).rstrip(' ,;:-') + '…'


def first_name(name) -> str:
    parts = (name or '').split()
    return parts[0] if parts else ''


def initials(name) -> str:
    return (name or '?').strip()[:1].upper() or '?'


def _year(v) -> str:
    m = re.search(r'(19|20)\d{2}', str(v or ''))
    return m.group(0) if m else ''


def _is_current(entry) -> bool:
    end = str(entry.get('end_date') or '').strip().lower()
    return not end or end == 'present'


def _zone_to_category(zone):
    from app.blueprints.public.routes import _zone_to_category as z2c
    return z2c(zone)


# ── The shared member list ──────────────────────────────────────────────────

def members(viewer=None) -> list:
    """Every public member as a card dict, in today's /explore order (before featuring).

    Batched: the bio-page join, one simulation query, one chat-count query and
    one video query, whatever the number of members.
    """
    from sqlalchemy import func, or_
    from app.extensions import db
    from app.models.bio_page import BioChatSession, BioPage
    from app.models.profile import UserProfile
    from app.models.simulation import Simulation
    from app.services import contact_masking
    from app.services.bio_service import listed_bio_pages_query

    rows = listed_bio_pages_query().filter(
        BioPage.show_on_explore == True,  # noqa: E712
        or_(UserProfile.privacy_mode.is_(None), UserProfile.privacy_mode != 'private'),
    ).order_by(BioPage.view_count.desc()).all()
    if not rows:
        return []
    uids = [bp.user_id for bp, _ in rows]

    latest_zone, zones = {}, {}
    for uid, zone in (db.session.query(Simulation.user_id, Simulation.expertise_zone)
                      .filter(Simulation.user_id.in_(uids), Simulation.status == 'complete')
                      .order_by(Simulation.created_at.asc()).all()):
        latest_zone[uid] = zone or 'Other'          # ascending: the last one wins
        if zone:
            zones.setdefault(uid, [])
            if zone not in zones[uid]:
                zones[uid].append(zone)

    chats = dict(db.session.query(BioChatSession.bio_page_id, func.count(BioChatSession.id))
                 .filter(BioChatSession.bio_page_id.in_([bp.id for bp, _ in rows]),
                         BioChatSession.status != BioChatSession.STATUS_DELETED)
                 .group_by(BioChatSession.bio_page_id).all())
    video = set()
    try:
        from app.models.simulation_video import SimulationVideo
        # A savepoint, so a failed lookup doesn't expire the rows already loaded.
        with db.session.begin_nested():
            video = {u for (u,) in db.session.query(SimulationVideo.user_id).filter(
                SimulationVideo.user_id.in_(uids), SimulationVideo.embedded_on_bio == True,  # noqa: E712
                SimulationVideo.status == 'complete').distinct().all()}
    except Exception:
        video = set()

    # Masking settings are read once per page, not once per member. Search text is
    # always masked (whatever the setting), so contact details are never searchable.
    mask_on = contact_masking.is_enabled()
    mask_style = contact_masking.setting('bio_mask_style') if mask_on else None

    def shown(text):
        return contact_masking.mask_text(text, mask_style, force=True) if mask_on else text

    def searchable(text):
        return contact_masking.mask_text(text, 'hidden', force=True)

    first, second = set(), set()
    if viewer is not None and getattr(viewer, 'is_authenticated', False):
        from app.models.social import UserConnection
        first = set(UserConnection.first_degree_ids(viewer.id))
        second = UserConnection.second_degree_ids(viewer.id)

    out = []
    for bp, profile in rows:
        zone = latest_zone.get(bp.user_id, 'Other')
        category = _zone_to_category(zone)
        chat_count = chats.get(bp.id, 0)
        like_count = getattr(bp, 'like_count', 0) or 0
        has_video = bp.user_id in video
        # FR-VOICE-11 ranking, unchanged: views×1 + likes×3 + chats×5 + leads×10 + video×8
        engagement = ((bp.view_count or 0) + like_count * 3 + chat_count * 5
                      + (bp.contact_form_count or 0) * 10 + (8 if has_video else 0))
        degree, via_name = None, ''
        if first or second:
            if bp.user_id != viewer.id:
                if bp.user_id in first:
                    degree = 1
                elif bp.user_id in second:
                    from app.models.social import UserConnection
                    degree, via_name = 2, UserConnection.via_name(viewer.id, bp.user_id)
        name = profile.display_name or ''
        tagline = shown(profile.tagline or '')
        career = [e for e in (profile.career_history or []) if isinstance(e, dict)]
        role = next((str(e.get('role') or '') for e in career if _is_current(e) and e.get('role')), '')
        search = searchable(' '.join([
            name, profile.tagline or '', category, zone or '', role, profile.location or '',
            plain_text(profile.bio or ''),
            ' '.join(zones.get(bp.user_id, [])),
            ' '.join('%s %s' % (e.get('company_name') or '', e.get('role') or '') for e in career),
        ])).lower()
        out.append({
            'slug': profile.username, 'user_id': bp.user_id,
            'display_name': name, 'tagline': tagline[:120],
            'avatar_path': profile.avatar_path or '', 'initial': initials(name),
            'zone': zone, 'category': category,
            'chat_count': chat_count, 'like_count': like_count, 'has_video': has_video,
            'view_count': bp.view_count or 0, 'engagement': engagement,
            'degree': degree, 'via_name': via_name, '_search': search,
            # Pages published before published_at was recorded fall back to when the page was made.
            'published': bp.published_at or bp.created_at,
        })
    return out


def matches(card: dict, words: list) -> bool:
    return all(w in card['_search'] for w in words)


def listing(viewer=None, category='all', q='', member=None) -> dict:
    """Everything both views need: featured + rest (as today), search results, counts, selection."""
    everyone = members(viewer)
    in_cat = [c for c in everyone if category == 'all' or c['category'].lower() == category]
    # Featuring is today's rule: within the category, 1st-degree connections first, then engagement.
    in_cat.sort(key=lambda c: (c['degree'] == 1, c['engagement']), reverse=True)
    featured, rest = in_cat[:FEATURED_N], in_cat[FEATURED_N:]
    # Everyone after the featured row: newest published first.
    rest.sort(key=lambda c: c['published'] or datetime.min, reverse=True)

    words = [w for w in q.lower().split() if w][:12] if q else []
    f_hits = [c for c in featured if matches(c, words)]
    r_hits = [c for c in rest if matches(c, words)]

    hits_all = [c for c in everyone if matches(c, words)]
    counts = {cat: 0 for cat in CATEGORIES}
    for c in hits_all:
        counts[c['category']] = counts.get(c['category'], 0) + 1

    pool = f_hits + r_hits
    selected = None
    if member:
        selected = next((c for c in pool if (c['slug'] or '').lower() == member), None)
    if selected is None and pool:
        selected = pool[0]
    return {
        'everyone_n': len(everyone), 'featured': featured, 'rest': rest,
        'f_hits': f_hits, 'r_hits': r_hits, 'counts': counts, 'all_count': len(hits_all),
        'selected': selected, 'filtering': bool(words) or category != 'all',
    }


# ── Details panel (selected member only) ────────────────────────────────────

def detail(card: dict) -> dict | None:
    """Public panel data for one listed member, from what /u/<slug> shows a stranger."""
    if not card:
        return None
    from app.blueprints.bio.routes import _assemble_context
    from app.models.bio_page import BioPage
    from app.models.profile import UserProfile
    from app.services import bio_facts, contact_masking

    profile = UserProfile.query.filter_by(user_id=card['user_id']).first()
    bp = BioPage.query.filter_by(user_id=card['user_id']).first()
    if profile is None or bp is None or profile.is_private:
        return None
    ctx = contact_masking.mask_deep(_assemble_context(card['user_id'], bp) or {})
    try:
        facts = bio_facts.fact_box(profile, ctx, bp)
    except Exception:
        facts = {'rows': []}
    rows = {r['label']: r['value'] for r in (facts or {}).get('rows', []) if r.get('value')}

    fact_rows = [(k, rows[k]) for k in ('Role', 'Location', 'Experience', 'Availability') if rows.get(k)]
    fact_rows.append(('Category', card['category']))
    fact_rows.append(('Chats', card['chat_count']))
    fact_rows.append(('Likes', card['like_count']))

    focus = [z.get('zone') for z in (ctx.get('sim_zones') or []) if z.get('zone')][:6]

    career = []
    visible = ctx.get('bio_sections_visible') or profile.bio_sections_visible or {}
    if visible.get('career_timeline', True):
        entries = [e for e in (ctx.get('career_history') or []) if isinstance(e, dict)
                   and (e.get('company_name') or e.get('role'))]
        entries.sort(key=lambda e: str(e.get('start_date') or ''), reverse=True)
        for e in entries[:3]:
            start, end = _year(e.get('start_date')), _year(e.get('end_date'))
            years = ''
            if start and _is_current(e):
                years = '%s–present' % start
            elif start and end:
                years = start if start == end else '%s–%s' % (start, end)
            else:
                years = start or end
            career.append({'company': e.get('company_name') or '', 'title': e.get('role') or '', 'years': years})

    name = ctx.get('full_name') or card['display_name']
    booking = ctx.get('booking_url') if (profile.show_booking_btn is not False) else None
    return {
        'slug': card['slug'], 'name': name, 'first_name': first_name(name),
        'headline': card['tagline'] or ctx.get('professional_title') or '',
        'avatar_path': card['avatar_path'], 'initial': card['initial'],
        'chat_enabled': bool(bp.chat_enabled), 'booking_url': booking or None,
        'facts': fact_rows, 'about': excerpt(ctx.get('about_text')),
        'focus': focus, 'career': career,
    }
