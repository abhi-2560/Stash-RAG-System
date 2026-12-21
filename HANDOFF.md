# HANDOFF: rag-lab (RAG system with evals and harness)

Last updated: 2026-12-15

**Status: all five v1 steps are built and checked: foundation, auth and tenancy, ingestion and `/query`, evals, and the frontend.** What remains is for the user to choose what comes next (section 5). Commands are in `README.md`.

**Standing rules from the user:**
- **Never commit or push, and don't offer to.** The user makes all commits.
- **Never touch another application's Docker containers or volumes (strict).** Only use `docker compose` from this folder. No `prune`, and no restarting Docker Desktop. If a port is taken, change ours.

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
- **[User]** Three personas: `super_admin` (platform owner, exactly one), `org_admin` (runs one tenant), `org_member` (uses it). One tenant per person, for good. Full design and decisions (2026-12-16): `docs/user-journeys.md`, `docs/db-schema.md`.
- **[User]** `org_admin` and `user` have the same privileges for now.
- **[User]** This is a personal project, so confidential documents are not a concern when choosing an LLM tier. The user asked about using free-tier keys such as Gemini.

### Architecture [Proposed]
- **Modular monolith in a monorepo.** The API and worker share one codebase and one Docker image, started with different commands.
- Modules call each other's service functions, never each other's tables.
- Only `providers/` talks to Gemini, pgvector, or the disk, through `LLMClient`, `VectorStore` (`create_index`, `replace_document`, `search`), and `Storage` interfaces.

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
| Parsing | Docling (slim build, no OCR); Markdown is stored as is |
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
| Gemini **[Proposed]** | Answers `gemini-3.5-flash-lite` (setting `ANSWER_MODEL`), embeddings `gemini-embedding-001` at 1024 dimensions. Eval judge `gemini-3.1-flash-lite` | `GEMINI_API_KEY` |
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
- The persona is `users.persona`, with `users.tenant_id` (NULL only for the super admin). There is no memberships table. Only the seed script creates the super admin, and only one. No API endpoint may grant it.
- `super_admin` must choose a tenant explicitly and goes through the same tenant-scoped queries. Never skip the tenant filter. Cross-tenant pages live under `/admin/*`.
- Record super admin actions inside a tenant in `audit_log`.
- Invite only. The first sign-in creates the `users` row from an open invitation for the person's verified Clerk email. Without one, they get a 403 and no row. Tenants and users are never deleted: tenants are suspended, users disabled.
- **Row-level security.** The API and worker connect with `DATABASE_URL` and immediately `SET ROLE raglab_app` (`app/db/session.py`). They see tenant content only after `scope_to_tenant()`, which `require_tenant()` and the ingestion job call. Seed, migrations and evals run as the owner and bypass it. A new table with tenant content needs a grant and a policy (see migration `0006`; `tests/test_rls.py` fails otherwise). API tests in pytest run as the restricted role too.
- **Usage and cost.** Every model call a question or a document makes goes through `MeteredLLM` (`app/usage/metering.py`) and ends up in `usage_events` (migration `0007`), including failed and stopped ones. A new feature that calls the model for a tenant must do the same. Prices are list prices in `MODEL_PRICES` (`app/config.py`). The super admin reads it at `/admin/usage` (`GET /admin/usage?month=YYYY-MM`, UTC months). View only: no limits.
- **Search.** `SEARCH_MODE=vector` (default) finds passages by meaning; `hybrid` also finds them by their words and merges both lists with Reciprocal Rank Fusion (`app/rag/fusion.py`, `PgVectorStore.keyword_search`). Measure any change to search with `./rag-eval compare` first. Design, decisions and results: `docs/hybrid-search.md`.
- **Invitations must not reveal who is on the platform.** Anything an org admin can observe (status code, message, list, whether Clerk is called) is the same for an unknown email and for one known to another tenant. `tests/test_invitation_privacy.py`.
- Routes check permissions, not personas (`backend/app/auth/permissions.py`):

```python
MEMBER = {"query:run", "documents:read"}
ORG_ADMIN = MEMBER | {"documents:write", "members:manage", "members:disable", "insights:read"}
SUPER_ADMIN_PERMISSIONS = ORG_ADMIN - {"members:disable"}   # in any tenant, audited
```

