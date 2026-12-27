"""Public startup page routes (FOUNDER_PLAN.md WP6).

    GET  /startup/<slug>            the public view; published pages only, old slugs 301
    GET  /startup/<slug>/logo       the page logo (published pages only)
    POST /startup/<slug>/request    intro request (JSON or form); the data-room
                                    request is investor-view only (WP8 passes
                                    allow_data_room=True to submit_request)

Every route 404s while the founder_track switch is off. The investor view
(/startup/<slug>/i/<token>, /unlock, /signin/<token>, /onepager.pdf) is WP8's
investor.py; it renders the same template with investor_view=True.
"""
from __future__ import annotations

import os
import re

from flask import (abort, current_app, jsonify, make_response, redirect, render_template, request,
                   send_from_directory, url_for)
from flask_login import current_user

from app.blueprints.startup import startup_bp


def _gate():
    from app.services import founder_feature
    if not founder_feature.public_pages_enabled():
        abort(404)


def _published_or_404(slug, endpoint):
    """The published page for slug; an old slug 301s to the current one."""
    from app.services import startup_page_service as sps
    page, moved = sps.resolve_slug(slug)
    if page is None or not sps.is_public(page):
        abort(404)
    if moved:
        abort(redirect(url_for(endpoint, slug=moved), code=301))
    return page


def render_page(page, ctx, preview: bool = False, status: int = 200):
    """Shared by the public view, the founders' preview and WP8's investor view."""
    from app.services import bio_seo
    origin = bio_seo.canonical_origin(request.url_root)
    seo = {
        'title': '%s%s | SimiSI startup page' % (ctx['name'], (' - ' + ctx['one_liner']) if ctx['one_liner'] else ''),
        'description': (ctx['one_liner'] or ctx['sections']['problem']['text'] or ctx['name'])[:160],
        'canonical': '%s/startup/%s' % (origin, ctx['slug']),
        'image': ('%s/startup/%s/logo' % (origin, ctx['slug'])) if ctx['logo'] else None,
        'indexable': not preview and not ctx.get('investor_view'),
    }
    from app.services import startup_page_service as sps
    investor_gate = False
    if not preview and not ctx.get('investor_view'):
        try:
            from app.services import startup_access_service
            investor_gate = bool(startup_access_service.gate_open(page))
        except Exception:          # investor connection not available: the page is unchanged
            investor_gate = False
    from app.services import founder_feature
    if founder_feature.page_v2(page):
        # Redesign (sql/089), behind founder_startup_v2. Off: the original page below.
        from app.services import startup_page_v2_service as v2s
        return render_template('startup/page_v2.html', p=ctx, seo=seo, preview=preview, is_live=sps.is_public(page),
                               investor_view=bool(ctx.get('investor_view')), investor_gate=investor_gate,
                               v2=v2s.context(page, investor=bool(ctx.get('investor_view')))), status
    return render_template('startup/page.html', p=ctx, seo=seo, preview=preview, is_live=sps.is_public(page),
                           investor_view=bool(ctx.get('investor_view')), investor_gate=investor_gate), status


