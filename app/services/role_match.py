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


def stem_words(text: str) -> dict:
    """{stem: first word seen}. A stem is the first six letters of a word,
    so negotiator and negotiation, regulatory and regulation meet."""
    out = {}
    for w in re.findall(r'[a-z][a-z0-9]+', (text or '').lower()):
        if len(w) > 3 and w not in _STOP:
            out.setdefault(w[:6], w)
    return out


def stems(text: str) -> set:
    return set(stem_words(text))


def _member_doc(profile) -> dict:
    visible = profile.bio_sections_visible or {}
    career = ''
    if visible.get('career_timeline', True):
        career = ' '.join('%s %s' % (c.get('role') or '', c.get('company_name') or '')
                          for c in (profile.career_history or []) if isinstance(c, dict))
    zones = ' '.join(z.get('category') or '' for z in (profile.canonical_zones or []) if isinstance(z, dict))
    return {'tagline': stem_words(profile.tagline), 'career': stem_words(career), 'zones': stem_words(zones),
            'bio': stem_words((profile.bio or '')[:4000])}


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


# Fit rating, 1 to 5 (shown on the page):
#   coverage (75%): how many words of the role title the member's public
#     profile covers, and where: tagline or career titles count fully, the
#     expertise area 0.75, the bio 0.5; a synonym (research for discovery)
#     counts 0.75 of that.
#   context (25%): words from the role's description found on the profile;
#     two strong ones (tagline or career) fill it.
#   rating = coverage x 0.75 + context x 0.25, on a 1-5 scale.
FIELD_CREDIT = {'tagline': 1.0, 'career': 1.0, 'zones': 0.75, 'bio': 0.5}
FIELD_LABEL = {'tagline': 'tagline', 'career': 'career', 'zones': 'expertise area', 'bio': 'bio'}
SYNONYM_CREDIT = 0.75
RATING_LABELS = {5: 'Very strong fit', 4: 'Strong fit', 3: 'Good fit', 2: 'Partial fit', 1: 'Weak fit'}


def _find(doc: dict, stem: str, used: set = frozenset()):
    """(credit, field, word, stem) of the best place a stem appears, or None.
    A profile word already counted (``used``) does not count again."""
    if stem in used:
        return None
    best = None
    for field, credit in FIELD_CREDIT.items():
        words = doc.get(field) or {}
        if stem in words and (best is None or credit > best[0]):
            best = (credit, field, words[stem] if isinstance(words, dict) else stem, stem)
    return best


def assess(role_title: str, role_why: str, doc: dict):
    """Score, 1-5 rating and the words that matched, or None if the member
    shares no word with the role title."""
    core = list(stem_words(role_title))
    if not core:
        return None
    weights = dict((k, w) for k, w in _WEIGHTS[1:])
    covered, matched, raw, used = 0.0, [], 0.0, set()
    for c in core:
        hit = _find(doc, c, used)
        credit = hit[0] if hit else 0.0
        for syn in _SYNONYMS.get(c, ()):
            sh = _find(doc, syn, used)
            if sh and sh[0] * SYNONYM_CREDIT > credit:
                hit, credit = sh, sh[0] * SYNONYM_CREDIT
        if hit:
            used.add(hit[3])
            covered += credit
            raw += 3.0 * weights[hit[1]]
            matched.append((hit[2], hit[1]))
    if not matched:
        return None                    # must share a word with the role itself
    title_all = set(core) | {x for c in core for x in _SYNONYMS.get(c, ())}
    ctx = 0.0
    for w in stem_words(role_why):
        if w in title_all:
            continue
        hit = _find(doc, w, used)
        if hit:
            used.add(hit[3])
            ctx += weights[hit[1]]
            raw += weights[hit[1]]
            if len(matched) < 6:
                matched.append((hit[2], hit[1]))
    fit = 0.75 * (covered / len(core)) + 0.25 * min(1.0, ctx / 4.0)
    rating = max(1, min(5, int(fit * 5 + 0.5)))
    return {'score': raw, 'fit': round(fit, 3), 'rating': rating, 'label': RATING_LABELS[rating],
            'matched': ['%s (%s)' % (w, FIELD_LABEL[f]) for w, f in matched]}


def score(role_title: str, role_why: str, doc: dict) -> float:
    a = assess(role_title, role_why, doc)
    return a['score'] if a else 0.0


def match(role_title: str, role_why: str = '', limit: int = MAX_PER_ROLE, pool: list = None) -> list:
    """Up to ``limit`` members for a role, best fit first; [] when none fits."""
    pool = member_pool() if pool is None else pool
    rows = []
    for m in pool:
        a = assess(role_title, role_why, m['doc'])
        if a and a['score'] >= MIN_SCORE:
            rows.append((a, m))
    rows.sort(key=lambda x: (-x[0]['rating'], -x[0]['score'], -x[1]['views'], x[1]['name'].lower()))
    return [dict({k: m[k] for k in ('username', 'name', 'tagline', 'avatar_path')},
                 rating=a['rating'], rating_label=a['label'], matched=a['matched']) for a, m in rows[:limit]]
