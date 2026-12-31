"""Home page v2 view-model (HOME_V2_PLAN.md).

build_home() returns plain data for landing.html and its home/_*.html partials:
links, prices, the partner share, the sample plan rows on a shared timeline,
the Who it's for cards and the settings-driven figures. The templates hold no
business values: prices come from pricing_context() (Admin -> Pricing, the
checkout source), the partner share from partner_commission_rate, and the
minutes figures from sim_page_config (home_*).
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

TIMELINE_MONTHS = 24          # the sample plan's horizon (24-month plan; see COUNSEL_REVIEW_HOME.md)
TICKS = (0, 6, 12, 18, 24)       # month boundaries on the shared axis

# The existing sample plan (senior program manager, 15 years): example figures,
# labelled as such wherever they appear. Same numbers as the page before v2.
SAMPLE_ROWS = (
    {'when': 'Months 1–3', 'start': 1, 'end': 3, 'stream': 'Consulting', 'range': '$4K–$9K', 'per': '/month',
     'action': 'email 10 former colleagues offering a 4-week program review.'},
    {'when': 'Months 4–12', 'start': 4, 'end': 12, 'stream': 'Advising and workshops', 'range': '$2K–$5K',
     'per': '/month', 'action': 'turn your best project into a 90-minute paid workshop.'},
    {'when': 'Months 13–24', 'start': 13, 'end': 24, 'stream': 'An online course', 'range': '$1K–$4K',
     'per': '/month', 'action': 'outline a course from your workshop material.'},
)
FIRST_STEP = 'Email 10 former colleagues offering a 4-week program review.'

# The hero headline. Its words ride the mascot's lift (css/mascot_bg.css, .warp):
# k = how far a word rises and grows (0..1), d = which way it tilts (-1 / 1).
# Keyed by word, so editing HEADLINE never breaks the page: unknown words get
# WARP_DEFAULT. Values from docs/CLAUDE_CODE_PROMPT_Home_Mascot_Update.md.
HEADLINE = 'Your next 21 days, mapped out before you live them.'
WARP = {'Your': (0.1, -1), 'next': (0.25, -1), '21': (0.45, -1), 'days,': (0.85, 1), 'mapped': (0.15, -1),
        'out': (0.35, -1), 'before': (1, 1), 'you': (0.1, -1), 'live': (0.3, -1), 'them.': (0.6, 1)}
WARP_DEFAULT = (0.2, -1)


def headline_words(text: str = HEADLINE) -> list:
    """The headline split on spaces, each word with its --k / --d."""
    out = []
    for w in (text or '').split():
        k, d = WARP.get(w, WARP_DEFAULT)
        out.append({'word': w, 'k': k, 'd': d})
    return out


def timeline_rows() -> list:
    """SAMPLE_ROWS with bar geometry on the shared 24-month axis (percent of width)."""
    out = []
    for r in SAMPLE_ROWS:
        left = 100.0 * (r['start'] - 1) / TIMELINE_MONTHS
        width = 100.0 * (r['end'] - r['start'] + 1) / TIMELINE_MONTHS
        out.append(dict(r, left=round(left, 3), width=round(width, 3)))
    return out


def ticks() -> list:
    """Axis ticks at month boundaries: 'Start', 6, 12, 18, '24 mo'."""
    out = []
    for m in TICKS:
        label = 'Start' if m == 0 else ('%d mo' % m if m == TIMELINE_MONTHS else str(m))
        out.append({'month': m, 'left': round(100.0 * m / TIMELINE_MONTHS, 3), 'label': label})
    return out


def price_view(pricing: dict) -> dict:
    """What the Full plan card shows, from pricing_context()."""
    p = dict(pricing or {})
    if p.get('free'):
        return {'kind': 'free', 'amount': p.get('current_price') or 'Free', 'pill': None, 'was': None}
    if not p.get('available'):
        return {'kind': 'unknown', 'amount': None, 'pill': None, 'was': None}
    if p.get('is_discounted'):
        return {'kind': 'launch', 'amount': p.get('current_price'), 'was': p.get('original_price'),
                'pill': p.get('label') or 'Launch special', 'expires_at': p.get('expires_at')}
    return {'kind': 'regular', 'amount': p.get('current_price'), 'pill': None, 'was': None}


def audience_cards(links: dict, partner_pct: str) -> list:
    cards = [{'who': "I'm a professional", 'title': 'Map my next 21 days', 'href': '#how', 'selected': True}]
    if links.get('founder'):
        cards.append({'who': "I'm a founder", 'title': 'Founder Track · Own a venture', 'href': links['founder']})
    cards.append({'who': 'I run HR or outplacement', 'title': 'Transition Package', 'href': links['transition']})
    cards.append({'who': 'I coach or advise', 'title': 'Partner program · %s%%' % partner_pct, 'href': links['partner']})
    return cards


def build_home(user, testimonials: list, pricing: dict, partner_pct: str, member_plan_url: str | None,
               playbook_url: str | None = None) -> dict:
    from flask import url_for
    from app.services import sim_page_config
    member = bool(getattr(user, 'is_authenticated', False))
    register = url_for('pages.register_page')
    founder = None
    try:
        from app.services.site_nav import _founder_public
        if _founder_public():
            founder = url_for('founder.intro')
    except Exception:
        logger.warning('home: founder gate unavailable', exc_info=True)
    links = {
        'plan': (member_plan_url or url_for('pages.resumes_view')) if member else register,
        'register': register,
        'dashboard': url_for('pages.dashboard'),
        'transition': url_for('marketing.transition_package'),
        'partner': url_for('pages.partner_apply_page'),
        'methodology': url_for('pages.methodology_page'),
        'founder': founder,
        'playbook': playbook_url,
    }
    settings = sim_page_config.all_settings()
    t = testimonials[0] if testimonials else None
    return {
        'member': member,
        'links': links,
        'setup_minutes': int(settings.get('home_setup_minutes') or 3),
        'walkthrough_minutes': int(settings.get('home_walkthrough_minutes') or 3),
        'pricing': pricing,
        'price': price_view(pricing),
        'partner_pct': partner_pct,
        'audience': audience_cards(links, partner_pct),
        'rows': timeline_rows(),
        'ticks': ticks(),
        'first_step': FIRST_STEP,
        'headline': HEADLINE,
        'headline_words': headline_words(HEADLINE),
        'testimonial': t,
    }
