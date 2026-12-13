# HANDOFF: rag-lab (RAG system with evals and harness)

Last updated: 2026-12-13

**Status: step 1 (foundation) is built and tested. Step 2 (auth and tenancy) is next.** The user approved step 1 only; nothing has been committed to git yet. Commands are in `README.md`.

Decisions are tagged by where they came from:
- **[User]**: the user stated it. Do not change it without asking.
- **[Proposed]**: the previous agent recommended it and the user has not objected or explicitly approved it. Follow it by default; raise it if you have a strong reason to change it.

---

## 1. Overall goal

Build a personal project with three parts:

1. **RAG app:** answers questions over uploaded documents, with citations, and refuses when the documents don't support an answer.
2. **Eval suite:** a golden question set plus retrieval, generation, and system metrics.
3. **Harness:** runs the evals for any pipeline configuration, stores and compares runs, and gates CI on regressions.

**v1 scope:** one tenant, single-turn Q&A, PDF/DOCX/HTML/Markdown ingestion, minimal chat UI, basic super admin page, eval harness, CI gate.

**Not in v1:** multi-turn chat, streaming, tenant self-signup, billing, quotas, Postgres row-level security, table partitioning, connectors (Confluence, Drive, Notion), incremental sync, OCR/multimodal, feedback buttons, parameter sweeps, fine-tuning, agentic RAG.

**Starting quality targets [Proposed]**, to be adjusted once a baseline exists:

| Metric | Target |
|---|---|
| Recall@5 | >= 0.85 |
| Faithfulness | >= 0.90 |
| Answer correctness | >= 0.80 |
| Correct refusal on unanswerable questions | >= 0.80 |
| p95 query latency | < 5 s |

---

## 2. Key architectural decisions and constraints

### Stated by the user
- **[User]** Single tenant for the first versions, multi-tenant later. The architecture must allow for that.
- **[User]** Clerk for auth.
- **[User]** Three roles: `super_admin` (platform owner, manages everything), `org_admin` (manages everything for one tenant), `user` (belongs to a tenant).
- **[User]** `org_admin` and `user` have the same privileges for now.
- **[User]** This is a personal project, so confidential documents are not a concern when choosing an LLM tier. The user asked about using free-tier keys such as Gemini.

### Architecture [Proposed]
- **Modular monolith in a monorepo.** The API and worker share one codebase and one Docker image, started with different commands.
- Modules call each other's service functions, never each other's tables.
- Only `providers/` talks to Gemini, pgvector, or the disk, through `LLMClient`, `VectorStore` (`upsert`, `search`, `delete`), and `Storage` interfaces.

```
Browser --> Next.js --> FastAPI ---> Postgres + pgvector
   |                      |            ^      (data, vectors, jobs)
   v                      v            |
 Clerk                  Gemini <--- Worker (ingestion, eval runs)
```

### Tech stack [Proposed, except Clerk]

