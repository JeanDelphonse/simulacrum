import time
import logging
from datetime import datetime
from flask import render_template, redirect, url_for, jsonify, request, send_from_directory, current_app, make_response
from flask_login import current_user, login_required
from app.blueprints.pages import pages_bp
from app.extensions import db
from utils.id_gen import generate_id

logger = logging.getLogger(__name__)

def _cycle_steps_for(cycle) -> list:
    """Self-serve to-do steps for a cycle, as a list of strings.

    Parsed here rather than injected raw into the template's inline JS, so the
    GCC can hand it to |tojson. Both GCC render paths (owner and advisor) use
    this so the to-do list does not silently differ between them.
    """
    if not cycle or not getattr(cycle, 'cycle_steps', None):
        return []
    from app.services.email_service import _parse_cycle_steps
    return _parse_cycle_steps(cycle.cycle_steps)


# ── Landing page cache (avoids DB queries on every unauthenticated hit) ──────
_landing_cache = {'data': None, 'ts': 0.0}
_LANDING_TTL   = 300  # 5 minutes


def _get_landing_data():
    now = time.monotonic()
    if _landing_cache['data'] and now - _landing_cache['ts'] < _LANDING_TTL:
        return _landing_cache['data']

    from app.extensions import db as _db
    from app.models.feedback import UserFeedback
    from app.models.simulation import Simulation as _Sim
    from sqlalchemy import func as _func

    testimonials = UserFeedback.query.filter_by(status='approved').order_by(
        UserFeedback.is_featured.desc(),
        UserFeedback.display_order.asc(),
        UserFeedback.approved_at.desc(),
    ).limit(50).all()
    avg_row = _db.session.query(_func.avg(UserFeedback.star_rating)).filter_by(status='approved').scalar()
    data = {
        'testimonials': [t.to_public_dict() for t in testimonials],
        'trust_stats': {
            'avg_rating':        round(float(avg_row or 0), 1),
            'total_simulations': _Sim.query.count(),
            'approved_count':    len(testimonials),
        },
    }
    _landing_cache['data'] = data
    _landing_cache['ts']   = now
    return data


@pages_bp.route('/sitemap.xml')
def sitemap():
    """The curated static sitemap with every public bio page appended.

    static/sitemap.xml stays the hand-maintained part -- the marketing and legal
    URLs, with their own priorities. The bio pages cannot live there because they
    come and go with the members, so they are injected before the closing tag on
    each request.

    Inclusion is decided by bio_seo.is_indexable, the same gate the page itself
    uses for its robots tag, so the sitemap never advertises a URL that then
    tells the crawler to go away. If the query fails the static file is served
    unchanged rather than nothing at all.
    """
    import os as _os
    from flask import Response
    from xml.sax.saxutils import escape as _xesc

    path = _os.path.join(current_app.static_folder, 'sitemap.xml')
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            base = fh.read()
    except OSError:
        logger.warning('sitemap: static base unreadable at %s', path)
        return Response('', mimetype='application/xml', status=404)

    try:
        from app.services import bio_seo
        root = bio_seo.canonical_origin(request.url_root)
        rows = []
        for bio in bio_seo.indexable_bios():
            loc = _xesc(bio_seo.bio_url(root, bio['slug']))
            parts = ['  <url>', '    <loc>' + loc + '</loc>']
            if bio['updated_at']:
                parts.append('    <lastmod>'
                             + bio['updated_at'].strftime('%Y-%m-%d')
                             + '</lastmod>')
            parts.append('    <changefreq>weekly</changefreq>')
            parts.append('    <priority>0.7</priority>')
            parts.append('  </url>')
            rows.append('\n'.join(parts))
        if rows:
            block = ('\n' + '  <!-- Public bio pages -->' + '\n'
                     + '\n'.join(rows) + '\n')
            base = base.replace('</urlset>', block + '</urlset>')
    except Exception:
        logger.warning('sitemap: could not append bio pages', exc_info=True)

    # Careers: every open role in config/jobs.json, so the sitemap follows the postings.
    try:
        from app.services import bio_seo, careers_service
        root = bio_seo.canonical_origin(request.url_root)
        rows = ['  <url>\n    <loc>%s</loc>\n    <changefreq>weekly</changefreq>\n    <priority>0.6</priority>\n  </url>'
                % _xesc('%s/careers/%s' % (root, j['slug'])) for j in careers_service.list_jobs() if j.get('slug')]
        if rows:
            base = base.replace('</urlset>', '\n  <!-- Open roles -->\n' + '\n'.join(rows) + '\n</urlset>')
    except Exception:
        logger.warning('sitemap: could not append careers', exc_info=True)

    # The Journal: published posts only (drafts and removed posts serve noindex).
    try:
        from app.models.blog import BlogPost
        from app.services import bio_seo
        root = bio_seo.canonical_origin(request.url_root)
        rows = []
        for post in (BlogPost.query.filter(BlogPost.status == BlogPost.STATUS_PUBLISHED)
                     .order_by(BlogPost.published_at.desc()).limit(5000).all()):
            parts = ['  <url>', '    <loc>' + _xesc('%s/blog/%s' % (root, post.slug)) + '</loc>']
            stamp = post.updated_at or post.published_at
            if stamp:
                parts.append('    <lastmod>' + stamp.strftime('%Y-%m-%d') + '</lastmod>')
            parts += ['    <changefreq>monthly</changefreq>', '    <priority>0.6</priority>', '  </url>']
            rows.append('\n'.join(parts))
        if rows:
            base = base.replace('</urlset>', '\n  <!-- Journal posts -->\n' + '\n'.join(rows) + '\n</urlset>')
    except Exception:
        logger.warning('sitemap: could not append journal posts', exc_info=True)

    # Founder Track intro: public only while the track is fully on (/founder 404s otherwise).
    try:
        from app.services import bio_seo, founder_feature
        if founder_feature.mode() == 'on':
            root = bio_seo.canonical_origin(request.url_root)
            base = base.replace('</urlset>', '\n  <!-- Founder Track -->\n  <url>\n    <loc>%s/founder</loc>\n'
                                '    <changefreq>monthly</changefreq>\n    <priority>0.7</priority>\n  </url>\n</urlset>'
                                % _xesc(root))
    except Exception:
        logger.warning('sitemap: could not append the founder intro', exc_info=True)

    # Founder Track: the investor directory, once at least one startup is listed in it.
    try:
        from app.services import bio_seo, founder_feature
        if founder_feature.public_pages_enabled():
            from app.services import startup_page_service as _sps
            if _sps.directory_pages():
                root = bio_seo.canonical_origin(request.url_root)
                base = base.replace('</urlset>', '\n  <!-- Startup directory -->\n  <url>\n    <loc>%s/startups</loc>\n'
                                    '    <changefreq>daily</changefreq>\n    <priority>0.7</priority>\n  </url>\n</urlset>'
                                    % _xesc(root))
    except Exception:
        logger.warning('sitemap: could not append the startup directory', exc_info=True)

    # SDVA ventures for sale (/ventures), while the startup pages are public.
    try:
        from app.services import bio_seo, founder_feature
        if founder_feature.public_pages_enabled():
            root = bio_seo.canonical_origin(request.url_root)
            base = base.replace('</urlset>', '\n  <!-- Ventures for sale -->\n  <url>\n    <loc>%s/ventures</loc>\n'
                                '    <changefreq>daily</changefreq>\n    <priority>0.7</priority>\n  </url>\n</urlset>'
                                % _xesc(root))
    except Exception:
        logger.warning('sitemap: could not append /ventures', exc_info=True)

    # Founder Track: published public startup pages (none while the switch is off).
    try:
        from app.services import founder_feature
        if founder_feature.public_pages_enabled():
            from app.models.founder import StartupPage
            from app.services import bio_seo
            root = bio_seo.canonical_origin(request.url_root)
            rows = []
            for sp in (StartupPage.query.filter_by(status='published', name_check='clear')
                       .order_by(StartupPage.published_at).limit(5000).all()):
                parts = ['  <url>', '    <loc>' + _xesc('%s/startup/%s' % (root, sp.slug)) + '</loc>']
                if sp.updated_at:
                    parts.append('    <lastmod>' + sp.updated_at.strftime('%Y-%m-%d') + '</lastmod>')
                parts += ['    <changefreq>weekly</changefreq>', '    <priority>0.6</priority>', '  </url>']
                rows.append('\n'.join(parts))
            if rows:
                base = base.replace('</urlset>', '\n  <!-- Public startup pages -->\n' + '\n'.join(rows)
                                    + '\n</urlset>')
    except Exception:
        logger.warning('sitemap: could not append startup pages', exc_info=True)

    return Response(base, mimetype='application/xml')


# ── Site icons ──────────────────────────────────────────────────────────────
# Browsers request /favicon.ico from the web root on their own, and iOS asks for
# /apple-touch-icon.png (and the -precomposed variant) at the root when it wants
# a home-screen icon, both regardless of any <link> tag. Serving only from
# /static/icons/ would leave those root hits 404-ing in the logs and let an old
# cached icon survive, so the root paths are answered here too.
_ICON_MAX_AGE = 60 * 60 * 24 * 30      # 30 days; the ?v= query busts it


def _send_icon(filename, mimetype):
    from flask import send_from_directory
    import os as _os
    resp = send_from_directory(
        _os.path.join(current_app.static_folder, 'icons'), filename,
        mimetype=mimetype,
    )
    resp.headers['Cache-Control'] = 'public, max-age=%d' % _ICON_MAX_AGE
    return resp


@pages_bp.route('/favicon.ico')
def favicon():
    return _send_icon('favicon.ico', 'image/x-icon')


@pages_bp.route('/apple-touch-icon.png')
@pages_bp.route('/apple-touch-icon-precomposed.png')
def apple_touch_icon():
    return _send_icon('apple-touch-icon.png', 'image/png')


@pages_bp.route('/site.webmanifest')
def site_webmanifest():
    """Minimal manifest, so the 512px icon has somewhere to be used.

    Android and Chrome only reach that size through a manifest; a bare <link
    rel="icon" sizes="512x512"> is ignored there. Deliberately minimal: name,
    icons and colours only. Without a service worker this adds no install
    prompt or offline behaviour — it just tells the OS which artwork to use if
    someone saves the site to their home screen.
    """
    from flask import jsonify
    static = request.url_root.rstrip('/') + '/static/icons/'
    resp = jsonify({
        'name': 'SimiSI',
        'short_name': 'SimiSI',
        'icons': [
            {'src': static + 'favicon-32.png', 'sizes': '32x32', 'type': 'image/png'},
            {'src': static + 'apple-touch-icon.png', 'sizes': '180x180',
             'type': 'image/png'},
            {'src': static + 'simulacrum-icon-512.png', 'sizes': '512x512',
             'type': 'image/png'},
        ],
        'theme_color': '#0D1B3E',
        'background_color': '#0D1B3E',
        'display': 'standalone',
        'start_url': '/',
    })
    resp.headers['Content-Type'] = 'application/manifest+json'
    return resp


@pages_bp.route('/robots.txt')
def robots():
    """Point crawlers at the sitemap and keep them out of the signed-in app.

    There was no robots.txt at all, which left the sitemap undiscoverable short
    of manual submission and the authenticated surface open to crawl attempts.
    """
    from flask import Response
    from app.services import bio_seo
    root = bio_seo.canonical_origin(request.url_root)
    lines = [
        'User-agent: *',
        'Allow: /',
        '',
        '# The signed-in application: nothing here is a public document.',
        'Disallow: /dashboard',
        'Disallow: /settings',
        'Disallow: /simulations/',
        'Disallow: /admin',
        'Disallow: /api/',
        'Disallow: /onboarding',
        'Disallow: /sme',
        'Disallow: /partners/clients/',
        '',
        '# Owner-only and single-use URLs.',
        'Disallow: /u/*/edit',
        'Disallow: /share/',
        'Disallow: /outreach/',
        'Disallow: /verify/',
        'Disallow: /forgot-password',
        '',
        '# Filtered views of the directory duplicate the canonical listing.',
        'Disallow: /explore?*',
        '',
        '# Founder Track: private investor links, sign-in links and the founder app.',
        'Disallow: /startup/*/i/',
        'Disallow: /startup/*/signin/',
        'Disallow: /founder/',
        '',
        'Sitemap: ' + root + '/sitemap.xml',
        '',
    ]
    return Response('\n'.join(lines), mimetype='text/plain')


