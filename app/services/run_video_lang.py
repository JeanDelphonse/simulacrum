"""Run Videos language packs (SIM-PRD-RUNVIDEO-001 Phase 4).

English is built in: line templates (Admin > Run Videos), counsel wording
(legal_text rv_* keys) and the fixed strings below. Any other language is an
Admin-supplied pack, stored in the rv_language_packs setting:

    {"es": {"name": "Español",
            "templates": {... same groups and kinds as the line templates ...},
            "legal":     {"rv_disclaimer": "...", ...every key in LEGAL_KEYS...},
            "strings":   {"title_cycle": "Ciclo {n}", ...every key in STRINGS...},
            "agent_labels": {"cold_email_campaign": "..."},     # optional
            "voice_model": "eleven_multilingual_v2"}}            # optional

No machine translation: a language is offered to members only when its pack is
complete, keeps every {placeholder} of the English text, and passes the
banned-phrase check. The cycle reasoning (free text, English) is never used in
another language; the pack's fallback line is spoken instead.
"""
from __future__ import annotations

import copy
import re
import string

# Counsel wording that reaches a script, the film or a share page.
LEGAL_KEYS = (
    'rv_quiet_cycle', 'rv_member_intro', 'rv_member_back', 'rv_l5_note',
    'rv_gate_all', 'rv_gate_mixed', 'rv_gate_channels', 'rv_gate_none',
    'rv_private_label', 'rv_disclaimer', 'rv_member_voice_note', 'rv_not_advice', 'rv_footer',
    'rv_share_intro', 'rv_share_note',
)

# Fixed strings of the script builder and the film page (English).
STRINGS = {
    # title card
    'title_cycle': 'Cycle {n}',
    'title_phase': '{phase} phase',
    'title_engine': "{first_name}'s engine, this cycle",
    'title_engine_anon': 'Your engine, this cycle',
    'title_active': '{active} of {total} agents active',
    # agent lines: where the contacts work ("... new contacts in Fintech")
    'industry_clause': 'in {industry}',
    # end card
    'stat_dispatched': 'Agents dispatched',
    'stat_contacts': 'Contacts added',
    'stat_emails': 'Emails sent',
    'stat_replies': 'Replies',
    'stat_approved': 'Drafts you approved',
    'stat_calls': 'Calls booked',
    # dates: {month} is the month's name from the months string (comma separated)
    'months': 'Jan,Feb,Mar,Apr,May,Jun,Jul,Aug,Sep,Oct,Nov,Dec',
    'date': '{month} {day}, {year}',
    'date_short': '{month} {day}',
    # film page
    'header': '{cycle} · {engine} · {private}',
    'header_engine': "{first_name}'s engine",
    'header_engine_anon': 'Your engine',
    'header_share': '{cycle} · Shared by {first_name}',
    'ui_you': 'You',
    'ui_agents': 'Your agents',
    'ui_agents_share': "{first_name}'s agents",
    'ui_world': 'The world',
    'ui_reviews': 'Reviews and approves',
    'ui_approval': 'Your approval',
    'ui_crm': 'CRM',
    'ui_contacts_added': 'contacts added',
    'ui_calendar': 'Calendar',
    'ui_no_calls': 'no calls yet',
    'ui_call_booked': 'call booked',
    'ui_prospects': '{industry} prospects',
    'ui_prospects_any': 'Prospects',
    'ui_orchestrator': 'Orchestrator',
    'ui_next': 'Next: {label}',
    'ui_ai_voice': '{first_name} · AI voice',
    'tok_review': 'Review',
    'tok_call': 'Call',
    'tok_waiting': 'Waiting',
    'tok_next': 'Next',
}

ENGLISH = 'en'
_CODE = re.compile(r'^[a-z]{2,3}(-[A-Z]{2})?$')


class PackError(ValueError):
    pass


def placeholders(text: str) -> set:
    try:
        return {f for _, f, _, _ in string.Formatter().parse(text or '') if f}
    except ValueError:
        raise PackError('Unbalanced braces in: %s' % (text or '')[:80])


def english_pack(templates: dict | None = None) -> dict:
    """The English text a translator starts from (the current Admin templates)."""
    from app.services import legal_text
    from app.services import run_video_config as rvc
    return {
        'name': 'English',
        'templates': copy.deepcopy(templates if templates is not None else rvc.templates()),
        'legal': {k: legal_text.DEFAULTS[k][1] if k in legal_text.DEFAULTS else '' for k in LEGAL_KEYS},
        'strings': dict(STRINGS),
        'agent_labels': {},
    }


def _same_slots(where: str, english: str, translated) -> str:
    if not isinstance(translated, str) or not translated.strip():
        raise PackError('%s is missing or empty.' % where)
    want, got = placeholders(english), placeholders(translated)
    if want != got:
        raise PackError('%s must use exactly these placeholders: %s (found: %s).'
                        % (where, ', '.join('{%s}' % p for p in sorted(want)) or 'none',
                           ', '.join('{%s}' % p for p in sorted(got)) or 'none'))
    return translated.strip()


