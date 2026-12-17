"""
Read-only status info for the Settings screen. Never exposes API keys or
any secret — just enough for the UI to show "Lumi is running on Anthropic"
vs "Lumi is running on her own, without AI" honestly.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, current_app

bp = Blueprint("system_api", __name__, url_prefix="/api/system")


@bp.get("/info")
def system_info():
    primary = current_app.extensions["ai_primary_provider"]
    fallback = current_app.extensions["ai_fallback_provider"]

    return jsonify(
        {
            "ai_provider": primary.name,
            "ai_active": primary is not fallback,
        }
    )