@pages_bp.route('/ping')
def ping():
    """Lightweight keepalive — no DB queries. Hit by cron to keep Passenger warm."""
    return jsonify({'ok': True}), 200


def _get_recent_bio_pages(limit: int = 8) -> list:
    """FR-SOC-08: Most recently published bio pages for the landing sidebar."""
    try:
        from app.models.bio_page import BioPage
        from app.models.profile import UserProfile as _UP
        from sqlalchemy import func as _func
        # Order by published_at when available, fall back to created_at
        from app.services.bio_service import listed_bio_pages_query
        order_col = _func.coalesce(BioPage.published_at, BioPage.created_at)
        rows = listed_bio_pages_query().order_by(order_col.desc()).limit(limit).all()
        return [
            {
                'slug': p.username,
                'display_name': p.display_name or '',
                'tagline': (p.tagline or '')[:80],
                'avatar_path': p.avatar_path or '',
                'like_count': getattr(bp, 'like_count', 0) or 0,
            }
            for bp, p in rows
        ]
    except Exception as _e:
        logger.warning('_get_recent_bio_pages failed: %s', _e)
        return []


def _get_recent_startups(limit: int = 8) -> list:
    """Startups listed in the investor directory (/startups), newest first, for
    the home page and /founder. Same gate as the directory: public startup pages
    on, page published and name-cleared, founders opted in. Public facts only.
    Founders' ventures only: an SDVA venture SimiSI still owns stays on /startups;
    once a founder buys it, it is theirs and shows here."""
    try:
        from app.services import founder_feature
        if not founder_feature.public_pages_enabled():
            return []
        from app.services import startup_page_service as sps
        out = []
        for page in sps.directory_pages():
            if not sps.is_public(page):
                continue
            if getattr(page, 'origin', None) == 'sdva':
                from app.services import sdva_service
                if sdva_service.owned_by_simisi(page):
                    continue
            stage = page.stage or getattr(sps._venture(page), 'stage', None)
            out.append({'slug': page.slug, 'name': page.name, 'logo': bool(page.logo_path),
                        'stage_label': sps.STAGE_LABELS.get(stage, '')})
            if len(out) >= limit:
                break
        return out
    except Exception as _e:
        logger.warning('_get_recent_startups failed: %s', _e)
        return []


def _get_hero_cards(limit: int = 4) -> list:
    """4 randomly selected published users with at least one simulation."""
    import random
    try:
        from app.models.bio_page import BioPage
        from app.models.profile import UserProfile as _UP
        from app.models.simulation import Simulation as _Sim
        from app.blueprints.public.routes import _zone_to_category
        from sqlalchemy import exists
        from app.services.bio_service import listed_bio_pages_query
        rows = listed_bio_pages_query().filter(
            exists().where(_Sim.user_id == BioPage.user_id),
        ).all()
        if len(rows) > limit:
            rows = random.sample(rows, limit)
        cards = []
        for bp, p in rows:
            sim = _Sim.query.filter_by(user_id=bp.user_id).order_by(_Sim.created_at.desc()).first()
            zone = sim.expertise_zone if sim else ''
            cards.append({
                'slug': p.username,
                'display_name': p.display_name or '',
                'tagline': (p.tagline or '')[:120],
                'avatar_path': p.avatar_path or '',
                'like_count': getattr(bp, 'like_count', 0) or 0,
                'category': _zone_to_category(zone),
            })
        return cards
    except Exception as _e:
        logger.warning('_get_hero_cards failed: %s', _e)
        return []


@pages_bp.route('/')
def index():
    from app.services import site_context
    data = _get_landing_data()
    return render_template('landing.html',
                           testimonials=data['testimonials'],
                           pricing=site_context.pricing_context(),
                           partner_pct=_partner_commission_pct(),
                           member_plan_url=_member_plan_url(),
                           playbook_url=current_app.config['PLAYBOOK_URL'])


def _member_plan_url():
    """Where a signed-in member's "See my plan" goes: their most recent resume
    (/resumes/<id>, where a simulation starts), or /resumes to upload one.
    None for visitors (they go to sign-up)."""
    if not current_user.is_authenticated:
        return None
    from app.models.resume import Resume
    latest = (Resume.query.filter_by(user_id=current_user.id)
              .order_by(Resume.created_at.desc(), Resume.id.desc()).first())
    return url_for('pages.resume_detail', resume_id=latest.id) if latest else url_for('pages.resumes_view')


def _partner_commission_pct() -> str:
    """The default partner share (Admin: partner_commission_rate) as a
    percentage for marketing copy, e.g. '20' or '12.5'."""
    from app.models.platform_settings import PlatformSetting
    try:
        pct = float(PlatformSetting.get('partner_commission_rate', '0.20')) * 100
    except (TypeError, ValueError):
        pct = 20.0
    return ('%.1f' % pct).rstrip('0').rstrip('.')


@pages_bp.route('/methodology')
def methodology_page():
    """The five-layer model behind every plan (linked from the home page's
    sample plan). A first version: the layers, their agents and why they run in
    order, from agents.json."""
    from app.services import site_context
    return render_template('marketing/methodology.html', site_layers=site_context.site_layers(),
                           member_plan_url=_member_plan_url())


def _guide_enabled_for_current_user() -> bool:
    """Whether the signed-in visitor may open the SME Console (beta gate)."""
    if not current_user.is_authenticated:
        return False
    try:
        from app.services import guide_service as _gs
        return _gs.is_enabled(current_user)
    except Exception:
        return False


@pages_bp.route('/dashboard')
@login_required
def dashboard():
    from app.models.simulation import Simulation
    from app.models.resume import Resume
    from app.models.collaboration import Collaboration
    from app.models.partner import ReferralPartner
    from app.models.layer6 import Layer6Cycle
    from app.extensions import db as _db
    from sqlalchemy import func
    simulations = Simulation.query.filter_by(user_id=current_user.id).order_by(Simulation.created_at.desc()).all()
    sim_ids = [s.id for s in simulations]
    last_cycle_map = {}
    if sim_ids:
        rows = (
            _db.session.query(Layer6Cycle.simulation_id, func.max(Layer6Cycle.cycle_completed_at))
            .filter(Layer6Cycle.simulation_id.in_(sim_ids))
            .group_by(Layer6Cycle.simulation_id)
            .all()
        )
        last_cycle_map = {row[0]: row[1] for row in rows}
    resumes = Resume.query.filter_by(user_id=current_user.id).order_by(Resume.created_at.desc()).all()
    pending_collabs = Collaboration.query.filter_by(
        invitee_email=current_user.email,
        accepted_at=None,
        revoked_at=None,
    ).all()

    # Partner shortcut card (FR-CTP-10)
    partner = None
    if current_user.is_partner:
        partner = ReferralPartner.query.filter_by(
            user_id=current_user.id, status=ReferralPartner.STATUS_ACTIVE,
        ).first()

    # FR-CTP-09: one-time welcome modal for newly approved partners
    show_partner_welcome = current_user.is_partner and not current_user.partner_welcome_shown
    if show_partner_welcome:
        current_user.partner_welcome_shown = True
        _db.session.commit()

    # SIM-PRD-ORG-001: sponsoring-org banner + what-the-org-can-see transparency.
    org_banner = None
    try:
        from app.services import org_service
        _org = org_service.member_org(current_user.id)
        if _org:
            from app.models.profile import UserProfile as _UP
            _prof = _UP.query.filter_by(user_id=current_user.id).first()
            org_banner = {'name': _org.display_name,
                          'logo_url': _org.white_label_logo_url,
                          'is_admin': _org.admin_user_id == current_user.id,
                          'org_id': _org.id,
                          'hide_cobrand': bool(_prof and _prof.hide_org_cobrand)}
    except Exception:
        pass

    # PRD-SIM-TRANS-001: the employee's transition package, or a pending invite
    # remembered from /transition/join/<token> across sign-up and onboarding.
    transition_banner = None
    try:
        from flask import session as _session
        from app.services import transition_service as _ts
        _seat = _ts.live_seat(current_user.id)
        if _seat is not None:
            transition_banner = {'kind': 'live', 'tier': _ts.tiers()[_seat.tier]['label'],
                                 'expires': _seat.expires_at.strftime('%b %d, %Y')}
        elif _session.get('transition_invite'):
            try:
                _ts.seat_for_token(_session['transition_invite'])
                transition_banner = {'kind': 'invite', 'token': _session['transition_invite']}
            except _ts.TransitionError:
                _session.pop('transition_invite', None)
    except Exception:
        pass

    guide_enabled = False
    try:
        from app.services import guide_service as _gs
        guide_enabled = _gs.is_enabled(current_user)
    except Exception:
        pass

    # Founder Track shortcut: only for members the track is enabled for.
    founder_card = None
    try:
        from app.services import founder_feature as _ff
        if _ff.is_enabled(current_user):
            from app.services import founder_ventures as _fv
            founder_card = {'ventures': _fv.ventures_for_user(current_user.id)}
    except Exception:
        logger.warning('founder shortcut lookup failed', exc_info=True)

    outcome_due = None
    try:
        from app.services import outcome_service as _os
        outcome_due = _os.due(current_user.id)
    except Exception:
        logger.warning('outcome check-in lookup failed', exc_info=True)

    sme_meetings = []
    try:
        from app.services.sme_meeting_service import pending_for_member
        sme_meetings = pending_for_member(current_user.id)
    except Exception:
        logger.warning('meeting request lookup failed', exc_info=True)

    try:
        sources_ctx = _sources_context(current_user.id)
    except Exception:
        logger.warning('sources context failed', exc_info=True)
        sources_ctx = {'linkedin_enabled': False, 'bio_src': {'source': None, 'kind': None, 'note': None, 'ok': {}}}
    return render_template('dashboard/index.html',
                           sme_meetings=sme_meetings,
                           **sources_ctx,
                           guide_enabled=guide_enabled,
                           founder_card=founder_card,
                           outcome_due=outcome_due,
                           transition_banner=transition_banner,
                           simulations=simulations,
                           last_cycle_map=last_cycle_map,
                           resumes=resumes,
                           pending_collabs=pending_collabs,
                           partner=partner,
                           org_banner=org_banner,
                           show_partner_welcome=show_partner_welcome)


@pages_bp.route('/simulations/<sim_id>/delete', methods=['POST'])
@login_required
def simulation_delete(sim_id):
    from app.models.simulation import Simulation
    from app.extensions import db
    sim = Simulation.query.filter_by(id=sim_id, user_id=current_user.id).first_or_404()
    if sim.status == Simulation.STATUS_COMPLETE:
        from flask import abort
        abort(400)
    db.session.delete(sim)
    db.session.commit()
    return redirect(url_for('pages.dashboard'))


@pages_bp.route('/simulations/<sim_id>/confirmed')
@login_required
def simulation_confirmed(sim_id):
    from app.models.simulation import Simulation
    sim = Simulation.query.filter_by(id=sim_id, user_id=current_user.id).first_or_404()
    cents = sim.amount_charged_cents or int(current_app.config.get('SIMULATION_PRICE_CENTS', 69500))
    paid = f'${cents // 100:,}' if cents % 100 == 0 else f'${cents / 100:,.2f}'
    return render_template('simulations/confirmed.html', simulation=sim, payment_amount=paid)


