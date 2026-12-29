#!/bin/sh
# Backend container start script:
# 1. Run database migrations (Alembic)
# 2. Run initial setup (admin user, default layout, optional sample data)
# 3. Execute the actual start command (CMD)
set -e

echo ">> Running database migrations (alembic upgrade head) ..."
alembic upgrade head

echo ">> Initializing base data (admin, default layout, sample data if enabled) ..."
python -m app.initial_data

echo ">> Starting API server ..."
exec "$@"
