"""Run Videos, "Your Cycle, Replayed" (SIM-PRD-RUNVIDEO-001; RUN_VIDEOS_PLAN.md).

    GET  /api/simulations/<sid>/cycles/<cid>/run-video   storyboard for the owner only
    GET  /admin/run-videos                               settings and recent scripts (admin)
    GET/PUT /api/admin/run-videos/settings               the rv_* settings (admin)

Declares its own full paths; registered with no prefix, before pages_bp.
"""
from __future__ import annotations

from flask import Blueprint

run_videos_bp = Blueprint('run_videos', __name__)

from app.blueprints.run_videos import routes  # noqa: E402,F401
