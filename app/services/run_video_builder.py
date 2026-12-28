"""Run Videos script builder (SIM-PRD-RUNVIDEO-001; RUN_VIDEOS_PLAN.md Phase 1).

Pure and deterministic: the same cycle record, world record, settings and
legal wording always give the same script and the same hash. Nothing here
reads the clock, the database or the network.

Ported from docs/World/build_run.py, with its known faults fixed:
- "sent" counts sends only (the reference added opens, replies and bounces);
- no hardcoded agent count, layout, voices, caps or wording;
- no crash when there is no booking or no contact-finding agent.

Guards (BuildError on failure, nothing is saved):
- no contact name, email, company or phone number from the cycle's records,
  and nothing shaped like an email address or phone number, anywhere in the
  script;
- no banned earnings phrase (config/compliance_phrases.json);
- the orchestrator's reasoning, the only free text, is cut to its first two
  sentences; if that still names a contact or uses a banned phrase it is
  replaced by the fallback line.
"""
from __future__ import annotations

import hashlib
import json
import re
import string
from datetime import datetime

SCRIPT_VERSION = 1

_WORDS = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten')
_EMAIL = re.compile(r'[^\s@<>"]+@[^\s@<>"]+\.[A-Za-z]{2,}')
_PHONE = re.compile(r'(?:\+?\d[\s().-]*){7,}')
_URL = re.compile(r'https?://|www\.', re.IGNORECASE)
_SENTENCE = re.compile(r'(?<=[.!?])\s+')

# Which template line an agent gets, by what its records show (first match wins).
KIND_ORDER = ('layer5', 'escalated', 'failed', 'contacts', 'emails', 'review', 'running', 'done')


class BuildError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class _Blank(dict):
    def __missing__(self, key):
        return ''


def _fill(template: str, **values) -> str:
    try:
        out = string.Formatter().vformat(template or '', (), _Blank(values))
    except (ValueError, IndexError):
        out = template or ''
    return ' '.join(out.split())


def word(n: int, capital: bool = False) -> str:
    w = _WORDS[n] if 0 <= n < len(_WORDS) else str(n)
    return w[:1].upper() + w[1:] if capital else w


def _date(iso: str | None) -> str:
    if not iso:
        return ''
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return ''
    return '%s %d, %d' % (d.strftime('%b'), d.day, d.year)


def _when(iso: str | None) -> str:
    if not iso:
        return ''
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return ''
    return '%s %d' % (d.strftime('%b'), d.day)


def first_sentences(text: str, n: int = 2, max_chars: int = 320) -> str:
    parts = [p.strip() for p in _SENTENCE.split(' '.join((text or '').split())) if p.strip()]
    out = ' '.join(parts[:n])
    if len(out) > max_chars:
        cut = out[:max_chars].rsplit(' ', 1)[0].rstrip(',;:')
        out = cut + '.' if not cut.endswith(('.', '!', '?')) else cut
    return out


def _leaks(text: str, forbidden_low: list) -> list:
    low = (text or '').lower()
    hits = [f for f in forbidden_low if f in low]
    if _EMAIL.search(text or ''):
        hits.append('an email address')
    if _PHONE.search(text or ''):
        hits.append('a phone number')
    if _URL.search(text or ''):
        hits.append('a link')
    return hits


def _banned(text: str) -> list:
    from app.services.compliance_filter import banned_phrases
    return banned_phrases(text)


def agent_kind(agent: dict) -> str:
    f = agent.get('facts') or {}
    checks = {
        'layer5': int(agent.get('layer') or 0) == 5,
        'escalated': agent.get('status') == 'escalated',
        'failed': agent.get('status') == 'failed',
        'contacts': f.get('contacts_added', 0) > 0,
        'emails': f.get('emails_sent', 0) > 0,
        'review': f.get('pending_approvals', 0) > 0,
        'running': agent.get('status') == 'dispatched',
        'done': True,
    }
    return next(k for k in KIND_ORDER if checks[k])


