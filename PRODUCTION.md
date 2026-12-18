# RAG Service (production)

`src/ragservice/` is the production service. `src/rag/` stays as the learning/course app.

## Architecture

```
            ┌──────────── FastAPI (ragservice.api) ─────────────┐
 client ──► │ auth (API key → groups) · rate limit · request id │
            │ /v1/ask  /v1/ask/stream  /v1/search  /v1/feedback │
            │ /v1/admin/* (upload, ingest jobs, stats, queries) │
            └───────┬───────────────────────────┬───────────────┘
                    │ QAService                 │ IngestionService
                    ▼                           ▼
     guardrails → hybrid retrieval      load → chunk → embed (batched, retry)
     (pgvector HNSW + Postgres FTS,     content hash → skip unchanged
      RRF, optional LLM rerank,         ACL groups from config/access.json
      ACL filter in SQL)                atomic replace, delete missing
     → no-evidence check (no LLM call)
     → Claude answer with [n] citations
     → answer cache · cost/tokens · query_log
                    │                           │
                    └──────── PostgreSQL 16 + pgvector ─────────┘
              documents · chunks(vector + tsv) · query_log · ingest_jobs
```

What it does that the course app doesn't:

| Area | How |
|---|---|
| Storage | Postgres + pgvector (HNSW cosine) + full-text `tsvector` in one DB. Backups and HA work as for any Postgres. |
| Access control | Each chunk stores `allowed_groups`; the filter runs **in SQL**, so a user never sees chunks from documents outside their groups (`hr/*` is only for `hr`). |
| Incremental ingest | SHA-256 of the file + ACL + chunk settings + model. Unchanged files are skipped. Changed files are replaced atomically and deleted files are pruned. |
| Model safety | `schema_meta` stores the embedding dimension, so the service refuses to start if you switch embedding model without re-indexing. |
| Hallucination control | If retrieval finds no evidence, it answers "not in the documents" without calling the LLM. Documents are wrapped as data (prompt-injection defense), and invalid citations are removed. |
| Auth | API keys stored as SHA-256 hashes only; roles `user` / `admin`. |
| Limits | Per-key rate limit, question length limit, upload size and type limits. |
| Observability | JSON logs with `request_id`, Prometheus `/metrics` (latency, tokens, USD cost, answer outcomes), `query_log` table with user feedback. |
| Cost | Answer cache (invalidated automatically when the index changes) and per-query token cost. |
| Quality gate | `python -m ragservice.cli eval --min-hit-rate 0.8` fails CI if retrieval gets worse. |
| Deploy | Dockerfile (non-root, healthcheck), docker-compose, GitHub Actions CI. |

## ABLENET setup (Japanese support assistant)

The service is configured for ABLENET's website and support team:

| File | What it controls |
|---|---|
| `config/crawl.json` | Which site to crawl (start URLs, allowed prefixes, skipped URLs, max pages, delay). |
| `config/services.json` | URL path → service tag (`vps`, `rental-server`, `storage`, `gpu`, `security`, `general`, `internal`) and the labels shown in the UI's service filter. |
| `config/access.json` | Who can read what. Website pages are `public`; files in `data/internal/` are `support` only. |
| `config/assistant.json` | Persona, answer language (`ja`), escalation text (ABLEパネル「お問い合わせ」) and the "not found" message. |

**Content pipeline**

```bash
python -m ragservice.cli crawl --sync      # ablenet.jp -> data/web/**/*.md -> index (only changed pages are re-embedded)
```

- Each page becomes Markdown with front matter (`url`, `title`, `updated`). Price tables are kept as Markdown tables.
- Navigation, headers, footers, breadcrumbs, icons and HTML comments are removed.
- Pages that disappear (404, or no longer linked after a complete crawl) are deleted from `data/web/` and then from the index.
- robots.txt is respected; one request per second by default.
- Schedule it daily (cron, Kubernetes CronJob, or n8n calling `POST /v1/admin/ingest` with `{"crawl": true}`), or use the **Crawl website & update** button in the Admin page.
- Put internal documents (reply templates, incident runbooks, internal price notes) in `data/internal/`; only `support` users can retrieve them.

**Japanese search**

- Keyword search uses `KEYWORD_SEARCH=ngram`: terms are taken from the question (katakana words, kanji runs and their 2-character parts, plan names like `Win4`, `L2-AI`), weighted by rarity, and matched as substrings. Particles such as の/は/を are ignored.
- The `db` image in docker-compose adds **pg_bigm**, which indexes those substring searches. Without pg_bigm the search still works, only slower on large indexes.
- Text is NFKC-normalized (full-width `Ｗｉｎ４` = `Win4`). Chunks split at `。`, `！`, `？` and headings, 600 characters by default.
- Use a multilingual embedding model (OpenAI `text-embedding-3-small`/`-large`, `embeddinggemma`, `bge-m3`) and an LLM that writes good Japanese (Claude; locally at least `gemma3:12b`).

**Keys**

