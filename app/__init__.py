"""Flask application factory for TrustChain AI."""

from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from flask import Flask, jsonify, request

from app.config import Config
from app.routes import main_bp
from database import DEFAULT_CSV_PATH, get_connection, init_app as init_db_app, load_csv_to_db


def _configure_logging(app: Flask) -> None:
    """Configure application logging cleanly without duplicate handlers."""
    if not app.logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


def _register_error_handlers(app: Flask) -> None:
    """Ensure API routes return clean JSON errors without exposing stack traces."""

    @app.errorhandler(404)
    def handle_not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return error

    @app.errorhandler(405)
    def handle_method_not_allowed(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Method not allowed."}), 405
        return error

    @app.errorhandler(500)
    def handle_internal_error(error):
        app.logger.exception("Unhandled server error on %s", request.path)
        if request.path.startswith("/api/"):
            return jsonify({"error": "An internal server error occurred."}), 500
        return error


def create_app(test_config: Optional[Mapping[str, Any]] = None) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static",
    )
    app.config.from_object(Config)

    if test_config is not None:
        app.config.update(test_config)

    _configure_logging(app)
    _register_error_handlers(app)
    init_db_app(app)

    if not app.config.get("TESTING", False) and DEFAULT_CSV_PATH.exists():
        conn = get_connection(app.config["DATABASE"])
        try:
            count = int(conn.execute("SELECT COUNT(*) FROM tickets;").fetchone()[0])
        finally:
            conn.close()
        if count == 0:
            load_csv_to_db(csv_path=DEFAULT_CSV_PATH, db_path=app.config["DATABASE"])

    app.register_blueprint(main_bp)

    return app
