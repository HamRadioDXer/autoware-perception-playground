#!/bin/sh
set -eu

# Alembic owns production schema changes. Failure leaves the service stopped;
# the application never falls back to create_all against a production database.
python -m alembic upgrade head
exec "$@"
