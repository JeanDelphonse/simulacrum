"""/ventures routes. The page never researches and never fails on the daily job."""
from __future__ import annotations

import logging
import re

from flask import abort, jsonify, render_template, request, session
from flask_login import current_user

from app.blueprints.ventures import ventures_bp

logger = logging.getLogger(__name__)

_WORDS = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten')
_SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,79}$')
_BOT_RE = re.compile(r'bot|crawl|spider|slurp|preview|facebookexternalhit|embedly|headless|python-requests|curl/',
                     re.I)


def _gate():
    from app.services import founder_feature
    if not founder_feature.public_pages_enabled():
        abort(404)


def _is_bot() -> bool:
    return bool(_BOT_RE.search(request.headers.get('User-Agent', '') or ''))


@ventures_bp.route('/ventures')
def index():
    _gate()
    from app.services import bio_seo, ventures_service as vs
    raw = (request.args.get('venture') or '').strip().lower()
    slug = raw if _SLUG_RE.match(raw) else None
    market = (request.args.get('market') or '').strip()[:250] or None
    q = re.sub(r'\s+', ' ', request.args.get('q') or '').strip()[:100] or None
    data = vs.page_data(slug, market=market, q=q)
    if raw and not slug and data['d'] is not None:
        data['notice'] = 'That venture is not for sale any more, so here is the first one on the list.'
    n = len(data['today'])
    if request.args.get('fragment') == 'results':
        # The page script asks for just the results while the visitor types or
        # changes the market. Not a page view, so nothing is tracked.
        from flask import make_response
        resp = make_response(render_template('ventures/_results.html', t=vs.terms(),
                                             today_word=_WORDS[n] if n < len(_WORDS) else str(n), **data))
        resp.headers['Cache-Control'] = 'no-store'
        resp.headers['X-Robots-Tag'] = 'noindex'
        return resp
    if not _is_bot():
        d = data['d']
        vs.track('ventures_view', {'pick_date': data['pick_date'].isoformat() if data['pick_date'] else None,
                                   'selected': d['slug'] if d else None,
                                   'position': d['position'] if d else None,
                                   'ventures': len(data['items']), 'market': data['market'],
                                   'q': data['q'][:60] or None}, current_user)
    return render_template('ventures/index.html', t=vs.terms(),
                           selected_param=bool(raw or data['market'] or data['q']),
                           today_word=_WORDS[n] if n < len(_WORDS) else str(n),
                           canonical_origin=bio_seo.canonical_origin(request.url_root), **data)


@ventures_bp.route('/ventures/event', methods=['POST'])
def event():
    """select / buy_click from the page. Only slugs of ventures for sale are
    stored, with today's pick date and list position when it is a pick."""
    _gate()
    from app.models.founder import StartupPage
    from app.services import sdva_service as ss, ventures_service as vs
    d = request.get_json(force=True, silent=True) or {}
    kind = d.get('event')
    slug = str(d.get('venture') or '').strip().lower()
    if kind not in ('select', 'buy_click') or not _SLUG_RE.match(slug):
        return jsonify({'error': 'unknown event'}), 400
    page = StartupPage.query.filter_by(slug=slug, origin='sdva').first()
    if page is None or not ss.owned_by_simisi(page):
        return jsonify({'error': 'unknown venture'}), 400
    if _is_bot():
        return ('', 204)
    ref = vs.ref_for(page.venture_id)
    vs.track('ventures_' + kind, dict(ref, venture_id=page.venture_id, slug=slug), current_user)
    if kind == 'buy_click':
        # Carried to checkout and purchase (sdva routes read it for that venture only).
        session[vs.SESSION_KEY] = dict(ref, venture_id=page.venture_id)
    return ('', 204)
