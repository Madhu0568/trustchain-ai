"""Application entry point for TrustChain AI (local development & WSGI)."""

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    in_cloud = "PORT" in os.environ
    host = os.environ.get("HOST", "0.0.0.0" if in_cloud else "127.0.0.1")
    debug = False if in_cloud else bool(app.config.get("DEBUG", True))
    app.run(host=host, port=port, debug=debug)
