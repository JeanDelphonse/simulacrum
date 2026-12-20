"""/ventures: SDVA ventures for buyers and operators (docs/sdva-ventures-claude-code.md).

    /ventures            the list and detail page (?venture=<slug> selects one)
    /ventures/event      first-party analytics beacons (select, buy click)

Registered with no prefix.
"""
from __future__ import annotations

from flask import Blueprint

ventures_bp = Blueprint('ventures', __name__)

from app.blueprints.ventures import routes  # noqa: E402,F401
