import logging
import os

from app import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

app = create_app()

# Periodic LAN discovery. Gunicorn runs a single worker, so this starts exactly once.
if os.environ.get("DISCOVERY_SCHEDULER", "1") != "0":
    from app.discovery.engine import start_background_thread
    start_background_thread(app)

if __name__ == "__main__":
    app.run(debug=True, port=5001)
