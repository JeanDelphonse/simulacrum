"""Outside forces (SIM-PRD-FND-001, "Outside forces", Dec 2, 2026).

Four agents cover the forces outside the startup:

  Competitor Watch    (fnd_competitor_scan, L1)    -> competitor
  Environment Watch   (fnd_environment_watch, L1)  -> environment_signal
  Supplier and Vendor (fnd_supplier_vendor, L4)    -> vendor_dependency
  Regulatory Scan     (fnd_regulatory_scan, L4)    -> regulatory_item

This module:
  * research()  runs a web search pass before the agent's main call, so every
    item can cite a public source and its date. The agent may cite only the URLs
    this pass returned (or a venture document); anything else is dropped.
  * ingest()    stores the items from a run, matched across runs by item_key.
    On a later run, a material change (a new direct competitor, a new
    high-materiality signal, a new regulatory item, a dependency newly at risk)
    raises a finding and lowers confidence on the findings that depend on it.
  * suggestions for the Story tab (Competition, Why now) are kept on the page
    as story_suggestions; they reach the page only when the founder uses them.
  * run_due()   re-runs Competitor Watch, Environment Watch and Regulatory Scan
    on the admin cadence (fnd_watch_cadence), from app/scheduler.py and
    cron_founder_watch.py.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# kind -> agent key, model name, rubric dimensions a change touches, label
KINDS = {
    'competitor': {'agent': 'fnd_competitor_scan', 'model': 'Competitor', 'label': 'Competitors',
                   'dimension': 'competition', 'affects': ('competition', 'market', 'gtm')},
    'environment': {'agent': 'fnd_environment_watch', 'model': 'EnvironmentSignal', 'label': 'Outside signals',
                    'dimension': 'environment', 'affects': ('environment', 'market', 'problem')},
    'regulatory': {'agent': 'fnd_regulatory_scan', 'model': 'RegulatoryItem', 'label': 'Regulation',
                   'dimension': 'regulation', 'affects': ('regulation', 'operations')},
    'vendor': {'agent': 'fnd_supplier_vendor', 'model': 'VendorDependency', 'label': 'Suppliers and vendors',
               'dimension': 'suppliers', 'affects': ('suppliers', 'operations', 'business_model')},
}
AGENT_KIND = {v['agent']: k for k, v in KINDS.items()}
WATCHED = ('competitor', 'environment', 'regulatory')          # re-run on the cadence (PRD)
CADENCE_DAYS = {'off': None, 'weekly': 7, 'biweekly': 14, 'monthly': 30}
SUGGESTION_FIELD = {'competitor': 'competition', 'environment': 'why_now'}
MAX_ITEMS = 25
RESEARCH_MAX_SEARCHES = 5
RESEARCH_MAX_TOKENS = 6000
COUNSEL_LABEL = 'Information for counsel, not legal advice.'


def kind_of(agent_or_key) -> str | None:
    key = agent_or_key.get('action_type') if isinstance(agent_or_key, dict) else agent_or_key
    return AGENT_KIND.get(key)


def _model(kind):
    from app.models import founder as fm
    return getattr(fm, KINDS[kind]['model'])


# ---------------------------------------------------------------------------
# Tool schema: the structured items each agent returns alongside its Markdown
# ---------------------------------------------------------------------------

_SOURCE_PROPS = {
    'source_url': {'type': 'string', 'description': 'URL of the public source, copied exactly from the web '
                                                    'research results. Empty if the item comes from a venture document.'},
    'source_date': {'type': 'string', 'description': 'Publication date or page age of that source, as given.'},
    'source_ref': {'type': 'string', 'description': 'The venture document it comes from (e.g. pitch_deck@v2), '
                                                    'when there is no public source.'},
}
_ITEM_PROPS = {
    'competitor': {
        'name': {'type': 'string'},
        'kind': {'type': 'string', 'enum': ['direct', 'substitute', 'do_nothing']},
        'summary': {'type': 'string', 'description': 'What it is and who uses it.'},
        'stronger_at': {'type': 'string', 'description': 'Where it is stronger than the venture, plainly.'},
    },
    'environment': {
        'signal': {'type': 'string', 'description': 'The trend or event, in one line.'},
        'category': {'type': 'string', 'enum': ['economic', 'technology', 'social', 'political', 'trade', 'climate']},
        'direction': {'type': 'string', 'enum': ['tailwind', 'headwind']},
        'assumption': {'type': 'string', 'description': 'The venture assumption it bears on.'},
        'materiality': {'type': 'string', 'enum': ['low', 'medium', 'high']},
    },
    'regulatory': {
        'title': {'type': 'string', 'description': 'The law, license, permit, tax, data rule or grant.'},
        'kind': {'type': 'string', 'enum': ['law', 'license', 'permit', 'tax', 'data', 'grant', 'other']},
        'jurisdiction': {'type': 'string'},
        'requirement': {'type': 'string', 'description': 'What it requires, as the source states it.'},
        'counsel_question': {'type': 'string', 'description': 'The question to bring to counsel.'},
    },
    'vendor': {
        'name': {'type': 'string'},
        'category': {'type': 'string', 'enum': ['cloud', 'api', 'platform', 'manufacturer', 'payments', 'other']},
        'used_for': {'type': 'string'},
        'risk': {'type': 'string', 'enum': ['low', 'single_source', 'repricing', 'both']},
        'backup': {'type': 'string', 'description': 'A backup option, if any.'},
    },
}
_NAME_FIELD = {'competitor': 'name', 'environment': 'signal', 'regulatory': 'title', 'vendor': 'name'}


def tool_props(agent: dict) -> dict:
    """Extra deliver_output properties for an outside-forces agent."""
    kind = kind_of(agent)
    if not kind:
        return {}
    props = {'items': {
        'type': 'array', 'maxItems': MAX_ITEMS,
        'description': 'Every item in your output, each with its source.',
        'items': {'type': 'object', 'properties': dict(_ITEM_PROPS[kind], **_SOURCE_PROPS),
                  'required': [_NAME_FIELD[kind]]}}}
    if kind in SUGGESTION_FIELD:
        props['story_suggestion'] = {
            'type': 'string',
            'description': ('A short %s paragraph for the investor page, using only sourced facts.'
                            % ('Competition' if kind == 'competitor' else 'Why now'))}
    return props


def prompt_lines(agent: dict) -> list:
    kind = kind_of(agent)
    if not kind:
        return []
    lines = ['- List every item in "items" too, each with source_url and source_date copied exactly from the web '
             'research results, or source_ref for a venture document. Leave out anything you cannot source.',
             '- Never invent a URL, a date, a company, a law or a number.']
    if kind == 'regulatory':
        lines.append('- Start the output with "%s" Never say whether the startup complies or what it must file.'
                     % COUNSEL_LABEL)
    return lines


# ---------------------------------------------------------------------------
# Web research pass (before the agent's main call)
# ---------------------------------------------------------------------------

_RESEARCH_ASK = {
    'competitor': 'direct competitors, substitutes customers use today, and recent news about them',
    'environment': ('economic, technology, social, political, trade and climate trends and recent events that '
                    'bear on the assumptions below'),
    'regulatory': ('laws, licenses, permits, taxes, data and privacy rules that may apply to this product in its '
                   'region, and public grants it may qualify for, from official or reputable sources'),
    'vendor': ('the vendors, platforms and providers this kind of product depends on, their pricing pages and '
               'recent price changes, and alternatives'),
}


def _search_tool(model: str) -> dict:
    """web_search_20260209 (dynamic filtering) on models that support it, the
    basic variant on older ones (Haiku 4.5 and earlier)."""
    old = any(m in (model or '') for m in ('haiku-4', '3-5', '3-7', 'sonnet-4-5', 'opus-4-5', 'opus-4-1', '-4-0'))
    return {'type': 'web_search_20250305' if old else 'web_search_20260209', 'name': 'web_search',
            'max_uses': RESEARCH_MAX_SEARCHES}


def research(client, model: str, agent: dict, venture, brief: str) -> tuple:
    """(text for the briefing, [source dicts], [usage]). Never raises: on any failure the
    agent runs from the venture documents alone and says sources were unavailable."""
    kind = kind_of(agent)
    if not kind or not agent.get('web_research'):
        return '', [], []
    ask = ('Research %s for this startup. Use web search. Report what you find as a list; for each point give '
           'the source URL and its date. Report only what the sources say.\n\nStartup: %s\n\n%s'
           % (_RESEARCH_ASK[kind], getattr(venture, 'name', ''), (brief or '')[:6000]))
    messages = [{'role': 'user', 'content': ask}]
    texts, sources, seen, usages = [], [], set(), []
    try:
        for _ in range(4):                        # pause_turn: resume the server-side loop
            resp = client.messages.create(model=model, max_tokens=RESEARCH_MAX_TOKENS,
                                          tools=[_search_tool(model)], messages=messages)
            if getattr(resp, 'usage', None) is not None:
                usages.append(resp.usage)
            for block in getattr(resp, 'content', None) or []:
                btype = getattr(block, 'type', None)
                if btype == 'text' and getattr(block, 'text', None):
                    texts.append(block.text)
                elif btype == 'web_search_tool_result':
                    content = getattr(block, 'content', None)
                    if isinstance(content, list):              # an error comes back as an object, not a list
                        for r in content:
                            url = getattr(r, 'url', None)
                            if url and url not in seen and str(url).lower().startswith(('https://', 'http://')):
                                seen.add(url)
                                sources.append({'url': url[:500], 'title': (getattr(r, 'title', '') or '')[:300],
                                                'date': (getattr(r, 'page_age', '') or '')[:40]})
            if getattr(resp, 'stop_reason', None) == 'pause_turn':
                messages = [messages[0], {'role': 'assistant', 'content': resp.content}]
                continue
            break
    except Exception as exc:
        logger.warning('outside forces research failed for %s: %s', getattr(venture, 'id', '?'), exc)
        return ('Web research was unavailable for this run. Work from the venture documents only and say that '
                'public sources could not be checked.'), [], usages
    if not sources:
        return ('Web research found no public sources this run. Work from the venture documents only and say so.'), [], usages
    listing = '\n'.join('- %s | %s | %s' % (s['url'], s['date'] or 'date not given', s['title']) for s in sources)
    text = ('WEB RESEARCH RESULTS (cite only these URLs, with their dates):\n%s\n\nResearch notes:\n%s'
            % (listing, '\n'.join(texts)[:8000]))
    return text, sources, usages


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------

def _key(text) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', str(text or '').lower()).strip()[:160]


def _clip(v, n):
    v = str(v or '').strip()
    return v[:n] if v else None


def _norm_url(u: str) -> str:
    return (u or '').strip().rstrip('/').lower()


def clean_items(kind: str, items, sources: list) -> list:
    """Items with a usable name and a verifiable source. A URL must be one the
    research pass returned; otherwise the item may cite a venture document."""
    allowed = {_norm_url(s['url']): s for s in sources or []}
    out, seen = [], set()
    for it in (items or [])[:MAX_ITEMS]:
        if not isinstance(it, dict):
            continue
        name = _clip(it.get(_NAME_FIELD[kind]), 300)
        k = _key(name)
        if not name or not k or k in seen:
            continue
        url = _norm_url(it.get('source_url'))
        src = allowed.get(url) if url else None
        ref = _clip(it.get('source_ref'), 60)
        if url and not src:
            continue                              # a URL the research did not return: never stored
        if not src and not ref:
            continue                              # no source at all
        seen.add(k)
        row = {'item_key': k, 'source_url': src['url'] if src else None,
               'source_title': src['title'] if src else None,
               'source_date': _clip(it.get('source_date') or (src or {}).get('date'), 40),
               'source_ref': None if src else ref}
        props = _ITEM_PROPS[kind]
        for f, spec in props.items():
            v = it.get(f)
            if 'enum' in spec:
                v = v if v in spec['enum'] else spec['enum'][0]
            row[f] = _clip(v, 300 if f in ('name', 'title', 'signal') else 4000) if 'enum' not in spec else v
        out.append(row)
    return out


def _material(kind: str, row: dict, old) -> str | None:
    """Why this row is a material change, or None."""
    if kind == 'competitor':
        if old is None and row.get('kind') == 'direct':
            return 'New direct competitor: %s' % row['name']
    elif kind == 'environment':
        if row.get('materiality') == 'high' and (old is None or old.materiality != 'high'):
            return 'New material %s: %s' % (row.get('direction') or 'signal', row['signal'])
    elif kind == 'regulatory':
        if old is None:
            return 'New regulatory item to check with counsel: %s' % row['title']
    elif kind == 'vendor':
        at_risk = row.get('risk') in ('single_source', 'repricing', 'both')
        if at_risk and (old is None or old.risk == 'low'):
            return 'Dependency at risk (%s): %s' % (row['risk'].replace('_', ' '), row['name'])
    return None


def ingest(venture, step, output, payload: dict, sources: list, first_run: bool, user_id=None) -> dict:
    """Store the run's items; on a later run, turn material changes into
    findings. Returns counts. Commits."""
    from app.extensions import db
    kind = kind_of(step.agent_key)
    if not kind:
        return {}
    Model = _model(kind)
    rows = clean_items(kind, payload.get('items'), sources)
    now = datetime.utcnow()
    existing = {r.item_key: r for r in Model.query.filter_by(venture_id=venture.id).all()}
    changes, added, updated = [], 0, 0
    for row in rows:
        old = existing.get(row['item_key'])
        why = None if first_run else _material(kind, row, old)
        if old is None:
            obj = Model(venture_id=venture.id, first_seen_at=now, last_seen_at=now, output_id=output.id,
                        status='active', **row)
            db.session.add(obj)
            added += 1
        else:
            for f, v in row.items():
                setattr(old, f, v)
            old.status, old.last_seen_at, old.output_id = 'active', now, output.id
            obj = old
            updated += 1
        if why:
            changes.append((why, row))
    reported = {r['item_key'] for r in rows}
    gone = 0
    if rows:                                      # an empty run (research down) never clears the list
        for k, r in existing.items():
            if k not in reported and r.status == 'active':
                r.status = 'gone'
                gone += 1
    if kind in SUGGESTION_FIELD and str(payload.get('story_suggestion') or '').strip():
        _suggest(venture, SUGGESTION_FIELD[kind], payload['story_suggestion'], step.agent_key, output.id)
    db.session.commit()
    raised = _raise_findings(venture, kind, changes, step.agent_key) if changes else 0
    logger.info('outside forces %s for %s: +%d ~%d gone %d, %d material', kind, venture.id, added, updated,
                gone, raised)
    return {'added': added, 'updated': updated, 'gone': gone, 'material': raised}


def _suggest(venture, field: str, text: str, agent_key: str, output_id: str) -> None:
    from app.models.founder import StartupPage
    page = StartupPage.query.filter_by(venture_id=venture.id).first()
    if page is None:
        return
    s = dict(page.story_suggestions or {})
    s[field] = {'text': str(text).strip()[:1500], 'agent_key': agent_key, 'output_id': output_id,
                'at': datetime.utcnow().isoformat(timespec='seconds')}
    page.story_suggestions = s


def _raise_findings(venture, kind: str, changes: list, agent_key: str) -> int:
    """A finding per material change (on the latest evaluation run), and lower
    confidence on the open findings that depend on it."""
    from app.extensions import db
    from app.models.founder import EvaluationFinding, EvaluationRun
    from app.services.layer6 import _beta_mean
    from app.services import founder_evaluation_service as fes
    run = (EvaluationRun.query.filter_by(venture_id=venture.id, status='done')
           .order_by(EvaluationRun.started_at.desc()).first())
    if run is None:
        return 0
    dim = KINDS[kind]['dimension']
    affects = KINDS[kind]['affects']
    dependents = (EvaluationFinding.query
                  .filter(EvaluationFinding.venture_id == venture.id, EvaluationFinding.superseded_at.is_(None),
                          EvaluationFinding.dimension.in_(affects),
                          EvaluationFinding.ftype.in_(('strength', 'assumption'))).all())
    made = 0
    from app.services import founder_registry
    found_by = (founder_registry.get(agent_key) or {}).get('label') or 'A watch agent'
    for why, row in changes:
        if row.get('source_url'):
            src = '%s (%s)' % (row.get('source_title') or row['source_url'], row['source_url'])
        else:
            src = fes._ref_label(row.get('source_ref')) or ''
        detail = 'Found by %s on its latest check.%s' % (
            found_by, (' Source: %s%s.' % (src, ', ' + row['source_date'] if row.get('source_date') else ''))
            if src else '')
        c = 0.5
        db.session.add(EvaluationFinding(
            venture_id=venture.id, evaluation_run_id=run.id, artifact_id=None, dimension=dim,
            layer=fes.RUBRIC[dim][2], ftype='assumption',
            severity='high' if kind in ('competitor', 'regulatory') else 'medium',
            title=why[:300], detail=detail, alpha=c * fes.PRIOR_STRENGTH, beta=(1 - c) * fes.PRIOR_STRENGTH,
            confidence=0.5, citation_text=(row.get('summary') or row.get('requirement') or row.get('assumption')
                                           or row.get('used_for') or why)[:2000],
            citation_ref=('web:%s' % (row.get('source_date') or 'undated'))[:60] if row.get('source_url')
            else (row.get('source_ref') or '')[:60],
            recommended_agent=agent_key))
        made += 1
    # Each material change is one piece of evidence against what depended on it.
    for f in dependents:
        f.beta = float(f.beta or 1.0) + float(made)
        f.confidence = round(_beta_mean(f.alpha, f.beta), 3)
    db.session.commit()
    try:
        from app.services import founder_ventures
        founder_ventures.log_event(venture.id, 'outside_change', '%d material change%s from %s; %d finding%s '
                                   'now less certain' % (made, '' if made == 1 else 's', agent_key,
                                                         len(dependents), '' if len(dependents) == 1 else 's'))
        db.session.commit()
    except Exception as exc:
        logger.debug('outside change event skipped: %s', exc)
    return made


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def view(venture) -> list:
    """[{kind, label, agent, items: [dict], last_checked}] for the report."""
    out = []
    for kind, spec in KINDS.items():
        Model = _model(kind)
        rows = (Model.query.filter_by(venture_id=venture.id, status='active')
                .order_by(Model.first_seen_at.asc()).all())
        last = max((r.last_seen_at for r in rows), default=None)
        from app.services.founder_evaluation_service import _ref_label
        items = []
        for r in rows:
            d = r.to_dict()
            d['source_label'] = _ref_label(r.source_ref) if r.source_ref else None
            items.append(d)
        out.append({'kind': kind, 'label': spec['label'], 'agent': spec['agent'],
                    'items': items, 'last_checked': last})
    return out


# ---------------------------------------------------------------------------
# Watch cadence
# ---------------------------------------------------------------------------

def cadence_days() -> int | None:
    from app.services import founder_config
    try:
        return CADENCE_DAYS.get(founder_config.get('fnd_watch_cadence'))
    except Exception:
        return CADENCE_DAYS['monthly']


def due_steps(now: datetime | None = None) -> list:
    """Watch steps whose latest output is older than the cadence, on active,
    paid ventures. Only steps that have run before are re-run: the founders
    choose to start a watch; the cadence keeps it current."""
    from app.models.founder import FounderVenture, VentureAgentOutput, VenturePlanStep
    from app.services import founder_ventures
    days = cadence_days()
    if not days:
        return []
    now = now or datetime.utcnow()
    cutoff = now - timedelta(days=days)
    keys = [KINDS[k]['agent'] for k in WATCHED]
    out = []
    for step in VenturePlanStep.query.filter(VenturePlanStep.agent_key.in_(keys),
                                             VenturePlanStep.kind == 'agent').all():
        last = (VentureAgentOutput.query.filter_by(plan_step_id=step.id)
                .order_by(VentureAgentOutput.created_at.desc()).first())
        if last is None or (last.created_at and last.created_at > cutoff):
            continue
        venture = FounderVenture.query.get(step.venture_id)
        if venture is None or venture.status != 'active' or venture.paused_at is not None:
            continue
        try:
            if not founder_ventures.is_paid(venture):
                continue
        except Exception:
            continue
        out.append(step)
    return out


def run_due(limit: int = 50) -> dict:
    """Re-run every due watch step (trigger 'schedule'). Idempotent within a
    day: a step that just ran is no longer due."""
    from app.services import founder_agent_service as fas
    ran, skipped, failed = 0, 0, 0
    for step in due_steps()[:limit]:
        try:
            fas.execute(step, user=None, trigger='schedule')
            ran += 1
        except fas.AgentError as exc:
            skipped += 1
            logger.info('watch %s skipped: %s', step.id, exc)
        except Exception as exc:
            failed += 1
            logger.error('watch %s failed: %s', step.id, exc)
    return {'ran': ran, 'skipped': skipped, 'failed': failed}
