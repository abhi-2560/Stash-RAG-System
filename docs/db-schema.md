# Database schema

The target schema for the multi-tenant RAG platform. It supports the roles and journeys in [user-journeys.md](user-journeys.md) and replaces all current migrations with one fresh baseline.

Database: PostgreSQL 18 with pgvector.

## Decisions

Recorded 2026-12-16.

| Decision | Consequence |
|---|---|
| **One organization per person.** | `users` holds `tenant_id` and `persona`. There is no memberships table. |
| **Persona lives on `users`:** `super_admin`, `org_admin` or `org_member`. | Checked on **every request**, not only at sign-in, so disabling someone or changing their role takes effect at once. |
| **Clerk Organizations stay off.** | Our database is the only record of organizations and who belongs to them. Clerk's app-level invitations send invite emails and allow sign-up in Restricted mode. |
| **Invite only.** | A `users` row is created only when an invitation is accepted. Someone who signs in without one gets no row. |
| **Org admins can disable users in their own tenant.** The super admin cannot disable anyone. | Disabling replaces removing. |
| **Tenants and users are never deleted.** | No delete for either, not even a `deleted` status. A tenant can be suspended; a user can be disabled. |
| **Nobody leaves a tenant.** | `users.tenant_id` never changes once set. |
| **Exactly one super admin.** | Enforced by a unique index. |
| **The super admin can change a person's persona** between `org_member` and `org_admin`. | Used to recover a tenant whose org admin is gone. |
| **The word is `tenant`** in the database and code. The UI says "organization". | |
| **One knowledge base per tenant.** | No collections table yet. |
| **Fresh baseline.** | Old migrations and the local database are deleted, then the database is seeded again. |

## Conventions

- **Primary keys** are `uuid DEFAULT uuidv7()`, which is ordered by time and built into Postgres 18. Tables with very many rows (`chunks`, `audit_log`) use `bigint GENERATED ALWAYS AS IDENTITY`.
- **Tenant isolation in the schema.** Every table that belongs to a tenant has `tenant_id NOT NULL` and `UNIQUE (tenant_id, id)`. Child tables point at parents through `(tenant_id, parent_id)`, so a row can't reference another tenant's data.
- **Fixed lists of values** are `text` with a `CHECK` constraint, not Postgres enums, because a `CHECK` is easier to extend in a migration.
- **Timestamps** are `timestamptz`. Tables whose rows change have `created_at` and `updated_at`, both `DEFAULT now()`. The application sets `updated_at`.
- **Emails** are stored lowercased and enforced with `CHECK (email = lower(email))`.
- **Only content is ever deleted:** documents, their chunks and files. Tenants and users are never deleted, so foreign keys from `queries` and `audit_log` always stay valid.
- **Foreign keys** are `ON DELETE RESTRICT` unless a table says otherwise.

## Overview

```mermaid
erDiagram
    tenants ||--o{ users : "has (NULL for super admin)"
    tenants ||--o{ invitations : ""
    tenants ||--o{ documents : ""
    tenants ||--o{ index_versions : ""
    tenants ||--o{ queries : ""
    tenants ||--o{ usage_events : ""
    users ||--o{ invitations : "invited_by"
    users ||--o{ documents : "uploaded_by"
    users ||--o{ queries : "asked"
    users ||--o{ audit_log : "actor"
    documents ||--o{ chunks : "cascade"
    index_versions ||--o{ chunks : ""
    index_versions ||--o{ queries : ""
    tenants ||--o{ eval_datasets : ""
    eval_datasets ||--o{ eval_runs : ""
```

| Group | Tables |
|---|---|
| Access | `tenants`, `users`, `invitations`, `audit_log` |
| Knowledge base | `documents`, `index_versions`, `chunks` |
| Usage | `conversations`, `queries`, `query_feedback`, `usage_events` |
| Evals (super admin) | `eval_datasets`, `eval_questions`, `eval_runs`, `eval_results`, `llm_cache` |

## Access

### `tenants`

| Column | Type | Constraints |
|---|---|---|
| `id` | uuid | PK, `DEFAULT uuidv7()` |
| `slug` | text | NOT NULL, `CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND length(slug) <= 63)` |
| `name` | text | NOT NULL, `CHECK (length(name) BETWEEN 1 AND 200)` |
| `status` | text | NOT NULL, DEFAULT `'active'`, `CHECK (status IN ('active', 'suspended'))` |
| `created_by` | uuid | FK → `users.id`, NULL (the seeded default tenant has none) |
| `created_at`, `updated_at` | timestamptz | NOT NULL |

