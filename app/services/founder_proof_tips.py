"""Field suggestions on the proof-of-concept form, tailored to the venture
(/founder/v/<id>/proof).

The page renders generic suggestions at once; the page then asks for these.
They are written by Haiku from what SimiSI already knows about the venture
(name, one-liner, stage, the startup page story, its evaluation findings on
the problem, customer, solution, go-to-market and business model, and short
excerpts of its current documents) and cached on the venture
(founder_venture.proof_tips, sql/088) under a key of those inputs, so they are
written again only when the venture's evidence changes.

Figures only come from the venture's own documents; anything else is a
[bracketed placeholder], so a suggestion never states an invented number as a
fact. Any failure returns None and the generic suggestions stay.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

AI_CLIENT = None          # tests inject a fake
MAX_TOKENS = 2500
DOC_CHARS = 2500          # per document
DOCS_TOTAL = 7000
TEXT_MAX, EXAMPLE_MAX, EXAMPLES_MAX = 320, 180, 3
FIND_DIMS = ('problem', 'customer', 'solution', 'gtm', 'business_model', 'market', 'competition')

# key -> what the founder writes there (the model's brief for each field)
FIELDS = {
    'customer': 'Customer: one named organization (and the person who will say yes) for this pilot',
    'pain': 'The pain being tested: the problem in the customer\'s words, how often, who feels it',
    'baseline': 'Their baseline today: what the pain costs the customer now, with a unit and a source',
    'build': 'The smallest build that can test it: the least the founders can build or do by hand',
    'criteria': 'Success criteria (overview): 1 to 3 measurable results the customer cares about',
    'metric': 'What is measured: one countable thing, named as the customer would say it',
    'kind': 'Type: which kind of benefit a criterion is (Time, Cost, Revenue, Risk, Other)',
    'cbaseline': 'Baseline value: the number today with its unit (not the metric name)',
    'target': 'Target: the number that counts as success, same unit as the baseline',
    'how': 'How it will be measured: the record both sides trust, and who keeps it',
    'duration': 'Duration: how long the test runs and when the clock starts',
    'provides_f': 'What you provide: what the founders do or deliver during the test',
    'provides_c': 'What the customer provides: access, data and time the founders need',
    'success': 'What happens on success: the commitment agreed up front (paid plan, paid pilot, intro)',
}

SYSTEM = (
    'You help first-time founders fill in a proof-of-concept plan on SimiSI: a small test with one named customer, '
    'with success criteria agreed before it starts. For each field, write one or two short sentences on what to put '
    'there for THIS venture, and two or three examples written for this venture\'s customer, problem, solution and '
    'business model.\n'
    'Rules:\n'
    '- Fit the examples to the venture in the briefing: its customers, its problem, its product, its way of making '
    'money. Never fall back to examples from another industry.\n'
    '- Use a figure only if it appears in the briefing. Otherwise write a bracketed placeholder such as '
    '[hours per week], [price per month] or [number of bookings]. Never invent statistics, results, customers or '
    'names; a customer example may be a kind of organization with a placeholder, like "[Clinic name], the practice '
    'manager", unless the briefing names a real prospect.\n'
    '- Describe the customer\'s situation only as the briefing supports it; do not add vivid details, anecdotes '
    'or behaviours it does not mention.\n'
    '- Plain words, second person, no hype, no promises of results. Never mention investors, returns, valuations or '
    'fundraising.\n'
    '- Examples are short: what the founder would actually type in the field.\n'
    'Answer by calling deliver_tips.'
)


def _client():
    if AI_CLIENT is not None:
        return AI_CLIENT
    from app.services import claude
    return claude._client()


def _model() -> str:
    from utils.model_router import MODELS, ModelTier
    return MODELS[ModelTier.HAIKU]


def _tool() -> dict:
    tip = {'type': 'object', 'properties': {
        'text': {'type': 'string', 'description': 'What to write in this field, for this venture (1-2 sentences).'},
        'examples': {'type': 'array', 'minItems': 2, 'maxItems': EXAMPLES_MAX, 'items': {'type': 'string'},
                     'description': 'Examples written for this venture.'}},
        'required': ['text', 'examples']}
    return {'name': 'deliver_tips', 'description': 'Field suggestions for this venture\'s proof-of-concept plan.',
            'input_schema': {'type': 'object', 'properties': {k: dict(tip, description=v) for k, v in FIELDS.items()},
                             'required': list(FIELDS)}}


def _context(venture) -> tuple:
    """(briefing text, cache key). Founder uploads, the startup page and
    findings only: no email-imported data."""
    from app.models.founder import StartupPage
    from app.services import founder_evaluation_service as fes
    parts = ['<venture name="%s" stage="%s">%s</venture>' % (venture.name, venture.stage, venture.one_liner or '')]
    keybits = [venture.name, venture.one_liner or '', venture.stage]
    page = StartupPage.query.filter_by(venture_id=venture.id).first()
    if page is not None:
        story = {f: (getattr(page, f, None) or '')[:600] for f in ('problem', 'customer', 'solution', 'market',
                                                                    'business_model', 'competition')}
        story = {k: v for k, v in story.items() if v.strip()}
        if story:
            parts.append('<startup_page>%s</startup_page>' % json.dumps(story, ensure_ascii=False))
            keybits.append(json.dumps(story, sort_keys=True))
    try:
        rows = [f for f in fes.findings(venture) if f.dimension in FIND_DIMS][:14]
    except Exception:
        rows = []
    if rows:
        parts.append('<findings>\n%s\n</findings>' % '\n'.join(
            '- %s (%s): %s | "%s"' % (f.dimension, f.ftype, f.title, (f.citation_text or '')[:200]) for f in rows))
        keybits += sorted(f.id for f in rows)
    used = 0
    try:
        from app.services.founder_intake_service import artifact_text
        for a in fes.current_artifacts(venture):
            if used >= DOCS_TOTAL:
                break
            text = (artifact_text(a) or '')[:min(DOC_CHARS, DOCS_TOTAL - used)]
            if text.strip():
                used += len(text)
                parts.append('<document kind="%s">\n%s\n</document>' % (a.kind, text))
                keybits.append('%s@%s' % (a.kind, a.version))
    except Exception as exc:
        logger.info('proof tips: documents unavailable for %s: %s', venture.id, exc)
    key = hashlib.sha1('\x1f'.join(str(b) for b in keybits).encode('utf-8')).hexdigest()[:16]
    return '\n\n'.join(parts), key


def _clean(payload, venture) -> dict | None:
    if not isinstance(payload, dict):
        return None
    out = {}
    for k in FIELDS:
        v = payload.get(k)
        if not isinstance(v, dict):
            continue
        text = ' '.join(str(v.get('text') or '').split())[:TEXT_MAX]
        ex = [' '.join(str(e or '').split())[:EXAMPLE_MAX] for e in (v.get('examples') or [])][:EXAMPLES_MAX]
        ex = [e for e in ex if e]
        if text and ex:
            out[k] = {'text': text, 'examples': ex}
    if len(out) < len(FIELDS) // 2:
        return None
    try:
        from app.services import founder_compliance
        blob = '\n'.join(v['text'] + '\n' + '\n'.join(v['examples']) for v in out.values())
        if founder_compliance.check(blob, 1, founder_compliance.exemption_for(venture)):
            logger.info('proof tips for %s withheld by the founder rules', venture.id)
            return None
    except Exception as exc:
        logger.debug('proof tips compliance check skipped: %s', exc)
    return out


def get(venture, generate: bool = True) -> dict | None:
    """{field: {text, examples}} tailored to the venture, or None (the page
    keeps its generic suggestions). Cached until the venture's evidence changes."""
    from app.extensions import db
    brief, key = _context(venture)
    cached = venture.proof_tips or {}
    if cached.get('key') == key and cached.get('tips'):
        return cached['tips']
    if not generate or (not venture.one_liner and '<document' not in brief and '<findings>' not in brief):
        return None
    db.session.commit()            # release the connection before the slow call (as founder agents do)
    try:
        tool = _tool()
        resp = _client().messages.create(
            model=_model(), max_tokens=MAX_TOKENS, system=SYSTEM, tools=[tool],
            tool_choice={'type': 'tool', 'name': tool['name']},
            messages=[{'role': 'user', 'content': brief}])
        payload = next((getattr(b, 'input', None) for b in getattr(resp, 'content', None) or []
                        if getattr(b, 'type', None) == 'tool_use'), None)
    except Exception as exc:
        logger.warning('proof tips for %s failed: %s', venture.id, exc)
        return None
    tips = _clean(payload, venture)
    if not tips:
        return None
    venture.proof_tips = {'key': key, 'tips': tips, 'at': datetime.utcnow().isoformat(timespec='seconds')}
    db.session.commit()
    return tips
