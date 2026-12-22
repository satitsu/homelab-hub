#!/bin/sh
set -e

echo "Running database migrations..."
alembic upgrade head

echo "Starting application..."
# One worker (the discovery scheduler runs inside it) with several threads, so a slow
# request or a running scan never makes the rest of the web wait.
exec gunicorn --bind 0.0.0.0:8000 --workers 1 --worker-class gthread --threads 8 --timeout 120 wsgi:app