| Layer | Choice |
|---|---|
| Frontend | Next.js (App Router), TypeScript, Tailwind, shadcn/ui, TanStack Query |
| API client | Generated from the backend's OpenAPI spec |
| Backend | Python 3.12+, FastAPI, Pydantic, SQLAlchemy 2, Alembic, psycopg 3 |
| Jobs | Procrastinate (Postgres-backed), pinned to 3.12.x |
| RAG pipeline | Plain Python, no LangChain/LlamaIndex |
| Parsing | Docling |
| Database | Postgres 18 + pgvector 1.0.0 + Postgres full-text search |
| Files | Local disk behind the `Storage` interface |
| Harness | Typer CLI + YAML configs |
| Tooling | uv, Ruff, pytest, pnpm, GitHub Actions |
| Deployment | docker-compose, locally first, then one small VM (about 8 GB RAM, for Docling's models) |

Considered and dropped for v1: Redis/Celery, Langfuse, Streamlit (Clerk's prebuilt components don't fit it well), Fargate, Terraform, microservices, multirepo.

**Why pgvector and not Qdrant:** nothing extra to run, and documents and chunks change in one transaction. The size estimate is about 1M vectors (50k documents x 20 chunks), roughly 4 GB before indexes. Reconsider Qdrant at tens of millions of vectors, hundreds of active tenants, or if vector search slows the rest of the database.

### External APIs

| API | Used for | Env vars |
|---|---|---|
| Gemini **[Proposed]** | Answers `gemini-3.8-flash`, judge `gemini-3.6-flash`, embeddings `gemini-embedding-001` at 1024 dimensions | `GEMINI_API_KEY` |
| Clerk **[User]** | Login, sessions, JWTs | `CLERK_SECRET_KEY`, `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` |

Also needed: `DATABASE_URL`. Keys stay on the backend (except the Clerk publishable key) and out of git.

Earlier drafts of the plan used Claude and Voyage AI. Gemini replaced them.

Facts read from vendor pages on 2026-12-13:
- **Gemini free-tier rate limits** are not published for these text models. They are per project and visible in AI Studio.
- **Gemini free-tier data use:** Google may use content to improve its products, and human reviewers may read it. The user accepted this for their own documents. Revisit it before another organization uploads documents.
- **Gemini region rule:** apps offered to users in the EEA, UK, or Switzerland must use the paid service.
- **Clerk free plan:** 50,000 monthly retained users per app, 3 social connections, no MFA, no SAML SSO.
- **Clerk Organizations:** limited to 20 members per organization without a paid add-on. This is why tenants and roles live in our database.

### Tenancy rules [Proposed]
- `tenant_id` is on every top-level and frequently queried table from day one.
- Resolve the tenant in one FastAPI dependency. Every data-access function for tenant data takes `tenant_id` as a required argument.
- Uniqueness is per tenant. Storage paths and cache keys include the tenant ID.
- The frontend keeps the current tenant in the URL (`/t/[slug]/chat`), and the backend checks membership on every request.

### Auth rules [Proposed, implementing the user's role model]
- Clerk proves identity; our database decides access.
- `super_admin` is the `users.is_super_admin` flag, not a membership role. Only a seed script sets it, from a Clerk user ID. No API endpoint may grant it.
- `super_admin` must choose a tenant explicitly and goes through the same tenant-scoped queries. Never skip the tenant filter. Cross-tenant pages live under `/admin/*`.
- Record super admin actions inside a tenant in `audit_log`.
- The first login creates a `users` row. A non-super-admin with no membership gets a 403 and a "no access yet" page until the super admin assigns them.
- Routes check permissions, not roles:

```python
TENANT_MEMBER = {"query:run", "documents:read", "documents:write"}
ROLE_PERMISSIONS = {
    "org_admin": TENANT_MEMBER,   # later: | {"members:manage"}
    "user": TENANT_MEMBER,
}
```

| Action | super_admin | org_admin | user |
|---|---|---|---|
| Ask questions; upload and delete documents | any tenant | own tenant | own tenant |
| Create tenants, assign users and roles | yes | no | no |
| Evals, index settings, model choice | yes | no | no |
| Usage and cost across tenants | yes | no | no |

Keeping tenant and member management and evals for `super_admin` was the previous agent's reading of the role model. The user was shown the table and did not object.

### Eval and harness rules [Proposed]
- **Golden evidence is stored as document + character range, not chunk IDs**, because chunk IDs change whenever chunking changes. A retrieved chunk is a hit if it overlaps the range. Offsets refer to the stored parsed text (`documents.parsed_path`), so changing the parser invalidates them.
- Start with 50 golden questions (LLM-generated, every one checked by hand) and grow toward 200. Approximate mix: 50% factual, 20% multi-hop, 15% unanswerable, 10% ambiguous, 5% prompt injection inside documents.
- Retrieval metrics: Recall@k, hit rate, MRR, nDCG.
- Generation metrics: faithfulness, correctness, relevance, citation accuracy, correct refusal.
- System metrics: p50/p95 latency, tokens, cost, error rate.
- Compare the judge with about 50 human-labelled answers before trusting it (target: at least 85% agreement).
- Never compare scores produced by different judge models.
- The harness needs throttling, resumable runs, and cached responses. A 200-question run is about 800 LLM calls (200 answers + 600 judge calls).
- CI: retrieval metrics on every PR; the judged suite nightly or on demand; fail when a key metric drops past a threshold against the baseline.
- Hybrid search and the `bge-reranker` reranker are experiments. Keep them only if the evals show a gain.
- CLI shape: `rag-eval run --config <yaml>` and `rag-eval compare <run_a> <run_b>`.

### Planned repo layout [Proposed]

```
rag-lab/                 # contents go in this root directory
├── backend/
│   ├── app/
│   │   ├── api/         # routes only, no business logic
│   │   ├── auth/        # Clerk JWT, tenant resolution, permissions
│   │   ├── tenants/     # tenants, memberships, audit log
│   │   ├── documents/   # upload, parse, chunk, embed
│   │   ├── rag/         # retrieve, rerank, prompt, generate
│   │   ├── evals/       # datasets, metrics, judge, runner, CLI
│   │   ├── providers/   # LLMClient, VectorStore, Storage
│   │   ├── db/          # models, session
│   │   └── worker.py
│   ├── migrations/
│   └── tests/
├── frontend/            # Next.js
├── evals/               # golden datasets and experiment YAMLs
├── docker-compose.yml
└── .github/workflows/
```

---

## 3. Files modified or created

| File | Purpose |
|---|---|
| `README.md` | Run and development commands |
| `HANDOFF.md` | This file |
| `docker-compose.yml` | `db`, one-shot `migrate`, `api`, `worker` |
| `.env.example`, `.gitignore` | Settings template; `.env` is ignored by git |
| `.env` | Local copy of the template, with development values only |
| `backend/Dockerfile`, `.dockerignore` | One image for `migrate`, `api`, and `worker` |
| `backend/pyproject.toml`, `uv.lock`, `.python-version` | Python 3.12, dependencies, Ruff and pytest settings |
| `backend/alembic.ini`, `migrations/env.py`, `migrations/script.py.mako` | Alembic setup |
| `backend/migrations/versions/0001_initial_schema.py` | All 13 app tables |
| `backend/migrations/versions/0002_procrastinate.py` | Job queue schema, from the SQL copy below |
| `backend/migrations/sql/procrastinate_3.12.0.sql` | Unmodified copy from the Procrastinate package |
| `backend/app/config.py` | Settings from the environment or the root `.env` |
| `backend/app/db/models.py`, `session.py` | SQLAlchemy models, engine, `get_session` dependency |
| `backend/app/main.py`, `api/health.py` | FastAPI app, `GET /health` |
| `backend/app/worker.py` | Procrastinate app, no tasks yet |
| `backend/app/seed.py` | Default tenant and super admin |
| `backend/tests/` | 16 tests: migrations, database rules, seed, health |

The other modules in the planned layout don't exist yet. Create each one when its step needs it.

---

## 4. Current state (2026-12-13)

**Works, and was run:**
- `docker compose up -d --build --wait` from an empty database: migrations apply, then the API and worker start.
- `GET /health` returns 200, and 503 while the database is down.
- The worker ran a real job. After a database outage it exits, Docker restarts it, and jobs run again.
- Data survives recreating the database container.
- The seed script creates the default tenant and can be repeated. The default tenant exists in the local database.
- All 16 tests pass, including upgrade, full downgrade, and a check that fails if models and migrations drift apart.

**Not done or not tested:**
- **No super admin exists yet.** The seed logic for it is tested, but it needs the user's Clerk user ID.
- There is no auth. `/health` is the only endpoint.
- No CI, and nothing has been deployed. Images were built only on Apple silicon.
- It is unknown whether the user has Clerk and Gemini keys.
- Free-tier availability of `gemini-embedding-001`, and its support for 1024-dimension output, are still unconfirmed.
- Clerk's default session token may not include the user's email, which `users.email` requires. Check this, then add a custom claim or fetch the user from Clerk's API.

**Decisions made while building:**
- **Database code is synchronous** (SQLAlchemy sessions in plain `def` routes), which keeps the harness and CLI simple.
- **Three references gained tenant-safe foreign keys** that the original schema lacked: `queries` to `index_versions`, and `eval_runs` to `eval_datasets` and `index_versions`. The database now rejects cross-tenant links there.
- **The database is on host port 5433**, because something on the user's machine already uses 5432. Another project's container uses port 3000, which Next.js also defaults to (step 5).

**Watch out for:**
- **HNSW indexes:** code must create one partial index per index version, named `chunks_hnsw_v<id>`. The drift check ignores that prefix.
- **Put `index_version_id` in vector search SQL as a literal integer, not a bound parameter.** Tested on 4,000 rows: with a bound parameter and a generic query plan, Postgres skipped the index and scanned the table. psycopg prepares repeated queries automatically, so this could appear only after several searches.
- pgvector 1.0.0 has iterative index scans on by default (`strict_order`).
- The database does not check that an `eval_results` question belongs to the run's dataset. The eval code must.
- `doc_title` and `doc_type` are copied onto `chunks`. Update them in the same transaction as `documents`.
- Upgrading Procrastinate past 3.12 needs a new migration.

---

## 5. Immediate next steps

1. **Foundation: done.** Offer the user a first commit if they haven't made one.

2. **Auth and tenancy**
   - Ask the user for Clerk keys and their Clerk user ID. Have them put keys in `.env`, not in chat.
   - Build JWT verification, first-login user creation, tenant resolution, and permission checks.
   - *Done when* tests show that one tenant cannot read another's data, a user with no membership gets a 403, `super_admin` must name a tenant, and no endpoint can grant `super_admin`.

3. **Ingestion and `/query`:** upload, parse, chunk, embed, retrieve, and answer with citations and refusal. Needs `GEMINI_API_KEY`; check the quotas in AI Studio first.

4. **Evals:** golden dataset, metrics, judge check, harness CLI, recorded baseline, CI gate.

5. **Frontend:** Next.js with Clerk, chat page, documents page, basic `/admin` page.

Step 2 doesn't need a Gemini key. Step 4 needs a corpus, which the user has not chosen; public docs such as Kubernetes or Python were suggested.

---

## Appendix: database schema

The schema is in `backend/migrations/versions/0001_initial_schema.py`, with matching models in `backend/app/db/models.py`. The frontend has no database; its types will be generated from the OpenAPI spec.
