"""/ventures: SDVA ventures for buyers and operators (docs/sdva-ventures-claude-code.md Step 5).

Everything the page shows comes from three queries: the ventures for sale
(sdva_picks_service.eligible_rows), today's picks, and the showable market
facts. Research never runs on page load. No evidence rungs, interview results
or test outcomes are shown here, and nothing describes a venture as an
investment, validated or proven.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

EVENTS = ('ventures_view', 'ventures_select', 'ventures_buy_click', 'ventures_checkout', 'ventures_purchase')
SESSION_KEY = 'ventures_ref'


def _pct(v: float) -> str:
    return '%g%%' % round(float(v), 2)


def terms() -> dict:
    """Price and stakes from Admin -> SDVA -> Settings -> Sale."""
    from app.services import sdva_config, sdva_service as ss
    stake = float(sdva_config.get('sdva_default_stake_pct'))
    return {'price': ss.money(int(sdva_config.get('sdva_default_price_cents'))),
            'simisi_stake': _pct(stake), 'buyer_stake': _pct(max(0.0, 100.0 - stake))}


def _short(text, n: int) -> str:
    t = re.sub(r'\s+', ' ', str(text or '')).strip()
    return t if len(t) <= n else t[:n - 1].rsplit(' ', 1)[0] + '…'


def _haystack(*parts) -> str:
    return re.sub(r'\s+', ' ', ' '.join(str(p or '') for p in parts)).lower()


def _words(q: str) -> list:
    return [w for w in re.split(r'\s+', (q or '').lower()) if w][:8]


def page_data(selected_slug: str = None, market: str = None, q: str = None) -> dict:
    """{'today', 'more', 'd', 'pick_date', 'notice', 'items', 'total', 'markets',
    'market', 'market_label', 'q'} for the template. Market and keyword filter
    the list; "Today's" keeps its pick order inside the filter.
    Never raises: a failure gives an empty list, not an error page."""
    from app.services import sdva_picks_service as sps, sdva_service as ss
    from app.services import startup_page_service as pgs
    out = {'today': [], 'more': [], 'd': None, 'pick_date': None, 'notice': None, 'items': [], 'total': 0,
           'markets': [], 'market': None, 'market_label': '', 'q': ''}
    try:
        rows = sps.eligible_rows()
    except Exception as exc:
        logger.error('/ventures list failed: %s', exc)
        return out
    today_date = sps.local_today()
    try:
        picks = {p.venture_id: p for p in sps.picks_for(today_date)}
    except Exception as exc:
        logger.warning('/ventures picks unavailable: %s', exc)
        picks = {}
    try:
        facts = sps.public_facts([v.id for (_l, _p, v, _r) in rows], today_date)
    except Exception as exc:
        logger.warning('/ventures facts unavailable: %s', exc)
        facts = {}
    items = []
    for listing, page, venture, srun in rows:
        pick = picks.get(venture.id)
        fact = facts.get(venture.id)
        stage = page.stage or getattr(venture, 'stage', None)
        location = (srun.location if srun is not None else None) or None
        area = (srun.area if srun is not None else '') or ''
        mlabel = ss.market_label(location) if location else ''
        items.append({
            'slug': page.slug, 'name': page.name or venture.name, 'venture_id': venture.id,
            'logo': bool(page.logo_path), 'initial': ((page.name or venture.name or '?').strip()[:1] or '?').upper(),
            'field': _short(area or page.one_liner, 90),
            'description': _short(page.one_liner or page.problem or '', 400),
            'stage': pgs.STAGE_LABELS.get(stage, '') or 'Idea',
            'market': mlabel, 'location': location,
            'best_run_by': ((pick.best_run_by if pick else None) or (fact.best_run_by if fact else None)
                            or sps.best_run_by(srun) or ''),
            'url': '/startup/%s' % page.slug,
            'position': pick.position if pick else None,
            'pick_date': today_date.isoformat() if pick else None,
            'fact': fact,
            'show_market_fact': fact is not None,
            'search': _haystack(page.name, venture.name, page.one_liner, area, page.problem, page.customer,
                                page.solution, mlabel),
        })
    out['total'] = len(items)
    out['markets'] = pgs._market_options([i['location'] for i in items if i['location']])
    m = re.sub(r'\s+', ' ', market or '').strip()[:250]
    known = next((o for o in out['markets'] if o['value'].lower() == m.lower()), None) if m else None
    if known:
        out['market'], out['market_label'] = known['value'], known['full']
        items = [i for i in items if pgs.market_in(i['location'], known['value'])]
    words = _words(q)
    out['q'] = ' '.join(words)
    if words:
        items = [i for i in items if all(w in i['search'] for w in words)]
    today = sorted((i for i in items if i['position']), key=lambda i: i['position'])
    more = sorted((i for i in items if not i['position']), key=lambda i: i['name'].casefold())
    out.update(today=today, more=more, items=today + more,
               pick_date=today_date if today else None)
    ordered = today + more
    if not ordered:
        return out
    wanted = (selected_slug or '').strip().lower()
    chosen = next((i for i in ordered if i['slug'] == wanted), None) if wanted else None
    if wanted and chosen is None and not any(r[1].slug == wanted for r in rows):
        out['notice'] = 'That venture is not for sale any more, so here is the first one on the list.'
    out['d'] = chosen or ordered[0]
    return out


def track(event: str, data: dict = None, user=None) -> None:
    """A first-party analytics row (user_events). Never raises."""
    if event not in EVENTS:
        return
    try:
        from app.models.user_event import UserEvent
        uid = getattr(user, 'id', None) if getattr(user, 'is_authenticated', False) else None
        UserEvent.track(uid, event, data or {})
    except Exception as exc:
        logger.warning('ventures analytics skipped: %s', exc)


def ref_for(venture_id: str) -> dict:
    """{'pick_date', 'position'} of today's pick for the venture, or {} — the
    attribution carried from /ventures to checkout and purchase."""
    try:
        from app.services import sdva_picks_service as sps
        today = sps.local_today()
        for p in sps.picks_for(today):
            if p.venture_id == venture_id:
                return {'pick_date': today.isoformat(), 'position': p.position}
    except Exception:
        pass
    return {}