Indexes:
- `UNIQUE (slug)`

Notes:
- **Suspended:** members and org admins get 403 *This organization is suspended*. The super admin still has access and can make it active again.
- Tenants are never deleted.
- Quotas, when needed, become nullable columns here (`max_documents`, `max_storage_bytes`, `monthly_query_limit`), where NULL means no limit.

### `users`

One row per person, created when they accept an invitation. The super admin's row comes from the seed script.

| Column | Type | Constraints |
|---|---|---|
| `id` | uuid | PK, `DEFAULT uuidv7()` |
| `clerk_user_id` | text | NOT NULL, UNIQUE, `CHECK (clerk_user_id LIKE 'user\_%')` |
| `tenant_id` | uuid | FK → `tenants.id`, NULL only for the super admin |
| `persona` | text | NOT NULL, `CHECK (persona IN ('super_admin', 'org_admin', 'org_member'))` |
| `email` | text | NOT NULL, `CHECK (email = lower(email))` |
| `name` | text | NULL, from Clerk |
| `avatar_url` | text | NULL, from Clerk |
| `status` | text | NOT NULL, DEFAULT `'active'`, `CHECK (status IN ('active', 'disabled'))` |
| `disabled_by` | uuid | FK → `users.id`, NULL |
| `disabled_at` | timestamptz | NULL |
| `last_seen_at` | timestamptz | NULL, updated at most about once an hour |
| `created_at`, `updated_at` | timestamptz | NOT NULL |

Table constraints:
- `CHECK ((persona = 'super_admin') = (tenant_id IS NULL))`: an org user always has a tenant, and the super admin never does.
- `CHECK ((status = 'disabled') = (disabled_at IS NOT NULL))`

Indexes:
- `UNIQUE (clerk_user_id)`
- `UNIQUE (email)`: one account per email
- `UNIQUE (persona) WHERE persona = 'super_admin'` (`one_super_admin`): at most one super admin
- `(tenant_id, persona) WHERE status = 'active'`: member lists, and counting the active org admins

Rules (enforced in the service layer):
- Only the seed script writes `persona = 'super_admin'`. No API accepts it. The seed refuses to create a second super admin.
- Users are never deleted, and `tenant_id` never changes after the row is created: nobody leaves a tenant.
- An org admin can disable or re-enable users with the same `tenant_id`, including other org admins. They can't disable themselves or the last active org admin. The check runs in a transaction that takes `SELECT … FOR UPDATE` on that tenant's org admins.
- The super admin can change a person's persona between `org_member` and `org_admin`, for example promoting a member to org admin when the tenant has none left. The super admin can't disable anyone.
- Org admins can change personas in their own tenant. The last active org admin can't be demoted.

### `invitations`

| Column | Type | Constraints |
|---|---|---|
| `id` | uuid | PK, `DEFAULT uuidv7()` |
| `tenant_id` | uuid | NOT NULL, FK → `tenants.id` |
| `email` | text | NOT NULL, `CHECK (email = lower(email))` |
| `persona` | text | NOT NULL, `CHECK (persona IN ('org_admin', 'org_member'))` |
| `status` | text | NOT NULL, DEFAULT `'pending'`, `CHECK (status IN ('pending', 'accepted', 'revoked', 'expired'))` |
| `invited_by` | uuid | NOT NULL, FK → `users.id` |
| `clerk_invitation_id` | text | NULL, the Clerk app-level invitation that sends the email |
| `expires_at` | timestamptz | NOT NULL, 7 days after creation |
| `accepted_by` | uuid | FK → `users.id`, NULL |
| `accepted_at`, `revoked_at` | timestamptz | NULL |
| `created_at`, `updated_at` | timestamptz | NOT NULL |

Indexes:
- `UNIQUE (tenant_id, email) WHERE status = 'pending'`: one open invitation per person *per tenant*. It is deliberately not unique across tenants: that would tell an org admin that another organization had invited the same person.
- `(email) WHERE status = 'pending'`: the lookup at first sign-in
- `(tenant_id, created_at DESC)`: the tenant's invitation list

Rules:
- An org admin is told only about their own tenant (*already a member*, *already has an open invitation*). An invitation for someone known elsewhere is saved and answered like any other; if they already have an account, it can never be accepted. The super admin is told *This person already has an account*.
- If several tenants have invited one person, the invitation that was emailed wins, then the oldest.
- **Resending** revokes the old invitation and creates a new one. **Expiry** is applied when the row is read, and the status is updated when it's next touched.
- No token is stored. Accepting matches the **verified** primary email that Clerk returns.