def validate_pack(code: str, pack) -> dict:
    """A complete, clean pack, or PackError saying exactly what is wrong."""
    from app.services import run_video_config as rvc
    from app.services.compliance_filter import banned_phrases
    if not isinstance(code, str) or not _CODE.match(code) or code == ENGLISH:
        raise PackError('Language code %r must look like "es" or "pt-BR" (English is built in).' % code)
    if not isinstance(pack, dict):
        raise PackError('%s: the pack must be an object.' % code)
    en = english_pack(rvc.DEFAULT_TEMPLATES)
    out = {'name': str(pack.get('name') or '').strip()[:40], 'templates': {}, 'legal': {}, 'strings': {},
           'agent_labels': {}}
    if not out['name']:
        raise PackError('%s: give the language a name, e.g. "Español".' % code)
    tpl = pack.get('templates')
    if not isinstance(tpl, dict):
        raise PackError('%s: "templates" is missing.' % code)
    for group, rows in en['templates'].items():
        if group == 'by_agent':
            out['templates']['by_agent'] = {}
            for at, kinds in (tpl.get('by_agent') or {}).items():
                if not isinstance(kinds, dict):
                    raise PackError('%s: templates.by_agent.%s must be an object.' % (code, at))
                out['templates']['by_agent'][str(at)] = {
                    k: _same_slots('%s: templates.by_agent.%s.%s' % (code, at, k), en['templates']['agent'][k], v)
                    for k, v in kinds.items() if k in en['templates']['agent']}
            continue
        got = tpl.get(group)
        if not isinstance(got, dict):
            raise PackError('%s: templates.%s is missing.' % (code, group))
        out['templates'][group] = {k: _same_slots('%s: templates.%s.%s' % (code, group, k), line, got.get(k))
                                   for k, line in rows.items()}
    legal = pack.get('legal') or {}
    out['legal'] = {k: _same_slots('%s: legal.%s' % (code, k), en['legal'][k], legal.get(k)) for k in LEGAL_KEYS}
    strings_ = pack.get('strings') or {}
    out['strings'] = {k: _same_slots('%s: strings.%s' % (code, k), v, strings_.get(k)) for k, v in STRINGS.items()}
    if len([m for m in out['strings']['months'].split(',') if m.strip()]) != 12:
        raise PackError('%s: strings.months needs 12 month names, separated by commas.' % code)
    labels = pack.get('agent_labels') or {}
    if not isinstance(labels, dict):
        raise PackError('%s: agent_labels must be an object of action_type: name.' % code)
    out['agent_labels'] = {str(k): str(v).strip()[:120] for k, v in labels.items() if str(v).strip()}
    if pack.get('voice_model'):
        out['voice_model'] = str(pack['voice_model']).strip()[:100]
    blob = []
    for group in out['templates'].values():
        for v in group.values():
            blob += list(v.values()) if isinstance(v, dict) else [v]
    blob += list(out['legal'].values()) + list(out['strings'].values()) + list(out['agent_labels'].values())
    banned = banned_phrases('\n'.join(blob))
    if banned:
        raise PackError('%s: uses banned earnings phrases: %s.' % (code, ', '.join(banned)))
    return out


def validate_packs(data) -> dict:
    if data in (None, ''):
        return {}
    if not isinstance(data, dict):
        raise PackError('Language packs must be an object of code: pack.')
    return {code: validate_pack(code, pack) for code, pack in data.items()}


def packs() -> dict:
    from app.services import run_video_config as rvc
    return rvc.get('rv_language_packs') or {}


def pack_for(code: str | None) -> dict | None:
    """The pack for a language code, or None for English / an unknown code."""
    if not code or code == ENGLISH:
        return None
    pack = packs().get(code)
    return dict(pack, code=code) if pack else None


def choices() -> list:
    """[(code, name)] the members can pick: English first, then complete packs."""
    return [(ENGLISH, 'English')] + sorted(((c, p['name']) for c, p in packs().items()), key=lambda x: x[1])


def strings_for(pack: dict | None) -> dict:
    return dict(pack['strings']) if pack else dict(STRINGS)


def voice_model_for(code: str | None) -> str:
    """The ElevenLabs model for a video's language: the pack's own model when it
    names one, else the Admin voice model."""
    from app.services import run_video_config as rvc
    pack = pack_for(code)
    return (pack or {}).get('voice_model') or rvc.get('rv_voice_model')


def user_language(user) -> tuple:
    """(code, pack) for a member's chosen video language; English (None pack)
    when they chose none or the pack is gone or incomplete."""
    code = (getattr(user, 'run_video_language', None) or ENGLISH) if user is not None else ENGLISH
    pack = pack_for(code)
    return (code, pack) if pack else (ENGLISH, None)
