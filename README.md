# RAG Course App

A working Retrieval-Augmented Generation app that follows the course curriculum,
from basic retrieval to agentic RAG with LangGraph. Python + LangChain + LangGraph + Chroma.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e .
cp .env.example .env        # then add your API keys
```

In `.env` choose:
- **LLM**: `LLM_PROVIDER=anthropic` (default model `claude-opus-5-5`), `openai` or `ollama` (set `LLM_MODEL`).
- **Embeddings**: `EMBEDDING_PROVIDER=openai` (`text-embedding-3-small`) or `ollama` (`embeddinggemma`, free and local: `ollama pull embeddinggemma`).
- **No API key yet?** `LLM_PROVIDER=fake`, `EMBEDDING_PROVIDER=hashing`, `SCORE_THRESHOLD=0.1` runs everything offline (answers are placeholders).

## Quick start

```bash
python -m rag.cli ingest                                   # load data/, chunk, embed, store in Chroma
python -m rag.cli search "When is salary paid?"            # retrieval only
python -m rag.cli ask "How many sick days do I get?"       # retrieval + answer with sources
python -m rag.cli chat                                     # follow-up questions work
uvicorn rag.api:app --reload                               # REST API, docs at http://localhost:8000/docs
python -m pytest -q                                        # offline tests
```

The course app reads the sample documents in `samples/company-docs/` (set `COURSE_DATA_DIR` to use your own). `data/` is for the production service (ABLENET website + internal docs).

Put your own documents (PDF, TXT, MD, CSV, JSON) in `COURSE_DATA_DIR`, or `ingest --url https://...`.

## Where each module lives

| Module | Topic | Code | Try it |
|---|---|---|---|
| 1 | Fundamentals | `pipeline.py` (whole flow), `providers.py` | `ask "..."` |
| 2.1 | Document loaders | `loaders.py` | `ingest --path file.pdf`, `ingest --url ...` |
| 2.2–2.3 | Splitters, chunk size | `chunking.py` | `compare-chunking`, `ingest --splitter semantic` |
| 2.4 | Metadata, versioning | `loaders.py` (`version`, `loaded_at`), `chunking.py` (`chunk_id`) | re-run `ingest`: no duplicates |
| 3 | Embeddings | `providers.py` | change `EMBEDDING_PROVIDER`, re-ingest, `compare-retrievers` |
| 4 | Vector store CRUD | `vectorstore.py` | `index_chunks`, `update_chunk`, `delete_by_source`, `search_with_scores` |
| 5 | Similarity, threshold, MMR, hybrid | `retrievers.py` | `search "..." --retriever mmr` |
| 6 | Compression, parent doc, multi-query, re-rank | `retrievers.py` | `--retriever compression / parent / multi_query / rerank` |
| (added) | Prompt, citations, follow-ups | `generation.py` | `chat` |
| 7.1–7.2 | RAG Fusion, HyDE | `patterns.py` | `ask "..." --mode fusion` / `--mode hyde` |
| 7.3 | Corrective RAG (LangGraph) | `agent.py` → `build_crag_graph` | `ask "..." --mode crag` |
| 8 | Agentic RAG (retriever as a tool) | `agent.py` → `build_tool_agent` | `ask "..." --mode agent` (needs a real LLM) |
| 9 | Evaluation, RAGAS | `evaluate.py`, `eval/test_questions.json` | `compare-retrievers`, `eval --answers`, `eval --ragas` |
| 10 | API | `api.py` | `uvicorn rag.api:app` |

Retrievers: `similarity threshold mmr bm25 hybrid multi_query compression rerank parent`
Modes: `simple fusion hyde crag agent`

## Evaluation and the scorecard

`eval/test_questions.json` holds questions, expected answers and the file that should be found.
**Replace them with questions about your own documents.**

```bash
python -m rag.cli compare-retrievers --retrievers similarity mmr bm25 hybrid rerank
python -m rag.cli eval --retriever rerank --mode crag --answers
pip install ragas && python -m rag.cli eval --retriever hybrid --ragas
```

Every run appends to `eval/scorecard.csv` (hit rate, MRR, answer accuracy, RAGAS scores, latency),
so you can see which technique actually helps on your data.

## Not built yet (your exercises)

| Module | Exercise |
|---|---|
| 6.3 | Self-Query retriever: add `SelfQueryRetriever` with an `AttributeInfo` schema over `products.csv` |
| 7.3 | Web-search fallback in CRAG: add a node where `route_after_grade` has the comment |
| 7.4 | Self-RAG: after `generate`, grade the answer for faithfulness and loop back if it fails |
| 7.5 | Graph RAG with Neo4j |
| 7.6 | Multi-modal RAG (images, tables) |
| 10 | LangSmith tracing (set `LANGSMITH_TRACING=true` + key), Dockerfile and deployment |

## Weekly plan

| Week | Do this |
|---|---|
| 1 | Read `pipeline.py`. Run `ingest`, `ask`. Write your own 30+ test questions. |
| 2–3 | `compare-chunking`; try chunk sizes 300 / 800 / 1500 and record `compare-retrievers` each time |
| 4 | Switch embeddings (OpenAI vs EmbeddingGemma), re-ingest, compare |
| 5 | Use the CRUD functions in `vectorstore.py` from a notebook |
| 6 | Compare `similarity mmr bm25 hybrid` |
| 7 | Edit `SYSTEM_PROMPT` in `generation.py`; test follow-ups with `chat` |
| 8 | Compare `multi_query compression rerank parent` |
| 9–10 | `--mode fusion / hyde / crag`; build the Self-RAG and web-fallback exercises |
| 11 | `--mode agent`; add a second tool (e.g. a product lookup) |
| 12 | RAGAS on your best configuration |
| 13–14 | Capstone: your documents, best pipeline, LangSmith, Docker, deploy |

## Production service

See **[PRODUCTION.md](PRODUCTION.md)**: Postgres + pgvector, access control, incremental ingestion,
API keys, rate limits, streaming, metrics, cost tracking, Docker and CI.
