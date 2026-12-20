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


def page_data(selected_slug: str = None) -> dict:
    """{'today', 'more', 'd', 'pick_date', 'notice', 'items'} for the template.
    Never raises: a failure gives an empty list, not an error page."""
    from app.services import sdva_picks_service as sps, sdva_service as ss
    from app.services.startup_page_service import STAGE_LABELS
    out = {'today': [], 'more': [], 'd': None, 'pick_date': None, 'notice': None, 'items': []}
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
        items.append({
            'slug': page.slug, 'name': page.name or venture.name, 'venture_id': venture.id,
            'field': _short((srun.area if srun is not None else '') or page.one_liner, 90),
            'description': _short(page.one_liner or page.problem or '', 400),
            'stage': STAGE_LABELS.get(stage, '') or 'Idea',
            'market': ss.market_label(srun.location) if srun is not None and srun.location else '',
            'best_run_by': ((pick.best_run_by if pick else None) or (fact.best_run_by if fact else None)
                            or sps.best_run_by(srun) or ''),
            'url': '/startup/%s' % page.slug,
            'position': pick.position if pick else None,
            'pick_date': today_date.isoformat() if pick else None,
            'fact': fact,
            'show_market_fact': fact is not None,
        })
    today = sorted((i for i in items if i['position']), key=lambda i: i['position'])
    more = sorted((i for i in items if not i['position']), key=lambda i: i['name'].casefold())
    out.update(today=today, more=more, items=today + more,
               pick_date=today_date if today else None)
    ordered = today + more
    if not ordered:
        return out
    wanted = (selected_slug or '').strip().lower()
    chosen = next((i for i in ordered if i['slug'] == wanted), None) if wanted else None
    if wanted and chosen is None:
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
