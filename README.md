# rag-lab

Question answering over your own documents, with citations, plus an eval harness that
measures every change. See [HANDOFF.md](HANDOFF.md) for the design, decisions, and status.

## Run it

Needs Docker and [uv](https://docs.astral.sh/uv/).

```sh
cp .env.example .env                     # then add your Clerk and Gemini keys
docker compose up -d --build --wait      # database, migrations, API, worker, web
docker compose exec api python -m app.seed
```

Open http://localhost:3001 and sign in. Access is by invitation only: the super admin (Admin
page) or an org admin (Members page) invites people by email. Clerk emails them a sign-up
link to the first address in `FRONTEND_ORIGINS`, and they join that organization when they
first sign in with that email. To stop uninvited people creating Clerk accounts at all, turn
on the Restricted sign-up mode in the Clerk dashboard. Roles and journeys: [docs/user-journeys.md](docs/user-journeys.md); tables:
[docs/db-schema.md](docs/db-schema.md).

API docs: http://localhost:8000/docs. Every endpoint except `/health` needs a Clerk session token.

The first build takes a few minutes and downloads about 500 MB of PDF models into the image.

To create the super admin, pass your Clerk user ID (Clerk dashboard > Users):

```sh
docker compose exec api python -m app.seed --clerk-user-id user_... --email you@example.com
```

## Develop

Run these from `backend/`. They use `DATABASE_URL` from `.env`, so the `db` service must be up.

```sh
uv sync
uv run pytest                            # uses separate raglab_test* databases, no API calls
uv run pytest -m pdf                     # real PDF conversion; downloads the models once
uv run ruff format . && uv run ruff check .
docker compose stop api worker           # then run them from source, each in a terminal:
uv run uvicorn app.main:app --reload
PYTHONPATH=. uv run procrastinate --app=app.worker.app worker --concurrency 4
```

For the frontend, with [pnpm](https://pnpm.io), from `frontend/`:

```sh
pnpm install
docker compose stop web && pnpm dev      # http://localhost:3001
pnpm lint && pnpm test                   # `pnpm format` fixes formatting
pnpm gen:api                             # after changing the API
pnpm test:e2e                            # browser tests; see frontend/e2e/README.md
```

To see how the app copes with a 500-page PDF, many uploads, and many questions at once, run this
from `backend/`. It uses its own copy of the stack and takes about 25 minutes:

```sh
PYTHONPATH=. uv run python tests/run_load.py
```

## Measure quality

Needs the `db` service and a Gemini key. Every command explains itself with `--help`.

```sh
./rag-eval run evals/configs/baseline.yaml          # 50 questions, answered and graded (~4 min)
./rag-eval run <config> --retrieval-only            # search only
./rag-eval list
./rag-eval compare <run> <run>                      # run ID or config name
./rag-eval resume <run>                             # after hitting a rate limit
```

To try an idea, copy a file in `evals/configs/` and change its settings. To adopt it, change the
app's defaults, run the baseline, then run `./rag-eval set-baseline <run>` and
`./rag-eval cache-export`, and commit the files they write. CI fails a pull request that makes
search clearly worse than the baseline.

## Change the schema

In `backend/`, edit `app/db/models.py`, then:

```sh
uv run alembic revision --autogenerate -m "what changed"   # review the generated file
uv run alembic upgrade head
```

`docker compose down` stops everything and keeps the data. Adding `-v` deletes the database and
all uploaded files.