### `audit_log`

Rows are only ever added. It records every change to access, every deletion, and every time the super admin enters a tenant.

| Column | Type | Constraints |
|---|---|---|
| `id` | bigint | PK, identity |
| `actor_user_id` | uuid | NOT NULL, FK → `users.id` |
| `tenant_id` | uuid | FK → `tenants.id`, NULL for platform-level actions |
| `action` | text | NOT NULL, for example `invitation.create`, `user.disable`, `user.persona_change`, `document.delete`, `tenant.enter` |
| `target_type` | text | NULL: `user`, `invitation`, `document`, `tenant` |
| `target_id` | text | NULL |
| `details` | jsonb | NULL, for example `{"from": "org_member", "to": "org_admin"}` |
| `created_at` | timestamptz | NOT NULL |

Indexes:
- `(tenant_id, created_at DESC)`
- `(actor_user_id, created_at DESC)`

Later: revoke `UPDATE` and `DELETE` on this table from the application's database role.

## Knowledge base

### `documents`

The record of what's in a tenant's knowledge base. It holds the ingestion state, is the parent of chunks and the target of citations, and catches duplicate uploads. File bytes live in object storage, never in Postgres.

| Column | Type | Constraints |
|---|---|---|
| `id` | uuid | PK, `DEFAULT uuidv7()` |
| `tenant_id` | uuid | NOT NULL, FK → `tenants.id` |
| `uploaded_by` | uuid | FK → `users.id`; NULL only for documents the eval tooling loads |
| `title` | text | NOT NULL |
| `original_filename` | text | NOT NULL |
| `doc_type` | text | NOT NULL, `CHECK (doc_type IN ('pdf', 'docx', 'html', 'md'))` |
| `size_bytes` | bigint | NOT NULL, `CHECK (size_bytes > 0)` |
| `content_hash` | text | NOT NULL, SHA-256 of the original file |
| `storage_path` | text | NOT NULL, the original file |
| `parsed_path` | text | NULL, the extracted text; chunk and eval offsets refer to it |
| `page_count` | int | NULL |
| `status` | text | NOT NULL, DEFAULT `'pending'`, `CHECK (status IN ('pending', 'processing', 'ready', 'failed'))` |
| `error` | text | NULL |
| `attempts` | int | NOT NULL, DEFAULT 0 |
| `processing_started_at` | timestamptz | NULL, used to find stuck jobs |
| `processed_at` | timestamptz | NULL |
| `chunk_count` | int | NOT NULL, DEFAULT 0, the count for the active index version |
| `replace_older` | bool | NOT NULL, DEFAULT false: once ready, older documents with the same title and type are deleted |
| `metadata` | jsonb | NOT NULL, DEFAULT `'{}'`: author, source URL, future connectors |
| `created_at`, `updated_at` | timestamptz | NOT NULL |

Indexes:
- `UNIQUE (tenant_id, id)`: the target of child foreign keys
- `UNIQUE (tenant_id, content_hash)`: duplicate uploads
- `(tenant_id, created_at DESC)`: the documents list
- `(created_at) WHERE status IN ('pending', 'processing')`: the worker's queue

When collections are added, this table gets a nullable `collection_id`.

### `index_versions`

One chunking and embedding configuration per row. A tenant has exactly one active version; this is where the tenant's RAG settings live.

| Column | Type | Constraints |
|---|---|---|
| `id` | int | PK, identity |
| `tenant_id` | uuid | NOT NULL, FK → `tenants.id` |
| `chunker` | text | NOT NULL |
| `chunk_size` | int | NOT NULL, `CHECK (chunk_size > 0)` |
| `overlap` | int | NOT NULL, `CHECK (overlap >= 0 AND overlap < chunk_size)` |
| `embed_model` | text | NOT NULL |
| `is_active` | bool | NOT NULL, DEFAULT false |
| `created_by` | uuid | FK → `users.id`, NULL |
| `created_at` | timestamptz | NOT NULL |

Indexes:
- `UNIQUE (tenant_id, id)`
- `UNIQUE (tenant_id) WHERE is_active`: one active version per tenant

Each version gets its own partial HNSW index on `chunks`, named `chunks_hnsw_v<id>`, when the version is created.

### `chunks`

