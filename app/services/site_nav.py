"""The visitor navigation, defined once (NAV_AUDIENCE_PLAN.md §3).

Groups, items and the top-level links live here and
nowhere else. partials/_site_nav.html renders both the desktop panels and the
phone drawer from resolve(); the item and panel ids double as the allowlist for
the nav_open / nav_click events. No prices belong in this file.
"""
from __future__ import annotations

# An item's target is one of:
#   'endpoint' (+ optional 'anchor')  url_for at request time
#   'config'   (+ 'fallback' endpoint/anchor)  an app.config URL, e.g. the Amazon listing
#   'action': 'demo'                   the demo-video modal (a button, not a link)
# 'gate' names a condition in _gates(); the item is dropped when it is false.
# 'desc_visitor' replaces 'desc' for visitors.

# Short menus (2026-12-13): each group is one list of a few items. The same
# groups open from the visitor bar and the signed-in bar; For employers is a
# plain link. 'audience': 'visitor' | 'member' shows an item to one side only.
GROUPS = [
    {
        'id': 'professionals',
        'label': 'For professionals',
        'nojs': {'endpoint': 'pages.index', 'anchor': 'how'},
        'items': [
            {'id': 'nav_dashboard', 'title': 'Dashboard', 'desc': 'Your simulations and agents',
             'desc_visitor': 'Log in to your simulations and agents', 'endpoint': 'pages.dashboard'},
            # Members land on the dashboard from /register, so they see Dashboard only.
            {'id': 'run_simulation', 'title': 'Run a simulation',
             'desc': 'Free to start: 24 months of income across five layers', 'endpoint': 'pages.register_page',
             'audience': 'visitor'},
            # SDVA ventures for sale (/ventures), while the startup pages are public.
            {'id': 'own_venture', 'title': 'Own a venture',
             'desc': 'Take over a SimiSI venture and run it as yours', 'endpoint': 'ventures.index',
             'gate': 'ventures'},
            {'id': 'people', 'title': 'People on SimiSI',
             'desc': 'Browse live bio pages', 'endpoint': 'public.explore'},
            {'id': 'journal', 'title': 'The Journal',
             'desc': 'Notes on careers and income', 'endpoint': 'pages.blog_index', 'gate': 'blog'},
        ],
    },
    # Founder Track: shown only while the track is on for this visitor
    # (switch fully on for visitors; enabled for the signed-in member).
    {
        'id': 'founders',
        'label': 'Founder Track',
        'gate': 'founder_public',
        'nojs': {'endpoint': 'founder.intro'},
        'items': [
            {'id': 'fnd_intro', 'title': 'Founder Track',
             'desc': 'Pitch, evaluate, build the team, execute', 'endpoint': 'founder.intro'},
            {'id': 'fnd_directory', 'title': 'Explore startups',
             'desc': 'Founders on SimiSI, by stage', 'endpoint': 'startup.directory'},
        ],
    },
]

# For employers: a plain link in both bars.
EMPLOYERS = {'id': 'employers', 'title': 'For employers', 'endpoint': 'marketing.transition_package'}

# Playbook and Pricing left the bar on 2026-12-13 (still in the footer and on the home page).
LINKS = [EMPLOYERS]

ACTIONS = [
    {'id': 'log_in', 'title': 'Log in', 'endpoint': 'pages.login_page'},
    {'id': 'get_started', 'title': 'Get started free', 'endpoint': 'pages.register_page'},
]

# ── Signed-in members ────────────────────────────────────────────────────────
# Same panel style, compact (one column under its trigger). Role links show only
# to that role. The account menu is labelled with the member's name.
# Profile and bio page edits live in Settings -> Profile (the account menu's
# Settings link); there is no separate bio-editor item. 'action': 'signout' is
# the sign-out button. Gates: 'blog', 'blog_post', 'guide', 'founder'.