def _simulation_page_access(sim_id):
    """(sim, is_owner, collaboration) for the owner or an accepted collaborator; 403 otherwise."""
    from app.models.simulation import Simulation
    sim = Simulation.query.get_or_404(sim_id)
    from app.models.collaboration import Collaboration
    is_owner = sim.user_id == current_user.id
    is_collab = None if is_owner else Collaboration.query.filter_by(
        simulation_id=sim_id,
        invitee_email=current_user.email,
    ).filter(Collaboration.accepted_at.isnot(None), Collaboration.revoked_at.is_(None)).first()
    if not is_owner and not is_collab:
        from flask import abort
        abort(403)
    return sim, is_owner, is_collab


@pages_bp.route('/simulations/<sim_id>')
@login_required
def simulation_view(sim_id):
    """The member's simulation page (SIMULATION_PAGE_V2_PLAN.md): one view-model,
    stored data only, no model call."""
    sim, is_owner, is_collab = _simulation_page_access(sim_id)

    # Show agent selector for new simulations that haven't confirmed yet.
    # Guard: only intercept owner, complete sim, no cycles started.
    if (is_owner
            and sim.status == sim.STATUS_COMPLETE
            and sim.agent_selection_confirmed_at is None):
        from app.models.layer6 import Layer6Cycle
        has_cycles = Layer6Cycle.query.filter_by(simulation_id=sim_id).first() is not None
        if not has_cycles:
            return redirect(url_for('pages.simulation_setup', sim_id=sim_id))

    from app.services.simulation_page import build_simulation_page
    # After Stripe Checkout the return URL names the layer of the agent to run.
    requested = request.args.get('layer') or request.args.get('run_layer')
    vm = build_simulation_page(sim, current_user, requested_layer=requested, can_edit=is_owner)
    can_refine = is_owner or bool(is_collab and is_collab.permission_level == 'editor')
    return render_template('simulations/detail.html', vm=vm, can_refine=can_refine)


@pages_bp.route('/simulations/<sim_id>/page-state')
@login_required
def simulation_page_state(sim_id):
    """The live parts of the simulation page, re-rendered after a switch, a run or
    while an agent runs: numbers + next step, tabs, each layer's agents sidebar,
    and the agent data the Configure & Run panel reads. Read-only."""
    sim, is_owner, _collab = _simulation_page_access(sim_id)
    from app.services.simulation_page import build_simulation_page
    vm = build_simulation_page(sim, current_user, requested_layer=request.args.get('layer'), can_edit=is_owner)
    sidebars = {}
    for panel in vm['layers']:
        if panel.get('generated'):
            sidebars[panel['layer']] = render_template('simulations/_agents_sidebar.html', vm=vm,
                                                       n=panel['layer'], sb=panel['sidebar'])
    resp = jsonify({
        'numbers_html': render_template('simulations/_numbers.html', vm=vm),
        'tabs_html': render_template('simulations/_layer_tabs.html', vm=vm),
        'sidebars': sidebars,
        'selection': vm['selection'],
        'agents': vm['agents_js'],
        'any_running': vm['any_running'],
    })
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@pages_bp.route('/simulations/<sim_id>/setup')
@login_required
def simulation_setup(sim_id):
    """Agent selector — shown before Cycle 1 and available as ongoing management."""
    from app.models.simulation import Simulation
    sim = Simulation.query.filter_by(id=sim_id, user_id=current_user.id).first_or_404()
    from app.services.agent_selector import get_selector_data, PERSONA_NAMES, _PERSONA_DEFAULTS
    # Use cached descriptions; get_selector_data regenerates automatically when the
    # cache is empty or the resume/expertise-zone inputs changed. Forcing regen here
    # made every /setup load block on a Haiku call.
    selector = get_selector_data(sim)
    edit_mode = sim.agent_selection_confirmed_at is not None
    return render_template(
        'simulations/agent_selector.html',
        selector=selector,
        edit_mode=edit_mode,
        persona_defaults=_PERSONA_DEFAULTS,
    )


@pages_bp.route('/simulations/<sim_id>/income')
@login_required
def simulation_income(sim_id):
    from app.models.simulation import Simulation
    sim = Simulation.query.filter_by(id=sim_id, user_id=current_user.id).first_or_404()
    return render_template('simulations/income.html', simulation=sim)


@pages_bp.route('/settings')
@login_required
def settings_redirect():
    return redirect(url_for('pages.settings_profile'))


@pages_bp.route('/settings/profile')
@login_required
def settings_profile():
    from app.models.profile import UserProfile, SimulationVisibility
    from app.models.resume import Resume
    from app.models.simulation import Simulation
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    resume = Resume.query.filter_by(user_id=current_user.id).order_by(
        Resume.created_at.desc()
    ).first()
    # The bio is written from the readiness source (the chosen one, else the
    # newest with enough detail); show and prefill from that same source.
    from app.services import bio_readiness
    _bio_state = bio_readiness.readiness(current_user.id)
    bio_source = _bio_state.get('source_resume')
    if bio_source:
        resume = Resume.query.get(bio_source['id']) or resume
    has_source_data = (
        resume is not None
        or Simulation.query.filter_by(user_id=current_user.id).first() is not None
    )
    try:
        public_sim = SimulationVisibility.query.filter_by(
            user_id=current_user.id, is_public=True
        ).first() is not None
    except Exception:
        public_sim = False
    completeness_breakdown = {
        'avatar':      bool(profile and profile.avatar_path),
        'tagline':     bool(profile and profile.tagline),
        'bio':         bool(profile and profile.bio),
        'public_sim':  public_sim,
    }
    resume_text = (resume.parsed_text or '').strip() if resume else ''
    # SIM-PRD-SME-002 — 'Your Simi Expert' + opt-out state
    sme_expert = None
    sme_opted_out = bool(profile and getattr(profile, 'sme_opted_out', False))
    try:
        from app.services.sme_console_service import expert_card as _ec
        sme_expert = _ec(profile)
    except Exception:
        sme_expert = None
    return render_template(
        'settings/index.html',
        active_tab='profile',
        profile=profile,
        has_source_data=has_source_data,
        resume_text=resume_text,
        bio_source=bio_source,
        bio_source_kind=_bio_state.get('source'),
        completeness_breakdown=completeness_breakdown,
        sme_expert=sme_expert,
        sme_opted_out=sme_opted_out,
    )


@pages_bp.route('/u/<slug>/edit')
@login_required
def bio_editor(slug: str):
    """Bio page editor — authenticated owner only."""
    from flask import abort
    from app.models.profile import UserProfile
    from app.models.bio_page import BioPage
    profile = UserProfile.query.filter_by(username=slug.lower(), user_id=current_user.id).first()
    if not profile:
        abort(403)
    bio_page = BioPage.query.filter_by(user_id=current_user.id).first()
    from app.services import bio_readiness
    from app.services.bio_quality import HYPE_TERMS
    return render_template(
        'public/bio_editor.html',
        profile=profile,
        bio_page=bio_page,
        slug=slug,
        readiness=bio_readiness.public(bio_readiness.readiness(current_user.id)),
        hype_terms=HYPE_TERMS,
    )


@pages_bp.route('/settings/bio-privacy')
@login_required
def settings_bio_privacy():
    """SIM-PRD-PRIVACY-001 — Private Mode toggle, controls, and access dashboard."""
    from app.models.profile import UserProfile
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    return render_template('settings/index.html', active_tab='bio_privacy', profile=profile)


@pages_bp.route('/settings/visibility')
@login_required
def settings_visibility():
    from app.models.profile import UserProfile
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    if not profile:
        from app.models.profile import UserProfile as UP
        import re as _re
        from utils.id_gen import generate_id as _gen
        from app.extensions import db as _db
        base = _re.sub(r'[^a-z0-9]', '-', current_user.full_name.lower())
        base = _re.sub(r'-+', '-', base).strip('-')[:28] or 'user'
        candidate = base
        n = 1
        while UP.query.filter_by(username=candidate).first():
            candidate = f'{base}-{n}'; n += 1
        profile = UP(id=_gen(), user_id=current_user.id, username=candidate, display_name=current_user.full_name)
        _db.session.add(profile); _db.session.commit()
    return render_template('settings/index.html', active_tab='visibility', profile=profile)


@pages_bp.route('/settings/security')
@login_required
def settings_security():
    from app.models.profile import UserProfile
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    return render_template('settings/index.html', active_tab='security', profile=profile)


@pages_bp.route('/settings/testimonials')
@login_required
def settings_testimonials():
    from app.models.profile import UserProfile
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    return render_template('settings/index.html', active_tab='testimonials', profile=profile)


@pages_bp.route('/settings/my-chats')
@login_required
def settings_my_chats():
    from app.models.profile import UserProfile
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    return render_template('settings/index.html', active_tab='my_chats', profile=profile)


@pages_bp.route('/settings/integrations')
@login_required
def settings_integrations():
    from app.models.profile import UserProfile
    from app.models.integration import UserIntegration
    from app.models.platform_settings import PlatformSetting
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    apollo = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='apollo'
    ).first()
    stripe_int = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='stripe'
    ).first()
    cal_int = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='cal'
    ).first()
    pandadoc_int = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='pandadoc'
    ).first()
    ck_int = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='convertkit'
    ).first()
    kajabi_int = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='kajabi'
    ).first()
    plaid_int = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='plaid'
    ).first()
    alpaca_int = UserIntegration.query.filter_by(
        user_id=current_user.id, provider='alpaca'
    ).first()
    sg_connected = bool(PlatformSetting.get('sendgrid_api_key'))
    linkedin_enabled = PlatformSetting.get('linkedin_integration_enabled') == 'on'

    alpaca_meta = alpaca_int.get_meta() if alpaca_int else {}

    # LinkedIn connection state (profile URL stored on user's resume record)
    from app.models.resume import Resume as _Resume
    linkedin_resume = _Resume.query.filter_by(
        user_id=current_user.id, source='linkedin'
    ).order_by(_Resume.created_at.desc()).first()

    return render_template(
        'settings/index.html',
        active_tab='integrations',
        linkedin_enabled=linkedin_enabled,
        linkedin_resume=linkedin_resume,
        profile=profile,
        apollo=apollo,
        stripe_int=stripe_int,
        cal_int=cal_int,
        pandadoc_int=pandadoc_int,
        ck_int=ck_int,
        kajabi_int=kajabi_int,
        plaid_int=plaid_int,
        alpaca_int=alpaca_int,
        alpaca_paper=alpaca_meta.get('paper', True),
        sg_connected=sg_connected,
        apollo_connected=request.args.get('apollo_connected') == '1',
        apollo_error=request.args.get('apollo_error'),
        stripe_connected=request.args.get('stripe_connected') == '1',
        stripe_error=request.args.get('stripe_error'),
        cal_connected=request.args.get('cal_connected') == '1',
        cal_error=request.args.get('cal_error'),
        pandadoc_connected=request.args.get('pandadoc_connected') == '1',
        pandadoc_error=request.args.get('pandadoc_error'),
        ck_saved=request.args.get('ck_saved') == '1',
        ck_error=request.args.get('ck_error'),
        kajabi_saved=request.args.get('kajabi_saved') == '1',
        kajabi_error=request.args.get('kajabi_error'),
        sg_saved=request.args.get('sg_saved') == '1',
        sg_error=request.args.get('sg_error'),
    )