| Action | super_admin | org_admin | org_member |
|---|---|---|---|
| Ask questions; read documents | any tenant | own tenant | own tenant |
| Upload, retry, and delete documents | any tenant | own tenant | no |
| Invite people, change personas | any tenant | own tenant | no |
| Disable and re-enable people | no | own tenant | no |
| See everyone's questions and who asked (Insights) | any tenant | own tenant | no |
| Read the audit log | yes | no | no |
| Create, rename, and suspend tenants | yes | no | no |
| Evals, index settings, model choice | yes | no | no |
| Usage and cost across tenants | yes | no | no |

Keeping tenant and member management and evals for `super_admin` was the previous agent's reading of the role model. The user was shown the table and did not object.

### Eval and harness rules [Proposed]
- **Golden evidence is stored as document + character range, not chunk IDs**, because chunk IDs change whenever chunking changes. A retrieved chunk is a hit if it overlaps the range. Offsets refer to the stored parsed text (`documents.parsed_path`), so changing the parser invalidates them.
- 50 golden questions now, growing toward 200: 25 factual, 10 multi-hop, 8 unanswerable, 5 ambiguous, 2 prompt injection. An AI agent wrote them from the corpus and checked every quote by script; **no person has reviewed them yet**.
- Retrieval metrics: Recall@k, hit rate, MRR, nDCG.
- Generation metrics: faithfulness, correctness, relevance, citation accuracy, correct refusal.
- System metrics: p50/p95 latency, tokens, cost, error rate.
- Compare the judge with about 50 human-labelled answers before trusting it (target: at least 85% agreement).
- Never compare scores produced by different judge models.
- The harness needs throttling, resumable runs, and cached responses. A 200-question run is about 800 LLM calls (200 answers + 600 judge calls).
- CI: retrieval metrics on every PR; the full judged run on demand; fail when a key metric drops past a threshold against the baseline.
- Hybrid search and the `bge-reranker` reranker are experiments. Keep them only if the evals show a gain.
- The corpus is 37 pages of the public Kubernetes docs **[User]**, plus two fictional documents that contain prompt injections.

### Planned repo layout [Proposed]

