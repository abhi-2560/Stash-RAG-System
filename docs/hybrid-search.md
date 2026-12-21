# Hybrid search

The design and build plan for adding keyword search to rag-lab's vector search, and merging the two. This is the reference for building it and for any later change to search.

**Status:** built 2026-12-22, available with `SEARCH_MODE=hybrid`, default stays `vector`. On `kubernetes-v2` it was slightly better but didn't meet the switch criteria, because vector search already found every exact-term question ([section 14](#14-results)).

## Contents

1. [Summary](#1-summary)
2. [Decisions](#2-decisions)
3. [How search works today](#3-how-search-works-today)
4. [What changes](#4-what-changes)
5. [Keyword search](#5-keyword-search)
6. [Merging the results (RRF)](#6-merging-the-results-rrf)
7. [Code changes, file by file](#7-code-changes-file-by-file)
8. [Tests](#8-tests)
9. [Measuring it with evals](#9-measuring-it-with-evals)
10. [Rollout and rollback](#10-rollout-and-rollback)
11. [Limits and edge cases](#11-limits-and-edge-cases)
12. [Later improvements](#12-later-improvements)
13. [Checklist](#13-checklist)
14. [Results](#14-results)

## 1. Summary

Today a question is answered from the 8 chunks closest to it **in meaning** (vector search). Hybrid search also finds chunks that **contain the question's words** (keyword search), then merges both lists with Reciprocal Rank Fusion (RRF) and keeps the best 8.

It helps most with exact terms that vector search treats as "similar enough": error codes, IDs, product and people's names, field names, command-line flags, clause numbers.

| | |
|---|---|
| New infrastructure | None. Postgres full-text search is built in |
| Migration | None. `chunks.content_tsv` and its GIN index already exist |
| Re-processing documents | None |
| Extra AI calls or cost | None |
| Extra time per question | A few milliseconds (one more query) |
| Default after it ships | Vector search, until the evals show hybrid is better |

## 2. Decisions

| Decision | Reason |
|---|---|
| **Stay on Postgres; no Qdrant or other search engine.** | Keeps row-level security, transactions and one database to run. Postgres is far from its limits at our size (642 chunks on 2026-12-22). |
| **Keyword search with Postgres's built-in full-text search**, not a BM25 extension. | RRF only uses each chunk's position, so the ranking formula matters less. A BM25 extension would change the database image. Revisit only if evals show keyword ranking is the weak part. |
| **A chunk matches if it contains any of the question's words** (OR), not all of them (AND). | Tested on 2026-12-22: with AND, *"What is the maximum amount of data a ConfigMap can hold?"* matched **0** of the eval chunks; with OR, it matched 85. Questions are full sentences, so AND almost never matches. |
| **Keyword results ranked with `ts_rank` and length normalization**, not `ts_rank_cd`. | Measured 2026-12-22 (section 14): `ts_rank_cd` found the evidence for 0.73 of the eval questions on its own and made hybrid search clearly worse; this ranking found 0.88 and kept hybrid within one question of vector search. |
| **RRF with k = 60, 30 candidates from each search, top 8 kept, both lists weighted equally.** | Standard values. 30 candidates gives both lists room to contribute. 8 is today's `TOP_K`. |
| **One setting for the whole platform** (`SEARCH_MODE`), not per organization. | Search mode doesn't change the index, so it doesn't belong on `index_versions`. Per-organization control can come later if needed. |
| **Default stays `vector`** until the eval comparison passes (section 9). | A search change can make answers worse on plain-language questions. The evals decide. |
| **English text rules**, as the existing column uses. | Changing them means a migration and re-computing the column. See section 11. |

## 3. How search works today

```
question
  → (follow-up? rewritten as a standalone question first)
  → Gemini embedding of the question                     retrieve(), backend/app/rag/service.py
  → pgvector: 8 chunks with the smallest cosine distance PgVectorStore.search(), backend/app/providers/vector_store.py
  → numbered [S1]…[S8] in the prompt → answer with citations
```

Details that the new code must keep:

- **The embedding call happens outside a database transaction.** `retrieve()` commits before calling the model, so a slow model call doesn't hold a database connection.
- **Search is limited to one organization and one index version:** `WHERE tenant_id = :tenant AND index_version_id = <version>`. Row-level security on `chunks` also enforces the organization, as a second layer.
- **The index version is written into the SQL as a literal number**, not a bound parameter. Each version has its own partial HNSW index, and Postgres can't use a partial index with a generic plan for a parameter.
- **`hnsw.ef_search = 200`** for the vector query (see the comment in `vector_store.py`). It is larger than 30, so asking for 30 vector candidates needs no change.
- **`Hit.score`** is the cosine similarity. Nothing in the app reads it: no threshold, no UI. Only the eval harness stores it in `eval_results.retrieved`.
- **Chunk order is the source order.** The first hit becomes `[S1]`.
- **Follow-ups** are searched with their rewritten standalone question (`rewrite.question or question`), so hybrid search applies to them unchanged.

What already exists for keyword search, unused:

```python
# backend/app/db/models.py, class Chunk
content_tsv = Computed("to_tsvector('english'::regconfig, content)", persisted=True)
Index("chunks_content_tsv_idx", "content_tsv", postgresql_using="gin")
```

Postgres fills `content_tsv` for every chunk on insert.

## 4. What changes

```
question ─┬─ embedding ─→ vector search:  30 closest in meaning ─┐
          │                                                     ├─ RRF → best 8 → [S1]…[S8] → answer
          └─ words ─────→ keyword search: 30 best word matches ─┘
```

Both queries run one after the other in the same short transaction, after the embedding call. A session can't run two queries at once, and the keyword query takes about a millisecond, so running them in parallel isn't worth it.

## 5. Keyword search

### 5.1 How Postgres reads text

`to_tsvector('english', text)` turns text into **lexemes**: lowercased words reduced to their stem, with common words (*the*, *is*, *what*, *a*) removed. The query must use the same function, so both sides match.

Tested on 2026-12-22:

| Text | Lexemes |
|---|---|
| `What is the maximum amount of data a ConfigMap can hold?` | `maximum`, `amount`, `data`, `configmap`, `hold` |
| `Error PAY-409 in kube-proxy` | `error`, `pay`, `-409`, `kube-proxi`, `kube`, `proxi` |
| `PAY 409` | `pay`, `409` |
| `TooManyMissedTimes` | `toomanymissedtim` |
| `.spec.failedJobsHistoryLimit` | `spec.failedjobshistorylimit` |
| `v1.29`, `REDACT_IP_ADDRESS`, `user@example.com` | kept whole |
| `What is the?` | nothing: every word is a stop word |
| `Wie viele Urlaubstage habe ich?` | `wie`, `viel`, `urlaubstag`, `habe`, `ich` (English rules applied to German) |

Things to know from this:
- **Hyphenated codes split into parts.** `PAY-409` gives `pay` and `-409` (with the minus sign). A question typed as `PAY 409` gives `409`, which doesn't match `-409`, but still matches through `pay`. Section 11 covers this.
- **A question can have no lexemes at all.** Keyword search must then return nothing, without an error.

### 5.2 Building the query: any word matches

Don't use `websearch_to_tsquery` or `plainto_tsquery`: both require **every** word to match (`'maximum' & 'amount' & 'data' & 'configmap' & 'hold'`), which matched 0 chunks in the test above.

Instead, take the question's lexemes and join them with OR (`|`):

```
'amount' | 'configmap' | 'data' | 'hold' | 'maximum'
```

Build it **from the lexemes directly** and cast with `::tsquery`, which doesn't process the words again. Don't pass them through `to_tsquery()`: that would stem the stems again and split hyphenated lexemes such as `kube-proxi`.

Each lexeme must be quoted for the tsquery syntax: wrap it in single quotes, double any single quote inside it, and escape backslashes. Don't use `quote_literal()`: for text with a backslash it returns the `E'…'` form, which is not valid tsquery syntax.

Keep at most **64 lexemes** (`MAX_QUERY_TERMS`), so a long pasted question can't create a very large query. `to_tsvector` returns lexemes in alphabetical order, so the cap keeps the alphabetically first 64, not the first 64 typed. Questions are almost never that long; if it matters later, keep the rarest words instead.

### 5.3 The SQL

One statement. `:question` and `:tenant` are bound parameters; the version is a literal, as in the vector query.

```sql
WITH terms AS (
  SELECT lexeme
  FROM unnest(tsvector_to_array(to_tsvector('english', :question))) AS lexeme
  LIMIT 64
),
query AS (
  SELECT string_agg(
           '''' || replace(replace(lexeme, '\', '\\'), '''', '''''') || '''',
           ' | '
         )::tsquery AS q
  FROM terms
)
SELECT c.id, c.document_id, c.doc_title, c.content, c.char_start, c.char_end, c.page,
       ts_rank(c.content_tsv, query.q, 1) AS rank
FROM chunks c, query
WHERE query.q IS NOT NULL
  AND c.tenant_id = :tenant
  AND c.index_version_id = <version>
  AND c.content_tsv @@ query.q
ORDER BY rank DESC, c.id
LIMIT 30;
```

- **`query.q IS NOT NULL`:** a question with no lexemes returns no rows.
- **`ts_rank(…, 1)`** scores chunks by how often the question's words appear, divided by the logarithm of the chunk's length, so long chunks don't win just by being long. It doesn't give rare words extra weight (that's what BM25 adds). The plan first used `ts_rank_cd`, which also rewards the words appearing close together; it ranked much worse on the eval questions (section 14).
- **`ORDER BY … c.id`** makes ties come out in the same order every time, so eval runs are repeatable.
- **Indexes:** checked with `EXPLAIN` on 2026-12-22. Postgres combines the GIN index on `content_tsv` with the `(tenant_id, document_id)` index, then filters by version. 0.5–8 ms on the local database.

Write it with SQLAlchemy `text()` or Core; either is fine. Return the same `Hit` type as vector search, with `score` set to the keyword rank.

### 5.4 Special characters

The quoting in 5.2 is covered by tests (`tests/test_search.py`): questions with `'`, `\`, `:`, `&`, `|`, `!`, `(`, `)`, `<b>`, `*` and emoji cause no error and still find the chunk with the same text. Text that looks like an HTML tag (`<b>`) is dropped by Postgres's parser on both sides.

## 6. Merging the results (RRF)

### 6.1 The formula

Each chunk gets a point from each list it appears in, based on its position:

```
score(chunk) = Σ over the lists it is in:  1 / (60 + position)
```

Positions start at 1. A chunk missing from a list gets nothing from that list.

| Chunk | Vector position | Keyword position | Score |
|---|---|---|---|
| A | 1 | 12 | 1/61 + 1/72 = 0.0303 |
| B | 3 | 1 | 1/63 + 1/61 = **0.0323**, ranks first |
| C | 2 | – | 1/62 = 0.0161 |
| D | – | 2 | 1/62 = 0.0161 |

The constant 60 keeps one list's first place from outweighing everything else. Chunks both searches agree on rise to the top.

### 6.2 Rules

- **Same chunk, two lists:** identified by `chunk_id`. Keep the `Hit` from the vector list (both have the same content).
- **Ties:** higher score first, then the better vector position, then lower `chunk_id`. A chunk found only by keyword search counts as vector position 31. This keeps results repeatable and, on a tie, prefers what today's search would have returned.
- **`Hit.score`** becomes the RRF score in hybrid mode. Nothing in the app depends on its scale (section 3). Evals record it as before.
- **Fewer than 8 results** is fine, for example with only a few chunks in the organization. An empty result goes on to today's "no answer" path, unchanged.
- **Keyword search returns nothing** (no lexemes, or no match): the result is the vector top 8, in the same order as today.

### 6.3 The function

A pure function in a new module `backend/app/rag/fusion.py`, with no database or model access, so it is easy to test:

```python
from dataclasses import replace

from app.providers.vector_store import Hit

RRF_K = 60


def fuse(vector: list[Hit], keyword: list[Hit], *, limit: int, k: int = RRF_K) -> list[Hit]:
    """Reciprocal Rank Fusion of two best-first lists. Ties prefer the vector order."""
    scores: dict[int, float] = {}
    hits: dict[int, Hit] = {}
    vector_rank: dict[int, int] = {}
    for position, hit in enumerate(vector, start=1):
        scores[hit.chunk_id] = 1 / (k + position)
        hits[hit.chunk_id] = hit
        vector_rank[hit.chunk_id] = position
    for position, hit in enumerate(keyword, start=1):
        scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1 / (k + position)
        hits.setdefault(hit.chunk_id, hit)
    unranked = len(vector) + 1
    best = sorted(
        scores,
        key=lambda chunk: (-scores[chunk], vector_rank.get(chunk, unranked), chunk),
    )[:limit]
    return [replace(hits[chunk], score=scores[chunk]) for chunk in best]
```

## 7. Code changes, file by file

### 7.1 `backend/app/config.py`

Add to `Settings`:

```python
# How questions find chunks: "vector" (meaning only) or "hybrid" (meaning and words,
# merged). See docs/hybrid-search.md.
search_mode: Literal["vector", "hybrid"] = "vector"
```

Set with the `SEARCH_MODE` environment variable. Add it to `docker-compose.yml` for the `api` service (`SEARCH_MODE: ${SEARCH_MODE:-vector}`), and to `.env.example` with a one-line comment. The worker doesn't search, so it doesn't need it.

### 7.2 `backend/app/providers/vector_store.py`

- Add `keyword_search(self, *, tenant_id, index_version_id, question, limit) -> list[Hit]` to `PgVectorStore` and to the `VectorStore` protocol, with the SQL from section 5.3.
- Add constants `MAX_QUERY_TERMS = 64`.
- Leave `search()` unchanged. Its `limit` already allows 30.
- Update the module docstring: "Chunk storage, vector search and keyword search."

### 7.3 `backend/app/rag/fusion.py` (new)

`fuse()` and `RRF_K`, as in section 6.3.

### 7.4 `backend/app/rag/service.py`

```python
TOP_K = 8
CANDIDATES = 30  # from each search, in hybrid mode
SearchMode = Literal["vector", "hybrid"]


def retrieve(session, llm, *, tenant_id, question, index, top_k=TOP_K, mode=None) -> list[Hit]:
    mode = mode or get_settings().search_mode
    session.commit()
    vector = llm.embed_query(index.embed_model, question)
    store = PgVectorStore(session)
    if mode == "vector":
        hits = store.search(tenant_id=..., index_version_id=..., embedding=vector, limit=top_k)
    else:
        by_meaning = store.search(..., limit=max(CANDIDATES, top_k))
        by_words = store.keyword_search(..., question=question, limit=max(CANDIDATES, top_k))
        hits = fuse(by_meaning, by_words, limit=top_k)
    session.commit()
    return hits
```

- The embedding call stays before any query, outside the transaction.
- `mode` lets the eval harness choose; the app leaves it out and gets the setting.
- Update `retrieve()`'s docstring: "The best chunks, best first: by meaning, or by meaning and words merged, depending on the search mode."

Nothing else in `service.py` changes. `ask_steps()` already passes the standalone question for follow-ups.

### 7.5 Eval harness

- **`backend/app/evals/config.py`:** add `search: Literal["vector", "hybrid"]` to `ExperimentConfig`, defaulting to `get_settings().search_mode`. This keeps `baseline.yaml` meaning "the app as it ships". The setting is then recorded in every run's config and shown by `compare`.
- **`backend/app/evals/runner.py`:** pass `mode=config.search` to `retrieve()` in `evaluate()`.
- **`evals/configs/hybrid.yaml`** (new):
  ```yaml
  # Meaning and words, merged with RRF. See docs/hybrid-search.md.
  name: hybrid
  search: hybrid
  ```
- **`exact_term`** is added to the allowed question categories (`backend/app/evals/dataset.py`).
- **Per-category scores** in `./rag-eval show` and `compare` (`backend/app/evals/report.py`): recall@5 and correctness for each question category, next to the overall ones. Needed to see whether hybrid helps the exact-term questions without hurting the others (section 9). Each question already has a `category`.
- **Baselines recorded before this change** have no `search` key. `compare` will show `search: None → vector`. That is expected; it isn't a real difference.

The eval cache needs no change: keyword search makes no model calls. CI's search-only run therefore works for hybrid without an API key.

### 7.6 Docs, when it ships

- [HANDOFF.md](../HANDOFF.md): the search mode, the setting, and that a new search method must be measured with evals first.
- [db-schema.md](db-schema.md), `chunks`: "`content_tsv` is used by keyword search (hybrid mode)".
- This document: status, and the eval results from section 9.

## 8. Tests

### 8.1 `backend/tests/test_fusion.py` (new, no database)

- A chunk in both lists ranks above chunks in only one, at the same positions.
- The worked example in section 6.1 gives exactly A, B, C, D's scores and the order B, A, C, D.
- Empty keyword list: the result equals the vector list cut to `limit`, same order.
- Empty vector list: the result is the keyword list cut to `limit`.
- Both empty: empty result.
- Ties are broken by vector position, then `chunk_id`; the result is the same on every call.
- `limit` larger than the number of distinct chunks returns all of them.
- A duplicate chunk appears once.

### 8.2 Keyword search (`backend/tests/test_rag.py` or a new `test_search.py`, with the database)

- A chunk containing `PAY-409` is found for the question *"What does PAY-409 mean?"*.
- A chunk is found if it contains any one of the question's words.
- A question made only of stop words (*"What is the?"*) returns `[]` with no error.
- Questions with each of `' \ : & | ! ( ) < *` and an emoji run without error, and a chunk containing the same special-character word is found.
- Results come only from the given index version.
- **Isolation:** another organization's chunk with the same words is never returned. Run it as the restricted database role, like the other API tests, so row-level security is exercised too.
- Ranking: a chunk with more of the question's words ranks above one with fewer.

### 8.3 `retrieve()` and the API

- With `SEARCH_MODE=vector`, results are identical to today's (guards against accidental changes).
- With `SEARCH_MODE=hybrid`, a question about an exact code gets the chunk with that code into the answer's sources, where vector search alone (with the fake embedding model) doesn't.
- Follow-up questions in hybrid mode search with the rewritten question.
- Add the new search to `tests/test_rls.py` if that file lists the queries made as the app role.

### 8.4 Eval harness (`backend/tests/test_evals.py`)

- `ExperimentConfig` accepts `search: hybrid` and rejects other values.
- A config without `search` takes the app setting.
- A retrieval-only run in hybrid mode completes with the offline model (no API key), using cached embeddings.
- Per-category averages are computed correctly.

Run everything as usual: `ruff format --check`, `ruff check`, `pytest`, the frontend checks, and the browser tests, which should pass unchanged since nothing in the UI changes.

## 9. Measuring it with evals

### 9.1 Why new questions come first

The current set (`kubernetes-v1`, 50 questions) already scores **0.96 recall@5** and **1.0 hit rate@5** with vector search. It leaves almost no room to show a gain, and none of its questions were written to test exact terms.

### 9.2 New questions

Create a new dataset version, **`kubernetes-v2`**: all 50 questions of v1, plus 12–15 new ones with the category `exact_term`. Keep v1 unchanged so old runs stay comparable with each other.

Good `exact_term` questions name something that must match literally, taken from the existing 37 pages:
- Field and option names: *"What does `.spec.failedJobsHistoryLimit` control?"*
- Events and error names: *"When is `TooManyMissedTimes` recorded?"*
- Command-line flags: *"What does `--node-monitor-period` set?"*
- Specific numbers and units, annotations, labels and API kinds.

Also add 3–5 plain-language questions that use **none** of the document's words, to check that hybrid doesn't hurt them.

Each question needs a reference answer and evidence quoted exactly from the page, like the existing ones. To find where vector search struggles, run `./rag-eval run evals/configs/baseline.yaml --retrieval-only` on draft questions and look at which ones fall short.

### 9.3 Running the comparison

```bash
./rag-eval run evals/configs/baseline.yaml --replace     # vector, on kubernetes-v2
./rag-eval run evals/configs/hybrid.yaml                 # hybrid, same questions
./rag-eval compare baseline hybrid --output /tmp/hybrid-vs-vector.md
```

Both runs need answers and grading (not `--retrieval-only`) for the decision. That is about 65 questions × 2 model calls for each run on the free tier, so allow for rate limits; `./rag-eval resume` continues a paused run.

### 9.4 When hybrid becomes the default

All of these, on `kubernetes-v2`:

| Check | Requirement |
|---|---|
| Recall@5, `exact_term` questions | Clearly higher than vector |
| Recall@5, MRR, all questions | Not lower than vector by more than the gate allows (0.02 and 0.03) |
| Correctness, faithfulness | Not lower by more than 0.05 |
| Correct refusals | No more than one fewer |
| Errors | None |
| Search time | No visible change in answer time p50 and p95 |

Read the "Got worse" questions in the comparison before deciding, not only the averages. With 65 questions, one question moves an average by about 0.015.

If hybrid only helps the `exact_term` questions and hurts others, try before giving up: weighting the keyword list at 0.5 (section 12), or 10 candidates instead of 30. Decide on the new question set, not on `kubernetes-v1`, and prefer the simplest variant that passes: with dozens of variants and few questions, the best score is partly luck.

## 10. Rollout and rollback

1. Build sections 7 and 8 with `SEARCH_MODE=vector` as the default. Ship it: nothing changes for users.
2. Write `kubernetes-v2`, run the comparison (section 9).
3. If it passes: change the default to `hybrid` in `config.py`, set `kubernetes-v2` as the default eval dataset, then
   ```bash
   ./rag-eval run evals/configs/baseline.yaml   # now measures hybrid
   ./rag-eval set-baseline baseline
   ./rag-eval cache-export
   ```
   and commit the new baseline and cache files. CI then holds hybrid search to the new standard.
4. Ask a few questions with codes and names in the local app, and look at the sources.

**Rollback:** set `SEARCH_MODE=vector` and restart the API. No data changes, so it is instant and safe. Then set the baseline back from the matching vector run.

## 11. Limits and edge cases

| Case | Behaviour | Mitigation |
|---|---|---|
| **Non-English documents and questions** | English stemming and stop words are applied. Exact words still match, but forms of a word don't, and that language's common words add noise. | Vector search still works. Later: a language setting per organization (section 12). |
| **Hyphenated codes typed differently** (`PAY-409` vs `PAY 409`) | Matches through the shared part (`pay`) only. | Acceptable at first. Later, a normalizing step for code-like words. |
| **Very common words** (for example "pod" in Kubernetes documents) | Match many chunks; their ranking is weak because there's no rare-word weighting. | The 30-candidate limit and RRF keep this contained. BM25 fixes it if needed. |
| **Question of only stop words** | Keyword search returns nothing; vector results are used. | – |
| **Large organizations** | Ranking sorts every matching chunk; an OR query on common words can match many. | Measure `keyword_search` time if an organization passes ~100,000 chunks. |
| **Words only in the document title** | Not in `content_tsv`, so not matched. | Later: include the title with a higher weight (section 12). |
| **Scanned PDFs** | No text, so nothing for either search. | OCR, a separate feature. |

Security is unchanged: the keyword query filters by organization like the vector query, row-level security applies to both, and the question is only ever a bound parameter.

## 12. Later improvements

Only if evals show a need, roughly in this order:

1. **Weighted RRF:** count one list more than the other, for example `1.0 × vector + 0.5 × keyword`.
2. **Title matching:** a migration to make `content_tsv` include `doc_title` with weight A (`setweight`). Re-computes the column for every chunk.
3. **True BM25,** through a Postgres extension (ParadeDB's `pg_search` or VectorChord-BM25). Requires a different database image and a new index. Check that the extension works alongside pgvector on Postgres 18 first.
4. **A language per organization:** store a text-search configuration (`english`, `german`, `simple`…) and use it on both sides of the match. Needs a migration, since the generated column has one fixed configuration.
5. **A reranker** after RRF: a model that rescores the top 20–30 chunks. Adds time and possibly cost; a separate decision.
6. **Search mode per organization,** if organizations' documents differ enough to need it.

Not planned: moving vectors to Qdrant or another search engine. Revisit only for tens of millions of chunks or search load that a read replica can't handle.

## 13. Checklist

**Build**
- [x] `SEARCH_MODE` setting, Compose and `.env.example`
- [x] `PgVectorStore.keyword_search()` with OR query, quoting, 64-term cap
- [x] `fusion.py` with `fuse()`
- [x] `retrieve()` with `mode`, 30 candidates each
- [x] `search` in `ExperimentConfig`, passed through by the runner
- [x] `evals/configs/hybrid.yaml`
- [x] Per-category averages in `show` and `compare`

**Test**
- [x] Merge tests (in `tests/test_search.py`, with the keyword search tests)
- [x] Keyword search tests, including special characters, stop words and isolation
- [x] Vector mode unchanged; hybrid finds an exact code
- [x] Eval config tests
- [x] Full backend run passes (451 tests). No frontend code changed

**Measure and ship**
- [x] `kubernetes-v2` with 14 `exact_term` and 4 plain-language questions
- [x] Full runs: vector and hybrid, then `compare`
- [x] Section 9.4 criteria checked: not met (section 14), default stays vector
- [ ] Default switched, new baseline and cache exported: not done, see section 14
- [x] HANDOFF, db-schema and this document updated

## 14. Results

### 2026-12-22: search only, on `kubernetes-v1`

Measured with `--retrieval-only`, from the cached embeddings, so free and repeatable. This set has **no exact-term questions**, so it can only show whether hybrid search does harm, not whether it helps.

**Keyword ranking, alone and merged** (equal weights, 30 candidates):

| Ranking | Keyword search alone, recall@5 | Hybrid, recall@5 | Hybrid, MRR |
|---|---|---|---|
| Vector search only (today) | – | 0.964 | 0.847 |
| `ts_rank_cd` (first plan) | 0.726 | 0.893 | 0.813 |
| `ts_rank_cd`, length-normalized | 0.726 | 0.893 | 0.813 |
| `ts_rank` | 0.845 | 0.952 | 0.855 |
| **`ts_rank`, length-normalized (built)** | **0.881** | **0.952** | **0.855** |

**Through the harness** (`./rag-eval compare baseline hybrid`, runs `01a29a92` and `01a29a93`):

| Metric | Vector | Hybrid | Change |
|---|---|---|---|
| Recall@5 | 0.964 | 0.952 | −0.012 |
| Hit rate@5 | 1.0 | 1.0 | = |
| MRR | 0.847 | 0.855 | +0.008 |
| nDCG@5 | 0.860 | 0.860 | = |

- Got worse: `statefulset-pvc-delete` (recall@5 1.0 → 0.5). Got better: none.
- By category, only `multi_hop` moved (0.90 → 0.85).
- `./rag-eval gate` passes for both.

**Reading:** on questions written in the documents' own words, hybrid search costs about one question and slightly improves ranking. Whether it helps is for `kubernetes-v2` to show (section 9.2). Variants with the keyword list weighted at 0.3–0.5 scored up to 0.964 recall and 0.876 MRR, but were picked from 36 tries on 50 questions; test them on the new set before believing them.

### 2026-12-22: full runs on `kubernetes-v2`

68 questions: the 50 of v1, plus 14 `exact_term` and 4 plain-language questions. Each reference answer was checked by an independent agent answering from the pages alone; one question was dropped because its page contradicts itself. Runs `01a29aa2` (vector) and `01a29aa7` (hybrid), with answers and grading.

| Metric | Vector | Hybrid | Change |
|---|---|---|---|
| Recall@5 | 0.958 | 0.967 | +0.008 |
| Hit rate@5 | 0.983 | 1.0 | +0.017 |
| MRR | 0.851 | 0.868 | +0.017 |
| Correctness | 0.983 | 0.992 | +0.008 |
| Faithfulness | 1.0 | 1.0 | = |
| Citation accuracy | 0.992 | 1.0 | +0.008 |
| Correct refusals | 1.0 | 1.0 | = |
| Errors | 0 | 0 | = |

| Category | Recall@5 vector → hybrid | Correctness vector → hybrid |
|---|---|---|
| exact_term (14) | 1.0 → 1.0 | 0.964 → 1.0 |
| factual (29) | 0.966 → 1.0 | 1.0 → 1.0 |
| multi_hop (10) | 0.90 → 0.85 | 1.0 → 0.95 |
| ambiguous (5) | 0.90 → 0.90 | 0.90 → 1.0 |

- Got better: `plain-disk-in-use` (recall 0 → 1: vector search missed it entirely), `et-wait-for-first-consumer` and `amb-eviction` (correctness 0.5 → 1).
- Got worse: `statefulset-pvc-delete` (recall 1 → 0.5), `pdb-drain-blocked` (correctness 1 → 0.5).
- Answer times aren't comparable: answers the two runs share come from the cache with the first run's time.

**Decision against section 9.4: not met, so the default stays `vector`.** The main criterion, clearly higher recall on `exact_term` questions, can't be met: vector search already finds all 14. Gemini's embeddings handle these Kubernetes identifiers well. Nothing got worse beyond the allowed margins, and the net change is +1 question on search and +1 on answers, which is within noise for 68 questions.

**What would change this:** documents whose identifiers carry little meaning, such as error codes, invoice and ticket numbers or part numbers, where embeddings are weakest. Test hybrid on an organization's own documents with questions of that kind before switching. Hybrid stays available with `SEARCH_MODE=hybrid`.

