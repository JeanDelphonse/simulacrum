"""Run Videos, "Your Cycle, Replayed" (SIM-PRD-RUNVIDEO-001; sql/096).

One row per (cycle, voice mode, cut): the private video, and optionally a
redacted share cut (sql/097). Every status change writes a RunVideoEvent
(run_video_service.transition). Clips are cached narration lines, keyed by
voice id and text hash; a member voice's clips belong to that member only.
"""
from __future__ import annotations

import json
from datetime import datetime

from app.extensions import db
from utils.id_gen import generate_pk


class RunVideo(db.Model):
    __tablename__ = 'run_videos'
    # sql/097: a cycle can have a shareable cut beside its private video
    __table_args__ = (db.UniqueConstraint('cycle_id', 'voice_mode', 'cut', name='uq_run_videos_cycle_voice_cut'),)

    CUT_PRIVATE = 'private'
    CUT_SHARE = 'share'

    STATUS_QUIET = 'quiet'
    STATUS_QUIET_RECAP = 'quiet_recap'
    STATUS_SCRIPTED = 'scripted'
    STATUS_AWAITING_REVIEW = 'awaiting_review'
    STATUS_QUEUED = 'queued'
    STATUS_CAPPED = 'capped'
    STATUS_RENDERING = 'rendering'
    STATUS_READY = 'ready'
    STATUS_EXPIRED = 'expired'
    STATUS_FAILED = 'failed'
    STATUS_SUPERSEDED = 'superseded'
    STATUSES = (STATUS_QUIET, STATUS_QUIET_RECAP, STATUS_SCRIPTED, STATUS_AWAITING_REVIEW, STATUS_QUEUED,
                STATUS_CAPPED, STATUS_RENDERING, STATUS_READY, STATUS_EXPIRED, STATUS_FAILED, STATUS_SUPERSEDED)

    VOICE_STANDARD = 'standard'
    VOICE_MEMBER = 'member'

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    simulation_id = db.Column(db.String(9), db.ForeignKey('simulations.id', ondelete='CASCADE'),
                              nullable=False, index=True)
    cycle_id = db.Column(db.String(9), db.ForeignKey('layer6_cycles.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.String(9), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, index=True)
    script_json = db.Column(db.Text, nullable=True)
    script_hash = db.Column(db.String(64), nullable=True)
    voice_mode = db.Column(db.String(10), nullable=False, default=VOICE_STANDARD)
    photo_used = db.Column(db.Boolean, nullable=False, default=False)
    duration_s = db.Column(db.Numeric(7, 2), nullable=True)
    video_path = db.Column(db.String(500), nullable=True)
    thumb_path = db.Column(db.String(500), nullable=True)
    chars_used = db.Column(db.Integer, nullable=False, default=0)
    voice_cost_usd = db.Column(db.Numeric(10, 4), nullable=False, default=0)
    render_seconds = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    render_cost_usd = db.Column(db.Numeric(10, 4), nullable=False, default=0)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    ready_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    # Phase 4 (sql/097)
    cut = db.Column(db.String(10), nullable=False, default=CUT_PRIVATE)
    language = db.Column(db.String(10), nullable=False, default='en')
    share_token = db.Column(db.String(64), nullable=True, unique=True)
    share_expires_at = db.Column(db.DateTime, nullable=True)
    share_revoked_at = db.Column(db.DateTime, nullable=True)

    @property
    def script(self):
        try:
            return json.loads(self.script_json) if self.script_json else None
        except ValueError:
            return None


class RunVideoEvent(db.Model):
    __tablename__ = 'run_video_events'

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    run_video_id = db.Column(db.String(9), db.ForeignKey('run_videos.id', ondelete='CASCADE'),
                             nullable=False, index=True)
    event = db.Column(db.String(40), nullable=False)
    from_status = db.Column(db.String(20), nullable=True)
    to_status = db.Column(db.String(20), nullable=True)
    actor = db.Column(db.String(20), nullable=False)
    detail = db.Column(db.Text, nullable=True)
    ts = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class RunVideoClip(db.Model):
    __tablename__ = 'run_video_clips'
    __table_args__ = (db.UniqueConstraint('voice_id', 'text_hash', name='uq_run_video_clips_voice_text'),)

    id = db.Column(db.String(9), primary_key=True, default=generate_pk)
    voice_id = db.Column(db.String(64), nullable=False)
    voice_mode = db.Column(db.String(10), nullable=False)
    owner_user_id = db.Column(db.String(9), nullable=True, index=True)
    text_hash = db.Column(db.String(64), nullable=False)
    chars = db.Column(db.Integer, nullable=False, default=0)
    duration_ms = db.Column(db.Integer, nullable=False, default=0)
    path = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
