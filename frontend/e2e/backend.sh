# Started by Playwright from backend/: a new database, then the worker and the API.
set -e
DATABASE_URL=$(uv run python tests/e2e_database.py)
export DATABASE_URL
rm -rf "$DATA_DIR"
uv run alembic upgrade head
uv run procrastinate --app=app.worker.app worker --concurrency 4 &
exec uv run uvicorn app.main:app --port 8100 --log-level warning
