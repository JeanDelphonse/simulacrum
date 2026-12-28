import os
import logging
from logging.handlers import RotatingFileHandler
from flask import Flask
from config import config
from app.extensions import db, migrate, login_manager, bcrypt, mail, cors


def _configure_logging(app):
    """Write logs to error.log at the project root."""
    log_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'error.log')
    handler = RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=5)
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(logging.Formatter(
        '[%(asctime)s] %(levelname)s in %(module)s: %(message)s'
    ))
    # Route everything through the root logger only.
    # app.logger and werkzeug both propagate to root by default, so attaching
    # the handler only to root avoids every record being written twice.
    root = logging.getLogger()
    if not any(isinstance(h, RotatingFileHandler) and getattr(h, 'baseFilename', None) == log_path
               for h in root.handlers):
        root.setLevel(logging.DEBUG)
        root.addHandler(handler)
    # Prevent Flask's app logger from double-writing via propagation + its own handlers
    app.logger.handlers = []
    app.logger.propagate = True
    app.logger.setLevel(logging.DEBUG)


def _dispose_pool_after_fork(app):
    """Passenger loads the app once and forks worker processes from it. A pooled
    MySQL connection opened before the fork would be inherited by every worker,
    and two processes reading one socket corrupt each other's packets (PyMySQL
    'struct.error: unpack_from requires a buffer...'). In each forked child,
    drop the inherited pool without closing the parent's sockets, so the child
    opens its own connections (SQLAlchemy's documented multiprocessing recipe).
    A no-op where nothing forks."""
    if not hasattr(os, 'register_at_fork'):
        return
    from app.extensions import db

    def _after_fork_in_child():
        try:
            with app.app_context():
                for engine in db.engines.values():
                    engine.dispose(close=False)
        except Exception:
            pass
    os.register_at_fork(after_in_child=_after_fork_in_child)