@pages_bp.route('/settings/notifications')
@login_required
def settings_notifications():
    from app.models.profile import UserProfile
    from app.services.notification_service import get_preferences
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    prefs = get_preferences(current_user.id)
    from app.services import sender_identity
    return render_template(
        'settings/index.html',
        active_tab='notifications',
        profile=profile,
        notif_prefs=prefs,
        postal_address=sender_identity.postal_address(current_user),
    )


@pages_bp.route('/settings/trust-controls')
@login_required
def settings_trust_controls():
    from app.models.profile import UserProfile
    from app.models.simulation import Simulation
    from app.models.layer6 import Layer6Config
    profile = UserProfile.query.filter_by(user_id=current_user.id).first()
    sims = Simulation.query.filter_by(user_id=current_user.id).order_by(
        Simulation.created_at.desc()
    ).limit(10).all()
    configs = {
        c.simulation_id: c
        for c in Layer6Config.query.filter(
            Layer6Config.simulation_id.in_([s.id for s in sims])
        ).all()
    }
    return render_template(
        'settings/index.html',
        active_tab='trust_controls',
        profile=profile,
        trust_sims=sims,
        trust_configs=configs,
    )


@pages_bp.route('/settings/voice')
@login_required
def settings_voice():
    from app.models.user import User
    from datetime import datetime as _dt
    user = User.query.get(current_user.id)

    # Verify Stripe Checkout session on success redirect (webhook fallback)
    session_id = request.args.get('voice_session')
    if session_id and user and not user.voice_training_paid_at:
        try:
            import stripe as _stripe
            _stripe.api_key = current_app.config.get('STRIPE_SECRET_KEY')
            cs = _stripe.checkout.Session.retrieve(session_id)
            if (cs.payment_status == 'paid'
                    and cs.metadata.get('product') == 'voice_training'
                    and str(cs.metadata.get('user_id')) == str(user.id)):
                user.voice_training_paid_at = _dt.utcnow()
                db.session.commit()
        except Exception as _e:
            current_app.logger.warning('Voice session verify failed: %s', _e)

    return render_template(
        'settings/index.html',
        active_tab='voice',
        voice_paid=bool(user and user.voice_training_paid_at),
        voice_trained=bool(user and user.voice_trained_at),
        voice_trained_at=user.voice_trained_at if user else None,
        voice_consent_given=bool(user and user.voice_consent_accepted_at),
        run_video_voice_opt_in=bool(user and getattr(user, 'run_video_voice_opt_in_at', None)),
        run_videos_on=_run_videos_on(),
    )


@pages_bp.route('/settings/videos')
@login_required
def settings_videos():
    from app.models.simulation_video import SimulationVideo
    from app.models.simulation import Simulation

    vids = SimulationVideo.query.filter_by(
        user_id=current_user.id,
    ).order_by(SimulationVideo.created_at.desc()).all()

    video_data = []
    for v in vids:
        sim = Simulation.query.get(v.simulation_id)
        sim_label = (sim.expertise_zone or sim.name) if sim else 'Simulation'
        dur = v.duration_seconds or 0
        video_data.append({
            'id':              v.id,
            'sim_label':       sim_label,
            'simulation_id':   v.simulation_id,
            'format':          v.format,
            'duration_label':  f'{dur // 60}:{dur % 60:02d}' if dur else '',
            'embedded_on_bio': v.embedded_on_bio,
            'status':          v.status,
            'has_video':       bool(v.video_path and v.video_path.endswith('.mp4')),
            'thumbnail_path':  v.thumbnail_path,
            'created_at':      v.created_at.strftime('%b %-d, %Y') if v.created_at else '',
        })

    rv_member = None
    if _run_videos_on():
        from app.services.run_video_data import bio_photo
        from app.services.run_video_lang import choices
        rv_member = {
            'photo': current_user.run_video_photo or 'profile',
            'language': current_user.run_video_language or 'en',
            'languages': choices(),
            'has_bio_photo': bool(bio_photo(current_user.id)),
        }

    return render_template(
        'settings/index.html',
        active_tab='videos',
        video_data=video_data,
        rv_member=rv_member,
    )


@pages_bp.route('/api/simulations/<sim_id>/unlock-layers', methods=['PUT'])
@login_required
def toggle_unlock_layers(sim_id):
    from app.models.simulation import Simulation
    sim = Simulation.query.get_or_404(sim_id)
    if sim.user_id != current_user.id:
        from flask import abort
        abort(403)
    data = request.get_json(force=True) or {}
    sim.unlock_all_layers = bool(data.get('unlock_all_layers', False))
    from app.extensions import db as _db
    _db.session.commit()
    return jsonify({'ok': True, 'unlock_all_layers': sim.unlock_all_layers}), 200


@pages_bp.route('/resumes')
@login_required
def resumes_view():
    from app.models.resume import Resume
    from app.models.platform_settings import PlatformSetting
    resumes = Resume.query.filter_by(user_id=current_user.id).order_by(Resume.created_at.desc()).all()
    return render_template('resumes/list.html', resumes=resumes, **_sources_context(current_user.id))


def _sources_context(user_id) -> dict:
    """What resumes/_uploader.html and resumes/_source_list.html need, for
    /resumes and /dashboard: the LinkedIn switch and which source the bio uses."""
    from app.models.platform_settings import PlatformSetting
    from app.services import bio_readiness
    state = bio_readiness.readiness(user_id)
    return {'linkedin_enabled': PlatformSetting.get('linkedin_integration_enabled') == 'on',
            'bio_src': {'source': state.get('source_resume'), 'kind': state.get('source'),
                        'note': state.get('preferred_note'), 'ok': bio_readiness.source_verdicts(user_id)}}


@pages_bp.route('/api/resumes/bio-source', methods=['POST'])
@login_required
def resumes_bio_source():
    """Choose the source the bio is written from ({resume_id}), or automatic ({resume_id: null})."""
    from flask import jsonify, request
    from app.services import bio_readiness
    rid = (request.get_json(silent=True) or {}).get('resume_id') or None
    try:
        bio_readiness.set_bio_source(current_user.id, rid)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 404
    state = bio_readiness.readiness(current_user.id)
    return jsonify({'ok': True, 'source': state.get('source_resume'), 'note': state.get('preferred_note')})


@pages_bp.route('/resumes/<resume_id>')
@login_required
def resume_detail(resume_id):
    from flask import current_app
    from app.models.resume import Resume
    from app.models.bio_page import BioPage
    resume = Resume.query.filter_by(id=resume_id, user_id=current_user.id).first_or_404()
    stripe_pk = current_app.config.get('STRIPE_PUBLISHABLE_KEY', '')
    bio_page = BioPage.query.filter_by(user_id=current_user.id).first()
    bio_slug = bio_page.slug if bio_page else None
    return render_template('resumes/detail.html', resume=resume, stripe_pk=stripe_pk, bio_slug=bio_slug)


@pages_bp.route('/samples/marcus')
def sample_marcus():
    return render_template('samples/simulacrum_usecase_marcus.html')


@pages_bp.route('/samples/maya')
def sample_maya():
    return render_template('samples/simulacrum_usecase_maya.html')


@pages_bp.route('/login')
def login_page():
    if current_user.is_authenticated:
        return redirect(url_for('pages.dashboard'))
    return render_template('auth/login.html')


@pages_bp.route('/register')
def register_page():
    if current_user.is_authenticated:
        return redirect(url_for('pages.dashboard'))
    return render_template('auth/register.html')


@pages_bp.route('/join/<token>')
def contact_invite_join(token):
    """A contact opened their SimiSI invite: remember it for sign-up."""
    if current_user.is_authenticated:
        return redirect(url_for('pages.dashboard'))
    from flask import session
    from app.services import contact_invite_service
    contact_invite_service.remember_token(session, token)
    return redirect(url_for('pages.register_page'))


@pages_bp.route('/verify-sent')
def verify_sent_page():
    return render_template('auth/verify_sent.html')


@pages_bp.route('/forgot-password')
def forgot_password_page():
    return render_template('auth/reset_password.html')


@pages_bp.route('/reset-password/<token>')
def reset_password_page(token):
    """Where the reset email lands: choose a new password. The form posts to
    POST /api/auth/reset-password/<token>."""
    from flask import make_response
    from app.blueprints.auth.routes import find_reset_user, MIN_PASSWORD_LENGTH
    resp = make_response(render_template('auth/reset_password_confirm.html', token=token,
                                         token_valid=find_reset_user(token) is not None,
                                         min_length=MIN_PASSWORD_LENGTH))
    resp.headers['Referrer-Policy'] = 'no-referrer'      # keep the token out of Referer
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@pages_bp.route('/admin')
@login_required
def admin_view():
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from sqlalchemy import func
    from app.models.platform_settings import PlatformSetting
    from app.models.user import User
    from app.models.profile import UserProfile
    from app.models.simulation import Simulation
    from app.models.ai_interaction import AIInteraction
    from app.extensions import db

    settings = {s.key: s.value for s in PlatformSetting.query.all()}

    # The users table is filtered and paginated in the browser, so whatever is
    # rendered here is all the column filter can search. At the old cap of 50, a
    # filter for anyone who signed up before the fiftieth-newest account would
    # silently report "no match" — a filter that lies. Rendering costs two
    # queries total (users + profiles) whatever the count, because spend and
    # simulation count are plain columns, so the cap can sit high. It stays
    # admin-configurable for the day the user base outgrows the page.
    try:
        render_limit = int(PlatformSetting.get('admin_users_render_limit') or 1000)
    except (TypeError, ValueError):
        render_limit = 1000
    render_limit = max(50, render_limit)
    users_total = User.query.count()
    users = User.query.order_by(User.created_at.desc()).limit(render_limit).all()
    user_ids = [u.id for u in users]
    profiles = {p.user_id: p for p in UserProfile.query.filter(UserProfile.user_id.in_(user_ids)).all()}
    try:
        from app.services.onboarding_nudge_service import stages_for
        stages = stages_for(users, profiles)
    except Exception as exc:
        current_app.logger.warning('admin users: onboarding stages unavailable: %s', exc)
        stages = {}

    total_completed = Simulation.query.filter_by(status=Simulation.STATUS_COMPLETE).count()
    total_refunded = Simulation.query.filter_by(status=Simulation.STATUS_REFUNDED).count()
    revenue_row = db.session.query(
        func.coalesce(func.sum(Simulation.amount_charged_cents), 0)
    ).filter_by(status=Simulation.STATUS_COMPLETE).first()
    total_revenue_cents = revenue_row[0] if revenue_row else 0
    refund_rate = round(total_refunded / max(total_completed + total_refunded, 1) * 100, 2)

    token_row = db.session.query(
        func.coalesce(func.sum(AIInteraction.prompt_tokens), 0),
        func.coalesce(func.sum(AIInteraction.completion_tokens), 0),
    ).first()
    total_tokens = (token_row[0] or 0) + (token_row[1] or 0)

    revenue_stats = {
        'total_revenue_usd': total_revenue_cents / 100,
        'total_simulations_completed': total_completed,
        'refund_rate_pct': refund_rate,
        'total_tokens': total_tokens,
    }

    try:
        from app.services.signup_guard import recent_declines
        signup_declines = recent_declines(50)
    except Exception:
        signup_declines = []
    return render_template('admin/index.html', settings=settings, users=users,
                           profiles=profiles, stages=stages, revenue_stats=revenue_stats,
                           users_total=users_total, signup_declines=signup_declines)


@pages_bp.route('/admin/analytics')
@login_required
def admin_analytics_view():
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    return render_template('admin/analytics.html')


@pages_bp.route('/admin/feedback')
@login_required
def admin_feedback_view():
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    return render_template('admin/feedback.html')


@pages_bp.route('/admin/outreach')
@login_required
def admin_outreach_view():
    """Admin Outreach Email Automation panel (SIM-PRD-OUTREACH-001, FR-OUT-01)."""
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    return render_template('admin/outreach.html')


