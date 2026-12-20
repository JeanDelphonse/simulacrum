"""SDVA routes: the admin console, the concept-test page and the buyer flow."""
from __future__ import annotations

import logging
import re
from functools import wraps
from urllib.parse import urlsplit

from flask import (Response, abort, current_app, jsonify, redirect, render_template, request,
                   stream_with_context, url_for)
from flask_login import current_user, login_required

from app.blueprints.sdva import sdva_bp
from app.extensions import db

logger = logging.getLogger(__name__)


def _same_origin() -> bool:
    src = request.headers.get('Origin') or request.headers.get('Referer')
    if not src:
        return True
    if src == 'null':
        return False
    return urlsplit(src).netloc.lower() == (request.host or '').lower()


def admin_api(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not getattr(current_user, 'is_admin', False):
            return jsonify({'error': 'Admin access required'}), 403
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and not _same_origin():
            return jsonify({'error': 'refused', 'message': 'Cross-site request refused.'}), 403
        return f(*args, **kwargs)
    return decorated


def admin_only(f):
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not getattr(current_user, 'is_admin', False):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def _err(message, code=400):
    return jsonify({'error': 'refused', 'message': str(message)}), code


def _data() -> dict:
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else request.form.to_dict()


def _run_or_404(run_id):
    from app.services import sdva_service as ss
    run = ss.get_run(run_id)
    if run is None:
        abort(404)
    return run


# ---------------------------------------------------------------------------
# Admin pages
# ---------------------------------------------------------------------------

TABS = (('runs', 'Runs'), ('picks', 'Daily picks'), ('settings', 'Settings'), ('portfolio', 'Portfolio'))


@sdva_bp.route('/admin/sdva')
@admin_only
def admin_page():
    from app.services import sdva_config, sdva_picks_service as sps, sdva_service as ss
    tab = request.args.get('tab', 'runs')
    tab = tab if tab in dict(TABS) else 'runs'
    picks = {}
    if tab == 'picks':
        picks = {'days': sps.admin_days(), 'today': sps.local_today(), 'budget': sps.budget_usd(),
                 'eligible': len(sps.eligible_rows()), 'per_day': sdva_config.get('sdva_picks_per_day'),
                 'run_at': sdva_config.get('sdva_picks_run_at'), 'tz': sdva_config.get('sdva_picks_tz'),
                 'unreviewed': sdva_config.get('sdva_picks_publish_unreviewed') == 'on',
                 'shows': sps.shows_publicly}
    return render_template('admin/sdva.html', tab=tab, tabs=TABS, runs=ss.runs(), picks=picks,
                           status_labels=ss.STATUS_LABELS, step_labels=ss.STEP_LABELS, tier_labels=ss.TIER_LABELS,
                           settings=sdva_config.spec_rows(), portfolio=ss.portfolio(),
                           budget=sdva_config.get('sdva_budget_usd'), areas=sdva_config.get('sdva_areas'),
                           locations=sdva_config.get('sdva_locations'),
                           max_concurrent=sdva_config.get('sdva_max_concurrent'), executing=ss.executing_count(),
                           sales_open=sdva_config.sales_open(), money=ss.money)


@sdva_bp.route('/admin/sdva/run/<run_id>')
@admin_only
def admin_run(run_id):
    from app.services import sdva_service as ss
    run = _run_or_404(run_id)
    return render_template('admin/sdva_run.html', run=run, snap=ss.snapshot(run), methods=ss.METHOD_LABELS,
                           tier_labels=ss.TIER_LABELS)


@sdva_bp.route('/admin/sdva/run/<run_id>/artifact/<kind>')
@admin_only
def admin_artifact(run_id, kind):
    from app.services import founder_evaluation_service as fes
    from app.services import sdva_service as ss
    from app.services.founder_intake_service import artifact_text
    run = _run_or_404(run_id)
    v = ss.venture_of(run)
    a = next((x for x in fes.current_artifacts(v) if x.kind == kind), None) if v else None
    if a is None:
        abort(404)
    return Response(artifact_text(a) or '', mimetype='text/plain; charset=utf-8')


@sdva_bp.route('/admin/sdva/run/<run_id>/preview')
@admin_only
def admin_preview(run_id):
    """The startup page as it is (draft, unlisted or live): admins only."""
    from app.blueprints.startup.routes import render_page
    from app.models.founder import StartupPage
    from app.services import startup_page_service as sps
    run = _run_or_404(run_id)
    page = StartupPage.query.filter_by(venture_id=run.venture_id).first() if run.venture_id else None
    if page is None:
        abort(404)
    resp, status = render_page(page, sps.public_context(page), preview=True)
    return resp, status


@sdva_bp.route('/admin/sdva/run/<run_id>/logo')
@admin_only
def admin_logo(run_id):
    """The venture's logo for the run page, published or not: admins only."""
    import os
    from flask import send_file
    from app.models.founder import StartupPage
    from app.services import sdva_service as ss
    run = _run_or_404(run_id)
    page = StartupPage.query.filter_by(venture_id=run.venture_id).first() if run.venture_id else None
    path = ss.logo_file(page)
    if not path:
        abort(404)
    resp = send_file(os.path.abspath(path), mimetype='image/png')
    resp.headers['Cache-Control'] = 'private, no-cache'
    return resp


# ---------------------------------------------------------------------------
# Admin API
# ---------------------------------------------------------------------------

def _act(fn):
    from app.services import sdva_config, sdva_service as ss
    try:
        return fn()
    except ss.SdvaError as exc:
        db.session.rollback()
        return _err(exc, exc.status)
    except sdva_config.SdvaConfigError as exc:
        db.session.rollback()
        return _err(exc, 400)


@sdva_bp.route('/admin/sdva/api/runs', methods=['POST'])
@admin_api
def api_start():
    from app.services import sdva_service as ss
    d = _data()

    def go():
        run = ss.start(current_user, d.get('area'), d.get('location'))
        return jsonify({'ok': True, 'run_id': run.id, 'url': url_for('sdva.admin_run', run_id=run.id)})
    return _act(go)


@sdva_bp.route('/admin/sdva/api/run/<run_id>')
@admin_api
def api_snapshot(run_id):
    from app.services import sdva_service as ss
    return jsonify(ss.snapshot(_run_or_404(run_id)))


@sdva_bp.route('/admin/sdva/run/<run_id>/stream')
@admin_api
def api_stream(run_id):
    from app.services import sdva_service as ss
    _run_or_404(run_id)
    try:
        after = int(request.args.get('after') or request.headers.get('Last-Event-ID') or 0)
    except ValueError:
        after = 0
    return Response(stream_with_context(ss.stream(run_id, after)), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@sdva_bp.route('/admin/sdva/api/run/<run_id>/<action>', methods=['POST'])
@admin_api
def api_control(run_id, action):
    from app.services import sdva_service as ss
    run = _run_or_404(run_id)
    d = _data()

    def go():
        if action == 'pause':
            ss.pause(run, current_user)
        elif action == 'resume':
            ss.resume(run, current_user)
        elif action == 'cancel':
            ss.cancel(run, current_user, d.get('reason') or '')
        elif action == 'evidence':
            ss.record_evidence(run, current_user, d.get('kill_rule_id'), d.get('sample_size'), d.get('successes'),
                               d.get('result'), d.get('source'), d.get('observed_on'),
                               supersedes_id=d.get('supersedes_id') or None,
                               close=str(d.get('close', '1')).lower() in ('1', 'true', 'yes', 'on'))
        elif action == 'close_test':
            from app.models.sdva import SdvaKillRule
            rule = db.session.get(SdvaKillRule, d.get('kill_rule_id') or '-')
            if rule is None or rule.sdva_run_id != run.id or rule.method != 'landing_page' or rule.status != 'locked':
                raise ss.SdvaError('Pick the open landing-page test.', 400)
            if not ss.close_landing(rule, actor=current_user, reason='closed by an admin'):
                raise ss.SdvaError('This test is already closed.')
        elif action == 'verdict':
            ss.override_verdict(run, current_user, d.get('verdict'), d.get('reason'))
        elif action == 'logo':
            ss.regenerate_logo(run, current_user)
        elif action == 'financial_model':
            ss.add_financial_model(run, current_user)
        elif action == 'reopen':
            ss.reopen(run, current_user, d.get('mode'), d.get('reason'), assumption_id=d.get('assumption_id'),
                      method=d.get('method'), add_budget_usd=d.get('add_budget_usd'))
        else:
            abort(404)
        return jsonify({'ok': True, 'snapshot': ss.snapshot(ss.get_run(run_id))})
    return _act(go)


@sdva_bp.route('/admin/sdva/api/approval/<approval_id>', methods=['POST'])
@admin_api
def api_approval(approval_id):
    from app.models.sdva import SdvaApproval
    from app.services import sdva_service as ss
    ap = db.session.get(SdvaApproval, approval_id)
    if ap is None:
        abort(404)
    d = _data()
    action = d.get('action')
    if action not in ('approve', 'reject'):
        return _err('Choose approve or reject.')

    def go():
        publish = None
        if ap.kind == 'publish':        # price and stake come from Settings -> Sale
            publish = {'visibility': d.get('visibility') or 'listed', 'name': d.get('name')}
        out = ss.decide(ap, action == 'approve', current_user, d.get('note') or '', publish=publish)
        return jsonify(dict(out, snapshot=ss.snapshot(ss.get_run(ap.sdva_run_id))))
    try:
        return _act(go)
    except ValueError:
        return _err('The price must be a number.')


@sdva_bp.route('/admin/sdva/api/kill_rule/<rule_id>/override', methods=['POST'])
@admin_api
def api_rule_override(rule_id):
    from app.models.sdva import SdvaKillRule
    from app.services import sdva_service as ss
    rule = db.session.get(SdvaKillRule, rule_id)
    if rule is None:
        abort(404)
    d = _data()

    def go():
        ss.override_kill_rule(rule, current_user, d.get('reason'), d.get('min_sample'), d.get('kill_below_pct'),
                              d.get('persevere_at_pct'))
        return jsonify({'ok': True, 'snapshot': ss.snapshot(ss.get_run(rule.sdva_run_id))})
    return _act(go)


@sdva_bp.route('/admin/sdva/api/listing/<listing_id>', methods=['POST'])
@admin_api
def api_listing(listing_id):
    from app.models.sdva import SdvaListing
    from app.services import sdva_service as ss
    listing = db.session.get(SdvaListing, listing_id)
    if listing is None:
        abort(404)
    d = _data()

    def go():
        # Price and stake are not per listing: every unsold venture follows Settings -> Sale.
        ss.update_listing(listing, current_user, visibility=d.get('visibility') or None,
                          withdraw=bool(d.get('withdraw')))
        return jsonify({'ok': True})
    return _act(go)


@sdva_bp.route('/admin/sdva/api/transfer/<transfer_id>', methods=['POST'])
@admin_api
def api_transfer(transfer_id):
    from app.models.sdva import SdvaTransfer
    from app.services import sdva_service as ss
    t = db.session.get(SdvaTransfer, transfer_id)
    if t is None:
        abort(404)
    d = _data()

    def go():
        ss.update_transfer(t, current_user, incorporation_status=d.get('incorporation_status') or None,
                           stake_instrument=d.get('stake_instrument'), stake_issued_on=d.get('stake_issued_on'),
                           note=d.get('note'))
        return jsonify({'ok': True})
    return _act(go)


def _picks_act(fn):
    from app.services import sdva_picks_service as sps
    try:
        return fn()
    except sps.PicksError as exc:
        db.session.rollback()
        return _err(exc, exc.status)


@sdva_bp.route('/admin/sdva/api/pick/<pick_id>', methods=['POST'])
@admin_api
def api_pick(pick_id):
    """Edit, approve or reject one daily pick (action: save | approve | reject | rerun)."""
    from app.models.sdva import SdvaDailyPick
    from app.services import sdva_picks_service as sps
    pick = db.session.get(SdvaDailyPick, pick_id)
    if pick is None:
        abort(404)
    d = _data()
    action = d.get('action')

    def go():
        if action == 'rerun':
            sps.rerun_pick(pick, current_user)
            return jsonify({'ok': True, 'message': 'Research started; reload in a minute or two.'})
        fields = d.get('fields') if isinstance(d.get('fields'), dict) else {}
        sps.review(pick, current_user, action, fields)
        return jsonify({'ok': True, 'pick': sps.as_json(pick)})
    return _picks_act(go)


@sdva_bp.route('/admin/sdva/api/picks/run', methods=['POST'])
@admin_api
def api_picks_run():
    from app.services import sdva_picks_service as sps

    def go():
        sps.run_now(current_user)
        return jsonify({'ok': True, 'message': 'Started. Reload in a few minutes.'})
    return _picks_act(go)


@sdva_bp.route('/admin/sdva/api/settings', methods=['POST'])
@admin_api
def api_settings():
    from app.services import sdva_config
    d = _data()
    changes = d.get('changes') if isinstance(d.get('changes'), dict) else d
    if not changes:
        return _err('Nothing to save.')

    def go():
        saved = {}
        for k, v in changes.items():
            if not str(k).startswith(sdva_config.PREFIX):
                raise sdva_config.SdvaConfigError('%s is not an SDVA setting.' % k)
            if sdva_config.get(k) == sdva_config._validate(k, v):
                continue
            saved[k] = sdva_config.set(k, v, current_user.id)
        return jsonify({'ok': True, 'saved': saved})

    def guarded():
        try:
            return go()
        except KeyError as exc:
            return _err('Unknown setting %s.' % exc)
    return _act(guarded)


# ---------------------------------------------------------------------------
# Concept-test landing page (public)
# ---------------------------------------------------------------------------

_BOT_RE = re.compile(r'bot|crawl|spider|slurp|preview|facebookexternalhit|embedly|headless|python-requests|curl/',
                     re.I)


@sdva_bp.route('/try/<token>', methods=['GET', 'POST'])
def landing(token):
    from app.services import sdva_config, sdva_service as ss
    rule = ss.rule_for_token(token)
    if rule is None:
        abort(404)
    is_open = ss.landing_open(rule)
    vh = ss.visitor_hash(request)
    state = None
    if request.method == 'POST':
        if not is_open:
            state = 'closed'
        elif (request.form.get('website') or '').strip():          # honeypot
            state = 'thanks'
        else:
            state = 'thanks' if ss.landing_signup(rule, vh, request.form.get('email')) else 'bad_email'
    elif is_open and not _BOT_RE.search(request.headers.get('User-Agent') or ''):
        ss.landing_visit(rule, vh)          # crawlers and link previews are not visitors
    resp = render_template('sdva/landing.html', c=rule.test_content or {}, token=token, is_open=is_open,
                           state=state, retention_days=sdva_config.get('sdva_retention_days'))
    return resp, 200, {'X-Robots-Tag': 'noindex', 'Cache-Control': 'no-store'}


# ---------------------------------------------------------------------------
# Buyer flow
# ---------------------------------------------------------------------------

def _listing_or_404(listing_id):
    from app.models.sdva import SdvaListing
    from app.services import founder_feature
    if not founder_feature.public_pages_enabled():
        abort(404)
    listing = db.session.get(SdvaListing, listing_id)
    if listing is None or listing.visibility != 'listed':
        abort(404)
    return listing


@sdva_bp.route('/founder/buy/<listing_id>', methods=['GET', 'POST'])
@login_required
def buy(listing_id):
    from app.models.founder import FounderVenture, StartupPage
    from app.services import sdva_service as ss
    listing = _listing_or_404(listing_id)
    venture = db.session.get(FounderVenture, listing.venture_id)
    page = db.session.get(StartupPage, listing.startup_page_id)
    error = ss.buy_refusal(listing, current_user)
    if request.method == 'POST' and not error:
        from flask import session as flask_session
        from app.services import ventures_service as vs
        ref = flask_session.get(vs.SESSION_KEY) or {}
        ref = ref if ref.get('venture_id') == listing.venture_id else {}
        try:
            url = ss.start_purchase(
                listing, current_user, request.form.get('accept') == 'yes',
                success_url=url_for('sdva.buy_done', listing_id=listing.id, _external=True),
                cancel_url=url_for('sdva.buy', listing_id=listing.id, cancelled=1, _external=True), ref=ref)
            return redirect(url, code=303)
        except ss.SdvaError as exc:
            db.session.rollback()
            error = str(exc)
        except Exception as exc:
            db.session.rollback()
            logger.error('sdva checkout failed for %s: %s', listing.id, exc)
            error = 'Payments are not available right now. Please try again later.'
    return render_template('sdva/buy.html', listing=listing, venture=venture, page=page, error=error,
                           agreement=ss.agreement_text(listing), version=ss.agreement_version(),
                           price=ss.money(ss.sale_price_cents(listing)), stake_pct=ss.sale_stake_pct(listing),
                           sold=listing.status == 'sold',
                           cancelled=bool(request.args.get('cancelled')),
                           tier_label=ss.TIER_LABELS.get(listing.evidence_tier, listing.evidence_tier))


@sdva_bp.route('/founder/buy/<listing_id>/done')
@login_required
def buy_done(listing_id):
    """After checkout. Ownership is granted only by the verified Stripe webhook
    (payments routes -> sdva_service.fulfil); this page just waits for it."""
    from app.models.sdva import SdvaTransfer
    listing = _listing_or_404(listing_id)
    t = SdvaTransfer.query.filter_by(listing_id=listing.id, buyer_user_id=current_user.id,
                                     status='transferred').first()
    if t is not None:
        return redirect('/founder/v/%s' % t.venture_id)
    return render_template('sdva/buy_pending.html', listing=listing)
