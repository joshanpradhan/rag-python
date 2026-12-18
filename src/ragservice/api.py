"""FastAPI service.   uvicorn ragservice.api:app --host 0.0.0.0 --port 8000"""
from __future__ import annotations

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from rag.loaders import SUPPORTED
from ragservice import observability as obs
from ragservice.auth import Principal
from ragservice.container import Container
from ragservice.guardrails import InvalidQuestion
from ragservice.settings import ServiceSettings, get_settings

log = logging.getLogger("ragservice.api")
STATIC_DIR = Path(__file__).parent / "static"
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


# ---------------------------------------------------------------- request models
class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=8000)


ServiceList = list[str] | None


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    history: list[Turn] = Field(default_factory=list, max_length=20)
    services: ServiceList = Field(default=None, max_length=10, description="Only search these services, e.g. ['vps']")


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=8000)
    services: ServiceList = Field(default=None, max_length=10)


class FeedbackRequest(BaseModel):
    query_id: uuid.UUID
    rating: int = Field(ge=-1, le=1)
    comment: str | None = Field(default=None, max_length=2000)


class IngestRequest(BaseModel):
    prune: bool = True
    crawl: bool = False  # crawl the website (config/crawl.json) before indexing


# ---------------------------------------------------------------- app factory
def create_app(settings: ServiceSettings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        obs.setup_logging(settings.log_level)
        app.state.c = container or Container.build(settings)
        yield
        if container is None:
            app.state.c.close()

    app = FastAPI(title="Company Knowledge Assistant (RAG)", version="1.0.0", lifespan=lifespan)
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","),
                           allow_methods=["GET", "POST", "DELETE"], allow_headers=["*"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        obs.request_id_var.set(rid)
        started = time.perf_counter()
        route = request.url.path
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error")
            response = JSONResponse({"detail": "Internal server error", "request_id": rid}, status_code=500)
        route_obj = request.scope.get("route")
        route = getattr(route_obj, "path", route)
        obs.REQUESTS.labels(route, str(response.status_code)).inc()
        obs.LATENCY.labels(route).observe(time.perf_counter() - started)
        response.headers["x-request-id"] = rid
        if not route.startswith(("/docs", "/redoc")):  # Swagger UI loads its assets from a CDN
            for k, v in SECURITY_HEADERS.items():
                response.headers.setdefault(k, v)
        return response

    # ------------------------------------------------------------ dependencies
    def c(request: Request) -> Container:
        return request.app.state.c

    def current_user(request: Request) -> Principal:
        header = request.headers.get("authorization", "")
        key = header[7:] if header.lower().startswith("bearer ") else request.headers.get("x-api-key")
        user = c(request).auth.authenticate(key)
        if user is None:
            raise HTTPException(401, "Invalid or missing API key", headers={"WWW-Authenticate": "Bearer"})
        if not c(request).limiter.allow(user.name):
            raise HTTPException(429, "Rate limit exceeded. Try again in a minute.")
        return user

    def admin_user(user: Principal = Depends(current_user)) -> Principal:
        if not user.is_admin:
            raise HTTPException(403, "Admin role required")
        return user

    # ------------------------------------------------------------ web UI
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def ui():
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------ ops
    @app.get("/healthz", tags=["ops"])
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz", tags=["ops"])
    def readyz(request: Request):
        try:
            c(request).store.ping()
        except Exception:
            raise HTTPException(503, "database unavailable")
        return {"status": "ready"}

    @app.get("/metrics", tags=["ops"])
    def metrics():
        return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # ------------------------------------------------------------ users
    @app.post("/v1/ask", tags=["assistant"])
    def ask(req: AskRequest, request: Request, user: Principal = Depends(current_user)):
        try:
            return c(request).qa.ask(user, req.question, [t.model_dump() for t in req.history], req.services)
        except InvalidQuestion as e:
            raise HTTPException(422, str(e))
        except Exception:
            log.exception("ask failed")
            raise HTTPException(503, "The language model is unavailable. Please try again.")

    @app.post("/v1/ask/stream", tags=["assistant"])
    def ask_stream(req: AskRequest, request: Request, user: Principal = Depends(current_user)):
        try:
            events = c(request).qa.stream(user, req.question, [t.model_dump() for t in req.history], req.services)
            first = next(events)  # validates input before the 200 header is sent
        except InvalidQuestion as e:
            raise HTTPException(422, str(e))

        def body():
            yield first
            yield from events

        return StreamingResponse(body(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/v1/search", tags=["assistant"])
    def search(req: SearchRequest, request: Request, user: Principal = Depends(current_user)):
        try:
            return c(request).qa.search(user, req.query, req.services)
        except InvalidQuestion as e:
            raise HTTPException(422, str(e))

    @app.post("/v1/feedback", tags=["assistant"])
    def feedback(req: FeedbackRequest, request: Request, user: Principal = Depends(current_user)):
        if not c(request).qa.feedback(user, str(req.query_id), req.rating, req.comment):
            raise HTTPException(404, "Query not found")
        return {"status": "saved"}

    @app.get("/v1/services", tags=["assistant"])
    def services(request: Request, user: Principal = Depends(current_user)):
        """Services that have indexed documents, with display labels, for the service filter."""
        cont = c(request)
        counts = cont.store.services()
        labels = cont.services.labels
        order = list(labels) + sorted(k for k in counts if k not in labels)
        return [{"id": k, "label": labels.get(k, k), "documents": counts[k]} for k in order if k in counts]

    @app.get("/v1/me", tags=["assistant"])
    def me(user: Principal = Depends(current_user)):
        return {"name": user.name, "groups": list(user.groups), "role": user.role}

    # ------------------------------------------------------------ admin
    @app.post("/v1/admin/ingest", tags=["admin"], status_code=202)
    def start_ingest(req: IngestRequest, background: BackgroundTasks, request: Request,
                     user: Principal = Depends(admin_user)):
        job_id = str(uuid.uuid4())
        with c(request).store.pool.connection() as conn:
            conn.execute("INSERT INTO ingest_jobs (id, status, requested_by) VALUES (%s, 'running', %s)",
                         (job_id, user.name))
        background.add_task(_run_ingest, c(request), job_id, req.prune, req.crawl)
        return {"job_id": job_id, "status": "running"}

    @app.get("/v1/admin/jobs/{job_id}", tags=["admin"])
    def job_status(job_id: uuid.UUID, request: Request, user: Principal = Depends(admin_user)):
        with c(request).store.pool.connection() as conn:
            row = conn.execute("SELECT status, stats, error, created_at, finished_at FROM ingest_jobs WHERE id = %s",
                               (str(job_id),)).fetchone()
        if not row:
            raise HTTPException(404, "Job not found")
        return dict(zip(("status", "stats", "error", "created_at", "finished_at"), row))

    @app.get("/v1/admin/documents", tags=["admin"])
    def documents(request: Request, user: Principal = Depends(admin_user)):
        return c(request).store.list_documents()

    @app.post("/v1/admin/documents", tags=["admin"], status_code=201)
    async def upload(request: Request, file: UploadFile = File(...), user: Principal = Depends(admin_user)):
        cont = c(request)
        name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename or "upload").name)
        if Path(name).suffix.lower() not in SUPPORTED:
            raise HTTPException(415, f"Unsupported file type. Allowed: {sorted(SUPPORTED)}")
        data = await file.read(cont.settings.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > cont.settings.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"File is larger than {cont.settings.max_upload_mb} MB")
        root = Path(cont.settings.data_dir).resolve()
        target = root / "uploads" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        status = cont.ingestion.ingest_file(target, root)
        if status == "failed":
            raise HTTPException(422, "The file could not be processed")
        return {"file": f"uploads/{name}", "status": status}

    @app.delete("/v1/admin/documents/{document_id}", tags=["admin"])
    def delete_document(document_id: str, request: Request, user: Principal = Depends(admin_user)):
        if not c(request).store.delete_document(document_id):
            raise HTTPException(404, "Document not found")
        return {"status": "deleted"}

    @app.get("/v1/admin/queries", tags=["admin"])
    def recent_queries(request: Request, limit: int = 50, user: Principal = Depends(admin_user)):
        cols = ("id", "created_at", "user_name", "question", "answer", "latency_ms", "cost_usd", "status",
                "cached", "feedback", "feedback_comment")
        with c(request).store.pool.connection() as conn:
            rows = conn.execute(f"SELECT {', '.join(cols)} FROM query_log ORDER BY created_at DESC LIMIT %s",
                                (min(limit, 500),)).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    @app.get("/v1/admin/stats", tags=["admin"])
    def stats(request: Request, user: Principal = Depends(admin_user)):
        with c(request).store.pool.connection() as conn:
            row = conn.execute("""
                SELECT count(*), coalesce(avg(latency_ms), 0)::int, coalesce(sum(cost_usd), 0),
                       count(*) FILTER (WHERE feedback = 1), count(*) FILTER (WHERE feedback = -1),
                       count(*) FILTER (WHERE status = 'no_evidence')
                FROM query_log WHERE created_at > now() - interval '7 days'""").fetchone()
        return {**c(request).store.stats(),
                "last_7_days": dict(zip(("questions", "avg_latency_ms", "cost_usd", "thumbs_up", "thumbs_down",
                                         "not_found"), row))}

    return app


def _run_ingest(c: Container, job_id: str, prune: bool, crawl: bool = False) -> None:
    try:
        stats = {}
        if crawl:
            from ragservice.crawler import CrawlConfig, Crawler

            stats["crawl"] = Crawler(CrawlConfig.load(c.settings.crawl_config)).run()
        stats.update(c.ingestion.sync(c.settings.data_dir, prune=prune))
        status, error = "succeeded", None
    except Exception as e:
        log.exception("ingest job failed")
        stats, status, error = None, "failed", f"{type(e).__name__}: {e}"
    with c.store.pool.connection() as conn:
        conn.execute("UPDATE ingest_jobs SET status = %s, stats = %s, error = %s, finished_at = now() WHERE id = %s",
                     (status, Jsonb(stats) if stats else None, error, job_id))


app = create_app()
