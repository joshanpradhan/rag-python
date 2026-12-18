"""Module 10: REST API.   uvicorn rag.api:app --reload   then open http://localhost:8000/docs"""
from __future__ import annotations

from functools import lru_cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from rag.pipeline import RagApp

app = FastAPI(title="RAG course API")


@lru_cache
def rag() -> RagApp:
    return RagApp()


class AskRequest(BaseModel):
    question: str
    retriever: str | None = None
    mode: str = "simple"
    history: list[dict] = []


class IngestRequest(BaseModel):
    path: str | None = None
    url: str | None = None
    splitter: str | None = None


@app.post("/ingest")
def ingest(req: IngestRequest) -> dict:
    return rag().ingest(req.path, req.url, req.splitter)


@app.get("/search")
def search(q: str, retriever: str | None = None) -> list[dict]:
    try:
        return rag().sources(rag().search(q, retriever))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@app.post("/ask")
def ask(req: AskRequest) -> dict:
    try:
        return rag().ask(req.question, req.retriever, req.mode, req.history)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