```
rag-lab/                 # contents go in this root directory
├── backend/
│   ├── app/
│   │   ├── api/         # routes only, no business logic
│   │   ├── auth/        # Clerk JWT, tenant resolution, permissions
│   │   ├── tenants/     # tenants, users, invitations, audit log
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
| `docker-compose.yml` | `db`, one-shot `migrate`, `api`, `worker`, `web` |
| `.env.example`, `.gitignore` | Settings template; `.env` is ignored by git |
| `.env` | Local copy of the template, with development values only |
| `backend/Dockerfile`, `.dockerignore` | One image for `migrate`, `api`, and `worker` |
| `backend/pyproject.toml`, `uv.lock`, `.python-version` | Python 3.12, dependencies, Ruff and pytest settings |
| `backend/alembic.ini`, `migrations/env.py`, `migrations/script.py.mako` | Alembic setup |
| `backend/migrations/versions/0001_initial_schema.py` | All 13 app tables |
| `backend/migrations/versions/0002_procrastinate.py` | Job queue schema, from the SQL copy below |
| `backend/migrations/versions/0003_replace_documents.py` | `documents.replace_older` |
| `backend/migrations/sql/procrastinate_3.12.0.sql` | Unmodified copy from the Procrastinate package |
| `backend/app/config.py` | `Settings` (all processes), `ClerkSettings` (API), `GeminiSettings` (API and worker) |
| `backend/app/db/models.py`, `session.py` | SQLAlchemy models, engine, `get_session` dependency |
| `backend/app/main.py`, `api/` | FastAPI app and routes: `health`, `me`, `documents`, `query`, `members` (an org admin's people, shared with `admin`), `insights`, `admin` (including usage and the audit log); `limits.py` caps request size |
| `backend/app/auth/clerk.py` | Session token checks and the Clerk user lookup |
| `backend/app/auth/permissions.py` | Persona-to-permission map |
| `backend/app/auth/dependencies.py` | `CurrentUser`, `SuperAdmin`, `require_tenant(permission)` |
| `backend/app/tenants/service.py` | Tenants, users, invitations, audit log |
| `backend/app/documents/service.py`, `uploads.py` | Add, list, and delete documents; upload checks |
| `backend/app/documents/parsing.py`, `chunking.py` | File to Markdown with page offsets; text to chunks |
| `backend/app/documents/ingestion.py`, `tasks.py` | The ingestion steps and the background job around them |
| `backend/app/documents/indexes.py` | Creates each tenant's default index version |
| `backend/app/providers/` | `llm.py` (Gemini), `vector_store.py` (pgvector), `storage.py` (disk) |
| `backend/app/rag/prompt.py`, `service.py` | Prompt, citation parsing, `retrieve()`, `generate_answer()`, `ask()` |
| `backend/app/rag/feedback.py` | Ratings of answers. Only the person who asked can rate. Org admins see the answer itself only when it was rated as not helpful |
| `backend/app/rag/followup.py`, `conversations.py` | Chats, and rewriting a follow-up into a standalone question before the search. Earlier answers are only used for the rewrite, never as a source. After changing the rewrite prompt or the model, run `tests/check_followups.py` (real Gemini) |
| `backend/app/evals/` | The harness: `config`, `dataset`, `metrics`, `judge`, `cache`, `runner`, `report`, `labels`, and the command line in `__main__.py` |
| `rag-eval` | Runs the harness from the repo root |
| `evals/datasets/kubernetes-v1.jsonl` | Golden questions, with evidence as exact quotes |
| `evals/corpus/` | The documents, and the script that fetched them (CC BY 4.0, see its README) |
| `evals/configs/` | Experiments. `baseline.yaml` always means the app's own defaults |
| `evals/baselines/kubernetes-v1.json` | Scores the CI gate compares against |
| `evals/cache/kubernetes-v1.jsonl.gz` | Embeddings, so CI needs no API key |
| `evals/judge/constructed-v1.jsonl` | 20 answers with known grades, for checking the judge |
| `evals/labels/baseline-74edac40.csv` | 42 answers to grade, still blank |
| `evals/labels/baseline-74edac40.graded-by-claude.csv` | The same answers graded by an AI (Claude), with notes. **Not human labels** |
| `.github/workflows/ci.yml` | Tests and the retrieval gate on every PR; full eval on demand |
| `backend/app/worker.py` | Procrastinate app; restarts jobs of dead workers, removes old jobs |
| `backend/app/seed.py` | Default tenant and super admin |
| `backend/app/openapi.py` | Prints the API description for `pnpm gen:api` |
| `frontend/src/app/` | Routes: `/` (public landing page), `/sign-in`, `/sign-up` (form only with an invitation link), `/start` (sends each role to its dashboard), `/t/[slug]/home`, `/t/[slug]/chat`, `/t/[slug]/documents`, `/t/[slug]/members` and `/t/[slug]/insights` (org admins and super admin), `/admin/audit-log` and `/admin/usage` (super admin), `/admin` (super admin dashboard), `/admin/organizations`, `/admin/organizations/[slug]` |
| `frontend/src/components/shell.tsx`, `page.tsx` | The app layout (role-based sidebar, no-access screens, super admin's organization tabs) and the shared page header, card, and status badge. New pages use these |
| `frontend/src/components/` | The pages' contents, the header, and shadcn/ui in `ui/` |
| `frontend/src/lib/` | API client, queries, citation markers, formatting, and their tests |
| `frontend/openapi.json`, `src/lib/api-schema.ts` | Generated. Run `pnpm gen:api` after changing the API |
| `frontend/Dockerfile` | Standalone Next.js server |
| `backend/tests/` | 212 tests. Five convert real PDFs and run only with `pytest -m pdf` |
| `backend/tests/fake_gemini.py` | Stands in for Gemini in browser and load tests, including its embedding limit |
| `backend/tests/run_load.py` | Heavy-use test, run by hand: 500-page PDF, many uploads and questions at once |
| `frontend/e2e/`, `frontend/playwright.config.ts` | 47 browser test steps (`pnpm test:e2e`), with real Clerk and a fake Gemini. See its README |

The other modules in the planned layout don't exist yet. Create each one when its step needs it.

---

## 4. Current state (2026-12-13)

**Works, and was run:**
- `docker compose up -d --build --wait` from an empty database: migrations apply, then the API and worker start.
- `GET /health` returns 200, and 503 while the database is down.
- The worker ran a real job. After a database outage it exits, Docker restarts it, and jobs run again.
- Data survives recreating the database container.
- The seed script creates the default tenant and super admin and can be repeated. Both exist in the local database (super admin: `user_3NPxzZOr7AbXfwGt0NrD6hpsRJV`).
- All 212 backend and 15 frontend tests, and all 47 browser test steps, pass, including upgrade, full downgrade, and a check that fails if models and migrations drift apart.

- With a real Clerk session: the first sign-in creates an ordinary user with no access, the seed script promotes them, and the super admin can then list tenants and open one (with an audit entry). Missing, tampered, and expired tokens get a 401.
- With real Gemini: PDF, DOCX, HTML, and Markdown files were uploaded, processed, and questioned. Answers cite the right document and page, took 1.1 to 1.8 seconds (12 questions), and were refused when the documents had no answer. A prompt injection inside a document was ignored.
- A 15-page PDF takes about 25 seconds to process. A job whose worker was killed partway restarted by itself and finished in under 90 seconds.

- **Eval baseline** (run `01a285d9`, prompt v5, 50 questions): recall@5 0.96, MRR 0.85, faithfulness 1.00, correctness 0.99, citation accuracy 1.00, correct refusal 1.00, wrong refusal 0. Median answer time 1.4 s (it follows Gemini's load; an earlier run had 3.1 s). Answers lead with a bold sentence when detail follows it; `plain_if_alone()` removes the bold from a lone sentence, and `extract_citations()` moves markers out of bold.
- **The evals can't see whether an answer is complete.** Their questions are single facts. A prompt that scored 98.8% still left out the flexi-entry and late-arrival rules when asked for office timings (0 of 8 samples), which is what users noticed. Adding "include what qualifies the answer" brought them in 4 of 8, but lowered correctness to 94% and produced a wrong bold lead on a calculation question: answer-first makes the model commit before it has worked the answer out. Sample a prompt change 8 times on the questions that matter, not once, and consider adding fuller-answer questions to the golden set.
- The CI steps were simulated on a clean copy with no `.env`, no API key, and an empty database. The gate passed, then failed when search was broken on purpose.

- **The frontend, in a real browser** (headless Chrome, real Clerk sign-in, real Gemini): sign-in redirect, upload with rejected files, live status, questions with citations, refusals, deleting, adding and removing a member, and signing out. Also checked at phone size and in dark mode. What other roles see, and API errors, were checked with faked API responses.
- Clerk tokens from the browser carry the right origin (`azp`), and the API accepts them.

**Not done or not tested:**
- The browser test job on GitHub. It runs on demand and needs the secrets `CLERK_SECRET_KEY` and `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`.
- A second real person. All three roles were tested with temporary Clerk users (2026-12-15).
- **The judge has not been compared with a person.** The user chose not to grade by hand and asked Claude to do it (2026-12-14). Claude had already seen the run's scores, so this was not a blind check.
  - It agreed with the judge on 40 of 42 for correctness and 42 of 42 for faithfulness. That says little: 38 answers were plainly correct and none was unfaithful, so a judge that always approved would score 90% and 100%.
  - Claude found 4 partial answers and the judge caught 2. It missed `amb-grace-period` and `node-eviction-rate`, which leave out what a number refers to. With Claude's grades, correctness is 0.95 instead of 0.98.
  - The judge also passed an incomplete citation in `oom-order`: the last claim is in S6, but the answer cites only S1.
  - The better evidence is the 20 constructed answers, which include bad ones: 100% for faithfulness and 85% for correctness. Treat correctness as slightly generous.
- **The GitHub workflow has not been seen passing on GitHub.** Its first run failed at `pytest`: a test needed Clerk keys, which the tests were silently reading from the local `.env`. `tests/conftest.py` now hides real keys from all tests. The `test` job's steps then passed in a Linux (arm64) container from a clean copy. The full eval job needs a `GEMINI_API_KEY` repository secret.
- The upload progress of a large file on a slow connection: the page shows that it's uploading, but no percentage.
- **Some Gemini quotas are still unknown.** Seen so far on the free tier: `gemini-3.6-flash` 20 requests a day; `gemini-3.1-flash-lite` 15 requests a minute; `gemini-embedding-001` 30,000 tokens a minute. Daily limits for the models in use were not reached. A full eval makes up to 50 answer and 42 judge calls.
- Search quality on the user's own documents, and several very large PDFs at once.
- The image has only been built and run on Apple silicon. The lock file selects CPU-only PyTorch for x86 Linux, but that is untested.

**Decisions made while building:**
- **Database code is synchronous** (SQLAlchemy sessions in plain `def` routes), which keeps the harness and CLI simple.
- **Three references gained tenant-safe foreign keys** that the original schema lacked: `queries` to `index_versions`, and `eval_runs` to `eval_datasets` and `index_versions`. The database now rejects cross-tenant links there.
- **The database is on host port 5433**, because something on the user's machine already uses 5432. Another project's container uses port 3000, which Next.js also defaults to (step 5).

- **Auth (step 2):**
  - Tenant routes are `/tenants/{tenant_slug}/...`. `require_tenant("<permission>")` is the only way for a route to get a tenant ID.
  - Clerk tokens carry no email, so it is read from Clerk's API at first sign-in. Later email changes in Clerk are not picked up.
  - Inviting saves the invitation, then asks Clerk (`POST /v1/invitations`, 7 days, `ignore_existing: false`) to email a sign-up link to `<first FRONTEND_ORIGINS>/sign-up`. If Clerk refuses, usually because the email already has a Clerk account, the invitation is kept without an email and the admin sees Clerk's reason: signing in is enough to join. If Clerk can't be reached, nothing is saved (503). Cancelling revokes the Clerk invitation first. Clerk Restricted mode is not yet turned on (a dashboard setting).
  - People without access get the same 403 whether or not the tenant exists.
  - A super admin is audited whenever they enter a tenant through super admin power. In a tenant where they are an ordinary member, they act as a member and are not logged.
  - `/me` returns the persona and the one tenant (`null` for the super admin). Someone without an invitation gets a 403 from every route, and the start page shows it.
  - `/admin` endpoints to create tenants and manage members were added now, because otherwise nobody could be given access.
  - JSON is camelCase. Request bodies reject unknown fields.
  - The frontend uses port 3001 (`FRONTEND_ORIGINS`), since the user's other project uses 3000.

- **Clerk Organizations must stay off.** With them on, Clerk kept every session `pending` until the user picked an organization, and our API rejects pending sign-ins. They were turned off on 2026-12-13 with the user's approval. Don't accept `pending` tokens instead: that status also covers other unfinished sign-in steps.

- **Ingestion and questions (step 3):**
  - **`gemini-3.8-flash` was too slow to use.** On 2026-12-13 and 14 it took 17 to 43 seconds per answer, timed out once at 60, and once returned "high demand". `gemini-3.6-flash` was also slow. `gemini-3.5-flash-lite` took about 1 second.
  - The upload and its job are committed in one transaction. Uploading a failed or waiting file again requeues it; any other duplicate gets a 409.
  - Chunks are up to 1,600 characters with up to 200 of overlap, and never cross a PDF page, so page citations are exact.
  - The model cites sources as `[S1]`. An answer with no valid citation is turned into a refusal. A row in `queries` with no citations means "not answered".
  - `retrieve()` and `generate_answer()` store nothing, and the app and the harness both use them, so evals measure the real code.
  - The app streams answers (`/query/stream`, one JSON object per line) through the same steps as `/query`. Text is only sent up to the last citation that has arrived (`cited_so_far()` in `prompt.py`), because an answer without citations is discarded and must never have been shown. Short answers therefore arrive in one piece. Stopping or leaving ends the request to the model, and nothing is saved. Gemini sometimes reports being busy in the middle of a stream that began with a 200; the whole answer is then requested again without streaming.
  - `queries.cost_usd` is left empty. Tokens are stored, so cost can be worked out later.
  - Scanned PDFs fail with a clear message, since OCR is not in v1. Uploads are limited to 25 MB.

- **Evals (step 4):**
  - Each dataset gets its own tenant (`eval-kubernetes-v1`) with a fixed ID. It appears in the admin tenant list.
  - Model responses are cached in `llm_cache`, so repeating a run is free and a paused run resumes. Run IDs live in the local database only.
  - The first full run (prompt v1) scored 0.88 for correctness. It found a prompt injection that worked and correct answers thrown away for lacking a citation marker. Prompt v2 fixed both, and held against 5 injections outside the dataset.
  - `larger-chunks.yaml` (2,400 characters) scored recall@5 0.99 against 0.96. That is two questions, so the default was not changed. Hybrid search and the reranker have not been tried.
  - Recall counts only labelled passages. When a miss turns out to be an unlabelled passage stating the same fact, add it under `also` in the dataset.

- **Frontend (step 5):**
  - The browser calls the API directly, so `FRONTEND_ORIGINS` controls both CORS and which Clerk tokens are accepted. `NEXT_PUBLIC_API_URL` is fixed when the `web` image is built.
  - Answers come from a model that has read untrusted documents. They are rendered as Markdown without images, links, or HTML, so an injected answer can't send data to another site. Keep it that way.
  - The Ask page shows your own earlier questions in that organization, 10 at a time (`GET /tenants/{slug}/queries`). Nobody can read someone else's, not even the super admin.
  - `/t/[slug]` in the address picks the tenant. The UI calls tenants "organizations".
  - Next.js 16 differs from older versions (`proxy.ts`, Cache Components). Read `frontend/AGENTS.md` first.
  - `/admin/users` now includes `tenantCount`, which the admin page uses to show who is waiting for access.

- **Prompt v3 (2026-12-15)** added one rule: say what each number applies to and counts.
  - Repeating questions six times per prompt: "What is the default grace period?" was answered clearly 6 of 6 times (v2: 2), and the pod eviction rate named its unit 3 of 6 times (v2: 0). Seven questions outside the dataset showed little difference.
  - Its full run (`b794ad55`) scored 0.95 for correctness against 0.98 for v2. The drop is one answer thrown away for lacking a citation, which is random: 3 of 102 answers with v3, 2 of 102 with v2.
- **Retry for forgotten citations (prompt v4, 2026-12-15).** In 2 to 3% of answers the model forgot its citation marker, and a correct answer was shown as "I couldn't find an answer". `generate_answer()` now asks once more, with a reminder that also allows it to refuse.
  - The second request, sent on its own, came back uncited 1 time in 66. Both failing should be rare, roughly 1 in 2,700 answers if the two are independent, though 66 tries is a small sample.
  - It did not talk the model into answering: all 16 tries on unanswerable questions were refused.
  - Full run `86aa2beb`: correctness 0.98, wrong refusals 0. It is now the committed baseline.
- **One eval run is one sample.** The model's answers vary between tries, and the cache then freezes them. Repeat a question several times before blaming or crediting a prompt change.

- **Heavy use (2026-12-15).** Measured with `run_load.py` on a separate copy of the stack:
  - 20 uploads at once were ready in 2 s. 100 questions from 20 people took at most 1.7 s each, with a model that takes 1.5 s.
  - A 500-page PDF: 5 minutes to read, 17 in total under the free tier's embedding limit. Small files uploaded meanwhile were ready in 5 s, and questions were not slowed. Worker memory peaked at 2.1 GB.
  - It found four problems, all fixed:
    - Embedding requests of 100 chunks exceeded the free tier's 30,000 tokens a minute, so documents over about 40 pages could never finish (confirmed with real Gemini). Requests are now limited by size (`EMBED_BATCH_CHARS`).
    - Google sometimes suggests waits of milliseconds, which used up all retries in under 40 s. Waits now grow.
    - One large file blocked all others. The worker now runs 4 jobs at once, and PDFs are read 10 pages at a time, taking turns. The extracted text is kept in `parsed.json`, so a retry doesn't read the file again.
    - The vector index missed the best passage for 10 of 72 questions on the test data with pgvector's default `hnsw.ef_search` of 40. It is now 200, which adds about 3 ms. The Kubernetes evals never showed this: at 423 chunks the index was exact.

- **UX round (2026-12-15):**
  - **Same name, different content:** the API answers an upload with a 409 whose detail has the code `name_taken`, and the page asks: replace, keep both, or don't upload. With "replace", the old version answers questions until the new one is ready, and is then deleted in the same transaction. If the new one fails, the old one stays. If the older document had failed, it's replaced without asking.
  - **Retry** (`POST .../documents/{id}/retry`) uses the stored file, for any failed document, including ones that will fail again, such as scans.
  - **Originals** are sent as attachments with a sandbox policy. The page opens PDF and Markdown (as plain text) in a tab and only downloads HTML and DOCX, because uploaded HTML could run scripts as this app. Keep it that way.
  - **Stop** only stops waiting. The server finishes the answer, so it appears in the history later.
  - **Deleting an organization** deletes its documents, questions, and files. Audit entries stay, without their link to it. The eval organization is protected. The address of an organization can't be changed.
  - The admin page asks for new sign-ups every 10 seconds, and people without access check every 5.

**Watch out for:**
- **Raise `PARSER` in `parsing.py`** when the same file would give different text. Otherwise a retry may reuse the old text.
- If a job fails during embedding, its finished embeddings are lost and it starts that part again.
- **Browser tests share one database** (`raglab_test_e2e`). Two runs at the same time break each other, even from different folders.
- **Changing search settings, the corpus, or the questions needs three committed files to stay in step**: run the baseline, then `./rag-eval set-baseline` and `./rag-eval cache-export`. CI fails with an explanation otherwise.
- **Raise `PROMPT_VERSION`, `JUDGE_VERSION`, or `CHUNKER` when editing what they describe.** Runs and indexes are matched by these names. The harness can't notice a forgotten one.
- **Docling has two silent failures**, both handled in `parsing.py` and tested: it drops the text of tables it takes for pictures (needs `traverse_pictures=True`), and its page breaks skip blank pages, which shifts later page numbers (so pages are exported one at a time). Run `pytest -m pdf` after upgrading it.
- The super admin gets an audit entry for every request in a tenant they don't belong to. The Documents page polls every 3 seconds while a file is processed. To avoid that noise, add yourself as a member of your own tenant on the admin page.
- `gemini-embedding-001` cuts off text beyond 2,048 tokens. Keep that in mind before raising the chunk size.
- A change to chunking or the embedding model needs a new index version and re-ingestion. The harness does this for its own corpus, but **there is no command to re-index a real tenant's documents**. Build one before changing the app's defaults.
- **HNSW indexes:** code must create one partial index per index version, named `chunks_hnsw_v<id>`. The drift check ignores that prefix.
- **Put `index_version_id` in vector search SQL as a literal integer, not a bound parameter.** Tested on 4,000 rows: with a bound parameter and a generic query plan, Postgres skipped the index and scanned the table. psycopg prepares repeated queries automatically, so this could appear only after several searches.
- pgvector 1.0.0 has iterative index scans on by default (`strict_order`).
- The database does not check that an `eval_results` question belongs to the run's dataset. The eval code must.
- `doc_title` and `doc_type` are copied onto `chunks`. Update them in the same transaction as `documents`.
- Upgrading Procrastinate past 3.12 needs a new migration.

---

## 5. Immediate next steps

1. **Foundation: done.**

2. **Auth and tenancy: done.**

3. **Ingestion and `/query`: done.**

4. **Evals: done.** If a person ever grades even 15 rows of the blank sheet, score it with `./rag-eval labels-score 74edac40 <file>`.

5. **Frontend: done.**

**Possible next work**, none of it agreed with the user yet:
- Re-index command for real tenants, needed before changing chunk settings.
- Deployment to a VM: HTTPS, a Clerk production instance, backups of the `db-data` and `doc-data` volumes, and a paid Gemini key before other organizations upload documents.
- Streaming answers, hybrid search, the reranker, and more eval questions.

---

## Appendix: database schema

The schema is in `backend/migrations/versions/0001_initial_schema.py`, with matching models in `backend/app/db/models.py`. The frontend has no database; its types will be generated from the OpenAPI spec.