| Column | Type | Constraints |
|---|---|---|
| `tenant_id` | uuid | PK part 1 |
| `id` | bigint | PK part 2, identity |
| `document_id` | uuid | NOT NULL |
| `index_version_id` | int | NOT NULL |
| `content` | text | NOT NULL |
| `char_start`, `char_end` | int | NOT NULL, `CHECK (char_start >= 0 AND char_end > char_start)` |
| `page` | int | NULL |
| `embedding` | vector(1024) | NOT NULL |
| `content_tsv` | tsvector | `GENERATED ALWAYS AS (to_tsvector('english', content)) STORED`; used by keyword search in hybrid mode ([hybrid-search.md](hybrid-search.md)) |
| `doc_title`, `doc_type` | text | NOT NULL, copied from the document so search needs no join; updated in the same transaction as the document |

Foreign keys:
- `(tenant_id, document_id)` → `documents (tenant_id, id)` **ON DELETE CASCADE**
- `(tenant_id, index_version_id)` → `index_versions (tenant_id, id)`

Indexes:
- `(tenant_id, document_id)`
- GIN on `content_tsv`, for keyword search
- HNSW on `embedding WHERE index_version_id = <id>`, one per version

Later: partition by `tenant_id` once some tenant's data becomes large.

## Usage

### `conversations`

One person's chat in a tenant: questions that can follow on from each other. Added in migration `0003`.

| Column | Type | Constraints |
|---|---|---|
| `id` | uuid | PK, `DEFAULT uuidv7()`; the client may choose it for a new chat |
| `tenant_id` | uuid | NOT NULL, FK → `tenants.id` |
| `user_id` | uuid | NOT NULL, FK → `users.id`, the owner |
| `title` | text | NOT NULL, 1–200 characters; starts as the first question, the owner can rename it |
| `created_at`, `updated_at` | timestamptz | NOT NULL; `updated_at` is the last answered question, for sorting |

Indexes:
- `UNIQUE (tenant_id, user_id, id)`, the target of the foreign key from `queries`
- `(tenant_id, user_id, updated_at DESC)`: a person's list of chats

### `queries`

Every question asked, with its answer. Members see their own; org admins and the super admin see all of a tenant's.

| Column | Type | Constraints |
|---|---|---|
| `id` | uuid | PK, `DEFAULT uuidv7()` |
| `tenant_id` | uuid | NOT NULL, FK → `tenants.id` |
| `user_id` | uuid | NOT NULL, FK → `users.id` (may be the super admin) |
| `index_version_id` | int | NULL |
| `conversation_id` | uuid | NOT NULL, the chat it belongs to |
| `question` | text | NOT NULL, as the person typed it |
| `search_query` | text | NULL; for a follow-up, the standalone question that was searched for |
| `answer` | text | NULL |
| `outcome` | text | NOT NULL, `CHECK (outcome IN ('answered', 'no_answer', 'error'))` |
| `error` | text | NULL |
| `citations` | jsonb | NOT NULL, DEFAULT `'[]'`, a snapshot so old answers stay readable after re-indexing |
| `model` | text | NOT NULL |
| `latency_ms` | int | NULL |
| `tokens_in`, `tokens_out` | int | NULL |
| `cost_usd` | numeric(10,6) | NULL |
| `created_at` | timestamptz | NOT NULL |

Foreign keys:
- `(tenant_id, index_version_id)` → `index_versions (tenant_id, id)`
- `(tenant_id, user_id, conversation_id)` → `conversations (tenant_id, user_id, id)`, so a question can't be in another person's chat

Indexes:
- `UNIQUE (tenant_id, id)`, the target for `query_feedback`
- `(tenant_id, conversation_id, created_at)`: the questions of one chat
- `(tenant_id, created_at DESC)`: all of a tenant's questions (org admin)
- `(tenant_id, user_id, created_at DESC)`: a member's own history
- `(tenant_id, created_at DESC) WHERE outcome = 'no_answer'`: questions the knowledge base couldn't answer

### `query_feedback`

Whether an answer helped, from the person who asked. One per answer; added in migration `0004`.

| Column | Type | Constraints |
|---|---|---|
| `tenant_id`, `query_id` | uuid | PK; FK → `queries (tenant_id, id)` ON DELETE CASCADE |
| `user_id` | uuid | NOT NULL, FK → `users.id` |
| `rating` | smallint | NOT NULL, `CHECK (rating IN (-1, 1))` |
| `comment` | text | NULL, 1–1000 characters |
| `created_at`, `updated_at` | timestamptz | NOT NULL |

