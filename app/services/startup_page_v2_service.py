"""Startup page redesign (docs/startup-page-redesign-prompt.md, sql/089).

Behind founder_feature.page_v2(page). Reads startup_page (pitch, story),
startup_page_v2 and startup_page_month, the venture's evidence rung and proof
results, and the team; writes only startup_page_v2 / startup_page_month.

Rules the redesign holds to:
  * Every figure comes from stored data. A section or tile with missing data is
    left out of the context (None or absent), never shown as zero.
  * Projections are flagged (is_projection) and labelled "Founder projection";
    the plan chart and projected business-model tiles follow
    fnd_spv2_plan_visibility (investor view only by default). No investor
    returns anywhere.
  * Monthly actuals are founder-reported. Only the evidence ladder and the
    measured benefits case count as verified.
  * Consistency checks (price, SOM versus the plan, the plan's start) block
    publishing until each is fixed or confirmed; a projection needs at least
    fnd_spv2_min_assumptions assumptions.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date, datetime

logger = logging.getLogger(__name__)

KPI_KEYS = ('mrr', 'growth', 'customers', 'sam')
KPI_LABELS = {'mrr': 'Monthly revenue', 'growth': 'Average monthly growth', 'customers': 'Paying customers',
              'sam': 'Serviceable market (SAM)'}
BM_KEYS = ('price', 'gross_margin', 'cac_payback', 'ltv_cac')
BM_LABELS = {'price': 'Price', 'gross_margin': 'Gross margin', 'cac_payback': 'CAC payback',
             'ltv_cac': 'LTV to CAC'}
PRICE_UNITS = {'month': 'a month', 'year': 'a year', 'one_time': 'one-time'}
LAYERS = ('tam', 'sam', 'som')
LAYER_LABELS = {'tam': 'TAM', 'sam': 'SAM', 'som': 'SOM'}
LAYER_DEFAULT_DEFS = {'tam': 'Total addressable market', 'sam': 'Serviceable addressable market',
                      'som': 'Serviceable obtainable market'}
HIGHLIGHT_SOURCES = ('founder', 'ladder', 'benefits', 'revenue')
VERIFIED_SOURCES = ('ladder', 'benefits')
ASSUMPTION_KINDS = ('price', 'sales', 'channels', 'churn', 'other')
ASSUMPTION_LABELS = {'price': 'Price', 'sales': 'Sales capacity', 'channels': 'Channels', 'churn': 'Churn',
                     'other': 'Other'}
STEPS = 3
CRITERIA_MAX, ALTS_MAX, CRITERIA_MIN, ALTS_MIN = 5, 4, 3, 2
SECTORS_MAX, ASSUMPTIONS_MAX, MONTHS_MAX = 5, 5, 60
TEXT = {'why_now_line': 240, 'bm_line': 300, 'step_title': 24, 'step_line': 120, 'definition': 160,
        'cell': 60, 'name': 60, 'advantage': 240, 'assumption': 200, 'milestone': 80, 'topdown': 300,
        'highlight': 80, 'sector': 40}


class V2Error(ValueError):
    pass


def _cfg(key):
    from app.services import founder_config
    return founder_config.get(key)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def row(page, create: bool = False):
    from app.extensions import db
    from app.models.founder import StartupPageV2
    r = StartupPageV2.query.filter_by(startup_page_id=page.id).first()
    if r is None and create:
        r = StartupPageV2(startup_page_id=page.id)
        db.session.add(r)
        db.session.flush()
    return r


def months(page) -> tuple:
    """(actual, projected): lists of month rows, oldest first."""
    from app.models.founder import StartupPageMonth
    rows = (StartupPageMonth.query.filter_by(startup_page_id=page.id)
            .order_by(StartupPageMonth.month.asc()).all())
    return [r for r in rows if not r.is_projection], [r for r in rows if r.is_projection]


# ---------------------------------------------------------------------------
# Parsing (editor input)
# ---------------------------------------------------------------------------

def _text(v, n) -> str:
    return ' '.join(str(v or '').split())[:n]


def money_cents(v):
    """'$1,250', '1.5k', '2m', 1250 -> cents; '' -> None. Raises V2Error."""
    if v in (None, ''):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        n = float(v)
    else:
        s = str(v).strip().lower().replace(',', '').replace('$', '').replace('us', '').strip()
        if not s:
            return None
        mult = 1
        if s[-1:] in ('k', 'm'):
            mult = 1000 if s[-1] == 'k' else 1000000
            s = s[:-1].strip()
        try:
            n = float(s) * mult
        except ValueError:
            raise V2Error('"%s" is not an amount. Use a number such as 1250 or 1.5k.' % v)
    if n < 0 or n > 1e12:
        raise V2Error('Amounts must be between 0 and 1 trillion dollars.')
    return int(round(n * 100))


def _num(v, lo, hi, label, integer=False):
    if v in (None, ''):
        return None
    try:
        n = float(str(v).replace(',', '').replace('%', '').strip())
    except ValueError:
        raise V2Error('%s must be a number.' % label)
    if n < lo or n > hi:
        raise V2Error('%s must be between %g and %g.' % (label, lo, hi))
    return int(round(n)) if integer else round(n, 2)


def _month(v) -> date:
    m = re.match(r'^\s*(\d{4})-(\d{1,2})', str(v or ''))
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise V2Error('Months are written as YYYY-MM, for example 2026-07.')
    return date(int(m.group(1)), int(m.group(2)), 1)


def _check_copy(page, text, public=True):
    if not text:
        return
    from app.services import startup_page_service as sps
    problem = sps.copy_problem(text, sps._exemption(sps._venture(page)), public=public)
    if problem:
        raise V2Error(problem)


def save(page, data: dict, user=None, commit: bool = True) -> list:
    """Apply the editor's redesign fields. Every field optional; a key absent
    from data is left as it is. Returns the sections changed. Raises V2Error."""
    from app.extensions import db
    from app.models.founder import StartupPageMonth
    data = data or {}
    r = row(page, create=True)
    changed = []

    if 'why_now_line' in data:
        v = _text(data['why_now_line'], int(_cfg('fnd_spv2_why_now_max')))
        _check_copy(page, v)
        r.why_now_line = v or None
        changed.append('why_now_line')
    if 'sectors' in data:
        raw = data['sectors']
        items = raw if isinstance(raw, list) else re.split(r'[;,]', str(raw or ''))
        r.sectors = [s for s in (_text(x, TEXT['sector']) for x in items) if s][:SECTORS_MAX] or None
        changed.append('sectors')
    if 'highlights' in data:
        out = []
        for h in (data['highlights'] or [])[:int(_cfg('fnd_spv2_highlights_max'))]:
            if not isinstance(h, dict):
                continue
            src = h.get('source') if h.get('source') in HIGHLIGHT_SOURCES else 'founder'
            text = _text(h.get('text'), TEXT['highlight'])
            if src == 'founder':
                if not text:
                    continue
                _check_copy(page, text)
                out.append({'source': 'founder', 'text': text})
            else:
                out.append({'source': src})          # text is computed from data at render time
        r.highlights = out or None
        changed.append('highlights')
    if 'kpi_keys' in data:
        keys = [k for k in (data['kpi_keys'] or []) if k in KPI_KEYS]
        r.kpi_keys = list(dict.fromkeys(keys))[:int(_cfg('fnd_spv2_kpi_max'))] or None
        changed.append('kpi_keys')
    if 'bm_line' in data:
        v = _text(data['bm_line'], TEXT['bm_line'])
        _check_copy(page, v)
        r.bm_line = v or None
        changed.append('bm_line')
    if 'bm_metrics' in data:
        bm = data['bm_metrics'] or {}
        out = {}
        price = bm.get('price') or {}
        cents = money_cents(price.get('value'))
        if cents is not None:
            unit = price.get('unit') if price.get('unit') in PRICE_UNITS else 'month'
            out['price'] = {'cents': cents, 'unit': unit, 'is_projection': bool(price.get('is_projection'))}
        for k, lo, hi, label, integer in (('gross_margin', -100, 100, 'Gross margin', False),
                                          ('cac_payback', 0, 120, 'CAC payback (months)', False),
                                          ('ltv_cac', 0, 100, 'LTV to CAC', False)):
            m = bm.get(k) or {}
            n = _num(m.get('value'), lo, hi, label, integer)
            if n is not None:
                out[k] = {'value': n, 'is_projection': bool(m.get('is_projection'))}
        r.bm_metrics = out or None
        changed.append('bm_metrics')
    if 'how_steps' in data:
        steps = []
        for s in (data['how_steps'] or [])[:STEPS]:
            if not isinstance(s, dict):
                continue
            t, line = _text(s.get('title'), TEXT['step_title']), _text(s.get('line'), TEXT['step_line'])
            if t or line:
                _check_copy(page, t + ' ' + line)
                steps.append({'title': t, 'line': line})
        r.how_steps = steps or None
        changed.append('how_steps')
    if 'market' in data:
        mk = data['market'] or {}
        out = {}
        for layer in LAYERS:
            m = mk.get(layer) or {}
            customers = _num(m.get('customers'), 0, 1e10, '%s customers' % LAYER_LABELS[layer], True)
            cents = money_cents(m.get('price'))
            definition = _text(m.get('definition'), TEXT['definition'])
            _check_copy(page, definition)
            if customers is not None or cents is not None or definition:
                out[layer] = {'customers': customers, 'price_cents': cents, 'definition': definition or None}
        r.market = out or None
        changed.append('market')
    if 'topdown' in data:
        td = data['topdown'] or {}
        text, source = _text(td.get('text'), TEXT['topdown']), _text(td.get('source'), TEXT['topdown'])
        _check_copy(page, text)
        r.topdown = {'text': text, 'source': source} if text and source else None
        changed.append('topdown')
    if 'comparison' in data:
        cp = data['comparison'] or {}
        criteria = [c for c in (_text(x, TEXT['cell']) for x in (cp.get('criteria') or [])) if c][:CRITERIA_MAX]
        alts = []
        for a in (cp.get('alternatives') or [])[:ALTS_MAX]:
            if not isinstance(a, dict) or not _text(a.get('name'), TEXT['name']):
                continue
            vals = [_text(v, TEXT['cell']) for v in (a.get('values') or [])][:len(criteria)]
            alts.append({'name': _text(a.get('name'), TEXT['name']), 'values': vals + [''] * (len(criteria) - len(vals))})
        mine = [_text(v, TEXT['cell']) for v in (cp.get('startup') or [])][:len(criteria)]
        advantage = _text(cp.get('advantage'), TEXT['advantage'])
        _check_copy(page, ' '.join(criteria + mine + [advantage] + [a['name'] for a in alts]))
        r.comparison = ({'criteria': criteria, 'alternatives': alts,
                         'startup': mine + [''] * (len(criteria) - len(mine)), 'advantage': advantage}
                        if criteria or alts or advantage else None)
        changed.append('comparison')
    if 'assumptions' in data:
        out = []
        for a in (data['assumptions'] or [])[:ASSUMPTIONS_MAX]:
            if not isinstance(a, dict):
                continue
            text = _text(a.get('text'), TEXT['assumption'])
            kind = a.get('kind') if a.get('kind') in ASSUMPTION_KINDS else 'other'
            item = {'kind': kind, 'text': text}
            if kind == 'price':
                cents = money_cents(a.get('price'))
                if cents is not None:
                    item['price_cents'] = cents
                    item['price_unit'] = a.get('price_unit') if a.get('price_unit') in PRICE_UNITS else 'month'
            if text or item.get('price_cents') is not None:
                _check_copy(page, text, public=False)
                out.append(item)
        r.assumptions = out or None
        changed.append('assumptions')
    if 'milestone' in data:
        ms = data['milestone'] or {}
        text = _text(ms.get('text'), TEXT['milestone'])
        if text:
            _check_copy(page, text, public=False)
            r.milestone = {'month': _month(ms.get('month')).strftime('%Y-%m'), 'text': text}
        else:
            r.milestone = None
        changed.append('milestone')
    for key, proj in (('actual_months', False), ('projected_months', True)):
        if key not in data:
            continue
        rows, seen = [], set()
        for m in (data[key] or [])[:MONTHS_MAX]:
            if not isinstance(m, dict) or not str(m.get('month') or '').strip():
                continue
            d = _month(m.get('month'))
            if d in seen:
                raise V2Error('%s is listed twice.' % d.strftime('%Y-%m'))
            seen.add(d)
            rev = money_cents(m.get('revenue'))
            cust = _num(m.get('customers'), 0, 1e9, 'Customers', True)
            if rev is None and cust is None:
                continue
            rows.append(StartupPageMonth(startup_page_id=page.id, month=d, revenue_cents=rev, customers=cust,
                                         is_projection=proj))
        StartupPageMonth.query.filter_by(startup_page_id=page.id, is_projection=proj).delete()
        db.session.add_all(rows)
        changed.append(key)
    r.updated_at = datetime.utcnow()
    if commit:
        db.session.commit()
    return changed


def confirm_check(page, key: str, commit: bool = True) -> bool:
    """The founder confirms a consistency mismatch is right as it stands. The
    confirmation holds until the values behind it change."""
    from app.extensions import db
    hit = next((c for c in checks(page) if c['key'] == key), None)
    if hit is None:
        return False
    r = row(page, create=True)
    ack = dict(r.consistency_ack or {})
    ack[key] = hit['fingerprint']
    r.consistency_ack = ack
    if commit:
        db.session.commit()
    return True


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------

def fmt_money(cents, short=True) -> str:
    if cents is None:
        return ''
    d = cents / 100.0
    if short and abs(d) >= 1e9:
        return '$%sB' % _trim(d / 1e9)
    if short and abs(d) >= 1e6:
        return '$%sM' % _trim(d / 1e6)
    if short and abs(d) >= 1e4:
        return '$%sk' % _trim(d / 1e3)
    return '${:,.0f}'.format(d) if d == int(d) or abs(d) >= 100 else '${:,.2f}'.format(d)


def _trim(x) -> str:
    s = ('%.1f' % x) if abs(x) < 100 else ('%.0f' % x)
    return s[:-2] if s.endswith('.0') else s


def fmt_int(n) -> str:
    return '{:,}'.format(int(n)) if n is not None else ''


def annual_cents(cents, unit):
    if cents is None:
        return None
    return cents * 12 if unit == 'month' else cents if unit == 'year' else None


def cmgr(first, last, n_months):
    """Compound monthly growth between two values n_months apart, in percent."""
    if not first or not last or n_months < 1 or first <= 0 or last <= 0:
        return None
    return round(((float(last) / first) ** (1.0 / n_months) - 1) * 100, 1)


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _plan_window(actual, projected):
    """The plan's projected rows inside the configured length, from the first
    projected month."""
    if not projected:
        return []
    n = int(_cfg('fnd_spv2_plan_months'))
    start = projected[0].month
    return [p for p in projected if _months_between(start, p.month) < n]


# ---------------------------------------------------------------------------
# Consistency checks
# ---------------------------------------------------------------------------

def _fp(*vals) -> str:
    return hashlib.sha1(json.dumps(vals, sort_keys=True, default=str).encode('utf-8')).hexdigest()[:12]


def _close(a, b) -> bool:
    tol = float(_cfg('fnd_spv2_match_tolerance_pct')) / 100.0
    if a is None or b is None:
        return True
    return abs(a - b) <= tol * max(abs(a), abs(b))


def checks(page) -> list:
    """Every mismatch between the sections, with whether the founder has
    confirmed it: [{key, title, detail, fingerprint, confirmed}]."""
    r = row(page)
    if r is None:
        return []
    actual, projected = months(page)
    ack = r.consistency_ack or {}
    out = []

    # 1. Price: business model vs market layers vs the plan's price assumption.
    bm_price = (r.bm_metrics or {}).get('price')
    prices = {}
    if bm_price:
        a = annual_cents(bm_price['cents'], bm_price['unit'])
        if a is not None:
            prices['business model'] = a
    for layer in LAYERS:
        p = ((r.market or {}).get(layer) or {}).get('price_cents')
        if p is not None:
            prices['%s price' % LAYER_LABELS[layer]] = p
    for a in r.assumptions or []:
        if a.get('kind') == 'price' and a.get('price_cents') is not None:
            v = annual_cents(a['price_cents'], a.get('price_unit'))
            if v is not None:
                prices['plan assumption'] = v
                break
    if len(prices) >= 2:
        vals = list(prices.values())
        if not all(_close(vals[0], v) for v in vals[1:]):
            out.append({'key': 'price', 'title': 'Prices do not match',
                        'detail': 'Yearly price per customer: ' + '; '.join(
                            '%s %s' % (k, fmt_money(v, short=False)) for k, v in prices.items()) + '.',
                        'fingerprint': _fp(prices), 'fix': 'pv2-bm'})

    # 2. The SOM must hold more customers than the plan reaches.
    som = ((r.market or {}).get('som') or {}).get('customers')
    plan = _plan_window(actual, projected)
    reach = max((p.customers for p in plan if p.customers is not None), default=None)
    if som is not None and reach is not None and som <= reach:
        out.append({'key': 'som', 'title': 'The plan reaches more customers than the SOM',
                    'detail': 'The SOM holds %s customers; the plan reaches %s.' % (fmt_int(som), fmt_int(reach)),
                    'fingerprint': _fp(som, reach), 'fix': 'pv2-market'})

    # 3. The plan starts where the actual numbers end.
    if actual and plan:
        last = actual[-1]
        first = plan[0]
        gap = _months_between(last.month, first.month)
        same = next((p for p in plan if p.month == last.month), None)
        problem = None
        if gap > 1:
            problem = 'The plan starts in %s, more than a month after the latest actual month (%s).' % (
                first.month.strftime('%b %Y'), last.month.strftime('%b %Y'))
        elif gap < 0:
            problem = 'The plan starts in %s, before the latest actual month (%s).' % (
                first.month.strftime('%b %Y'), last.month.strftime('%b %Y'))
        elif same is not None and not _close(same.revenue_cents, last.revenue_cents):
            problem = 'For %s the actual revenue is %s but the plan shows %s.' % (
                last.month.strftime('%b %Y'), fmt_money(last.revenue_cents, False), fmt_money(same.revenue_cents, False))
        if problem:
            out.append({'key': 'start', 'title': 'The plan does not start from the latest actual month',
                        'detail': problem + ' The monthly revenue tile shows the latest actual month.',
                        'fingerprint': _fp(str(last.month), last.revenue_cents, str(first.month),
                                           first.revenue_cents, same and same.revenue_cents),
                        'fix': 'pv2-months'})
    for c in out:
        c['confirmed'] = ack.get(c['key']) == c['fingerprint']
    return out


def plan_ready(page) -> tuple:
    """(has_projection, enough_assumptions, needed)."""
    r = row(page)
    _a, projected = months(page)
    n = len([a for a in ((r.assumptions if r else None) or []) if (a.get('text') or a.get('price_cents') is not None)])
    need = int(_cfg('fnd_spv2_min_assumptions'))
    return bool(projected), n >= need, need


def publish_problems(page) -> list:
    """Founder-facing reasons the redesigned page cannot be published yet."""
    out = ['%s: %s Fix it, or confirm it is correct.' % (c['title'], c['detail'])
           for c in checks(page) if not c['confirmed']]
    has_proj, enough, need = plan_ready(page)
    if has_proj and not enough:
        out.append('Your projection needs at least %d assumptions (price, sales capacity, channels, churn).' % need)
    return out


# ---------------------------------------------------------------------------
# Rendering context
# ---------------------------------------------------------------------------

def _first_sentence(text, n=220) -> str:
    text = ' '.join(str(text or '').split())
    if not text:
        return ''
    m = re.match(r'^(.+?[.!?])(\s|$)', text)
    s = m.group(1) if m else text
    return s if len(s) <= n else s[:n - 1].rsplit(' ', 1)[0] + '…'


def _proof_outcome(venture) -> dict | None:
    """The newest measured proof result as one line: {customer, line, met}."""
    from app.models.founder import ProofPlan, ProofResult
    res = (ProofResult.query.filter_by(venture_id=venture.id, measured=True)
           .order_by(ProofResult.created_at.desc()).first())
    if res is None:
        return None
    plan = ProofPlan.query.get(res.proof_plan_id)
    crit = {c.get('id'): c for c in ((plan.success_criteria if plan else None) or [])}
    for x in res.results or []:
        c = crit.get(x.get('criterion_id'))
        if c and x.get('basis', 'measured') == 'measured' and str(x.get('value') or '').strip():
            before = str(c.get('baseline') or '').strip()
            line = '%s: %s%s' % (c.get('metric') or 'Result', (before + ' to ') if before else '', x.get('value'))
            return {'customer': (plan.customer_name if plan else '') or '', 'line': _first_sentence(line, 160),
                    'met': bool(x.get('met')), 'paid': res.paid_at is not None}
    return None


def _highlight_items(r, venture, actual, outcome, rung) -> list:
    out = []
    for h in r.highlights or []:
        src = h.get('source')
        if src == 'founder' and h.get('text'):
            out.append({'text': h['text'], 'verified': False, 'label': 'Founder-stated'})
        elif src == 'ladder' and rung >= 2:
            from app.services import startup_page_service as sps
            title = next((t for (n, t, *_r) in sps._ladder() if n == rung), '')
            out.append({'text': 'Evidence rung %d of 5: %s' % (rung, title.lower()), 'verified': True,
                        'label': 'Verified on the evidence ladder'})
        elif src == 'benefits' and outcome:
            out.append({'text': ('Proof of concept: %s' % outcome['line'])[:TEXT['highlight'] + 40],
                        'verified': True, 'label': 'Measured against agreed criteria'})
        elif src == 'revenue' and len(actual) >= 2:
            g = cmgr(actual[0].revenue_cents, actual[-1].revenue_cents, _months_between(actual[0].month,
                                                                                         actual[-1].month))
            if g is not None:
                out.append({'text': 'Revenue %s %s%% a month for %d months' % (
                    'up' if g >= 0 else 'down', _trim(abs(g)), _months_between(actual[0].month, actual[-1].month)),
                    'verified': False, 'label': 'Actual (founder-reported)'})
    return out


def highlight_options(page) -> list:
    """Data-backed badges the founders may pick: [{source, text, verified, label}]."""
    from app.services import startup_page_service as sps
    venture = sps._venture(page)
    actual, _p = months(page)
    outcome, rung = _proof_outcome(venture), int(venture.rung or 1)
    out = []
    for src in ('ladder', 'benefits', 'revenue'):
        one = type('R', (), {'highlights': [{'source': src}]})()
        items = _highlight_items(one, venture, actual, outcome, rung)
        if items:
            out.append(dict(items[0], source=src))
    return out


def context(page, investor: bool = False) -> dict:
    """The redesigned sections. A section is None (or a tile absent) when its
    data is missing."""
    from app.services import startup_page_service as sps
    venture = sps._venture(page)
    r = row(page)
    actual, projected = months(page)
    rung = int(getattr(venture, 'rung', 1) or 1)
    show_proj = investor or _cfg('fnd_spv2_plan_visibility') == 'public'
    outcome = _proof_outcome(venture)
    pitch_max = int(_cfg('fnd_spv2_pitch_max'))
    pitch = ' '.join((page.one_liner or '').split())
    ctx = {'pitch': pitch if len(pitch) <= pitch_max else pitch[:pitch_max - 1].rsplit(' ', 1)[0] + '…',
           'rung': rung, 'show_projections': show_proj}
    if r is None:
        r = type('Empty', (), {k: None for k in ('why_now_line', 'sectors', 'highlights', 'kpi_keys', 'bm_line',
                                                 'bm_metrics', 'how_steps', 'market', 'topdown', 'comparison',
                                                 'assumptions', 'milestone')})()

    # 1. Overview
    ctx['why_now'] = r.why_now_line or _first_sentence(page.why_now or '', int(_cfg('fnd_spv2_why_now_max'))) or None
    ctx['sectors'] = list(r.sectors or [])

    # 2. Highlights
    ctx['highlights'] = _highlight_items(r, venture, actual, outcome, rung)[:int(_cfg('fnd_spv2_highlights_max'))]

    # 3. KPI strip (actual data only)
    tiles = []
    last = actual[-1] if actual else None
    rev_months = [a for a in actual if a.revenue_cents is not None]
    sam = (r.market or {}).get('sam') or {}
    for k in (r.kpi_keys or list(KPI_KEYS))[:int(_cfg('fnd_spv2_kpi_max'))]:
        if k == 'mrr' and rev_months:
            tiles.append({'key': k, 'value': fmt_money(rev_months[-1].revenue_cents),
                          'label': KPI_LABELS[k] + ', ' + rev_months[-1].month.strftime('%b %Y'),
                          'source': 'Actual (founder-reported)'})
        elif k == 'growth' and len(rev_months) >= 2:
            n = _months_between(rev_months[0].month, rev_months[-1].month)
            g = cmgr(rev_months[0].revenue_cents, rev_months[-1].revenue_cents, n)
            if g is not None:
                tiles.append({'key': k, 'value': '%s%%' % _trim(g), 'label': '%s over %d months' % (KPI_LABELS[k], n),
                              'source': 'Actual (founder-reported)'})
        elif k == 'customers':
            cust = next((a for a in reversed(actual) if a.customers is not None), None)
            if cust is not None:
                tiles.append({'key': k, 'value': fmt_int(cust.customers), 'label': KPI_LABELS[k],
                              'source': 'Actual (founder-reported)'})
            elif outcome and outcome.get('paid'):
                tiles.append({'key': k, 'value': '1', 'label': 'Paying pilot customer',
                              'source': 'Verified on the evidence ladder'})
        elif k == 'sam' and sam.get('customers') is not None and sam.get('price_cents') is not None:
            tiles.append({'key': k, 'value': fmt_money(sam['customers'] * sam['price_cents']), 'label': KPI_LABELS[k],
                          'source': 'Bottom-up'})
    ctx['kpis'] = tiles

    # 4. Business model
    bm = r.bm_metrics or {}
    bm_tiles = []
    for k in BM_KEYS:
        m = bm.get(k)
        if not m or (m.get('is_projection') and not show_proj):
            continue
        if k == 'price':
            value = '%s %s' % (fmt_money(m['cents'], short=False), PRICE_UNITS.get(m['unit'], ''))
        elif k == 'gross_margin':
            value = '%s%%' % _trim(m['value'])
        elif k == 'cac_payback':
            value = '%s month%s' % (_trim(m['value']), '' if m['value'] == 1 else 's')
        else:
            value = '%s : 1' % _trim(m['value'])
        bm_tiles.append({'key': k, 'label': BM_LABELS[k], 'value': value.strip(), 'projection': bool(m.get('is_projection'))})
    ctx['business_model'] = ({'line': r.bm_line or _first_sentence(page.business_model), 'tiles': bm_tiles}
                             if (r.bm_line or page.business_model or bm_tiles) else None)

    # 5. Problem and solution, how it works
    problem, solution = _first_sentence(page.problem), _first_sentence(page.solution)
    steps = [s for s in (r.how_steps or []) if s.get('title') or s.get('line')][:STEPS]
    ctx['problem_solution'] = ({'problem': problem, 'solution': solution, 'steps': steps,
                                'outcome': outcome if steps else None}
                               if (problem or solution or steps) else None)

    # 6. Traction (actual months only)
    tr = [a for a in actual if a.revenue_cents is not None]
    if len(tr) >= int(_cfg('fnd_spv2_traction_min_months')):
        n = _months_between(tr[0].month, tr[-1].month)
        g = cmgr(tr[0].revenue_cents, tr[-1].revenue_cents, n)
        from app.services import startup_charts
        ctx['traction'] = {
            'headline': ('Revenue has grown %s%% a month for %d months' % (_trim(g), n)) if g is not None and g >= 0
            else ('Monthly revenue over %d months' % (n + 1)),
            'chart': startup_charts.pair(startup_charts.revenue_bars, tr, fmt_money),
            'summary': [(a.month.strftime('%b %Y'), fmt_money(a.revenue_cents, False), a.customers) for a in tr]}
    else:
        ctx['traction'] = None

    # 7. Market, bottom-up (every layer needs customers and price)
    mk = r.market or {}
    if all((mk.get(l) or {}).get('customers') is not None and (mk.get(l) or {}).get('price_cents') is not None
           for l in LAYERS):
        layers = []
        for l in LAYERS:
            m = mk[l]
            layers.append({'key': l, 'label': LAYER_LABELS[l], 'definition': m.get('definition') or LAYER_DEFAULT_DEFS[l],
                           'customers': fmt_int(m['customers']), 'price': fmt_money(m['price_cents'], short=False),
                           'value_cents': m['customers'] * m['price_cents'],
                           'value': fmt_money(m['customers'] * m['price_cents'])})
        plan = _plan_window(actual, projected)
        reach = max((p.customers for p in plan if p.customers is not None), default=None)
        recon = None
        if reach is not None and mk['som']['customers'] and show_proj:
            recon = 'The plan reaches %s customers, %s%% of the SOM.' % (
                fmt_int(reach), _trim(100.0 * reach / mk['som']['customers']))
        from app.services import startup_charts
        ctx['market'] = {'layers': layers, 'chart': startup_charts.market_circles(layers),
                         'reconciliation': recon, 'topdown': r.topdown}
    else:
        ctx['market'] = None

    # 8. Competition
    cp = r.comparison or {}
    if len(cp.get('criteria') or []) >= CRITERIA_MIN and len(cp.get('alternatives') or []) >= ALTS_MIN:
        ctx['competition'] = {'criteria': cp['criteria'], 'alternatives': cp['alternatives'],
                              'startup': cp.get('startup') or [], 'advantage': cp.get('advantage') or ''}
    else:
        ctx['competition'] = None

    # 9. Proof and team
    from app.services import startup_charts
    ctx['proof_row'] = {'ladder': startup_charts.pair(startup_charts.ladder_bar, rung,
                                                      [t for (_n, t, *_r) in sps._ladder()]),
                        'outcome': outcome}

    # 10. The plan (investor view, unless Admin makes it public)
    has_proj, enough, _need = plan_ready(page)
    plan = _plan_window(actual, projected)
    if show_proj and has_proj and enough and [p for p in plan if p.revenue_cents is not None]:
        prev = [a for a in actual if a.revenue_cents is not None][-6:]
        pl = [p for p in plan if p.revenue_cents is not None]
        start_val = prev[-1].revenue_cents if prev else pl[0].revenue_cents
        n = int(_cfg('fnd_spv2_plan_months'))
        boxes = []
        first = plan[0].month
        for i in range(0, n, 6):
            lo, hi = _add_months(first, i), _add_months(first, min(i + 6, n) - 1)
            inside = [p for p in plan if lo <= p.month <= hi and p.customers is not None]
            if inside:
                boxes.append({'label': 'Months %d to %d' % (i + 1, min(i + 6, n)), 'customers': fmt_int(inside[-1].customers),
                              'projection': True})
        ctx['plan'] = {
            'months': n,
            'headline': '%d-month plan: %s to %s monthly revenue' % (n, fmt_money(start_val), fmt_money(pl[-1].revenue_cents)),
            'chart': startup_charts.pair(startup_charts.plan_line, prev,
                                         [p for p in pl if not prev or p.month > prev[-1].month] or pl,
                                         r.milestone, fmt_money),
            'boxes': boxes,
            'assumptions': [{'label': ASSUMPTION_LABELS.get(a.get('kind'), 'Other'),
                             'text': a.get('text') or '',
                             'price': ('%s %s' % (fmt_money(a['price_cents'], False), PRICE_UNITS.get(a.get('price_unit'), '')))
                             if a.get('price_cents') is not None else ''} for a in (r.assumptions or [])],
            'milestone': r.milestone}
    else:
        ctx['plan'] = None
    try:
        from app.services import contact_masking
        for k in ('highlights', 'business_model', 'problem_solution', 'competition', 'plan', 'why_now', 'market'):
            if ctx.get(k):
                chart = ctx[k].get('chart') if isinstance(ctx[k], dict) else None   # SVG markup: not text
                ctx[k] = contact_masking.mask_deep(ctx[k], force=True)
                if chart is not None:
                    ctx[k]['chart'] = chart
    except Exception as exc:
        logger.warning('startup page v2 masking failed: %s', exc)
    return ctx


def editor_data(page) -> dict:
    """The redesign fields as the editor shows them (money in dollars)."""
    r = row(page)
    actual, projected = months(page)

    def m(rows):
        return [{'month': x.month.strftime('%Y-%m'),
                 'revenue': ('%g' % (x.revenue_cents / 100.0)) if x.revenue_cents is not None else '',
                 'customers': x.customers if x.customers is not None else ''} for x in rows]

    def dollars(c):
        return ('%g' % (c / 100.0)) if c is not None else ''
    bm = (r.bm_metrics if r else None) or {}
    mk = (r.market if r else None) or {}
    return {
        'why_now_line': (r.why_now_line if r else '') or '',
        'sectors': ', '.join((r.sectors if r else None) or []),
        'highlights': (r.highlights if r else None) or [],
        'kpi_keys': (r.kpi_keys if r else None) or list(KPI_KEYS),
        'bm_line': (r.bm_line if r else '') or '',
        'bm': {'price': {'value': dollars((bm.get('price') or {}).get('cents')),
                         'unit': (bm.get('price') or {}).get('unit', 'month'),
                         'is_projection': bool((bm.get('price') or {}).get('is_projection'))},
               **{k: {'value': ('%g' % bm[k]['value']) if bm.get(k) else '',
                      'is_projection': bool((bm.get(k) or {}).get('is_projection'))}
                  for k in ('gross_margin', 'cac_payback', 'ltv_cac')}},
        'how_steps': ((r.how_steps if r else None) or []) + [{'title': '', 'line': ''}] * STEPS,
        'market': {l: {'customers': (mk.get(l) or {}).get('customers', '') if (mk.get(l) or {}).get('customers') is not None else '',
                       'price': dollars((mk.get(l) or {}).get('price_cents')),
                       'definition': (mk.get(l) or {}).get('definition') or ''} for l in LAYERS},
        'topdown': (r.topdown if r else None) or {'text': '', 'source': ''},
        'comparison': (r.comparison if r else None) or {'criteria': [], 'alternatives': [], 'startup': [], 'advantage': ''},
        'assumptions': [dict(a, price=dollars(a.get('price_cents'))) for a in ((r.assumptions if r else None) or [])],
        'milestone': (r.milestone if r else None) or {'month': '', 'text': ''},
        'actual_months': m(actual), 'projected_months': m(projected),
    }