def create_app(config_name=None):
    if config_name is None:
        config_name = os.environ.get('FLASK_ENV', 'development')

    app = Flask(__name__, template_folder='templates', static_folder='static')
    config_obj = config[config_name]
    app.config.from_object(config_obj)
    if hasattr(config_obj, 'init_app'):
        config_obj.init_app(app)

    # Force UPLOAD_FOLDER to an absolute path relative to this file
    # (relative paths break under Passenger where cwd != app root)
    if not os.path.isabs(app.config.get('UPLOAD_FOLDER', 'uploads')):
        app.config['UPLOAD_FOLDER'] = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            app.config['UPLOAD_FOLDER'],
        )

    _configure_logging(app)
    app.logger.info('App starting up — config=%s', config_name)

    # Ensure upload folder exists
    app.logger.info('startup: makedirs UPLOAD_FOLDER')
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    # Initialize extensions
    app.logger.info('startup: db.init_app')
    db.init_app(app)
    _dispose_pool_after_fork(app)
    app.logger.info('startup: migrate.init_app')
    migrate.init_app(app, db)
    app.logger.info('startup: login_manager.init_app')
    login_manager.init_app(app)
    app.logger.info('startup: bcrypt.init_app')
    bcrypt.init_app(app)
    app.logger.info('startup: mail.init_app')
    mail.init_app(app)
    app.logger.info('startup: cors.init_app')
    cors.init_app(app, resources={r'/api/*': {'origins': '*'}})

    login_manager.login_view = 'pages.login_page'
    login_manager.login_message_category = 'info'

    # Register blueprints
    app.logger.info('startup: importing blueprints')
    from app.blueprints.auth import auth_bp
    app.logger.info('startup: auth_bp imported')
    from app.blueprints.resumes import resumes_bp
    app.logger.info('startup: resumes_bp imported')
    from app.blueprints.simulations import simulations_bp
    app.logger.info('startup: simulations_bp imported')
    from app.blueprints.collaboration import collaboration_bp
    app.logger.info('startup: collaboration_bp imported')
    from app.blueprints.payments import payments_bp
    app.logger.info('startup: payments_bp imported')
    from app.blueprints.admin import admin_bp
    app.logger.info('startup: admin_bp imported')
    from app.blueprints.partners import partners_bp
    app.logger.info('startup: partners_bp imported')
    from app.blueprints.layer6 import layer6_bp
    app.logger.info('startup: layer6_bp imported')
    from app.blueprints.artifacts import artifacts_bp
    app.logger.info('startup: artifacts_bp imported')
    from app.blueprints.profile import profile_bp
    app.logger.info('startup: profile_bp imported')
    from app.blueprints.public import public_bp
    app.logger.info('startup: public_bp imported')
    from app.blueprints.feedback import feedback_bp
    app.logger.info('startup: feedback_bp imported')
    from app.blueprints.advisor import advisor_bp
    app.logger.info('startup: advisor_bp imported')
    from app.blueprints.contacts import contacts_bp
    app.logger.info('startup: contacts_bp imported')
    from app.blueprints.income import income_bp
    app.logger.info('startup: income_bp imported')
    from app.blueprints.chat import chat_bp
    app.logger.info('startup: chat_bp imported')
    from app.blueprints.integrations import integrations_bp
    app.logger.info('startup: integrations_bp imported')
    from app.blueprints.publishing import publishing_bp
    app.logger.info('startup: publishing_bp imported')
    from app.blueprints.notifications import notifications_bp
    app.logger.info('startup: notifications_bp imported')
    from app.blueprints.artifact_view import artifact_view_bp
    app.logger.info('startup: artifact_view_bp imported')
    from app.blueprints.bio import bio_bp
    app.logger.info('startup: bio_bp imported')
    from app.blueprints.bio_chat import bio_chat_bp
    from app.blueprints.bio_privacy import bio_privacy_bp
    app.logger.info('startup: bio_chat_bp imported')
    from app.blueprints.corporate import corporate_bp
    app.logger.info('startup: corporate_bp imported')
    from app.blueprints.social import social_bp
    app.logger.info('startup: social_bp imported')
    from app.blueprints.onboarding import onboarding_bp
    from app.blueprints.voice import voice_bp
    app.logger.info('startup: onboarding_bp imported')
    from app.blueprints.sme import sme_bp, sme_user_bp
    app.logger.info('startup: sme_bp imported')
    from app.blueprints.calibration import calibration_bp
    app.logger.info('startup: calibration_bp imported')
    from app.blueprints.careers import careers_bp
    app.logger.info('startup: careers_bp imported')
    from app.blueprints.blog import blog_bp
    app.logger.info('startup: blog_bp imported')
    from app.blueprints.observability import observability_bp
    app.logger.info('startup: observability_bp imported')
    from app.blueprints.peer import peer_bp
    app.logger.info('startup: peer_bp imported')

    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(resumes_bp, url_prefix='/api/resumes')
    app.register_blueprint(simulations_bp, url_prefix='/api/simulations')
    app.register_blueprint(collaboration_bp)
    app.register_blueprint(payments_bp, url_prefix='/api/payments')
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    app.register_blueprint(partners_bp, url_prefix='/api/partners')
    app.register_blueprint(layer6_bp, url_prefix='/api/simulations')
    app.register_blueprint(artifacts_bp, url_prefix='/api/simulations')
    app.register_blueprint(profile_bp)
    app.register_blueprint(public_bp)
    app.register_blueprint(feedback_bp)
    app.register_blueprint(advisor_bp, url_prefix='/api/advisor')
    app.register_blueprint(contacts_bp, url_prefix='/api/contacts')
    app.register_blueprint(income_bp, url_prefix='/api/simulations')
    app.register_blueprint(chat_bp, url_prefix='/api/simulations')
    app.register_blueprint(integrations_bp)
    app.register_blueprint(publishing_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(artifact_view_bp)
    app.register_blueprint(bio_bp)
    app.register_blueprint(bio_chat_bp)
    app.register_blueprint(bio_privacy_bp)
    app.register_blueprint(corporate_bp)
    app.register_blueprint(social_bp)
    app.register_blueprint(onboarding_bp)
    app.register_blueprint(voice_bp)
    # Declares its own full paths (/api/calibration/..., /api/admin/calibration/...)
    app.register_blueprint(calibration_bp)
    # Declares its own full paths (/api/careers/..., /api/admin/careers/...)
    app.register_blueprint(careers_bp)
    # Declares its own full paths (/api/blog/..., /api/admin/blog/...)
    app.register_blueprint(blog_bp)
    # Declares its own full paths (/api/admin/observability/..., /api/admin/guardrails/...)
    app.register_blueprint(observability_bp)
    # Declares its own full paths (/api/peers/..., /api/blends/..., /api/u/...)
    app.register_blueprint(peer_bp)
    # Agent Execution Layer P3 — declares its own full paths (/api/artifacts/<id>/plan,
    # /api/plan-steps/..., /api/agent-autonomy, /settings/agent-autonomy)
    from app.blueprints.execution import execution_bp
    app.register_blueprint(execution_bp)

    from app.blueprints.mail import mail_bp
    app.register_blueprint(mail_bp)

    from app.blueprints.transition import transition_bp
    app.register_blueprint(transition_bp)

    from app.blueprints.marketing import marketing_bp
    app.register_blueprint(marketing_bp)

    from app.blueprints.guide import guide_bp
    app.register_blueprint(guide_bp)
    from app.blueprints.compliance import compliance_bp
    app.register_blueprint(compliance_bp)
    # One source for legal and claims wording (COMPLIANCE_PLAN): {{ legal('key') }}.
    from app.services import legal_text as _legal_text
    app.jinja_env.globals['legal'] = _legal_text.get
    # Voice training price from Admin, for the pages that show it: {{ voice_price() }}.
    from app.services.pricing_service import voice_training_price_label as _voice_price
    app.jinja_env.globals['voice_price'] = _voice_price
    from app.services.claims import mentions_results as _mentions_results
    app.jinja_env.tests['mentions_results'] = _mentions_results
    from app.services import l5_feature as _l5_feature
    app.jinja_env.globals['l5_switch_off'] = lambda: not _l5_feature.enabled()
    # New contacts whose address is suppressed are Do Not Contact (COMPLIANCE_PLAN C2).
    from app.services import suppression_service as _suppression
    _suppression.install(app)
    app.register_blueprint(sme_bp, url_prefix='/api/sme')
    app.register_blueprint(sme_user_bp, url_prefix='/api/sme-advisor')

    # Founder Track (FOUNDER_PLAN.md): every route 404s while founder_track is off.
    from app.blueprints.founder import founder_bp
    app.register_blueprint(founder_bp)
    from app.blueprints.startup import startup_bp
    app.register_blueprint(startup_bp)
    # Self-Directed Venture Agent (SIM-PRD-SDVA-001): admin console, concept tests, buyer flow.
    from app.blueprints.sdva import sdva_bp
    app.register_blueprint(sdva_bp)
    from app.blueprints.ventures import ventures_bp
    app.register_blueprint(ventures_bp)
    # Run Videos (SIM-PRD-RUNVIDEO-001): cycle storyboards, admin settings (sql/096).
    from app.blueprints.run_videos import run_videos_bp
    app.register_blueprint(run_videos_bp)

    # Register page routes
    from app.blueprints.pages import pages_bp
    app.logger.info('startup: pages_bp imported')
    app.register_blueprint(pages_bp)
    # AI team (ai_team/): six AI employees at /admin/ai-team. Adds its own blueprint,
    # ai_team_* tables (sql/094_ai_team.sql) and the work loop cron_ai_team.py runs.
    from app.services import ai_team_adapters as _ai_team
    _ai_team.register(app)
    app.logger.info('startup: all blueprints registered')

    # Start in-process scheduler (replaces Celery Beat on shared hosting)
    from app.scheduler import start_scheduler
    start_scheduler(app)

    # Page view tracking middleware (FR-ANALYTICS-10)
    @app.after_request
    def _track_page_view(response):
        try:
            from flask import request as _req, session as _sess
            from flask_login import current_user as _cu
            if (
                _req.method == 'GET'
                and response.status_code == 200
                and not _req.path.startswith(('/static/', '/api/', '/admin', '/_'))
                and 'text/html' in (response.content_type or '')
            ):
                import hashlib as _hl
                _fp = f"{_req.remote_addr}|{_req.user_agent.string}|{_req.accept_languages}"
                _vid = _hl.sha256(_fp.encode()).hexdigest()[:64]
                _ua  = _req.user_agent.string or ''
                _dev = 'mobile' if any(k in _ua.lower() for k in ('mobile','android','iphone')) \
                       else 'tablet' if 'tablet' in _ua.lower() else 'desktop'
                from app.models.page_view import PageView as _PV
                _PV.record(
                    path        = _req.path,
                    visitor_id  = _vid,
                    session_id  = _sess.get('_id') if _sess else None,
                    referrer    = _req.referrer,
                    user_agent  = _ua[:500],
                    user_id     = _cu.id if _cu.is_authenticated else None,
                    device_type = _dev,
                )
        except Exception:
            pass
        return response

    # Cross-site request guard (security review 2026-11). A browser always
    # sends Origin (or at least Referer) on a cross-site POST, and form or
    # text/plain posts need no CORS preflight, so every state-changing request
    # must come from this site. Requests with neither header (cron, curl, the
    # test client, mail providers' one-click unsubscribe) pass; webhooks are
    # authenticated by their own signatures and are exempt.
    _CSRF_EXEMPT = ('/webhooks/', '/api/webhooks/', '/api/payments/webhook')

    @app.before_request
    def _cross_site_guard():
        from flask import request as _req, jsonify as _jsonify
        from urllib.parse import urlsplit as _split
        if _req.method in ('GET', 'HEAD', 'OPTIONS') or _req.path.startswith(_CSRF_EXEMPT):
            return None
        # Sec-Fetch-Site is set by the browser itself and can't be changed by
        # page script. It says same-origin even where a no-referrer policy
        # (investor links, reset and approval pages) makes the browser send
        # Origin: null, so it is checked first; Origin/Referer is the
        # fallback for browsers that don't send it.
        fetch_site = (_req.headers.get('Sec-Fetch-Site') or '').lower()
        if fetch_site:
            if fetch_site in ('same-origin', 'none'):
                return None
            src = '%s (Sec-Fetch-Site %s)' % (_req.headers.get('Origin') or '-', fetch_site)
        else:
            src = _req.headers.get('Origin') or _req.headers.get('Referer')
            if not src:
                return None
            host = (_req.host or '').lower()
            if src != 'null' and _split(src).netloc.lower() == host:
                return None
        app.logger.warning('cross-site %s %s refused (origin %s)', _req.method, _req.path, src[:120])
        if _req.path.startswith('/api/') or _req.is_json:
            return _jsonify({'error': 'Cross-site request refused.'}), 403
        return 'Cross-site request refused.', 403

    # Security headers on every response: no framing by other sites
    # (clickjacking), no MIME sniffing, a conservative referrer policy and HSTS
    # over HTTPS. Routes that set their own value keep it.
    @app.after_request
    def _security_headers(response):
        from flask import request as _req
        h = response.headers
        h.setdefault('X-Frame-Options', 'SAMEORIGIN')
        h.setdefault('X-Content-Type-Options', 'nosniff')
        h.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        if _req.is_secure or _req.headers.get('X-Forwarded-Proto', '') == 'https':
            h.setdefault('Strict-Transport-Security', 'max-age=31536000')
        return response

    # Onboarding gate: redirect incomplete users to /onboarding
    @app.before_request
    def _onboarding_gate():
        from flask import redirect as _redirect, request as _req
        from flask_login import current_user as _cu

        # Skip API calls, static files, the onboarding route itself, and the SME console
        # (SMEs are advisors — their linked login need not complete the user onboarding).
        if _req.path.startswith(('/api/', '/static/', '/onboarding', '/sme')):
            return
        # Skip public/auth pages
        _public_prefixes = ('/legal/', '/u/', '/share/', '/samples/', '/ref/',
                            '/auth/', '/ping', '/sitemap.xml', '/outreach/',
                            '/careers', '/blog', '/startup/', '/founder/join/')
        if _req.path.startswith(_public_prefixes):
            return
        if _req.path in ('/login', '/register', '/verify-sent', '/forgot-password',
                         '/partners', '/partners/apply', '/') or _req.path.startswith('/reset-password/'):
            return
        # Machine-requested files served from the web root rather than /static/.
        # A browser asks for these on its own, so redirecting them to onboarding
        # means a half-onboarded user sees no favicon at all and the redirect is
        # cached in its place.
        if _req.path in ('/favicon.ico', '/apple-touch-icon.png',
                         '/apple-touch-icon-precomposed.png',
                         '/site.webmanifest', '/robots.txt'):
            return

        if not _cu.is_authenticated or not _cu.email_verified:
            return

        if getattr(_cu, 'onboarding_completed_at', None) is None:
            step = getattr(_cu, 'onboarding_step', 1) or 1
            return _redirect(f'/onboarding?step={step}')

    # Catch all unhandled exceptions and log the full traceback
    import traceback as _tb

    @app.errorhandler(Exception)
    def _handle_exception(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return e
        app.logger.error('Unhandled exception:\n' + _tb.format_exc())
        from flask import jsonify, request as _req
        if _req.path.startswith('/api/'):
            return jsonify({'error': 'Internal server error'}), 500
        from flask import render_template
        try:
            return render_template('500.html'), 500
        except Exception:
            return '<h1>500 Internal Server Error</h1>', 500

    # SIM-PRD-SME-002 — expose whether the current login is an SME (for the nav link).
    @app.context_processor
    def _inject_sme_flag():
        from flask_login import current_user as _cu
        is_sme = False
        try:
            if _cu.is_authenticated:
                from app.models.sme import SimiSME
                is_sme = db.session.query(SimiSME.id).filter_by(
                    auth_user_id=_cu.id, status=SimiSME.STATUS_ACTIVE,
                ).first() is not None
        except Exception:
            is_sme = False
        return {'current_user_is_sme': is_sme}

    # PRD-SIM-BLOG-001 — "September 5, 2026" without a leading zero on the day.
    # strftime('%-d') is a glibc extension and raises on Windows, so the day is
    # interpolated rather than formatted.
    @app.template_filter('journal_date')
    def _journal_date(value):
        if not value:
            return ''
        return '%s %d, %d' % (value.strftime('%B'), value.day, value.year)

    # Mask email addresses and phone numbers in a template expression. Used for
    # the few public templates that read free text straight off a model rather
    # than from an assembled context dict — masking the model attribute itself
    # would put the masked value into the session and risk persisting it.
    @app.template_filter('safe_href')
    def _safe_href(value):
        """A member-supplied link, or '#' when it isn't http(s), mailto or a
        same-site path (blocks javascript:, data: and protocol-relative URLs)."""
        from utils.validators import safe_url
        return safe_url(value) or '#'

    @app.template_filter('mask_contacts')
    def _mask_contacts(value):
        try:
            from app.services import contact_masking
            return contact_masking.mask_text(value)
        except Exception:
            return value

    # PRD-SIM-BLOG-001 — whether the top-nav Journal link should render.
    # Gated on blog_nav_min_posts so an empty journal need not be advertised.
    @app.context_processor
    def _inject_blog_nav():
        try:
            from app.services import blog_service
            return {'blog_nav_visible': blog_service.nav_visible()}
        except Exception:
            return {'blog_nav_visible': False}

    # One canonical origin for every absolute URL a template emits. Built from
    # the request host it would vary with however the visitor arrived (www or
    # bare), which is the duplicate-URL problem canonicals exist to solve.
    @app.context_processor
    def _inject_canonical_origin():
        from app.services import bio_seo
        from flask import request as _rq
        try:
            return {'canonical_origin': bio_seo.canonical_origin(_rq.url_root)}
        except Exception:
            return {'canonical_origin': ''}

    # The shared public footer (partials/_footer_public.html) links to the
    # Playbook from every external page, not just the landing route that used to
    # pass this in, so it has to be available everywhere the footer renders.
    @app.context_processor
    def _inject_playbook_url():
        return {'playbook_url': app.config.get('PLAYBOOK_URL')}

    # The visitor nav (NAV_AUDIENCE_PLAN.md): one config, resolved only by the
    # templates that call it, so signed-in pages don't pay for it.
    from app.services import site_nav as _site_nav
    app.jinja_env.globals['site_nav'] = _site_nav.resolve
    app.jinja_env.globals['member_nav'] = _site_nav.resolve_member
    # The public footer's Founder Track link follows the same gate as the menu.
    app.jinja_env.globals['founder_public'] = _site_nav._founder_public
    # /ventures and /startups share one switch (founder_feature.public_pages_enabled).
    app.jinja_env.globals['startup_pages_public'] = _site_nav.startup_pages_public

    def _guide_available():
        try:
            from flask_login import current_user as _cu
            from app.services import guide_service
            return bool(_cu.is_authenticated and guide_service.is_enabled(_cu))
        except Exception:
            return False
    app.jinja_env.globals['guide_available'] = _guide_available

    # Shell context
    @app.shell_context_processor
    def make_shell_context():
        from app.models.user import User
        from app.models.resume import Resume
        from app.models.simulation import Simulation, SimulationLayer, IncomeStream
        from app.models.collaboration import Collaboration, CollabActivity
        from app.models.platform_settings import PlatformSetting
        from app.models.ai_interaction import AIInteraction
        from app.models.audit_log import AuditLog
        from app.models.agent_action import AgentAction
        from app.models.agent_context import AgentContext
        from app.models.layer6 import (
            Layer6Config, Layer6Cycle, Layer6ActionQueue,
            Layer6Outcome, Layer6Momentum, Layer6ExecutionLog,
        )
        from app.models.bayesian import BayesianPosterior
        from app.models.kajabi import KajabiProduct
        from app.models.prospect_research import ProspectResearchRun
        from app.models.artifact import (
            PrefillCorrection, ArtifactVersion, ArtifactBundle,
            ArtifactDependency, BundleTypeConfig,
        )
        from app.models.discount import SimulationDiscount
        from app.models.simulation_video import SimulationVideo
        return dict(
            db=db, User=User, Resume=Resume, Simulation=Simulation,
            SimulationLayer=SimulationLayer, IncomeStream=IncomeStream,
            Collaboration=Collaboration, CollabActivity=CollabActivity,
            PlatformSetting=PlatformSetting, AIInteraction=AIInteraction,
            AuditLog=AuditLog, AgentAction=AgentAction, AgentContext=AgentContext,
            Layer6Config=Layer6Config, Layer6Cycle=Layer6Cycle,
            PrefillCorrection=PrefillCorrection, ArtifactVersion=ArtifactVersion,
            ArtifactBundle=ArtifactBundle, ArtifactDependency=ArtifactDependency,
            BundleTypeConfig=BundleTypeConfig,
            BayesianPosterior=BayesianPosterior, KajabiProduct=KajabiProduct,
        )

    return app