@pages_bp.route('/admin/contacts')
@login_required
def admin_contacts_view():
    """Admin Contacts — the founder's own outreach pipeline (SIM-PRD-CRM-001).

    The prospects here are firms SimiSI is selling TO, which is the opposite
    direction from every other 'contacts' view in the app. Admin-only (FR-CRM-01).
    """
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from app.models.admin_prospect import AdminProspect
    return render_template(
        'admin/contacts.html',
        stages=[{'key': s, 'label': AdminProspect.STAGE_LABELS[s]}
                for s in AdminProspect.STAGES],
        fits=list(AdminProspect.FITS),
    )


@pages_bp.route('/outreach/unsubscribe/<token>', methods=['GET', 'POST'])
def outreach_unsubscribe(token):
    """One-click unsubscribe from marketing outreach (CAN-SPAM, FR-OUT-10).

    Public — no login required. Adds the address to the suppression list, which all
    outreach sends check first. Transactional emails are unaffected.
    """
    from app.services.outreach_campaign_service import parse_unsubscribe_token
    from app.services import suppression_service

    email = parse_unsubscribe_token(token)
    if not email:
        return render_template('public/unsubscribe.html', ok=False, email=None), 400

    # Global opt-out plus Do Not Contact on every contact with this address.
    suppression_service.opt_out(email, via='unsubscribe_link', detail='outreach one-click unsubscribe')
    return render_template('public/unsubscribe.html', ok=True, email=email)


@pages_bp.route('/admin/calibration')
@login_required
def admin_calibration_view():
    """Admin Calibration Layer console (SIM-PRD-CAL-001 §12.8)."""
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    return render_template('admin/calibration.html')


@pages_bp.route('/admin/simulation-page')
@login_required
def admin_simulation_page_view():
    """Admin > Simulation page settings (SIMULATION_PAGE_V2_PLAN.md section 4)."""
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from app.services import sim_page_config
    resp = make_response(render_template('admin/simulation_page.html', settings=sim_page_config.rows()))
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@pages_bp.route('/api/admin/simulation-page/settings', methods=['GET', 'PUT'])
@login_required
def admin_simulation_page_settings():
    if not current_user.is_admin:
        return jsonify({'error': 'Forbidden'}), 403
    from app.services import sim_page_config as spc
    if request.method == 'PUT':
        data = (request.get_json(silent=True) or {}).get('settings')
        if not isinstance(data, dict) or not data:
            return jsonify({'error': 'Send a settings object'}), 400
        current = spc.all_settings()
        errors = {}
        for key, value in data.items():
            try:
                if key in current and current[key] == spc._validate(key, value):
                    continue
                spc.set(key, value, current_user.id)
            except (spc.SimPageConfigError, KeyError) as exc:
                errors[key] = str(exc)
        if errors:
            return jsonify({'error': '; '.join(errors.values()), 'errors': errors,
                            'settings': spc.rows()}), 400
    resp = jsonify({'settings': spc.rows()})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@pages_bp.route('/admin/observability')
@login_required
def admin_observability_view():
    """Agent Observability & Governance console (PRD-SIM-OBS-001 §11).

    Admin-only and cross-user: it shows every user's agent activity, so every
    run or artifact opened from here writes an admin_access_audit row.
    """
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    return render_template('admin/observability.html')


@pages_bp.route('/admin/experts')
@login_required
def admin_experts_view():
    """Admin Simi SME Assignment panel (SIM-PRD-SME-001, FR-SME-01/09)."""
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    return render_template('admin/experts.html')


# ---------------------------------------------------------------------------
# SIM-PRD-SME-002 — SME console (advisor workspace)
# ---------------------------------------------------------------------------

def _require_sme():
    """Return the active SimiSME behind this login, or abort 403."""
    from app.services.sme_console_service import get_sme_for_login
    sme = get_sme_for_login(current_user)
    if not sme:
        from flask import abort
        abort(403)
    return sme


@pages_bp.route('/sme')
@login_required
def sme_console():
    """SME console home — caseload dashboard with triage (FR-SMV-09)."""
    sme = _require_sme()
    return render_template('sme/console.html', sme=sme, active_view='caseload')


@pages_bp.route('/sme/recommendations')
@login_required
def sme_recommendations():
    sme = _require_sme()
    return render_template('sme/console.html', sme=sme, active_view='recommendations')


@pages_bp.route('/sme/profile')
@login_required
def sme_profile():
    sme = _require_sme()
    return render_template('sme/console.html', sme=sme, active_view='profile')


@pages_bp.route('/sme/users/<user_id>')
@login_required
def sme_user_detail(user_id):
    """Read-only drill-down into one assigned user + recommendation composer (FR-SMV-03/04)."""
    from app.services.sme_console_service import assigned_profile, log_denial
    sme = _require_sme()
    profile = assigned_profile(sme, user_id)
    if not profile:
        log_denial(sme, user_id)
        from flask import abort
        abort(404)
    # The meeting card on this page shows the member's reply: it's now seen.
    try:
        from app.services.sme_meeting_service import mark_replies_read
        mark_replies_read(current_user.id, user_id)
    except Exception:
        logger.warning('could not mark meeting replies read', exc_info=True)
    return render_template('sme/user_detail.html', sme=sme, target_user_id=user_id)


@pages_bp.route('/admin/partners')
@login_required
def admin_partners_view():
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from app.models.partner import ReferralPartner
    partners = ReferralPartner.query.order_by(ReferralPartner.applied_at.desc()).all()
    from app.models.platform_settings import PlatformSetting
    try:
        min_payout = float(PlatformSetting.get('min_payout_threshold', '25.00'))
    except (TypeError, ValueError):
        min_payout = 25.0
    try:
        default_rate = float(PlatformSetting.get('partner_commission_rate', '0.20'))
    except (TypeError, ValueError):
        default_rate = 0.20
    return render_template('admin/partners.html', partners=partners, min_payout=min_payout,
                           default_rate=default_rate)


@pages_bp.route('/admin/corporate')
@login_required
def admin_corporate_view():
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from app.models.corporate import CorporateAccount
    from datetime import date, timedelta
    orgs = CorporateAccount.query.order_by(CorporateAccount.created_at.desc()).all()
    # SIM-PRD-ORG-001 FR-ORG-13: renewal tasks — contracts ending within 30 days.
    soon = date.today() + timedelta(days=30)
    renewals = [o for o in orgs
                if o.contract_end and o.status == CorporateAccount.STATUS_ACTIVE
                and date.today() <= o.contract_end <= soon]
    return render_template('admin/corporate.html', orgs=orgs, renewals=renewals)


@pages_bp.route('/admin/users/<target_uid>/integrations')
@login_required
def admin_user_integrations(target_uid):
    """Admin override view for a user's integration settings (FR-SETTINGS-07)."""
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from app.models.user import User
    from app.models.integration import UserIntegration, IntegrationAuditLog
    target = User.query.get_or_404(target_uid)
    integrations = {
        rec.provider: rec
        for rec in UserIntegration.query.filter_by(user_id=target_uid).all()
    }
    recent_audits = IntegrationAuditLog.query.filter_by(
        target_user_id=target_uid,
    ).order_by(IntegrationAuditLog.created_at.desc()).limit(50).all()
    return render_template(
        'admin/user_integrations.html',
        target_user=target,
        integrations=integrations,
        recent_audits=recent_audits,
    )


@pages_bp.route('/admin/audit')
@login_required
def admin_audit_log():
    """Integration audit log viewer (FR-SETTINGS-09)."""
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from app.models.integration import IntegrationAuditLog
    page     = request.args.get('page', 1, type=int)
    provider = request.args.get('provider', '')
    q = IntegrationAuditLog.query
    if provider:
        q = q.filter_by(integration_type=provider)
    entries = q.order_by(IntegrationAuditLog.created_at.desc()).paginate(
        page=page, per_page=50, error_out=False
    )
    return render_template('admin/audit_log.html', entries=entries, provider_filter=provider)


# Admin API: emergency token revoke
@pages_bp.route('/api/admin/integrations/<target_uid>/<provider>/revoke', methods=['POST'])
@login_required
def admin_revoke_token(target_uid, provider):
    """Emergency token revocation (FR-SETTINGS-10)."""
    if not current_user.is_admin:
        return jsonify({'error': 'Unauthorized'}), 403

    from app.models.integration import UserIntegration, IntegrationAuditLog
    from app.models.user import User

    integration = UserIntegration.query.filter_by(
        user_id=target_uid, provider=provider
    ).first()
    if not integration:
        return jsonify({'error': 'Integration not found'}), 404

    import json as _json
    changes = _json.dumps({
        'access_token_enc': {'from': 'exists', 'to': 'revoked'},
        'health_status': {'from': integration.health_status, 'to': 'revoked'},
    })

    integration.access_token_enc    = None
    integration.refresh_token_enc   = None
    integration.token_expires_at    = None
    integration.health_status       = 'revoked' if hasattr(integration, '_health_revoked') else 'expired'
    integration.disconnected_at     = datetime.utcnow()

    audit = IntegrationAuditLog(
        id=generate_id(),
        admin_user_id=current_user.id,
        target_user_id=target_uid,
        integration_type=provider,
        action='token_revoked',
        changes=changes,
        ip_address=request.remote_addr,
    )
    db.session.add(audit)
    db.session.commit()

    # Notify user
    try:
        from app.services.notification_service import send_notification
        target = User.query.get(target_uid)
        if target:
            send_notification(
                user_id=target_uid,
                notification_type='escalation',
                title=f'Your {provider.title()} connection was revoked',
                body=(
                    f'Your {provider.title()} connection was revoked by a SimiSI '
                    f'administrator. Please reconnect from Settings → Integrations.'
                ),
                cta_url=f'/settings/integrations?reauth={provider}',
                cta_label='Reconnect →',
                priority='high',
            )
    except Exception as exc:
        logger.warning('Revoke notification failed: %s', exc)

    return jsonify({'ok': True})


# ---------------------------------------------------------------------------
# Partner Program public pages
# ---------------------------------------------------------------------------

@pages_bp.route('/partners/apply')
def partner_apply_legacy():
    """Old address of the partner page: links in emails and posts keep working."""
    qs = request.query_string.decode('utf-8', 'ignore')
    return redirect(url_for('pages.partner_apply_page') + ('?' + qs if qs else ''), code=301)


@pages_bp.route('/partners')
def partner_apply_page():
    from app.models.platform_settings import PlatformSetting
    from app.models.partner import ReferralPartner
    commission_rate = int(float(PlatformSetting.get('partner_commission_rate', '0.20')) * 100)
    application = None
    if current_user.is_authenticated:
        from app.services.partner_payout_service import link_orphan_applications
        link_orphan_applications(current_user)
        application = ReferralPartner.query.filter_by(user_id=current_user.id).filter(
            ReferralPartner.status.in_([ReferralPartner.STATUS_PENDING, ReferralPartner.STATUS_ACTIVE])
        ).first()
    try:
        min_payout = float(PlatformSetting.get('min_payout_threshold', '25.00'))
    except (TypeError, ValueError):
        min_payout = 25.0
    # The partner video player shows once both cuts are deployed to static/media.
    import os
    media = os.path.join(current_app.static_folder, 'media')
    has_video = all(os.path.exists(os.path.join(media, 'simisi_partner_%s.mp4' % c)) for c in ('60s', 'full'))
    return render_template('partners/apply.html',
                           commission_rate=commission_rate,
                           partner_types=ReferralPartner.PARTNER_TYPES,
                           application=application,
                           min_payout=min_payout,
                           has_video=has_video)


