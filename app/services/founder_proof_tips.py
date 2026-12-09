"""Field suggestions tailored to the venture, for two founder forms:
  proof   the proof-of-concept form (/founder/v/<id>/proof)
  page    the startup page editor (/founder/v/<id>/page), including the
          redesigned investor sections (sql/089)

The page renders generic suggestions at once; the page then asks for these.
They are written by Haiku from what SimiSI already knows about the venture
(name, one-liner, stage, the startup page story, its evaluation findings on
the problem, customer, solution, go-to-market and business model, and short
excerpts of its current documents) and cached on the venture
(founder_venture.proof_tips, sql/088) under a key of those inputs, so they are
written again only when the venture's evidence changes. The proof form's
suggestions sit at the top level of that JSON ({key, tips, at}, as first
shipped); other forms sit under their name ({'page': {key, tips, at}}).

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


# The startup page editor. key -> (brief for the model, generic text, generic examples)
PAGE_FIELDS = {
    'name': ('Company name', 'The name investors will remember. Your company, not a tagline.',
             ['LoopLedger', 'Bay Area Experiences']),
    'website_url': ('The startup\'s own website', 'Your company\'s own website, if you have one. Leave it empty rather '
                    'than linking a placeholder or a social profile.', ['https://[yourstartup].com']),
    'stage': ('Stage: idea, pre-seed, seed or series A', 'Idea: no product yet. Pre-seed: building, first users or '
              'pilots. Seed: early revenue and a repeatable way to win customers. Series A: growth you can show.',
              ['Pre-seed: a working pilot with two customers', 'Seed: paying customers every month']),
    'one_liner': ('One-line pitch: what you do, for whom, and the result', 'What you do, for whom, and the result '
                  'they get, in one line. Skip buzzwords.',
                  ['Tip reconciliation for independent restaurants, in minutes instead of hours',
                   'Income paths for laid-off professionals, from their own resume']),
    'slug': ('Page address', 'Short and easy to type: your company name, lowercase, words joined by hyphens.',
             ['loopledger', 'bay-area-experiences']),
    'problem': ('The problem: what goes wrong for the customer, how often, what it costs', 'What goes wrong for the '
                'customer today, how often, and what it costs them. Their words, not your product.',
                ['Owners spend [hours] every week reconciling tips by hand',
                 'Laid-off employees get generic coaching that does not map their skills to income']),
    'customer': ('Who has it: the specific customer and the person who buys', 'The specific customer who feels it '
                 'and the person who pays. A segment you could list by name.',
                 ['Independent restaurants with 10 to 40 staff; the owner buys',
                  'HR teams running layoffs at companies of [size]']),
    'solution': ('Solution: what the product does and the result for the customer', 'What your product does and '
                 'the result for the customer. One or two sentences.',
                 ['Reads the POS and payroll exports and produces each tip-out in minutes',
                  'Turns a resume into five income paths and the first outreach drafts']),
    'demo_url': ('Demo video link', 'A short screen recording (1 to 3 minutes) on YouTube, Vimeo or Loom. Show the '
                 'product doing the job, not slides.', ['A Loom walkthrough of one customer task, start to finish']),
    'competition': ('Competition: who else solves this, including doing nothing, and why customers switch',
                    'Who else solves this today, including spreadsheets or doing nothing, and why customers switch '
                    'to you.', ['Most owners use spreadsheets; [competitor] needs its own hardware; we work with '
                                 'what they already have']),
    'market': ('Market: who could buy, counted', 'Who could buy, as a count you can defend: number of customers '
               'times price a year.', ['[number] independent restaurants in the US at [price] a year']),
    'market_method': ('How the market was sized: source and math', 'How you got the number: the source of the count '
                      'and the price you used. Bottom-up is trusted most.',
                      ['Census count of full-service restaurants x our annual price']),
    'why_now': ('Why now: what changed in the world that makes this work today', 'What changed recently (technology, '
                'rules, behaviour, costs) that makes this possible or urgent now.',
                ['Card tips replaced cash, so tip data now lives in software',
                 'Layoffs rose and HR teams need outplacement that costs less']),
    'business_model': ('Business model: who pays, for what, how often', 'Who pays, for what, and how often. Name '
                       'the unit you charge for.', ['A monthly subscription per location',
                                                    'A fee per laid-off employee, paid by the employer']),
    'traction': ('Traction metrics: the few numbers that show momentum', 'Two to four numbers that show momentum: '
                 'customers, revenue, pilots, retention. Add the date each was true.',
                 ['Paying customers: [number], as of [date]', 'Monthly revenue: [amount], as of [date]']),
    'ask_round': ('The round being raised', 'The round you are raising, as investors name it.',
                  ['Pre-seed', 'Seed']),
    'ask_amount': ('The amount being raised', 'The total you are raising, in US dollars. Only investors see it.',
                   ['[amount] for 18 months of runway']),
    'use_of_funds': ('Use of funds: where the money goes and what it achieves', 'Where the money goes and the '
                     'milestone it buys. Three or four lines with a share each.',
                     ['[%] engineering: finish the integration', '[%] sales: two reps to reach [number] customers']),
    'why_now_line': ('Why now in one sentence (investor layout)', 'Your why-now in one sentence for the top of the '
                     'page.', ['Card tips replaced cash, so tip-outs can finally be automated']),
    'sectors': ('Sectors', 'Up to five short sector names investors filter on.',
                ['Fintech, restaurant tech', 'HR tech, workforce transition']),
    'highlights': ('Highlights: short badges with proof', 'Three to five short, specific facts. Badges from your '
                   'evidence get a check mark; yours show as founder-stated.',
                   ['3 paying pilot customers', 'Live in [number] restaurants']),
    'kpis': ('Key number tiles', 'Pick the numbers you have real data for. A tile with no data is hidden.',
             ['Monthly revenue and paying customers, once you enter actual months']),
    'bm_line': ('How the company makes money, in one sentence', 'Who pays you, for what, how often, in one sentence.',
                ['Restaurants pay a monthly fee per location']),
    'price': ('Price per customer', 'What one customer pays, and per what. Tick Projection if no one pays it yet.',
              ['[price] a month per location', '[price] per seat, one-time']),
    'gross_margin': ('Gross margin', 'Revenue minus the direct cost to deliver, as a percent of revenue.',
                     ['70 (software with little delivery cost)', 'Tick Projection if it is a plan']),
    'cac_payback': ('CAC payback in months', 'Months of a customer\'s gross profit to earn back what it cost to win '
                    'them.', ['[months], from your last [number] customers']),
    'ltv_cac': ('LTV to CAC ratio', 'Lifetime gross profit of a customer divided by the cost to win one. Investors '
                'look for 3 or more.', ['[ratio], tick Projection until you have churn data']),
    'how': ('How it works: three steps', 'Three steps from the customer\'s side: a one-word title and one short line '
            'each.', ['Connect: link your POS', 'Reconcile: tip-outs calculated nightly', 'Pay: payroll file ready']),
    'months': ('Monthly revenue and customers, actual and projected', 'Actual months as reported in your books; '
               'projected months as your plan. Revenue in US dollars.',
               ['Actual: [month], [revenue], [customers]', 'Projected: start from your latest actual month']),
    'market_layers': ('TAM, SAM and SOM: count times price for each', 'For each layer: number of businesses and the '
                      'price a year. TAM: everyone; SAM: those you can serve; SOM: those you can win in a few years.',
                      ['TAM: [number] restaurants x [price]', 'SOM: [number] in your first two regions x [price]']),
    'topdown': ('Top-down cross-check and its source', 'An outside estimate of the market, with its source, to check '
                'your bottom-up number.', ['[Industry report], [year]: [market size]']),
    'comparison': ('Competition table: criteria and alternatives', 'Three to five things customers care about, and '
                   'two to four alternatives, including manual work today.',
                   ['Criteria: cost, setup time, accuracy', 'Alternatives: spreadsheets, [competitor]']),
    'advantage': ('The advantage that is hard to copy', 'What you have that a competitor cannot copy quickly: data, '
                  'contracts, a network, a hard integration.', ['Exclusive data from [number] customer integrations']),
    'assumptions': ('Projection assumptions: price, sales capacity, channels, churn', 'The few beliefs your plan '
                    'rests on, each one line: price, how many customers you can win per month, channels, churn.',
                    ['Price: [price] a month per customer', 'Sales: [number] new customers a month from month [n]']),
    'milestone': ('A milestone on the plan', 'One event on the plan that changes the slope, with its month.',
                  ['Partner channel opens', 'Second sales rep starts']),
}

SYSTEM_PAGE = (
    'You help first-time founders fill in their startup page on SimiSI, which investors read. For each field, write '
    'one or two short sentences on what to put there for THIS venture, and one to three examples written for this '
    'venture\'s customer, problem, solution and business model.\n'
    'Rules:\n'
    '- Fit the examples to the venture in the briefing. Never use examples from another industry.\n'
    '- Use a figure only if it appears in the briefing. Otherwise write a bracketed placeholder such as [number], '
    '[price] or [amount]. Never invent statistics, results, customers, competitors or sources; name a competitor or '
    'a source only if the briefing names it, else use [competitor] or [source].\n'
    '- Describe the customer\'s situation only as the briefing supports it.\n'
    '- Plain words, second person, no hype, no promises. Never mention investor returns, valuations or that the '
    'public may invest. For the ask, use placeholders for amounts. Never claim certainty: no words that assure '
    'results or say there is no risk.\n'
    '- Examples are short: what the founder would actually type in the field.\n'
    'Answer by calling deliver_tips.'
)

FORMS = {'page': (PAGE_FIELDS, SYSTEM_PAGE, 5000)}
FORM_EXAMPLES = {'proof': EXAMPLES_MAX, 'page': 2}     # fewer examples on the long page form (speed)
BACKGROUND_TIMEOUT = 180                                # seconds before a stuck background write may restart
_RUNNING = {}                                           # (venture_id, form) -> start time (this process)


def generic(form: str) -> dict:
    """{key: {text, examples}} the page shows at once, before tailoring."""
    if form == 'page':
        return {k: {'text': v[1], 'examples': v[2]} for k, v in PAGE_FIELDS.items()}
    return {}


def _client():
    if AI_CLIENT is not None:
        return AI_CLIENT
    from app.services import claude
    return claude._client()


def _model() -> str:
    from utils.model_router import MODELS, ModelTier
    return MODELS[ModelTier.HAIKU]


def _tool(fields: dict = None, n_examples: int = None) -> dict:
    fields = fields or FIELDS
    n_examples = n_examples or EXAMPLES_MAX
    tip = {'type': 'object', 'properties': {
        'text': {'type': 'string', 'description': 'What to write in this field, for this venture (1-2 sentences).'},
        'examples': {'type': 'array', 'minItems': min(2, n_examples), 'maxItems': n_examples, 'items': {'type': 'string'},
                     'description': 'Examples written for this venture.'}},
        'required': ['text', 'examples']}
    return {'name': 'deliver_tips', 'description': 'Field suggestions for this venture\'s proof-of-concept plan.',
            'input_schema': {'type': 'object', 'properties': {k: dict(tip, description=v) for k, v in fields.items()},
                             'required': list(fields)}}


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


def _clean(payload, venture, fields: dict = None) -> dict | None:
    fields = fields or FIELDS
    if not isinstance(payload, dict):
        return None
    out = {}
    for k in fields:
        v = payload.get(k)
        if not isinstance(v, dict):
            continue
        text = ' '.join(str(v.get('text') or '').split())[:TEXT_MAX]
        ex = [' '.join(str(e or '').split())[:EXAMPLE_MAX] for e in (v.get('examples') or [])][:EXAMPLES_MAX]
        ex = [e for e in ex if e]
        if text and ex:
            out[k] = {'text': text, 'examples': ex}
    if len(out) < len(fields) // 2:
        return None
    # The founder rules apply per field: a field that breaks one is dropped (its
    # generic suggestion stays on the page), the others are kept.
    try:
        from app.services import founder_compliance
        exemption = founder_compliance.exemption_for(venture)
        for k in list(out):
            blob = out[k]['text'] + chr(10) + chr(10).join(out[k]['examples'])
            if founder_compliance.check(blob, 1, exemption):
                logger.info('%s suggestion for %s withheld by the founder rules', k, venture.id)
                out.pop(k)
    except Exception as exc:
        logger.debug('field tips compliance check skipped: %s', exc)
    if len(out) < len(fields) // 2:
        return None
    return out


def get(venture, generate: bool = True, form: str = 'proof') -> dict | None:
    """{field: {text, examples}} tailored to the venture for a form ('proof'
    or 'page'), or None (the page keeps its generic suggestions). Cached until
    the venture's evidence changes."""
    from app.extensions import db
    if form == 'proof':
        fields, system, max_tokens = FIELDS, SYSTEM, MAX_TOKENS
    elif form in FORMS:
        fields, system, max_tokens = FORMS[form]
        fields = {k: v[0] for k, v in fields.items()}
    else:
        return None
    brief, key = _context(venture)
    store = dict(venture.proof_tips or {})
    slot = store if form == 'proof' else (store.get(form) or {})
    if slot.get('key') == key and slot.get('tips'):
        return slot['tips']
    if not generate or (not venture.one_liner and '<document' not in brief and '<findings>' not in brief):
        return None
    db.session.commit()            # release the connection before the slow call (as founder agents do)
    try:
        tool = _tool(fields, FORM_EXAMPLES.get(form))
        resp = _client().messages.create(
            model=_model(), max_tokens=max_tokens, system=system, tools=[tool],
            tool_choice={'type': 'tool', 'name': tool['name']},
            messages=[{'role': 'user', 'content': brief}])
        payload = next((getattr(b, 'input', None) for b in getattr(resp, 'content', None) or []
                        if getattr(b, 'type', None) == 'tool_use'), None)
    except Exception as exc:
        logger.warning('%s tips for %s failed: %s', form, venture.id, exc)
        return None
    tips = _clean(payload, venture, fields)
    if not tips:
        return None
    entry = {'key': key, 'tips': tips, 'at': datetime.utcnow().isoformat(timespec='seconds')}
    store = dict(venture.proof_tips or {})        # re-read: another form may have saved meanwhile
    if form == 'proof':
        store.update(entry)
    else:
        store[form] = entry
    venture.proof_tips = store
    db.session.commit()
    return tips


def start(venture, form: str = 'page') -> bool:
    """Write the venture's suggestions for a form in a background thread (the
    long page form takes Haiku tens of seconds). Returns True when a write is
    running or was started; the page polls get(generate=False) until it lands.
    One write per (venture, form) at a time in this process."""
    import threading
    import time
    from flask import current_app
    k = (venture.id, form)
    started = _RUNNING.get(k)
    if started and time.time() - started < BACKGROUND_TIMEOUT:
        return True
    brief, _key = _context(venture)
    if not venture.one_liner and '<document' not in brief and '<findings>' not in brief:
        return False
    _RUNNING[k] = time.time()
    app = current_app._get_current_object()
    vid = venture.id

    def _work():
        try:
            with app.app_context():
                from app.extensions import db
                from app.models.founder import FounderVenture
                v = db.session.get(FounderVenture, vid)
                if v is not None:
                    get(v, generate=True, form=form)
        except Exception as exc:
            logger.warning('%s tips background write for %s failed: %s', form, vid, exc)
        finally:
            _RUNNING.pop(k, None)
    threading.Thread(target=_work, daemon=True).start()
    return True
