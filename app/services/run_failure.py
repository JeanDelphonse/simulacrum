"""Why an agent run failed or stopped, in words a member can act on (GCC run status).

AgentAction.error_message holds whatever the failure path wrote: a raw exception
string, the stale-run message, or "Stopped by user". Members see a plain
sentence from reason(); admins also see the raw text (detail()), because the raw
text can name internals (model ids, hosts, SQL) that members shouldn't need.

A queue entry that failed with no agent run at all never started: the cycle
runs its agents one after another in the web process, and when the host
recycles that process the agents still waiting are marked failed later by
layer6.recover_stale_dispatches.
"""
from __future__ import annotations

NEVER_STARTED = ("Never started: the server restarted before this agent's turn came. "
                 "It can run again next cycle.")

# (words to look for in the lowercased error, member-facing reason). First match wins.
_RULES = (
    (('stopped by user',), 'You stopped it.'),
    (('restarted by user',), 'You restarted it.'),
    (('worker process recycled', 'stale cleanup', 'interrupted: the server'),
     'Interrupted: the server restarted while it was running. It can run again next cycle.'),
    (('credit balance', 'billing', 'insufficient_quota', 'payment required'),
     "SimiSI's AI service was unavailable (an account issue on our side, not yours)."),
    (('rate limit', 'rate_limit', '429', 'overloaded', '529', 'too many requests'),
     'The AI service was busy. Trying again later usually works.'),
    (('timed out', 'timeout', 'deadline'),
     'It took too long to get an answer and was stopped.'),
    (('jsondecodeerror', 'expecting value', 'unterminated string', 'invalid json', 'could not parse'),
     "The agent's answer came back incomplete, so it couldn't be used."),
    (('not connected', 'no integration', 'reconnect'),
     'An account it needs is not connected.'),
    (('connectionerror', 'connection refused', 'connection reset', 'name resolution', 'max retries exceeded',
      'apiconnectionerror'),
     "It couldn't reach a service it needed."),
    (('authentication', 'invalid x-api-key', 'invalid api key', '401'),
     "SimiSI's AI service rejected the request (a setup issue on our side, not yours)."),
)

UNKNOWN = 'Something unexpected stopped it.'


def reason(error_message: str | None, started: bool = True) -> str:
    """One plain sentence for a failed or stopped run."""
    if not started:
        return NEVER_STARTED
    text = (error_message or '').lower()
    if not text:
        return UNKNOWN
    for needles, words in _RULES:
        if any(n in text for n in needles):
            return words
    return UNKNOWN


def detail(error_message: str | None, limit: int = 300) -> str:
    """The raw error, trimmed, for admins only."""
    text = ' '.join((error_message or '').split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def viewer_is_admin() -> bool:
    """True when the signed-in user is an admin (the raw error is for them only)."""
    try:
        from flask_login import current_user
        return bool(current_user and current_user.is_authenticated and getattr(current_user, 'is_admin', False))
    except Exception:
        return False