MEMBER_GROUPS = [
    {
        'id': 'my_work',
        'label': 'My work',
        'nojs': {'endpoint': 'pages.dashboard'},
        'items': [
            {'id': 'm_simulations', 'title': 'Simulations',
             'desc': 'Your runs and what the agents are doing', 'endpoint': 'pages.dashboard'},
            {'id': 'm_resumes', 'title': 'Resumes',
             'desc': 'The source data behind your plans', 'endpoint': 'pages.resumes_view'},
            {'id': 'm_contacts', 'title': 'Contacts',
             'desc': 'Everyone your agents work with', 'endpoint': 'pages.contacts_list'},
            {'id': 'm_guide', 'title': 'SME guide',
             'desc': 'Ask an expert-trained guide (beta)', 'endpoint': 'guide.console_page', 'gate': 'guide'},
            {'id': 'm_founder', 'title': 'Founder Track',
             'desc': 'Evaluate your startup plan and work the next step', 'endpoint': 'founder.intro',
             'gate': 'founder'},
        ],
    },
    {
        'id': 'community',
        'label': 'Community',
        'nojs': {'endpoint': 'social.activity_feed'},
        'items': [
            {'id': 'm_feed', 'title': 'Feed',
             'desc': 'Updates from your connections', 'endpoint': 'social.activity_feed'},
            {'id': 'm_people', 'title': 'People on SimiSI',
             'desc': 'Browse live bio pages', 'endpoint': 'public.explore'},
            {'id': 'm_chats', 'title': 'My chats',
             'desc': 'Conversations with other members', 'endpoint': 'social.my_chats'},
            {'id': 'm_journal', 'title': 'The Journal',
             'desc': 'Notes on careers and income', 'endpoint': 'pages.blog_index', 'gate': 'blog'},
            {'id': 'm_write', 'title': 'Write a post',
             'desc': "Share what you're learning", 'endpoint': 'pages.blog_new', 'gate': 'blog_post'},
        ],
    },
]

# Members also get GROUPS (For professionals, Founder Track) and the For
# employers link, after their own groups. (The 'Explore SimiSI' panel is gone.)

MEMBER_ROLE_LINKS = [
    {'id': 'm_partner', 'title': 'Partner dashboard', 'endpoint': 'pages.partner_dashboard', 'role': 'partner'},
    {'id': 'm_sme', 'title': 'SME Console', 'endpoint': 'pages.sme_console', 'role': 'sme'},
    {'id': 'm_admin', 'title': 'Admin', 'endpoint': 'pages.admin_view', 'role': 'admin'},
]

MEMBER_ACCOUNT = {
    'id': 'account',
    'nojs': {'endpoint': 'pages.settings_profile'},
    'items': [
        {'id': 'm_settings', 'title': 'Settings',
         'desc': 'Profile, visibility and security', 'endpoint': 'pages.settings_profile'},
        {'id': 'm_integrations', 'title': 'Integrations',
         'desc': 'Connect the tools your agents use', 'endpoint': 'pages.settings_integrations'},
        {'id': 'm_notifications', 'title': 'Notifications',
         'desc': 'Email, sending and alerts', 'endpoint': 'pages.settings_notifications'},
        {'id': 'm_demo', 'title': 'Watch the demo', 'desc': 'See SimiSI in action', 'action': 'demo'},
        {'id': 'm_help', 'title': 'About Simi', 'desc': 'How your assistant works', 'endpoint': 'public.simi_help'},
        {'id': 'm_signout', 'title': 'Sign out', 'action': 'signout'},
    ],
}


def _ids():
    for g in GROUPS:
        for it in g['items']:
            yield it['id']
    for it in LINKS + ACTIONS:
        yield it['id']
    for g in MEMBER_GROUPS + [MEMBER_ACCOUNT]:
        for it in g['items']:
            yield it['id']
    for it in MEMBER_ROLE_LINKS:
        yield it['id']


PANEL_IDS = frozenset([g['id'] for g in GROUPS] + [g['id'] for g in MEMBER_GROUPS]
                      + [MEMBER_ACCOUNT['id']])
ITEM_IDS = frozenset(_ids())


def _gates() -> dict:
    try:
        from app.services import blog_service
        blog = bool(blog_service.nav_visible())
    except Exception:
        blog = False
    return {'blog': blog, 'founder_public': _founder_public(), 'ventures': startup_pages_public()}


def startup_pages_public() -> bool:
    """/ventures and /startups are open (one switch for both)."""
    try:
        from app.services import founder_feature
        return bool(founder_feature.public_pages_enabled())
    except Exception:
        return False


def _founder_public() -> bool:
    """The Founder Track panel: a signed-in member sees it when the track is
    enabled for them; a visitor only when the switch is fully on."""
    try:
        from flask_login import current_user
        from app.services import founder_feature
        if getattr(current_user, 'is_authenticated', False):
            return bool(founder_feature.is_enabled(current_user))
        return founder_feature.mode() == 'on'
    except Exception:
        return False


def _href(spec: dict) -> tuple:
    """(href, external) for an item spec."""
    from flask import current_app, url_for
    if spec.get('config'):
        url = (current_app.config.get(spec['config']) or '').strip()
        if url:
            return url, True
        spec = spec['fallback']
    url = url_for(spec['endpoint'])
    if spec.get('anchor'):
        url += '#' + spec['anchor']
    return url, False


