from __future__ import annotations

import logging
import os

from flask import Flask, render_template

from app.config import get_config
from app.database.db import make_session_factory, init_db


def create_app(config=None) -> Flask:
    config = config or get_config()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    web_dir = os.path.join(root, "web")

    app = Flask(
        __name__,
        template_folder=os.path.join(web_dir, "templates"),
        static_folder=os.path.join(web_dir, "static"),
    )
    app.config["DEBUG"] = config.debug
    app.config["TICK_SECONDS"] = config.tick_seconds
    app.config["AI_MAX_RECENT_MESSAGES"] = config.ai_max_recent_messages
    app.config["AI_MAX_RELEVANT_MEMORIES"] = config.ai_max_relevant_memories

    logging.basicConfig(level=logging.DEBUG if config.debug else logging.INFO)

    engine, session_factory = make_session_factory(config.database_url)
    init_db(engine)
    app.extensions["lumi_session_factory"] = session_factory

    from app.ai.factory import build_ai_providers

    primary_provider, fallback_provider = build_ai_providers(config)
    logging.getLogger("lumi.startup").warning(
        "AI provider in use: %s",
        "none (deterministic fallback only - check AI_PROVIDER and the matching API key in .env)"
        if primary_provider is fallback_provider
        else primary_provider.name,
    )
    app.extensions["ai_primary_provider"] = primary_provider
    app.extensions["ai_fallback_provider"] = fallback_provider

    from app.ai.embedding_factory import build_embedding_provider

    app.extensions["embedding_provider"] = build_embedding_provider(config)

    @app.teardown_appcontext
    def remove_session(exception=None):
        session_factory.remove()

    from app.api.routes import bp as api_bp
    from app.api.memory_routes import bp as memory_bp
    from app.api.conversation_routes import bp as conversation_bp
    from app.api.system_routes import bp as system_bp
    from app.api.timer_routes import bp as timer_bp

    app.register_blueprint(api_bp)
    app.register_blueprint(memory_bp)
    app.register_blueprint(conversation_bp)
    app.register_blueprint(system_bp)
    app.register_blueprint(timer_bp)

    @app.get("/")
    def home():
        return render_template("index.html")

    @app.errorhandler(500)
    def handle_500(e):
        app.logger.exception("Unhandled server error")
        return {"error": "Internal server error"}, 500

    return app