def _agent_line(agent: dict, templates: dict, top_industry: str) -> tuple:
    kind = agent_kind(agent)
    f = agent.get('facts') or {}
    override = (templates.get('by_agent') or {}).get(agent['action_type']) or {}
    tpl = override.get(kind) or templates['agent'][kind]
    replies = f.get('replies', 0)
    text = _fill(
        tpl,
        label=agent['label'],
        contacts_added=f.get('contacts_added', 0),
        emails_sent=f.get('emails_sent', 0),
        emails_sent_word=word(f.get('emails_sent', 0), capital=True),
        replies=replies,
        industry_clause=(' in %s' % top_industry) if top_industry else '',
        reply_clause=_fill(templates['world']['reply_clause'], replies_word=word(replies)) if replies else '',
        pending=f.get('pending_approvals', 0),
    )
    refs = ['queue:%s' % agent['queue_id'], 'queue:%s.status' % agent['queue_id']]
    refs += ['queue:%s.%s' % (agent['queue_id'], k) for k in ('contacts_added', 'emails_sent', 'replies',
                                                              'pending_approvals') if f.get(k)]
    return kind, text, refs


def _seconds(text: str, cfg: dict) -> float:
    return round(len(text) / float(cfg['rv_chars_per_second']) + float(cfg['rv_scene_pad_seconds']), 2)


_SINGULAR = {'contacts': 'contact', 'replies': 'reply', 'emails': 'email', 'drafts': 'draft', 'calls': 'call',
             'messages': 'message', 'agents': 'agent', 'prospects': 'prospect', 'meetings': 'meeting'}
_ONE_RE = re.compile(r'\b(1|[Oo]ne)((?: new)?) (%s)\b' % '|'.join(_SINGULAR))


def _singular(text):
    """'1 new contacts' -> '1 new contact', 'One replies' -> 'One reply' (templates
    are written in the plural; a count of one reads wrong in a voice line)."""
    if not isinstance(text, str):
        return text
    return _ONE_RE.sub(lambda m: '%s%s %s' % (m.group(1), m.group(2), _SINGULAR[m.group(3)]), text)


def _scene(sid, kind, cfg, text=None, speaker=None, caption=None, hud=None, refs=(), **extra):
    text, caption, hud = _singular(text), _singular(caption), _singular(hud)
    dur = _seconds(text, cfg) if text else float(cfg['rv_silent_scene_seconds'])
    s = {'id': sid, 'kind': kind, 'speaker': speaker, 'text': text, 'caption': caption or text,
         'hud': hud, 'dur': dur, 'source_refs': list(refs)}
    s.update(extra)
    return s


def is_quiet(record: dict) -> bool:
    return int(record.get('dispatched') or 0) == 0


def gate_key(record: dict) -> str | None:
    """Which approval string the records support (COUNSEL_REVIEW_RUN_VIDEOS item 1)."""
    sent = record['emails']['sent']
    approved = record['approvals']['approved']
    if sent:
        if record['emails']['approved_sends'] >= sent:
            return 'rv_gate_all'
        return 'rv_gate_mixed' if approved else 'rv_gate_channels'
    return 'rv_gate_none' if approved else None


