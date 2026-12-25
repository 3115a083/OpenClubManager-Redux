#!/bin/sh
set -eu
if [ "${1:-}" = "gunicorn" ]; then
  python manage.py migrate --noinput
  python manage.py bootstrap_default_admin
  python manage.py collectstatic --noinput
fi
exec "$@"