@pages_bp.route('/partners/dashboard')
@login_required
def partner_dashboard():
    from app.models.partner import ReferralPartner
    from app.services.partner_payout_service import link_orphan_applications
    link_orphan_applications(current_user)
    partner = ReferralPartner.query.filter_by(
        user_id=current_user.id,
        status=ReferralPartner.STATUS_ACTIVE,
    ).first()
    if not partner:
        return redirect(url_for('pages.partner_apply_page'))
    payouts_note = None
    if request.args.get('payouts') == 'return' and partner.stripe_connect_id:
        from app.services import partner_payout_service as pps
        payouts_note = 'ready' if pps.refresh(partner) else 'pending'
    return render_template('partners/dashboard.html', partner=partner, payouts_note=payouts_note)


@pages_bp.route('/partners/payouts/return')
@login_required
def partner_payouts_return():
    """Stripe sends the partner back here after onboarding."""
    return redirect(url_for('pages.partner_dashboard', payouts='return'))


@pages_bp.route('/partners/payouts/refresh')
@login_required
def partner_payouts_refresh():
    """Stripe's onboarding link expired or was reused: make a fresh one."""
    from app.models.partner import ReferralPartner
    from app.services import partner_payout_service as pps
    partner = ReferralPartner.query.filter_by(user_id=current_user.id,
                                              status=ReferralPartner.STATUS_ACTIVE).first()
    if not partner:
        return redirect(url_for('pages.partner_apply_page'))
    try:
        return redirect(pps.onboarding_url(partner,
                                           return_url=url_for('pages.partner_payouts_return', _external=True),
                                           refresh_url=url_for('pages.partner_payouts_refresh', _external=True)))
    except pps.PayoutError:
        return redirect(url_for('pages.partner_dashboard', payouts='unavailable'))


@pages_bp.route('/partners/advisor-view/<sim_id>')
@login_required
def partner_advisor_view(sim_id):
    from app.models.partner import ReferralPartner, AdvisorAccess, AdvisorNote
    from app.models.simulation import Simulation
    from app.models.user import User
    partner = ReferralPartner.query.filter_by(
        user_id=current_user.id,
        status=ReferralPartner.STATUS_ACTIVE,
    ).first()
    if not partner:
        from flask import abort
        abort(403)
    access = AdvisorAccess.query.filter_by(
        partner_id=partner.id, simulation_id=sim_id, revoked_at=None,
    ).first()
    if not access:
        from flask import abort
        abort(403)
    sim = Simulation.query.get_or_404(sim_id)
    client = User.query.get(access.granted_by)
    layers = sorted(sim.layers, key=lambda l: l.layer_number)
    notes = AdvisorNote.query.filter_by(advisor_access_id=access.id).all()
    return render_template('partners/advisor_view.html',
                           simulation=sim,
                           layers=layers,
                           notes=notes,
                           client_name=client.full_name if client else 'Unknown')


@pages_bp.route('/partners/clients/<client_uid>/integrations')
@login_required
def advisor_client_integrations(client_uid):
    """Read-only integration status view for partner advisors (FR-SETTINGS-07)."""
    from flask import abort
    from app.models.partner import ReferralPartner, AdvisorAccess
    from app.models.integration import UserIntegration
    from app.models.user import User

    partner = ReferralPartner.query.filter_by(
        user_id=current_user.id, status=ReferralPartner.STATUS_ACTIVE,
    ).first()
    if not partner:
        abort(403)

    # Any shared simulation grants read access to client integrations
    access = AdvisorAccess.query.filter_by(
        partner_id=partner.id, granted_by=client_uid, revoked_at=None,
    ).first()
    if not access:
        abort(404)

    client = User.query.get_or_404(client_uid)
    integrations = {
        rec.provider: rec
        for rec in UserIntegration.query.filter_by(user_id=client_uid).all()
    }
    total_possible = 9  # Apollo, Stripe, Cal, PandaDoc, ConvertKit, Kajabi, LinkedIn, Plaid, Alpaca
    connected_count = sum(
        1 for rec in integrations.values()
        if rec.is_connected and not rec.is_expired
    )
    return render_template(
        'partners/client_integrations.html',
        client=client,
        integrations=integrations,
        connected_count=connected_count,
        total_possible=total_possible,
        partner=partner,
        access=access,
    )


def _world_view_context():
    """Template flags for the Wealth Engine World (PRD-SIM-WORLD-001 §4).

    Off falls back to the legacy network tab untouched, so the feature can be
    disabled in production without a deploy.
    """
    try:
        from app.services import world_service
        return {
            'world_enabled': bool(world_service.setting('world_enabled')),
            'world_default_view': world_service.setting('world_default_view'),
        }
    except Exception:
        logger.warning('world view context unavailable', exc_info=True)
        return {'world_enabled': False, 'world_default_view': 'list'}


def _run_videos_on() -> bool:
    """Run Videos storyboard on the owner's cycle cards (sql/096). Advisors never get it."""
    try:
        from app.services import run_video_config
        return bool(run_video_config.get('rv_enabled'))
    except Exception:
        logger.warning('run videos flag unavailable', exc_info=True)
        return False


@pages_bp.route('/partners/clients/<client_uid>/simulations/<sim_id>/gcc')
@login_required
def advisor_gcc_view(client_uid, sim_id):
    """Advisor mode GCC view — partner sees client's GCC with coaching overlay."""
    from flask import abort
    from datetime import datetime as _dt
    from app.models.partner import ReferralPartner, AdvisorAccess, AdvisorNote
    from app.models.simulation import Simulation
    from app.models.profile import UserProfile
    from app.models.layer6 import Layer6Config, Layer6Cycle, Layer6ActionQueue, Layer6Momentum
    from app.models.agent_action import AgentAction
    from app.extensions import db as _db
    from sqlalchemy import func as _func

    partner = ReferralPartner.query.filter_by(
        user_id=current_user.id, status=ReferralPartner.STATUS_ACTIVE,
    ).first()
    if not partner:
        abort(403)

    # Validate access — 404 to avoid enumeration
    access = AdvisorAccess.query.filter_by(
        partner_id=partner.id,
        simulation_id=sim_id,
        revoked_at=None,
    ).first()
    if not access or access.granted_by != client_uid:
        abort(404)

    access.last_viewed_at = _dt.utcnow()
    _db.session.commit()

    sim = Simulation.query.get_or_404(sim_id)
    client_profile = UserProfile.query.filter_by(user_id=client_uid).first()

    # All shared sims for this partner/client pair (for banner selector)
    all_shared_accesses = AdvisorAccess.query.filter_by(
        partner_id=partner.id, granted_by=client_uid, revoked_at=None,
    ).all()
    advisor_shared_sims = []
    for _sa in all_shared_accesses:
        _sa_sim = Simulation.query.get(_sa.simulation_id)
        if _sa_sim:
            advisor_shared_sims.append({
                'sim_id': _sa_sim.id,
                'name': _sa_sim.name or _sa_sim.expertise_zone or 'Simulation',
                'expertise_zone': _sa_sim.expertise_zone,
                'is_current': _sa_sim.id == sim_id,
            })

    all_cycles = Layer6Cycle.query.filter_by(simulation_id=sim_id).order_by(
        Layer6Cycle.cycle_number.desc()
    ).all()
    latest_cycle = all_cycles[0] if all_cycles else None

    diagram_cycle = None
    if latest_cycle:
        diagram_cycle = latest_cycle.to_dict()
        actions = Layer6ActionQueue.query.filter_by(cycle_id=latest_cycle.id).order_by(
            Layer6ActionQueue.priority_score.desc()
        ).all()
        diagram_cycle['action_queue'] = [a.to_dict() for a in actions]

    momentum = Layer6Momentum.query.filter_by(simulation_id=sim_id).order_by(
        Layer6Momentum.snapshot_date.desc()
    ).first()

    action_pills = Layer6ActionQueue.query.filter(
        Layer6ActionQueue.simulation_id == sim_id,
        Layer6ActionQueue.status.in_(['dispatched', 'complete', 'escalated']),
    ).order_by(Layer6ActionQueue.dispatched_at.desc()).limit(20).all()

    esc_rows = _db.session.query(
        Layer6ActionQueue.source_layer,
        _func.count(Layer6ActionQueue.id).label('cnt'),
    ).filter_by(simulation_id=sim_id, status='escalated').group_by(
        Layer6ActionQueue.source_layer
    ).all()
    escalation_by_layer = {r.source_layer: r.cnt for r in esc_rows}

    done_rows = _db.session.query(
        AgentAction.layer_number,
        _func.count(AgentAction.id).label('cnt'),
    ).filter_by(simulation_id=sim_id, status=AgentAction.STATUS_COMPLETE).group_by(
        AgentAction.layer_number
    ).all()
    complete_by_layer = {r.layer_number: r.cnt for r in done_rows}

    # Advisor notes for this access record
    advisor_notes = AdvisorNote.query.filter_by(
        advisor_access_id=access.id, simulation_id=sim_id,
    ).order_by(AdvisorNote.created_at.desc()).all()
    advisor_notes_by_layer = {}
    for note in advisor_notes:
        key = note.layer_number or 0
        advisor_notes_by_layer.setdefault(key, []).append(note.to_dict())

    layer6_cfg = Layer6Config.query.filter_by(simulation_id=sim_id).first()
    advisor_dashboard = None
    advisor_journey = None
    try:
        from app.services.layer6 import build_dashboard, build_journey_data
        advisor_dashboard = build_dashboard(sim_id)
        advisor_journey = build_journey_data(sim_id)
    except Exception as _e:
        import logging as _log
        _log.getLogger(__name__).error('advisor GCC data build failed: %s', _e)

    # Variables shared with gcc_view template
    from app.models.simulation import Simulation as _Sim, SimulationLayer as _SL, IncomeStream as _IS
    from app.models.layer6 import Layer6Outcome as _Out
    from app.models.agent_action import AgentAction as _AA
    from datetime import date as _date

    sim_layers = _SL.query.filter_by(simulation_id=sim_id).order_by(_SL.layer_number).all()
    layer_ids = [l.id for l in sim_layers]

    outcome_rows = _db.session.query(
        _Out.layer_number, _func.sum(_Out.actual_income).label('total'),
    ).filter_by(simulation_id=sim_id).group_by(_Out.layer_number).all()
    income_by_layer = {r.layer_number: float(r.total or 0) for r in outcome_rows}
    total_income = sum(income_by_layer.values())

    this_month = _date.today().strftime('%Y-%m')
    income_this_month = float(
        _db.session.query(_func.sum(_Out.actual_income))
        .filter_by(simulation_id=sim_id, reporting_month=this_month).scalar() or 0
    )

    recent_income = _Out.query.filter_by(simulation_id=sim_id).order_by(
        _Out.created_at.desc()
    ).limit(20).all()

    layer_actions = _AA.query.filter_by(simulation_id=sim_id).order_by(
        _AA.created_at.desc()
    ).all()

    client_zone_count = _Sim.query.filter_by(user_id=client_uid).count()
    client_projected_annual = 0
    if layer_ids:
        client_projected_annual = sum(
            (s.est_monthly_high or 0) * 12
            for s in _IS.query.filter(_IS.layer_id.in_(layer_ids)).all()
        )

    from flask import request as _req
    active_tab = _req.args.get('tab', 'queue')
    _adv_cycle_count = latest_cycle.cycle_number if latest_cycle else 0
    _adv_cycle_limit = int(layer6_cfg.active_cycle_limit) if layer6_cfg else 30

    return render_template(
        'simulations/layer6.html',
        sim=sim,
        diagram_cycle=diagram_cycle,
        all_cycles=[c.to_dict_summary() for c in all_cycles],
        momentum=momentum,
        action_pills=[p.to_pill_dict() for p in action_pills],
        escalation_by_layer=escalation_by_layer,
        complete_by_layer=complete_by_layer,
        active_items=[],
        active_item_count=0,
        income_by_layer=income_by_layer,
        total_income=total_income,
        income_this_month=income_this_month,
        urgent_layers=[],
        recent_income=[r.to_dict() for r in recent_income],
        sim_layers=sim_layers,
        layer6_config=layer6_cfg.to_dict() if layer6_cfg else None,
        active_tab=active_tab,
        layer_actions=[a.to_dict() for a in layer_actions],
        active_flags=[],
        active_suggestions=[],
        advisor_mode=True,
        advisor_access=access,
        advisor_notes_by_layer=advisor_notes_by_layer,
        client_profile=client_profile,
        latest_cycle=latest_cycle,
        advisor_shared_sims=advisor_shared_sims,
        advisor_layer6_config=layer6_cfg.to_dict() if layer6_cfg else None,
        advisor_dashboard=advisor_dashboard,
        advisor_journey=advisor_journey,
        cycle_steps_list=_cycle_steps_for(latest_cycle),
        profile=client_profile,
        zone_count=client_zone_count,
        projected_annual=client_projected_annual,
        actual_income=total_income,
        lifecycle_phase=sim.lifecycle_phase,
        cycle_count=_adv_cycle_count,
        active_cycle_limit=_adv_cycle_limit,
        world_enabled=False,
        world_default_view='list',
    )


