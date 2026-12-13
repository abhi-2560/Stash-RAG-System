# rag-lab

Question answering over your own documents, with citations, plus an eval harness that
measures every change. See [HANDOFF.md](HANDOFF.md) for the design, decisions, and status.

## Run it

Needs Docker and [uv](https://docs.astral.sh/uv/).

```sh
cp .env.example .env
docker compose up -d --build --wait      # database, migrations, API, worker
curl localhost:8000/health               # {"status":"ok"}
docker compose exec api python -m app.seed
```

API docs: http://localhost:8000/docs

To create the super admin, pass your Clerk user ID (Clerk dashboard > Users):

```sh
docker compose exec api python -m app.seed --clerk-user-id user_... --email you@example.com
```

## Develop

Run these from `backend/`. They use `DATABASE_URL` from `.env`, so the `db` service must be up.

```sh
uv sync
uv run pytest                            # uses separate raglab_test* databases
uv run ruff format . && uv run ruff check .
docker compose stop api && uv run uvicorn app.main:app --reload
```

To change the schema, edit `app/db/models.py`, then:

```sh
uv run alembic revision --autogenerate -m "what changed"   # review the generated file
uv run alembic upgrade head
```

`docker compose down` stops everything and keeps the data. Adding `-v` deletes the database.