def _is_current(spec: dict) -> bool:
    """True when the item's endpoint is the page being shown (aria-current="page")."""
    try:
        from flask import has_request_context, request
        return bool(has_request_context() and spec.get('endpoint') and not spec.get('anchor')
                    and spec['endpoint'] == request.endpoint)
    except Exception:
        return False


def _item(spec: dict, member: bool = False) -> dict:
    desc = spec.get('desc', '') if member else spec.get('desc_visitor', spec.get('desc', ''))
    out = {'id': spec['id'], 'title': spec['title'], 'desc': desc}
    if spec.get('action'):
        out.update(action=spec['action'], href=None, external=False)
    else:
        out['href'], out['external'] = _href(spec)
        out['current'] = _is_current(spec)
    return out


def _groups(gates: dict, member: bool) -> list:
    """GROUPS for this request: gates and audience applied, URLs built."""
    side = 'member' if member else 'visitor'
    out = []
    for g in GROUPS:
        if g.get('gate') and not gates.get(g['gate'], False):
            continue
        items = [_item(it, member) for it in g['items']
                 if gates.get(it.get('gate', ''), True) and it.get('audience', side) == side]
        if items:
            out.append({'id': g['id'], 'label': g['label'], 'nojs_href': _href(g['nojs'])[0], 'items': items})
    return out


def resolve() -> dict:
    """The visitor nav for this request: URLs built, gates applied."""
    return {'groups': _groups(_gates(), False), 'links': [_item(x) for x in LINKS],
            'actions': [_item(x) for x in ACTIONS]}


def _member_gates(user) -> dict:
    gates = _gates()
    try:
        from app.services import blog_service
        gates['blog_post'] = gates['blog'] and bool(blog_service.can_publish(user)[0])
    except Exception:
        gates['blog_post'] = False
    try:
        from app.services import guide_service
        gates['guide'] = bool(guide_service.is_enabled(user))
    except Exception:
        gates['guide'] = False
    # Founder Track (FOUNDER_PLAN.md WP7): opt-in, hidden while the switch is off.
    try:
        from app.services import founder_feature
        gates['founder'] = bool(founder_feature.is_enabled(user))
    except Exception:
        gates['founder'] = False
    return gates


def _member_href(spec: dict, user) -> tuple:
    return _href(spec)


def _member_item(spec: dict, user) -> dict:
    out = {'id': spec['id'], 'title': spec['title'], 'desc': spec.get('desc', '')}
    if spec.get('action'):
        out.update(action=spec['action'], href=None, external=False)
    else:
        out['href'], out['external'] = _member_href(spec, user)
        out['current'] = _is_current(spec)
    return out


def resolve_member(user, is_sme: bool = False) -> dict:
    """The signed-in nav for this member: gates and roles applied."""
    gates = _member_gates(user)
    groups = []
    for g in MEMBER_GROUPS:
        items = [_member_item(it, user) for it in g['items'] if gates.get(it.get('gate', ''), True)]
        groups.append({'id': g['id'], 'label': g['label'], 'nojs_href': _href(g['nojs'])[0], 'items': items})
    roles = {'partner': bool(getattr(user, 'is_partner', False)), 'sme': bool(is_sme),
             'admin': bool(getattr(user, 'is_admin', False))}
    role_links = [_member_item(it, user) for it in MEMBER_ROLE_LINKS if roles[it['role']]]
    if roles['sme']:
        # Red dot: a member confirmed or declined a meeting and the SME hasn't
        # opened that member's page yet (sme_meeting_service.REPLY_TYPES).
        try:
            from app.services.sme_meeting_service import unread_reply_count
            n = unread_reply_count(getattr(user, 'id', None))
        except Exception:
            n = 0
        for it in role_links:
            if it['id'] == 'm_sme' and n:
                it['dot'] = n
    name = (getattr(user, 'full_name', None) or getattr(user, 'email', None) or 'Account').strip()
    account = {'id': MEMBER_ACCOUNT['id'], 'label': name, 'nojs_href': _href(MEMBER_ACCOUNT['nojs'])[0],
               'items': [_member_item(it, user) for it in MEMBER_ACCOUNT['items']]}
    # No top-level Dashboard link (2026-12-14): it is under For professionals and My work.
    return {'groups': groups, 'public_groups': _groups(_gates(), True), 'links': [_item(EMPLOYERS, True)],
            'role_links': role_links, 'account': account}
