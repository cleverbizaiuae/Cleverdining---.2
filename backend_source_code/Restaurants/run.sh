#!/usr/bin/env bash
# Exit on error
set -o errexit

# Run migrations at runtime
python manage.py migrate --noinput
python manage.py verify_schema --skip-type-check
# Never serve with a Super Admin password that was published in this repository.
python manage.py secure_super_admin
python manage.py seed_pranay_menu
python manage.py warm_upsell_intelligence

# Keep reservation lifecycle transitions and reminders running on deployments
# that only provision the web process (the default Render setup).
if [ "${RUN_RESERVATION_SCHEDULER:-true}" = "true" ]; then
  python manage.py run_reservation_scheduler &
fi

# Start ASGI server (HTTP + WebSocket compatible).
# Gunicorn supervises Uvicorn workers and restarts them cleanly if one wedges.
# Multiple workers are safe for Channels only when Redis is configured.
DEFAULT_WEB_CONCURRENCY=1
if [ -n "${REDIS_URL:-}" ] || [ -n "${REDIS_HOST:-}" ]; then
  DEFAULT_WEB_CONCURRENCY=2
fi
WEB_CONCURRENCY=${WEB_CONCURRENCY:-$DEFAULT_WEB_CONCURRENCY}
WEB_TIMEOUT=${WEB_TIMEOUT:-60}
WEB_GRACEFUL_TIMEOUT=${WEB_GRACEFUL_TIMEOUT:-30}
PORT=${PORT:-8000}

exec gunicorn RESTAURANTS.asgi:application \
  --worker-class uvicorn.workers.UvicornWorker \
  --workers "$WEB_CONCURRENCY" \
  --bind "0.0.0.0:$PORT" \
  --timeout "$WEB_TIMEOUT" \
  --graceful-timeout "$WEB_GRACEFUL_TIMEOUT" \
  --keep-alive 5 \
  --max-requests 500 \
  --max-requests-jitter 50 \
  --access-logfile - \
  --error-logfile -