def build(record: dict, world: dict, cfg: dict, legal, forbidden=(), voice_mode: str | None = None) -> dict:
    """The script for one cycle. ``legal(key, **values)`` returns counsel wording.

    Raises BuildError('quiet') for a cycle with no dispatched agents, and
    BuildError('pii' | 'banned') when a guard fails."""
    if is_quiet(record):
        raise BuildError('quiet', legal('rv_quiet_cycle'))

    templates = cfg['rv_line_templates']
    forbidden_low = sorted({f.lower() for f in forbidden if f and len(f.strip()) >= 3})
    member = record['member']
    if voice_mode is None:
        voice_mode = 'member' if member.get('voice_on') else 'standard'
    member_voice = voice_mode == 'member'
    member_left = int(cfg['rv_max_member_lines']) if member_voice else 0
    cyc = record['cycle']
    n = cyc['number']
    industries = record['contacts'].get('industries') or {}
    top_industry = next(iter(industries), '')
    active = world.get('active') or []
    total = int(world.get('total') or 0)
    scenes = []

    # 1. Title
    title = [
        ' · '.join(p for p in ('Cycle %d' % n, _date(cyc['completed_at']),
                               ('%s phase' % cyc['phase']) if cyc['phase'] else '') if p),
        "%s's engine, this cycle" % member['first_name'] if member['first_name'] else 'Your engine, this cycle',
        ' · '.join(p for p in (record['simulation'].get('expertise_zone') or '',
                               ('%d of %d agents active' % (len(active), total)) if total else '') if p),
    ]
    scenes.append(_scene('title', 'title', cfg, caption=title[0], hud=None,
                         refs=['cycle:number', 'cycle:completed_at', 'cycle:phase', 'world:active'], lines=title))

    # 2. Member intro (own AI voice only)
    if member_left > 0:
        scenes.append(_scene('member_intro', 'member', cfg, text=legal('rv_member_intro', n=n), speaker='member',
                             refs=['cycle:number']))
        member_left -= 1

    # 3. Orchestrator reasoning: the only free text
    orch = templates['orchestrator']
    reasoning = first_sentences(cyc['reasoning'], 2, int(cfg['rv_max_reasoning_chars']))
    reasoning_ref = 'cycle:reasoning'
    if not reasoning or _leaks(reasoning, forbidden_low) or _banned(reasoning):
        reasoning, reasoning_ref = _fill(orch['fallback_reasoning']), 'template:orchestrator.fallback_reasoning'
    greeting = _fill(orch['greeting'], first_name=member['first_name']) if member['first_name'] else ''
    scenes.append(_scene('reasoning', 'orchestrator', cfg, text=' '.join(p for p in (greeting, reasoning) if p),
                         speaker='orchestrator', hud=_fill(orch['reasoning_hud']),
                         refs=[reasoning_ref]))

    # 4. Dispatch
    dispatched = [a for a in record['agents'] if a['dispatched'] or a['status'] == 'escalated']
    scenes.append(_scene('dispatch', 'dispatch', cfg, hud=_fill(orch['dispatch'], dispatched=record['dispatched']),
                         refs=['queue:%s' % a['queue_id'] for a in dispatched],
                         agents=[a['action_type'] for a in dispatched],
                         # catalog names for the film's tiles (agents without a line too)
                         agent_meta=[{'key': a['action_type'], 'label': a['label'], 'layer': a['layer']}
                                     for a in dispatched]))

    # 5. One line per agent, highest projected value first (ties keep queue order)
    order = sorted(range(len(dispatched)), key=lambda i: (-float(dispatched[i]['projected_value'] or 0), i))
    ranked = [dispatched[i] for i in order]
    cap = int(cfg['rv_max_agent_lines'])
    agent_scenes = []
    for a in ranked[:cap]:
        kind, text, refs = _agent_line(a, templates, top_industry)
        extra = {'agent': a['action_type'], 'label': a['label'], 'layer': a['layer'], 'line_kind': kind}
        if kind == 'layer5':
            extra['note'] = legal('rv_l5_note')
        agent_scenes.append(_scene('agent_%s' % a['queue_id'], 'agent', cfg, text=text,
                                   speaker='agent:%s' % a['action_type'], refs=refs, **extra))
    scenes.extend(agent_scenes)
    if len(ranked) > cap:
        scenes.append(_scene('more', 'more', cfg, hud=_fill(orch['more'], more=len(ranked) - cap),
                             refs=['queue:%s' % a['queue_id'] for a in ranked[cap:]]))

    # 6. Approval gate
    gk = gate_key(record)
    if gk:
        gate_text = legal(gk, approved=record['approvals']['approved'])
        gate_refs = ['approvals:approved', 'emails:sent', 'emails:approved_sends']
        if member_left > 0:
            scenes.append(_scene('gate', 'gate', cfg, text=gate_text, speaker='member', refs=gate_refs))
            member_left -= 1
        else:
            scenes.append(_scene('gate', 'gate', cfg, hud=gate_text, caption=gate_text, refs=gate_refs))

    # 7. What came back
    em = record['emails']
    world_t = templates['world']
    if em['sent']:
        scenes.append(_scene('came_back', 'results', cfg,
                             hud=_fill(world_t['came_back'], replied=em['replied'], opened=em['opened'],
                                       bounced=em['bounced']),
                             refs=['emails:replied', 'emails:opened', 'emails:bounced'], counts=dict(em)))
    bookings = record.get('bookings') or []
    when = _when(bookings[0]['when']) if bookings else ''
    if member_left > 0 and (em['replied'] or bookings):
        clause = _fill(world_t['booking_clause'], when=when) if bookings else ''
        scenes.append(_scene('back', 'member', cfg, speaker='member',
                             text=legal('rv_member_back', replies=word(em['replied'], capital=True),
                                        booking_clause=clause),
                             refs=['emails:replied'] + (['bookings:0'] if bookings else [])))
        member_left -= 1
    elif bookings:
        scenes.append(_scene('booking', 'booking', cfg, speaker='orchestrator',
                             text=_fill(world_t['booking'], when=when), refs=['bookings:0']))

    # 8. Waiting for the member
    if record.get('pending'):
        scenes.append(_scene('waiting', 'waiting', cfg, hud=_fill(world_t['waiting'], pending=record['pending']),
                             refs=['plan_steps:pending']))

    # 9. Suggested next agent
    sug = world.get('suggestion')
    if sug:
        scenes.append(_scene('suggest', 'orchestrator', cfg, speaker='orchestrator',
                             text=_fill(orch['suggest'], label=sug['label'], reason=sug['reason']),
                             refs=['world:suggestion'], agent=sug['action_type'], label=sug['label']))

    # 10. End card
    stats = [
        {'label': 'Agents dispatched', 'value': record['dispatched'], 'ref': 'queue:dispatched'},
        {'label': 'Contacts added', 'value': record['contacts']['added'], 'ref': 'contacts:added'},
        {'label': 'Emails sent', 'value': em['sent'], 'ref': 'emails:sent'},
        {'label': 'Replies', 'value': em['replied'], 'ref': 'emails:replied'},
        {'label': 'Drafts you approved', 'value': record['approvals']['approved'], 'ref': 'approvals:approved'},
        {'label': 'Calls booked', 'value': len(bookings), 'ref': 'bookings'},
    ]
    notes = [legal('rv_private_label'), legal('rv_disclaimer')]
    if member_voice:
        notes.append(legal('rv_member_voice_note'))
    notes += [legal('rv_not_advice'), legal('rv_footer')]
    end = _scene('end', 'end', cfg, refs=[s['ref'] for s in stats], stats=stats, notes=notes)
    end['dur'] = float(cfg['rv_end_card_seconds'])

    # Length cap: drop the lowest-ranked agent lines first, keep at least one
    max_s = float(cfg['rv_max_seconds'])
    trimmed = 0

    def total_s():
        return sum(s['dur'] for s in scenes) + end['dur']
    while total_s() > max_s and sum(1 for s in scenes if s['kind'] == 'agent') > 1:
        last = max(i for i, s in enumerate(scenes) if s['kind'] == 'agent')
        scenes.pop(last)
        trimmed += 1
    scenes.append(end)

    script = {
        'version': SCRIPT_VERSION,
        'cycle_id': cyc['id'],
        'cycle_number': n,
        'voice_mode': voice_mode,
        'photo': bool(member.get('photo')),
        'member': {'first_name': member['first_name'], 'initials': member['initials'],
                   'avatar_path': member.get('avatar_path')},
        'scenes': scenes,
        'industry': top_industry,
        'trimmed_agent_lines': trimmed,
        'duration_s': round(total_s(), 2),
    }

    # Guards over every word that can reach the screen or a voice
    words = []
    for s in scenes:
        words += [s.get('text') or '', s.get('caption') or '', s.get('hud') or '', s.get('note') or '']
        words += list(s.get('lines') or []) + list(s.get('notes') or [])
        words += [x.get('label', '') for x in (s.get('stats') or [])]
    words.append(top_industry)
    blob = '\n'.join(w for w in words if w)
    leaks = _leaks(blob, forbidden_low)
    if leaks:
        raise BuildError('pii', 'The script would show contact details (%d match%s).'
                         % (len(leaks), '' if len(leaks) == 1 else 'es'))
    banned = _banned(blob)
    if banned:
        raise BuildError('banned', 'The script uses banned earnings phrases: %s.' % ', '.join(banned))

    script['hash'] = script_hash(script)
    return script


def script_hash(script: dict) -> str:
    body = {k: v for k, v in script.items() if k != 'hash'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
