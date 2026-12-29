"""Layer summary: the headline and "Why this layer fits you" bullets of the
simulation page (SIMULATION_PAGE_V2_PLAN.md D7, sql/098).

Written once, when a layer is generated or refined (the model returns
analysis_headline / analysis_bullets in the JSON it already produces) or by
backfill_analysis_bullets.py. Never on a page view: the page reads the stored
value, or falls back to the first sentences of ai_narrative.

Every line is cleaned the same way: trimmed, capped in length, and dropped when
it uses a banned earnings phrase (config/compliance_phrases.json).
"""
from __future__ import annotations

import re

HEADLINE_MAX = 140
BULLET_MAX = 240
SOURCE_MODEL = 'model'
SOURCE_NARRATIVE = 'narrative'

_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"“(])')


# A chunk ending in a title, an abbreviation or a single initial ("Dr.", "e.g.",
# "Jean M.") is not a sentence end; it is joined to the next chunk.
_NO_BREAK = re.compile(
    r'(?:\b(?:Dr|Mr|Mrs|Ms|Mx|Prof|Sr|Jr|St|Inc|Ltd|Co|Corp|vs|etc|approx|No)'
    r'|\b(?:e\.g|i\.e|U\.S|a\.m|p\.m)'
    r'|(?:^|\s)[A-Z])\.$')


def sentences(text: str) -> list:
    t = ' '.join((text or '').split())
    if not t:
        return []
    out = []
    for p in _SENTENCE.split(t):
        p = p.strip()
        if not p:
            continue
        if out and _NO_BREAK.search(out[-1]):
            out[-1] = out[-1] + ' ' + p
        else:
            out.append(p)
    return out


def _clip(text: str, limit: int) -> str:
    t = ' '.join(str(text or '').split())
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(' ', 1)[0].rstrip(',;:')
    return cut + '…'


def _clean_line(text, limit: int) -> str:
    from app.services.compliance_filter import banned_phrases
    t = _clip(text, limit).strip(' -•*·')
    if not t or banned_phrases(t):
        return ''
    return t


def from_model(layer_data: dict, count: int) -> dict | None:
    """The summary from a generation / refine result, or None if it has none."""
    if not isinstance(layer_data, dict):
        return None
    raw = layer_data.get('analysis_bullets')
    if not isinstance(raw, list):
        return None
    bullets = [b for b in (_clean_line(x, BULLET_MAX) for x in raw if isinstance(x, str)) if b][:count]
    if not bullets:
        return None
    headline = _clean_line(layer_data.get('analysis_headline') or '', HEADLINE_MAX)
    return {'headline': headline, 'bullets': bullets, 'source': SOURCE_MODEL}


def from_narrative(narrative: str, count: int) -> dict | None:
    """The no-model summary: the first sentences of the layer analysis."""
    bullets = [b for b in (_clean_line(s, BULLET_MAX) for s in sentences(narrative)) if b][:count]
    if not bullets:
        return None
    return {'headline': '', 'bullets': bullets, 'source': SOURCE_NARRATIVE}


def for_layer(layer_data: dict) -> dict | None:
    """What a save path stores: the model's summary when it gave one, else None
    (the page falls back to the narrative; the backfill can fill it later)."""
    from app.services import sim_page_config
    return from_model(layer_data, int(sim_page_config.get('sp_bullets_count')))


def prompt_fields(count: int) -> str:
    """The two JSON keys added to the layer generation prompt."""
    return ('  "analysis_headline": "one plain sentence, at most 12 words, naming why this layer suits this person; '
            'no income figures and no promises",\n'
            '  "analysis_bullets": [%d short sentences, each a reason this layer fits this person, drawn only from '
            'the overview and their background; no income figures, no promises, no guarantees],\n' % count)
