"""Run Videos narration (RUN_VIDEOS_PLAN.md Phase 2).

Each spoken scene of a script becomes one clip: ElevenLabs text-to-speech in
the speaker's voice, cached by (voice id, model, text). A cached clip costs
nothing. A member's own voice is used only when the script was made in member
mode and the member still has consent and the opt-in; its clips are stored
under that member and never used for anyone else.

The ElevenLabs key is ELEVENLABS_API_KEY (cPanel app environment).
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
from datetime import datetime

logger = logging.getLogger(__name__)

_TTS_URL = 'https://api.elevenlabs.io/v1/text-to-speech/%s/with-timestamps'


class VoiceError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _clip_root() -> str:
    from flask import current_app
    return os.path.join(current_app.config['UPLOAD_FOLDER'], 'run_video_clips')


def text_hash(model: str, text: str) -> str:
    return hashlib.sha256(('%s\n%s' % (model, text)).encode('utf-8')).hexdigest()


def member_voice_ok(user) -> bool:
    return bool(user is not None and user.elevenlabs_voice_id and user.voice_consent_accepted_at
                and getattr(user, 'run_video_voice_opt_in_at', None))


def assign_voices(script: dict, user=None) -> dict:
    """speaker -> (voice_id, voice_mode). Agents take the agent voices in turn,
    in order of first appearance, so the same script always gets the same voices."""
    from app.services import run_video_config as rvc
    orch = rvc.get('rv_voice_orchestrator')
    agents = rvc.get('rv_voices_agents')
    out = {}
    i = 0
    for s in script['scenes']:
        sp = s.get('speaker')
        if not s.get('text') or not sp or sp in out:
            continue
        if sp == 'orchestrator':
            if not orch:
                raise VoiceError('voices', 'No orchestrator voice is set in Admin > Run Videos.')
            out[sp] = (orch, 'standard')
        elif sp == 'member':
            if script.get('voice_mode') != 'member' or not member_voice_ok(user):
                raise VoiceError('member_voice', 'The member voice is not available for this video.')
            out[sp] = (user.elevenlabs_voice_id, 'member')
        else:
            if not agents:
                raise VoiceError('voices', 'No agent voices are set in Admin > Run Videos.')
            out[sp] = (agents[i % len(agents)], 'standard')
            i += 1
    return out


def lines(script: dict, voices: dict, model: str) -> list:
    """The spoken lines of a script, in order, with their cache keys."""
    out = []
    for s in script['scenes']:
        if not s.get('text') or not s.get('speaker'):
            continue
        voice_id, mode = voices[s['speaker']]
        out.append({'scene_id': s['id'], 'text': s['text'], 'voice_id': voice_id, 'voice_mode': mode,
                    'text_hash': text_hash(model, s['text'])})
    return out


def _find(line, owner_id):
    from app.models.run_video import RunVideoClip
    q = RunVideoClip.query.filter_by(voice_id=line['voice_id'], text_hash=line['text_hash'])
    if line['voice_mode'] == 'member':
        q = q.filter_by(owner_user_id=owner_id, voice_mode='member')
    else:
        q = q.filter(RunVideoClip.owner_user_id.is_(None))
    clip = q.first()
    if clip and not os.path.exists(clip.path):
        return None
    return clip


def _tts(voice_id: str, text: str, model: str) -> tuple:
    """(mp3 bytes, duration ms) from ElevenLabs."""
    import requests
    from flask import current_app
    key = current_app.config.get('ELEVENLABS_API_KEY') or os.environ.get('ELEVENLABS_API_KEY', '')
    if not key:
        raise VoiceError('no_key', 'ELEVENLABS_API_KEY is not set in the app environment.')
    resp = requests.post(_TTS_URL % voice_id, headers={'xi-api-key': key, 'Content-Type': 'application/json'},
                         json={'text': text, 'model_id': model}, timeout=90)
    if resp.status_code >= 400:
        raise VoiceError('tts_%d' % resp.status_code, 'ElevenLabs returned %d.' % resp.status_code)
    data = resp.json()
    audio = base64.b64decode(data.get('audio_base64') or '')
    ends = ((data.get('alignment') or {}).get('character_end_times_seconds') or [])
    if not audio or not ends:
        raise VoiceError('tts_empty', 'ElevenLabs returned no audio.')
    return audio, int(round(float(ends[-1]) * 1000))


def synthesize(video, user, limit: int) -> dict:
    """Record up to ``limit`` missing clips for a video. Returns
    {'clips': [...ready...], 'pending': n}. Updates the video's character
    count and voice cost estimate for clips recorded now (cached clips are free)."""
    from app.extensions import db
    from app.models.run_video import RunVideoClip
    from app.services import run_video_config as rvc
    from utils.id_gen import generate_pk

    from app.services.run_video_lang import voice_model_for
    script = video.script
    model = voice_model_for(getattr(video, 'language', None))
    voices = assign_voices(script, user)
    todo = lines(script, voices, model)
    ready, pending, made = [], 0, 0
    for line in todo:
        clip = _find(line, video.user_id)
        if clip is None and made < limit:
            audio, ms = _tts(line['voice_id'], line['text'], model)
            folder = os.path.join(_clip_root(), hashlib.sha256(line['voice_id'].encode()).hexdigest()[:16])
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, line['text_hash'] + '.mp3')
            with open(path, 'wb') as fh:
                fh.write(audio)
            clip = RunVideoClip.query.filter_by(voice_id=line['voice_id'], text_hash=line['text_hash']).first()
            if clip is None:
                clip = RunVideoClip(id=generate_pk(), voice_id=line['voice_id'], text_hash=line['text_hash'])
                db.session.add(clip)
            clip.voice_mode = line['voice_mode']
            clip.owner_user_id = video.user_id if line['voice_mode'] == 'member' else None
            clip.chars, clip.duration_ms, clip.path, clip.created_at = len(line['text']), ms, path, datetime.utcnow()
            video.chars_used = int(video.chars_used or 0) + len(line['text'])
            rate = float(rvc.get('rv_voice_usd_per_1k_chars'))
            video.voice_cost_usd = float(video.voice_cost_usd or 0) + len(line['text']) / 1000.0 * rate
            made += 1
            db.session.commit()
        if clip is None:
            pending += 1
        else:
            ready.append({'scene_id': line['scene_id'], 'clip_id': clip.id, 'duration_ms': clip.duration_ms})
    return {'clips': ready, 'pending': pending, 'recorded': made}


def delete_member_clips(user_id: str) -> int:
    """Files and rows of a member's own-voice clips (voice deletion)."""
    from app.extensions import db
    from app.models.run_video import RunVideoClip
    n = 0
    for clip in RunVideoClip.query.filter_by(owner_user_id=user_id, voice_mode='member').all():
        try:
            if clip.path and os.path.exists(clip.path):
                os.remove(clip.path)
        except OSError:
            logger.warning('could not delete clip file %s', clip.id)
        db.session.delete(clip)
        n += 1
    db.session.commit()
    return n