@startup_bp.route('/startups')
def directory():
    """Investor directory: published startup pages whose founders opted in,
    grouped by stage. Two views (startups_directory_service): Cards, the grid
    by stage, and Directory, a searchable list with the selected startup's
    public details. Both show public facts only; the full investor view (the
    ask, full proof, data room) goes through the per-venture investor access
    rule (startup_access_service: invited links free, otherwise the paid
    unlock, with founder approval under 506(b) or an undecided exemption).
    ``?fragment=results|panel`` returns that part of the Directory view,
    rendered from the same templates, for the page script."""
    _gate()
    from app.services import startup_page_service as sps
    from app.services import startups_directory_service as sds
    stage = (request.args.get('stage') or '').strip().lower()
    stage = stage if stage in sps.STAGE_LABELS else None
    origin = (request.args.get('origin') or '').strip().lower()
    origin = origin if origin in sps.ORIGINS else None
    market = re.sub(r'\s+', ' ', (request.args.get('market') or '')).strip()[:250] or None
    startup = sds.clean_slug(request.args.get('startup'))
    view = sds.clean_view(request.args.get('view'), startup)
    from app.services import bio_seo, founder_config
    common = dict(stage=stage, stages=sps.STAGE_LABELS, origin=origin, view=view,
                  refund_days=founder_config.get('fnd_refund_window_days'),
                  canonical_origin=bio_seo.canonical_origin(request.url_root))
    try:
        from app.services import startup_access_service as sas
        price = sas.price_cents()
    except Exception:              # investor connection unavailable: public facts only
        sas, price = None, None
    whole = sps.directory()
    any_sdva = bool(whole['origin_counts']['sdva']) or origin == 'sdva'
    page_total = sum(whole['origin_counts'].values())

    if view == 'directory':
        q = sds.clean_q(request.args.get('q'))
        data = sds.listing(stage, origin, market, q, startup)
        if market and not any(m['value'].lower() == market.lower() for m in data['markets']):
            market = None                   # unknown market: show everything rather than nothing
            data = sds.listing(stage, origin, None, q, startup)
        elif market:
            market = next(m['value'] for m in data['markets'] if m['value'].lower() == market.lower())
        sel = sds.detail(data['selected'])
        any_unlock = False
        if sas is not None and sas.gate_open():
            from app.services import founder_feature
            if founder_feature.mode(founder_feature.INVESTOR) == 'allowlist':   # per page, as in Cards
                any_unlock = any(sas.gate_open(c['page']) for c in sds.all_cards(data))
            else:
                any_unlock = True
        market_label = next((m['full'] for m in data['markets'] if m['value'] == market), '')
        ctx = dict(common, d=data, sel=sel, q=q, market=market, market_label=market_label,
                   price_cents=price, any_unlock=any_unlock, any_sdva=any_sdva, page_total=page_total,
                   origin_counts=data['origin_counts'], totals=data['counts'])
        frag = request.args.get('fragment')
        if frag in ('results', 'panel'):
            resp = make_response(render_template('startup/_directory_%s.html' % frag, **ctx))
            resp.headers['Cache-Control'] = 'no-store'
            resp.headers['X-Robots-Tag'] = 'noindex'
            return resp
        resp = make_response(render_template('startup/directory.html', **ctx))
        resp.headers['Cache-Control'] = 'private, no-store'   # the panel's buttons follow this browser's access
        return resp

    data = sps.directory(stage, origin, market)
    if market and not any(m['value'].lower() == market.lower() for m in data['markets']):
        market = None                       # unknown market: show everything rather than nothing
        data = sps.directory(stage, origin)
    elif market:
        market = next(m['value'] for m in data['markets'] if m['value'].lower() == market.lower())
    unfiltered = sps.directory(None, origin, market) if stage else data
    totals = unfiltered['counts']
    try:
        if sas is None:
            raise RuntimeError('investor connection unavailable')
        emails = sas.session_emails()
        for g in data['groups']:
            for c in g['cards']:
                page = c['page']
                c['unlock_open'] = bool(sas.gate_open(page))
                c['has_access'] = c['unlock_open'] and (
                    any(sas.has_access(page, e) for e in emails) or sas.session_link_for(page) is not None)
    except Exception:              # investor connection unavailable: public facts only
        price = None
        for g in data['groups']:
            for c in g['cards']:
                c['unlock_open'] = c['has_access'] = False
    any_unlock = any(c['unlock_open'] for g in data['groups'] for c in g['cards'])
    market_label = next((m['full'] for m in data['markets'] if m['value'] == market), '')
    return render_template('startup/directory.html', data=data, totals=totals, price_cents=price,
                           any_unlock=any_unlock, any_sdva=any_sdva, market=market, market_label=market_label,
                           origin_counts=data['origin_counts'], q='', page_total=page_total, **common)


@startup_bp.route('/startup/<slug>')
def public_page(slug):
    _gate()
    from app.services import startup_page_service as sps
    page = _published_or_404(slug, 'startup.public_page')
    sps.record_visit(page, request, view='public', user=current_user)
    resp, status = render_page(page, sps.public_context(page))
    return resp, status


@startup_bp.route('/startup/<slug>/logo')
def page_logo(slug):
    _gate()
    from app.services import founder_feature
    from app.services import founder_ventures
    from app.services import startup_page_service as sps
    page, moved = sps.resolve_slug(slug)
    if page is None or not page.logo_path:
        abort(404)
    if not sps.is_public(page):
        # The founders see their own logo in the preview before publishing.
        v = sps._venture(page)
        if not (founder_feature.is_enabled(current_user)
                and founder_ventures.get_member(v, getattr(current_user, 'id', None)) is not None):
            abort(404)
    folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
    path = os.path.join(folder, page.logo_path)
    if not os.path.isfile(path):
        abort(404)
    resp = send_from_directory(os.path.dirname(os.path.abspath(path)), os.path.basename(path), mimetype='image/png')
    resp.headers['Cache-Control'] = 'public, max-age=3600'
    return resp


@startup_bp.route('/startup/<slug>/request', methods=['POST'])
def page_request(slug):
    _gate()
    from app.services import startup_page_service as sps
    page, moved = sps.resolve_slug(slug)
    if page is None or not sps.is_public(page):
        return jsonify({'error': 'Not found.'}), 404
    from app.services import sdva_service
    if sdva_service.owned_by_simisi(page):         # SDVA venture for sale: no founders to introduce
        return jsonify({'error': 'This venture is offered for sale by SimiSI. Use "Buy this venture" on the '
                                 'page.'}), 409
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form.to_dict()
    for key in ('website', 'kind', 'name', 'email', 'firm', 'message'):
        if data.get(key) is not None and not isinstance(data.get(key), str):
            return jsonify({'error': 'Each field must be text.'}), 400
    if (data.get('website') or '').strip():          # honeypot: quietly accept, store nothing
        return jsonify({'ok': True, 'message': 'Thank you. Your request was sent to the founders.'})
    limited = sps.rate_limited(request, page)
    if limited == 'page':
        return jsonify({'error': 'This page has received many requests in the last hour. '
                                 'Please try again later.'}), 429
    if limited:
        return jsonify({'error': 'Too many requests from this connection. Please try again in an hour.'}), 429
    try:
        out = sps.submit_request(page, data, request)
    except sps.PageError as exc:
        return jsonify({'error': str(exc)}), 400
    return jsonify({'ok': True, 'kind': out['kind'],
                    'message': 'Thank you. Your request was sent to the founders of %s. They will reply '
                               'directly if they want to take it further.' % page.name})
