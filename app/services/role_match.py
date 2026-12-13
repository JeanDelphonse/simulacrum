"""Members whose public profiles fit a recommended team role.

Used on SDVA startup pages under "Recommended team roles". The pool is the
same as /explore: published bio pages listed on explore, active accounts,
public (not private-mode) profiles. Matching reads only what those members
already show publicly: tagline, bio text, career role titles (when the career
section is visible) and their expertise area. No model call; a member must
share a meaningful word with the role title to be shown, so a role with no
real match shows nobody rather than a weak guess.
"""
from __future__ import annotations

import re
import time

POOL_TTL_SECONDS = 600
MAX_PER_ROLE = 4
MIN_SCORE = 6.5                 # one overlapping word is not enough

# Words too generic to say anything about fit.
_STOP = frozenset((
    'the and for with that this from into your their about which while where when what will than then them they '
    'have has had are was were been being more most less over under also only just very such each other some '
    'many much like using based small large agents agent cannot without across within must should could would '
    'role roles team teams lead leads leader leaders leading officer expert experts manager managers head '
    'specialist specialists director senior chief owner people person work works working help helps company '
    'companies business years year new').split())
# Role words and the stems that show the same skill on a profile.
_SYNONYMS = {
    'discov': ('resear', 'interv', 'insigh'),
    'negoti': ('deals', 'sales', 'partne', 'procur'),
    'fundra': ('invest', 'capita', 'ventur', 'raised'),
    'invest': ('fundra', 'capita', 'ventur'),
    'compli': ('regula', 'legal', 'audit', 'risk'),
    'regula': ('compli', 'legal', 'policy'),
    'engine': ('develo', 'softwa', 'firmwa'),
    'market': ('growth', 'brand'),
    'financ': ('accoun', 'treasu'),
    'operat': ('logist', 'supply'),
}
_WEIGHTS = (('title', 3.0), ('tagline', 2.0), ('career', 2.0), ('zones', 1.5), ('bio', 1.0))

_pool_cache = {'at': 0.0, 'rows': None}


def stems(text: str) -> set:
    """Lower-case word stems: the first six letters, so negotiator and
    negotiation, regulatory and regulation meet."""
    out = set()
    for w in re.findall(r'[a-z][a-z0-9]+', (text or '').lower()):
        if len(w) > 3 and w not in _STOP:
            out.add(w[:6])
    return out


def _member_doc(profile) -> dict:
    visible = profile.bio_sections_visible or {}
    career = ''
    if visible.get('career_timeline', True):
        career = ' '.join('%s %s' % (c.get('role') or '', c.get('company_name') or '')
                          for c in (profile.career_history or []) if isinstance(c, dict))
    zones = ' '.join(z.get('category') or '' for z in (profile.canonical_zones or []) if isinstance(z, dict))
    return {'tagline': stems(profile.tagline), 'career': stems(career), 'zones': stems(zones),
            'bio': stems((profile.bio or '')[:4000])}


def member_pool(force: bool = False) -> list:
    """Public, opted-in members with their stems (cached for a few minutes)."""
    now = time.time()
    if not force and _pool_cache['rows'] is not None and now - _pool_cache['at'] < POOL_TTL_SECONDS:
        return _pool_cache['rows']
    from app.models.bio_page import BioPage
    from app.services.bio_service import listed_bio_pages_query
    rows = []
    for bp, profile in listed_bio_pages_query().filter(BioPage.show_on_explore == True).all():  # noqa: E712
        if profile.is_private:
            continue
        tagline = (profile.tagline or '')[:140]
        try:
            from app.services import contact_masking
            tagline = contact_masking.mask_deep(tagline, force=True)
        except Exception:
            pass
        rows.append({'user_id': profile.user_id, 'username': profile.username,
                     'name': profile.display_name or profile.username, 'tagline': tagline,
                     'avatar_path': profile.avatar_path or '', 'views': bp.view_count or 0,
                     'doc': _member_doc(profile)})
    _pool_cache.update(at=now, rows=rows)
    return rows


def score(role_title: str, role_why: str, doc: dict) -> float:
    title = stems(role_title)
    title |= {x for t in list(title) for x in _SYNONYMS.get(t, ())}
    why = stems(role_why) - title
    if not title:
        return 0.0
    member_weight = {}
    for key, w in _WEIGHTS[1:]:
        for s in doc.get(key, ()):
            member_weight[s] = max(member_weight.get(s, 0.0), w)
    hit_title = [member_weight[s] for s in title if s in member_weight]
    if not hit_title:
        return 0.0                     # must share a word with the role itself
    return 3.0 * sum(hit_title) + sum(member_weight[s] for s in why if s in member_weight)


def match(role_title: str, role_why: str = '', limit: int = MAX_PER_ROLE, pool: list = None) -> list:
    """Up to ``limit`` members for a role, best first; [] when none fits."""
    pool = member_pool() if pool is None else pool
    scored = [(score(role_title, role_why, m['doc']), m) for m in pool]
    scored = [x for x in scored if x[0] >= MIN_SCORE]
    scored.sort(key=lambda x: (-x[0], -x[1]['views'], x[1]['name'].lower()))
    return [{k: m[k] for k in ('username', 'name', 'tagline', 'avatar_path')} for _s, m in scored[:limit]]
