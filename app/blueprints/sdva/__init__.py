"""Self-Directed Venture Agent (SIM-PRD-SDVA-001).

    /admin/sdva                     runs (Run SDVA), settings, portfolio
    /admin/sdva/run/<id>            the live view (snapshot + SSE stream)
    /admin/sdva/api/...             admin JSON actions (same-origin, admin only)
    /try/<token>                    a concept-test landing page (public)
    /founder/buy/<listing_id>       the buyer's agreement and checkout

Declares its own full paths; registered with no prefix, before pages_bp.
"""
from __future__ import annotations

from flask import Blueprint

sdva_bp = Blueprint('sdva', __name__)

from app.blueprints.sdva import routes  # noqa: E402,F401