```bash
python -m ragservice.cli create-key support-taro --groups public,support         # support staff
python -m ragservice.cli create-key website-bot  --groups public                 # public chatbot
python -m ragservice.cli create-key admin        --groups public,support --admin # admin page
```

**Privacy:** email addresses, IP addresses, card-like numbers, phone numbers and `パスワード: …` are masked before a
question is logged or sent to the LLM.

**API additions:** `services` in `/v1/ask`, `/v1/ask/stream`, `/v1/search` (e.g. `{"services": ["vps"]}`),
`GET /v1/services`, `url` / `updated` / `service` in every source, `crawl` in `POST /v1/admin/ingest`.

## Web UI

Open **http://localhost:8000/** and sign in with an API key (from `create-key`).

- **Chat** (everyone): answers stream in, `[n]` citations open the matching source, 👍/👎 feedback with a comment,
  follow-up questions keep context, "New chat" resets it. Works on mobile (sources open as a bottom sheet).
- **Admin** (role `admin` only): 7-day stats (questions, not found, feedback, latency, LLM cost), documents with
  their access groups, upload by button or drag-and-drop, "Re-index all" with live job status, delete, and the
  recent questions log with feedback.

It is plain HTML/CSS/JS in `src/ragservice/static/`, served by the same FastAPI app, so there's no separate frontend
to build or deploy. All server text is inserted as text (never HTML), and the page is sent with a strict
Content-Security-Policy. The key is kept in `sessionStorage` (cleared when the tab closes). For company-wide use,
replace the key sign-in with SSO (see below).

## Run locally (Docker)

```bash
cp .env.example .env            # set ANTHROPIC_API_KEY, OPENAI_API_KEY (embeddings), POSTGRES_PASSWORD
docker compose up -d db
docker compose run --rm api python -m ragservice.cli create-key admin --groups employees,hr --admin
docker compose run --rm api python -m ragservice.cli create-key alice --groups employees
docker compose run --rm api python -m ragservice.cli sync
docker compose up -d api        # UI: http://localhost:8000/   API docs: /docs
```

`create-key` prints the key **once**. Only its hash is saved in `config/api_keys.json`.

## Run without Docker

```bash
pip install -r requirements.txt && pip install -e .
export DATABASE_URL=postgresql://rag:rag@localhost:5432/rag
python -m ragservice.cli migrate
python -m ragservice.cli create-key admin --groups employees,hr --admin
python -m ragservice.cli sync
uvicorn ragservice.api:app --port 8000
```

## API

```bash
KEY=rag_xxx
curl -s localhost:8000/v1/ask -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"question":"How many days of annual leave do I get?"}'
# → {"answer":"... [1]","sources":[...],"usage":{"input_tokens":..,"cost_usd":..},"cached":false,"query_id":42}

curl -N localhost:8000/v1/ask/stream -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"question":"Can I work from abroad?"}'                      # Server-Sent Events
curl -s localhost:8000/v1/feedback -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"query_id":42,"rating":1,"comment":"good"}'
curl -s localhost:8000/v1/admin/documents -H "Authorization: Bearer $ADMIN" -F file=@policy.pdf
curl -s -X POST localhost:8000/v1/admin/ingest -H "Authorization: Bearer $ADMIN"   # → job id
```

Follow-up questions: send `"history": [{"role":"user","content":"..."},{"role":"assistant","content":"..."}]`.

## Operations

- **Keep the index fresh**: run `python -m ragservice.cli sync` on a schedule (cron / Kubernetes CronJob), or call `POST /v1/admin/ingest`. It is idempotent.
- **Access rules**: edit `config/access.json` (first matching pattern wins), then `sync`. Changed ACLs re-index only the affected files.
- **Change embedding model**: set `EMBEDDING_MODEL` + `EMBEDDING_DIM`, use a new database (or drop the tables), then `sync`. The service refuses a mismatched dimension.
- **Tune `MIN_VECTOR_SCORE`** for each embedding model: ask 10–20 questions the documents *cannot* answer, look at the top scores in `/v1/search`, and set the threshold just above them. Start around 0.2–0.3 for `text-embedding-3-small`.
- **Watch**: `rag_answers_total{outcome="no_evidence"}` rising means missing documents; thumbs-down in `/v1/admin/queries` are the next eval questions; `rag_llm_cost_usd_total` is spend.
- **Evaluate before release**: add real questions to `eval/test_questions.json`; CI runs the gate. For answer quality use RAGAS (`python -m rag.cli evaluate --ragas`).

## Scaling and what's next

- **Several replicas**: the rate limiter and answer cache are in-process. Move them to Redis.
- **Company login**: replace API keys with OIDC/SSO (Entra ID, Okta, Google) and map IdP groups to `allowed_groups`.
- **Big ingest volumes**: move ingestion to a queue worker (Celery/RQ/Cloud Tasks) instead of FastAPI background tasks.
- **Source connectors**: SharePoint / Google Drive / Confluence sync into the same `IngestionService`, with ACLs taken from the source system.
- **Secrets**: keep API keys in a secret manager (AWS Secrets Manager, GCP Secret Manager), not `.env`.