@pages_bp.route('/simulations/<sim_id>/gcc')
@login_required
def gcc_view(sim_id):
    """Growth Command Center v2.0 — 4-tab action-first layout."""
    from flask import request as _req, redirect, url_for
    from app.models.simulation import Simulation, SimulationLayer
    from app.models.layer6 import (
        ActionItem, Layer6Cycle, Layer6ActionQueue, Layer6Config,
        Layer6Momentum, Layer6Outcome,
    )
    from app.models.agent_action import AgentAction
    from app.extensions import db as _db
    from sqlalchemy import func as _func

    sim = Simulation.query.get_or_404(sim_id)
    if sim.user_id != current_user.id:
        from flask import abort
        abort(403)

    # Active action items for Action Queue
    active_items = ActionItem.query.filter_by(
        simulation_id=sim_id,
        user_id=current_user.id,
        status=ActionItem.STATUS_ACTIVE,
    ).order_by(ActionItem.urgency_tier.asc(), ActionItem.created_at.desc()).all()

    # All orchestrator cycles (Cycle + Visuals tabs) — latest first
    all_cycle_objs = Layer6Cycle.query.filter_by(simulation_id=sim_id).order_by(
        Layer6Cycle.cycle_number.desc()
    ).all()
    latest_cycle = all_cycle_objs[0] if all_cycle_objs else None

    # Build diagram_cycle payload (latest cycle + its action queue)
    diagram_cycle = None
    if latest_cycle:
        diagram_cycle = latest_cycle.to_dict()
        dq_actions = Layer6ActionQueue.query.filter_by(cycle_id=latest_cycle.id).order_by(
            Layer6ActionQueue.priority_score.desc()
        ).all()
        diagram_cycle['action_queue'] = [a.to_dict() for a in dq_actions]

    # Latest momentum snapshot
    momentum = Layer6Momentum.query.filter_by(simulation_id=sim_id).order_by(
        Layer6Momentum.snapshot_date.desc()
    ).first()

    # Per-layer income totals (My Layers + Income tab)
    outcome_rows = _db.session.query(
        Layer6Outcome.layer_number,
        _func.sum(Layer6Outcome.actual_income).label('total'),
    ).filter_by(simulation_id=sim_id).group_by(Layer6Outcome.layer_number).all()
    income_by_layer = {r.layer_number: float(r.total or 0) for r in outcome_rows}
    total_income = sum(income_by_layer.values())

    # This month's income
    from datetime import date
    this_month = date.today().strftime('%Y-%m')
    month_rows = _db.session.query(
        _func.sum(Layer6Outcome.actual_income).label('total'),
    ).filter_by(simulation_id=sim_id, reporting_month=this_month).scalar()
    income_this_month = float(month_rows or 0)

    # Completed action count per layer (My Layers status dot)
    done_rows = _db.session.query(
        AgentAction.layer_number,
        _func.count(AgentAction.id).label('cnt'),
    ).filter_by(simulation_id=sim_id, status=AgentAction.STATUS_COMPLETE).group_by(
        AgentAction.layer_number
    ).all()
    complete_by_layer = {r.layer_number: r.cnt for r in done_rows}

    # Layers with active tier-1 or tier-2 items (amber dot in My Layers)
    urgent_layers = set(
        i.layer_number for i in active_items
        if i.urgency_tier in (1, 2) and i.layer_number
    )

    # Recent income events (Income tab — last 20)
    recent_income = Layer6Outcome.query.filter_by(simulation_id=sim_id).order_by(
        Layer6Outcome.created_at.desc()
    ).limit(20).all()

    # All agent actions across layers (Layer Actions tab)
    layer_actions = AgentAction.query.filter_by(
        simulation_id=sim_id,
    ).order_by(AgentAction.created_at.desc()).all()

    # SimulationLayer names for My Layers tab
    sim_layers = SimulationLayer.query.filter_by(simulation_id=sim_id).order_by(
        SimulationLayer.layer_number
    ).all()

    # Layer 6 config (for settings modal)
    layer6_config = Layer6Config.query.filter_by(simulation_id=sim_id).first()

    # Profile for header
    from app.models.profile import UserProfile as _UP
    profile = _UP.query.filter_by(user_id=current_user.id).first()

    tab = _req.args.get('tab', 'queue')
    _cycle_count = latest_cycle.cycle_number if latest_cycle else 0
    _active_cycle_limit = int(layer6_config.active_cycle_limit) if layer6_config else 30

    # SIM-PRD-SME-002 §5 — 'Your Simi Expert' card + pending recommendations
    sme_expert = None
    sme_pending = []
    try:
        from app.services import sme_console_service as _smc
        sme_expert = _smc.expert_card(profile)
        if sme_expert:
            sme_pending = [r.to_dict(include_sme=True)
                           for r in _smc.pending_recommendations(current_user.id, simulation_id=sim_id)]
    except Exception as _e:
        logger.warning('gcc expert card build failed: %s', _e)

    # Voice + video data for Visuals tab (FR-VOICE-06/10)
    from app.models.user import User as _User
    _usr = _User.query.get(current_user.id)
    voice_trained = bool(_usr and _usr.elevenlabs_voice_id)
    voice_paid    = bool(_usr and _usr.voice_training_paid_at)
    try:
        from app.models.simulation_video import SimulationVideo
        _sim_videos = SimulationVideo.query.filter_by(
            simulation_id=sim_id, user_id=current_user.id,
        ).order_by(SimulationVideo.created_at.desc()).all()
        sim_videos = []
        for v in _sim_videos:
            dur = v.duration_seconds or 0
            sim_videos.append({
                'id':              v.id,
                'format':          v.format,
                'duration_label':  f'{dur // 60}:{dur % 60:02d}' if dur else '',
                'duration_seconds': dur,
                'embedded_on_bio': v.embedded_on_bio,
                'status':          v.status,
                'has_video':       bool(v.video_path and v.video_path.endswith('.mp4')),
                'stream_url':      f'/api/voice/videos/{v.id}/stream',
                'created_at':      v.created_at.strftime('%b %-d, %Y') if v.created_at else '',
            })
    except Exception:
        sim_videos = []

    return render_template(
        'simulations/layer6.html',
        sim=sim,
        active_items=[i.to_dict() for i in active_items],
        active_item_count=len(active_items),
        latest_cycle=latest_cycle,
        cycle_steps_list=_cycle_steps_for(latest_cycle),
        momentum=momentum,
        income_by_layer=income_by_layer,
        total_income=total_income,
        income_this_month=income_this_month,
        complete_by_layer=complete_by_layer,
        urgent_layers=list(urgent_layers),
        recent_income=[r.to_dict() for r in recent_income],
        sim_layers=sim_layers,
        profile=profile,
        active_tab=tab,
        diagram_cycle=diagram_cycle,
        all_cycles=[c.to_dict_summary() for c in all_cycle_objs],
        layer_actions=[a.to_dict() for a in layer_actions],
        layer6_config=layer6_config.to_dict() if layer6_config else None,
        action_pills=[],
        escalation_by_layer={},
        active_flags=[],
        active_suggestions=[],
        zone_count=0,
        projected_annual=0,
        actual_income=total_income,
        lifecycle_phase=sim.lifecycle_phase,
        cycle_count=_cycle_count,
        active_cycle_limit=_active_cycle_limit,
        voice_trained=voice_trained,
        voice_paid=voice_paid,
        sim_videos=sim_videos,
        sme_expert=sme_expert,
        sme_pending=sme_pending,
        run_videos_on=_run_videos_on(),
        **_world_view_context(),
    )


@pages_bp.route('/simulations/<sim_id>/share-roi')
def share_roi_view(sim_id):
    """The shareable ROI card. The owner always sees it; anyone else only after
    the owner has turned sharing on (COMPLIANCE_PLAN D6). The income figure is
    the member's own recorded income, labelled self-reported, with the
    typical-results disclosure from the legal-text source."""
    from app.models.simulation import Simulation
    from app.models.layer6 import Layer6Outcome
    from app.extensions import db as _db
    from sqlalchemy import func
    from flask import abort

    sim = Simulation.query.get_or_404(sim_id)
    is_owner = current_user.is_authenticated and current_user.id == sim.user_id
    if not is_owner and not sim.roi_share_enabled:
        abort(404)

    total_income = float(
        _db.session.query(func.sum(Layer6Outcome.actual_income))
        .filter_by(simulation_id=sim_id).scalar() or 0
    )
    cost_usd = (sim.amount_charged_cents or 0) / 100
    roi_ratio = round(total_income / cost_usd, 1) if cost_usd > 0 else 0.0

    return render_template(
        'simulations/share_roi.html',
        sim=sim,
        total_income=total_income,
        cost_usd=cost_usd,
        roi_ratio=roi_ratio,
        is_owner=is_owner,
    )


@pages_bp.route('/api/simulations/<sim_id>/share-roi', methods=['POST'])
@login_required
def share_roi_toggle(sim_id):
    """Owner turns the public share card on or off."""
    from app.models.simulation import Simulation
    from app.models.audit_log import AuditLog
    sim = Simulation.query.get_or_404(sim_id)
    if sim.user_id != current_user.id:
        return jsonify({'error': 'Not your simulation.'}), 403
    sim.roi_share_enabled = bool((request.get_json(silent=True) or {}).get('enabled'))
    AuditLog.log('roi_share_' + ('on' if sim.roi_share_enabled else 'off'), user_id=current_user.id,
                 resource_id=sim.id)
    db.session.commit()
    return jsonify({'ok': True, 'enabled': sim.roi_share_enabled})


@pages_bp.route('/simulations/<sim_id>/layers/<int:layer_number>')
@login_required
def layer_detail_view(sim_id, layer_number):
    """Layer detail page — all Glance cards for one income layer."""
    from app.models.simulation import Simulation, SimulationLayer
    from app.models.agent_action import AgentAction

    sim = Simulation.query.get_or_404(sim_id)
    if sim.user_id != current_user.id:
        from flask import abort
        abort(403)

    if layer_number not in range(1, 6):
        from flask import abort
        abort(404)

    sim_layer = SimulationLayer.query.filter_by(
        simulation_id=sim_id, layer_number=layer_number
    ).first()

    artifacts = AgentAction.query.filter_by(
        simulation_id=sim_id,
        layer_number=layer_number,
        status=AgentAction.STATUS_COMPLETE,
    ).order_by(AgentAction.completed_at.desc()).all()

    layer_names = {
        1: 'Active income', 2: 'Leveraged income', 3: 'Productized income',
        4: 'Automated income', 5: 'Wealth deployment',
    }

    return render_template(
        'simulations/layer_detail.html',
        sim=sim,
        sim_layer=sim_layer,
        layer_number=layer_number,
        layer_name=layer_names.get(layer_number, f'Layer {layer_number}'),
        artifacts=artifacts,
    )