### `usage_events`

The ledger of what each tenant's use of the model cost. Added in migration `0007`. Rows are only ever added: the application's role can't update or delete them, so deleting a document or a chat doesn't lower what was used.

| Column | Type | Constraints |
|---|---|---|
| `id` | bigint | PK, identity |
| `tenant_id` | uuid | NOT NULL, FK → `tenants.id` |
| `kind` | text | NOT NULL, `CHECK (kind IN ('question', 'document'))` |
| `model` | text | NOT NULL |
| `tokens_in`, `tokens_out` | int | NOT NULL |
| `estimated` | bool | NOT NULL, DEFAULT false: the tokens were worked out from the text because the model didn't report them (embeddings, stopped streams) |
| `cost_usd` | numeric(12,8) | NULL when the model has no price in `MODEL_PRICES` |
| `created_at` | timestamptz | NOT NULL |

Indexes:
- `(tenant_id, created_at)`

The super admin's report comes from `usage_by_tenant(start, stop)`, a `SECURITY DEFINER` function that returns counts and no content. There are no limits or quotas.

## Evals

Super admin only. These tables are carried over unchanged from the current models (`backend/app/db/models.py`); they are already scoped by tenant:

- `eval_datasets` (UNIQUE `(tenant_id, name, version)`)
- `eval_questions` (evidence stored as `document_id` and character offsets, never chunk IDs)
- `eval_runs` (composite FKs to datasets and index versions)
- `eval_results` (PK `(run_id, question_id)`, so a stopped run can resume)
- `llm_cache`

## Key flows

### Sign-in (every API request)

1. Verify the Clerk session token and get `clerk_user_id`.
2. Load `users` by `clerk_user_id`.
3. **No row:** read the verified primary email from Clerk. Look for a `pending`, unexpired invitation for that email.
   - **None:** 403 *You don't have access*. No row is written.
   - **Found:** in one transaction, insert the user with the invitation's `tenant_id` and `persona`, and mark the invitation `accepted`.
4. `status = 'disabled'` → 403 *Your account has been disabled*.
5. Not the super admin, and the tenant is `suspended` → 403 *This organization is suspended*.
6. Routes inside a tenant check that `user.tenant_id` matches the tenant in the URL and that the persona has the permission. The super admin passes this check by persona, and the entry is written to `audit_log`.

### Disabling a user

In one transaction: check that the caller is an `org_admin` of the same tenant, lock the tenant's active org admins, refuse if the target is the caller or the last active org admin, set `status`, `disabled_by` and `disabled_at`, and write to `audit_log`. Re-enabling clears the three columns.

### What is never possible

- Deleting a tenant: suspend it instead.
- Deleting a user: disable them instead.
- Leaving a tenant, or moving a user to another tenant.
- A second super admin.

## Tenant isolation

1. `tenant_id` on every row that belongs to a tenant.
2. Composite foreign keys, so no row can point into another tenant.
3. Every tenant route resolves the tenant through `require_tenant()` and filters by `tenant_id`.
4. **Row-level security** (migration `0006`). The API and the worker run as the role `raglab_app`, and `scope_to_tenant()` sets `app.tenant_id` for each request or job. Policies on `documents`, `chunks`, `conversations`, `queries`, `query_feedback`, `index_versions` and `usage_events` show that role only that tenant's rows, and none if no tenant is set. `users`, `invitations` and `audit_log` have no policy: they are read before the tenant is known.

## Changes from the current schema

| Current | Target |
|---|---|
| `users.is_super_admin` | `users.persona`, with `tenant_id` on `users` |
| `memberships` table | Removed (one tenant per person) |
| Users created at first sign-in, with no access | Created only by accepting an invitation |
| No invitations | `invitations` table |
| No way to disable a person | `users.status`, `disabled_by`, `disabled_at` |
| `tenants` has only `name` and `slug` | Adds `status`, `created_by`, `updated_at` |
| Tenants can be deleted (`DELETE /admin/tenants/{slug}`) | Never deleted; suspended instead |
| Any number of super admins | Exactly one |
| `audit_log.target` is free text | `target_type`, `target_id` and `details` |
| `documents` | Adds `original_filename`, `size_bytes`, `page_count`, `attempts`, `processing_started_at`, `processed_at`, `metadata`, `updated_at` |
| `queries` | Adds `outcome` and `error`, plus indexes for own history and unanswered questions |
| `gen_random_uuid()` | `uuidv7()` |
| Several migrations | One baseline migration |
