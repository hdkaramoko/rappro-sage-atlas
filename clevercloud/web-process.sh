#!/bin/sh
# Le runtime uv lance sa commande sans expansion shell : le port est résolu ici.
set -eu
exec uv run --frozen --no-dev gunicorn --chdir app-suivi-reconciliation \
    config.wsgi:application --bind "0.0.0.0:${PORT:-8080}" \
    --workers 2 --threads 2 --worker-class gthread --no-control-socket \
    --timeout 600 --graceful-timeout 60