@pages_bp.route('/simulations/<sim_id>/layer6')
@login_required
def layer6_view(sim_id):
    """Redirect legacy /layer6 URL to the new GCC v2.0 route."""
    from flask import redirect, url_for
    return redirect(url_for('pages.gcc_view', sim_id=sim_id), 301)


@pages_bp.route('/share/layer6/<token>')
def layer6_share_view(token):
    """Read-only orchestrator diagram share view."""
    from datetime import datetime as _dt
    from flask import abort
    from app.models.layer6 import Layer6ShareToken, Layer6Cycle, Layer6ActionQueue
    from app.models.simulation import Simulation

    share = Layer6ShareToken.query.filter_by(token=token).first_or_404()
    if share.expires_at < _dt.utcnow():
        abort(410)

    sim = Simulation.query.get_or_404(share.simulation_id)

    all_cycles = Layer6Cycle.query.filter_by(simulation_id=sim.id).order_by(
        Layer6Cycle.cycle_number.desc()
    ).all()

    pinned = None
    if share.cycle_id:
        pinned = Layer6Cycle.query.get(share.cycle_id)
    display_cycle = pinned or (all_cycles[0] if all_cycles else None)

    diagram_cycle = None
    if display_cycle:
        diagram_cycle = display_cycle.to_dict()
        actions = Layer6ActionQueue.query.filter_by(cycle_id=display_cycle.id).order_by(
            Layer6ActionQueue.priority_score.desc()
        ).all()
        diagram_cycle['action_queue'] = [a.to_dict() for a in actions]

    return render_template(
        'simulations/layer6_share.html',
        sim=sim,
        diagram_cycle=diagram_cycle,
        all_cycles=[c.to_dict_summary() for c in all_cycles],
        share=share,
        read_only=True,
    )


@pages_bp.route('/legal/terms')
def legal_terms():
    """Terms of Service — stable URL (FR-TOS-10)."""
    from app.models.platform_settings import PlatformSetting
    tos_version = PlatformSetting.get('tos_version', '1.0')
    return render_template('legal/terms.html', tos_version=tos_version)


@pages_bp.route('/legal/privacy')
def legal_privacy():
    """Privacy Policy — stable URL (FR-TOS-10)."""
    from app.models.platform_settings import PlatformSetting
    pp_version = PlatformSetting.get('privacy_policy_version', '1.0')
    return render_template('legal/privacy.html', pp_version=pp_version)


# ---------------------------------------------------------------------------
# Careers — public job board (roles live in config/jobs.json)
# ---------------------------------------------------------------------------

@pages_bp.route('/careers')
def careers_index():
    from app.services import careers_service
    return render_template(
        'careers/index.html',
        jobs=careers_service.list_jobs(),
        meta=careers_service.careers_meta(),
    )


@pages_bp.route('/careers/<slug>')
def careers_detail(slug):
    from flask import abort
    from app.services import careers_service
    job = careers_service.get_job(slug)
    if not job:
        abort(404)
    return render_template(
        'careers/detail.html',
        job=job,
        meta=careers_service.careers_meta(),
        other_jobs=[j for j in careers_service.list_jobs() if j['slug'] != slug],
    )


@pages_bp.route('/admin/careers')
@login_required
def admin_careers_view():
    """Admin review of submitted job applications, with resume preview."""
    if not current_user.is_admin:
        from flask import abort
        abort(403)
    from app.models.job_application import JobApplication
    from app.services import careers_service
    return render_template(
        'admin/careers.html',
        jobs=[{'slug': j['slug'], 'title': j['title']} for j in careers_service.list_jobs()],
        statuses=[{'key': s, 'label': JobApplication.STATUS_LABELS[s]}
                  for s in JobApplication.STATUSES],
    )


@pages_bp.route('/contacts')
@login_required
def contacts_list():
    from app.models.contact import Contact
    from app.extensions import db as _db
    from sqlalchemy import func as _func
    stage_counts = dict(
        _db.session.query(Contact.pipeline_stage, _func.count(Contact.id))
        .filter_by(user_id=current_user.id, is_archived=False)
        .group_by(Contact.pipeline_stage).all()
    )
    total = sum(stage_counts.values())
    return render_template('contacts/list.html', stage_counts=stage_counts, total=total)


@pages_bp.route('/contacts/<contact_id>')
@login_required
def contact_detail(contact_id):
    from app.models.contact import Contact, ContactActivity
    contact = Contact.query.filter_by(id=contact_id, user_id=current_user.id).first_or_404()
    activities = ContactActivity.query.filter_by(contact_id=contact_id).order_by(
        ContactActivity.activity_date.desc()
    ).limit(100).all()
    return render_template('contacts/detail.html', contact=contact, activities=activities)


@pages_bp.route('/simulations/<sim_id>/contacts')
@login_required
def sim_contacts_view(sim_id):
    """Contact list with simulation context — shows contacts associated via agent actions."""
    from app.models.simulation import Simulation
    from app.models.contact import Contact, ContactActivity
    from app.extensions import db as _db
    from sqlalchemy import func as _func

    sim = Simulation.query.filter_by(id=sim_id, user_id=current_user.id).first_or_404()

    stage_counts = dict(
        _db.session.query(Contact.pipeline_stage, _func.count(Contact.id))
        .filter_by(user_id=current_user.id, is_archived=False)
        .group_by(Contact.pipeline_stage).all()
    )
    total = sum(stage_counts.values())
    return render_template('contacts/list.html',
                           stage_counts=stage_counts,
                           total=total,
                           sim=sim)


@pages_bp.route('/ref/<code>')
def referral_redirect(code):
    """Capture referral click, store in session, redirect to register."""
    from datetime import datetime
    from flask import session
    from app.models.partner import ReferralPartner, ReferralSignup
    from app.extensions import db

    partner = ReferralPartner.query.filter_by(
        referral_code=code, status=ReferralPartner.STATUS_ACTIVE,
    ).first()
    if partner:
        session['referral_code'] = code
        session['referral_clicked_at'] = datetime.utcnow().isoformat()
        # Log the click immediately (referred_user_id unknown until registration)
        # We store only the click time; ReferralSignup row created on register
    return redirect(url_for('pages.register_page') + f'?ref={code}')


# ---------------------------------------------------------------------------
# The Community Blog — PRD-SIM-BLOG-001
#
# Reading is public (guests included), so these pages render server-side: the
# feed and the calendar arrive with the HTML rather than after a round trip.
# Everything interactive — liking, commenting, month navigation, Load more —
# talks to /api/blog/... from the templates.
# ---------------------------------------------------------------------------

@pages_bp.route('/api/nav-event', methods=['POST'])
def nav_event():
    """nav_open / nav_click from the visitor nav (NAV_AUDIENCE_PLAN.md D6).

    Only panel names and item ids that exist in app/services/site_nav.py are
    stored. No user id, IP address or referrer is kept: the row says which
    menu was used, not who used it.
    """
    from app.models.user_event import UserEvent
    from app.services import site_nav
    data = request.get_json(force=True, silent=True) or {}
    event = data.get('event')
    if event == 'nav_open' and data.get('panel') in site_nav.PANEL_IDS:
        UserEvent.track(None, 'nav_open', {'panel': data['panel']})
    elif event == 'nav_click' and data.get('item') in site_nav.ITEM_IDS:
        UserEvent.track(None, 'nav_click', {'item': data['item']})
    else:
        return jsonify({'error': 'unknown nav event'}), 400
    return ('', 204)


@pages_bp.route('/blog')
def blog_index():
    from app.services import blog_service as svc

    year, month = svc.parse_month(request.args.get('month'))
    on_date = svc.parse_date(request.args.get('date'))

    if on_date:
        posts, meta = svc.feed(page=1, on_date=on_date)
    else:
        posts, meta = svc.cached_first_page()

    allowed, publish_gate = svc.can_publish(current_user)
    return render_template(
        'blog/index.html',
        calendar=svc.calendar_month(year, month),
        posts=posts,
        authors=svc.author_map(posts),
        liked_ids=svc.liked_post_ids(current_user, posts),
        feed_meta=meta,
        selected_date=on_date.isoformat() if on_date else None,
        can_publish=allowed,
        publish_gate=publish_gate,
        total_published=svc.published_count(),
    )


@pages_bp.route('/blog/new')
@login_required
def blog_new():
    from app.services import blog_service as svc
    allowed, gate = svc.can_publish(current_user)
    return render_template(
        'blog/editor.html',
        post=None,
        can_publish=allowed,
        publish_gate=gate,
        max_chars=svc.setting('blog_max_post_chars'),
    )


@pages_bp.route('/blog/<slug>')
def blog_post(slug):
    from flask import abort
    from app.models.blog import BlogPost, BlogReport
    from app.services import blog_service as svc

    post = BlogPost.query.filter_by(slug=slug).first()
    if not post:
        abort(404)
    # A draft or a removed post is readable only by its author and by admins.
    if not post.is_published and not svc.can_edit(post, current_user):
        abort(404)

    thread = svc.comment_thread(post)
    comments = svc.flat_comments(thread)
    can_comment, comment_gate = svc.can_comment(current_user)
    return render_template(
        'blog/post.html',
        post=post,
        thread=thread,
        authors=svc.authors_by_id({post.author_user_id} | {c.user_id for c in comments}),
        liked=post.id in svc.liked_post_ids(current_user, [post]),
        liked_comment_ids=svc.liked_comment_ids(current_user, comments),
        can_edit=svc.can_edit(post, current_user),
        can_comment=can_comment,
        comment_gate=comment_gate,
        reply_depth=svc.setting('blog_reply_depth'),
        max_comment_chars=svc.setting('blog_max_comment_chars'),
        report_reasons=[{'key': r, 'label': BlogReport.REASON_LABELS[r]}
                        for r in BlogReport.REASONS],
    )


@pages_bp.route('/blog/<slug>/edit')
@login_required
def blog_edit(slug):
    from flask import abort
    from app.models.blog import BlogPost
    from app.services import blog_service as svc

    post = BlogPost.query.filter_by(slug=slug).first()
    if not post:
        abort(404)
    if not svc.can_edit(post, current_user):
        abort(403)
    allowed, gate = svc.can_publish(current_user)
    return render_template(
        'blog/editor.html',
        post=post,
        can_publish=allowed,
        publish_gate=gate,
        max_chars=svc.setting('blog_max_post_chars'),
    )


@pages_bp.route('/admin/bio-review')
@login_required
def admin_bio_review_view():
    """Public bios that lack the source material to back them up. Admin decides each one."""
    from flask import abort
    if not current_user.is_admin:
        abort(403)
    from app.services import bio_readiness
    return render_template('admin/bio_review.html', settings=bio_readiness.all_settings())


@pages_bp.route('/admin/blog')
@login_required
def admin_blog_view():
    """Moderation queue plus the blog thresholds. PRD sections 11 and 12."""
    from flask import abort
    if not current_user.is_admin:
        abort(403)
    from app.models.blog import BlogPost, BlogReport
    from app.services import blog_service as svc
    return render_template(
        'admin/blog.html',
        stats=svc.moderation_stats(),
        settings=svc.all_settings(),
        report_statuses=[{'key': s, 'label': s.title()} for s in BlogReport.STATUSES],
        post_statuses=[{'key': s, 'label': s.title()} for s in BlogPost.STATUSES],
    )
