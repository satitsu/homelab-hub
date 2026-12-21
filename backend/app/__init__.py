import os

from flask import Flask, jsonify, send_from_directory

from .config import Config
from .models import db


def create_app(config_class=Config):
    static_dir = os.path.join(os.path.dirname(__file__), "..", "static")
    app = Flask(__name__, static_folder=static_dir, static_url_path="")

    app.config.from_object(config_class)

    db.init_app(app)

    # SQLite in WAL mode lets the UI read while a discovery run is writing.
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        from sqlalchemy import event

        with app.app_context():
            @event.listens_for(db.engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _record):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()

    # Enable CORS for development
    try:
        from flask_cors import CORS
        CORS(app)
    except ImportError:
        pass

    # Register blueprints
    from .routes import register_blueprints
    register_blueprints(app)

    # Health check
    @app.route("/api/health")
    def health():
        return jsonify(status="ok")

    # SPA catch-all: serve index.html for all non-API routes
    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def serve_spa(path):
        # Skip API routes - they're handled by blueprints
        api_prefixes = ("api/", "inventory/", "hardware/", "vms/", "apps/", 
                       "storage/", "shares/", "networks/", "misc/", "documents/", "map/")
        if path.startswith(api_prefixes):
            return jsonify(error="Not found"), 404
        file_path = os.path.join(static_dir, path)
        if os.path.isfile(file_path):
            return send_from_directory(static_dir, path)
        return send_from_directory(static_dir, "index.html")

    # Create tables on first request if they don't exist
    with app.app_context():
        db.create_all()

    return app
