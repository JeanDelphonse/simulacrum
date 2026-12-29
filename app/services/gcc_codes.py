"""The one code -> plain-label map for the Growth Command Center (GCC_V2_PLAN.md section 7).

The orchestrator's system graph names its parts with three-letter codes (ORC, BAY, CON ...).
Members see a plain label everywhere; the code may stay beside it as a small chip. Both the
"How Simi runs" view and the full system graph read this map, so a label is changed in one
place. Codes were checked against _NODE_CATALOG in app/blueprints/layer6/routes.py.
"""
from __future__ import annotations

# System parts: code -> (plain label, one-line purpose)
SYSTEM = {
    'ORC': ('Orchestrator', 'Runs the loop, picks the order, hands off to you when a decision is needed'),
    'BAY': ('Ranking', 'Scores each agent on what has worked so far'),
    'EXP': ('Explore or focus', 'Decides whether to try new approaches or repeat what worked'),
    'DAG': ('Scheduler', 'Puts agents in an order where each one has what it needs'),
    'ESC': ('Escalations', 'Stops and asks you before anything that needs your approval'),
    'GCC': ('Command Center', 'This page: what happened and what needs you'),
    'NUM': ('Numbers', 'The figures shown on your Command Center'),
    'ACT': ('Actions', 'The actions shown on your Command Center'),
    'MOM': ('Signals', 'The leading signals you track on Results'),
    'APO': ('Apollo contact search', 'Finds contacts who match your offer'),
    'LIN': ('LinkedIn', 'Your LinkedIn account, when connected'),
    'CON': ('ConvertKit email list', 'Your email list, when connected'),
    'CAL': ('Calendar (Cal.com)', 'Your booking calendar, when connected'),
    'STR': ('Stripe payments', 'Payments you receive, when connected'),
    'FIN': ('Bank and brokerage (off)', 'Not used: brokerage execution is switched off'),
    'AUT': ('Your limits', 'The approval, spending and contact limits you set'),
    'CHN': ('Channels', 'Which channels may send without asking you each time'),
    'SPD': ('Spend limit', 'The most an agent may spend in a cycle'),
    'QHR': ('Quiet hours', 'Times when nothing is sent'),
    'LOG': ('Run log', 'A record of every step, for you and for audit'),
    'L1': ('Active income', 'Your layer 1 agents'),
    'L2': ('Leveraged income', 'Your layer 2 agents'),
    'L3': ('Productized income', 'Your layer 3 agents'),
    'L4': ('Automated income', 'Your layer 4 agents'),
    'L5': ('Wealth deployment', 'Your layer 5 agents'),
}

# The four steps of a cycle on "How Simi runs": (key, title, [codes]).
STEPS = (
    ('gather', 'Gather', ['APO', 'CON', 'LIN', 'CAL', 'STR']),
    ('rank', 'Rank', ['BAY', 'EXP']),
    ('run', 'Run', ['DAG', 'L1', 'AUT', 'ESC']),
    ('report', 'Report', ['LOG', 'GCC', 'MOM']),
)
# Items that group several codes into one line on "How Simi runs".
GROUPS = {
    'LIN': ('Your accounts', 'LinkedIn, calendar and payments, when connected', ['LIN', 'CAL', 'STR']),
    'L1': ('Your agents', 'The agents you turned on, layer by layer', ['L1', 'L2', 'L3', 'L4', 'L5']),
    'AUT': ('Your limits', 'The approval, spending and contact limits you set', ['AUT', 'CHN', 'SPD', 'QHR']),
    'MOM': ('Signals', 'Leading signals and actions you track', ['MOM', 'ACT', 'NUM']),
}
_GROUPED_AWAY = {'CAL', 'STR'}   # shown inside "Your accounts"


def _agent_codes() -> dict:
    """agent code -> display name, from the same table the graph uses."""
    out = {}
    try:
        from app.blueprints.layer6.routes import _NODE_CATALOG
        from app.services.manage_agents_page import display_name
        for n in _NODE_CATALOG:
            if n.get('action_type') and n['id'] not in SYSTEM:
                out.setdefault(n['id'], display_name(n.get('label') or n['action_type']))
    except Exception:    # the map still covers every system code
        pass
    return out


def labels() -> dict:
    """code -> plain label, for every code the graph can show."""
    out = {code: label for code, (label, _p) in SYSTEM.items()}
    for code, name in _agent_codes().items():
        out.setdefault(code, name)
    return out


def how_columns(node_states: dict | None = None) -> list:
    """The four "How Simi runs" columns. node_states: code -> {'status': ...} for the latest
    cycle (from _node_states_for_cycle); a step item is ticked when any of its codes completed."""
    node_states = node_states or {}
    done_states = {'complete', 'active', 'running'}
    cols = []
    for key, title, codes in STEPS:
        items = []
        for code in codes:
            if code in _GROUPED_AWAY:
                continue
            if code in GROUPS:
                label, purpose, members = GROUPS[code]
            else:
                label, purpose = SYSTEM[code]
                members = [code]
            ticked = any((node_states.get(c) or {}).get('status') in done_states for c in members)
            items.append({'label': label, 'purpose': purpose, 'codes': members, 'ticked': ticked})
        cols.append({'key': key, 'title': title, 'items': items})
    return cols
