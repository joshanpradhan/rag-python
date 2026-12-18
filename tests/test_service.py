"""Production service tests against a real PostgreSQL + pgvector database.

Needs TEST_DATABASE_URL (default: postgresql://rag:rag@localhost:5432/rag_test).
Uses the fake LLM + hashing embeddings, so no API keys are needed.
"""
import json
import os
import shutil

import psycopg
import pytest
from fastapi.testclient import TestClient

from ragservice.api import create_app
from ragservice.auth import Principal
from ragservice.cli import run_eval
from ragservice.container import Container
from ragservice.guardrails import fix_citations
from ragservice.limits import RateLimiter
from ragservice.qa import NO_EVIDENCE
from ragservice.settings import ServiceSettings

DB_URL = os.getenv("TEST_DATABASE_URL", "postgresql://rag:rag@localhost:5432/rag_test")


def _db_available() -> bool:
    try:
        psycopg.connect(DB_URL, connect_timeout=3).close()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _db_available(), reason="PostgreSQL test database not available")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, documents, query_log, ingest_jobs, schema_meta CASCADE")
    tmp = tmp_path_factory.mktemp("svc")
    data = tmp / "data"
    shutil.copytree("samples/company-docs", data)
    settings = ServiceSettings(
        _env_file=None, llm_provider="fake", embedding_provider="hashing", embedding_dim=768,
        database_url=DB_URL, data_dir=str(data), access_file="samples/company-docs-access.json",
        services_file="none.json", assistant_file="none.json",
        api_keys_file=str(tmp / "keys.json"), min_vector_score=0.3, rate_limit_per_minute=1000,
        chunk_size=500, chunk_overlap=80, log_level="WARNING")
    container = Container.build(settings)
    keys = {
        "alice": container.auth.create_key("alice", ["employees"]),
        "hana": container.auth.create_key("hana", ["employees", "hr"]),
        "admin": container.auth.create_key("admin", ["employees"], "admin"),
    }
    first_sync = container.ingestion.sync(str(data))
    client = TestClient(create_app(settings, container))
    client.__enter__()
    yield {"c": container, "client": client, "keys": keys, "data": data, "first_sync": first_sync}
    client.__exit__(None, None, None)
    container.close()


def h(env, user):
    return {"Authorization": f"Bearer {env['keys'][user]}"}


# ------------------------------------------------------------------ ingestion
def test_first_sync_indexes_everything(env):
    assert env["first_sync"]["added"] == 7 and env["first_sync"]["failed"] == 0


def test_second_sync_skips_unchanged_files(env):
    stats = env["c"].ingestion.sync(str(env["data"]))
    assert stats["unchanged"] == 7 and stats["added"] == stats["updated"] == 0


def test_changed_and_deleted_files_are_detected(env):
    c, data = env["c"], env["data"]
    (data / "remote-work.md").write_text((data / "remote-work.md").read_text().replace("3 days", "2 days"))
    extra = data / "temp-note.txt"
    extra.write_text("Temporary note about the parking garage on level B2.")
    stats = c.ingestion.sync(str(data))
    assert stats["updated"] == 1 and stats["added"] == 1
    extra.unlink()
    assert c.ingestion.sync(str(data))["deleted"] == 1
    docs = {d["source"].rsplit("/", 1)[-1] for d in c.store.list_documents()}
    assert "temp-note.txt" not in docs


def test_chunks_are_replaced_not_duplicated(env):
    c = env["c"]
    before = c.store.stats()["chunks"]
    (env["data"] / "faq.json").touch()  # same content -> unchanged
    c.ingestion.sync(str(env["data"]))
    assert c.store.stats()["chunks"] == before


# ------------------------------------------------------------------ access control
def test_employee_cannot_see_hr_documents(env):
    r = env["client"].post("/v1/search", json={"query": "salary bands senior engineer"}, headers=h(env, "alice"))
    assert r.status_code == 200
    assert all(not (s["file"] or "").startswith("hr/") for s in r.json())


def test_hr_user_can_see_hr_documents(env):
    r = env["client"].post("/v1/search", json={"query": "salary bands senior engineer"}, headers=h(env, "hana"))
    assert r.json()[0]["file"] == "hr/salary-bands.md"


def test_employee_gets_no_answer_from_restricted_document(env):
    r = env["client"].post("/v1/ask", json={"question": "What is the senior engineer salary band?"},
                           headers=h(env, "alice"))
    body = r.json()
    assert all(not (s["file"] or "").startswith("hr/") for s in body["sources"])
    assert "12,000,000" not in body["answer"]


# ------------------------------------------------------------------ auth + limits
def test_missing_or_wrong_key_is_rejected(env):
    assert env["client"].post("/v1/ask", json={"question": "hi"}).status_code == 401
    assert env["client"].post("/v1/ask", json={"question": "hi"},
                              headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_admin_routes_need_admin_role(env):
    assert env["client"].get("/v1/admin/documents", headers=h(env, "alice")).status_code == 403
    assert env["client"].get("/v1/admin/documents", headers=h(env, "admin")).status_code == 200


def test_rate_limit_returns_429(env):
    c = env["c"]
    original = c.limiter
    c.limiter = RateLimiter(per_minute=2)
    try:
        codes = [env["client"].get("/v1/me", headers=h(env, "alice")).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        c.limiter = original


# ------------------------------------------------------------------ answering
def test_ask_returns_answer_sources_and_is_cached(env):
    q = {"question": "How many paid sick days do employees get?"}
    first = env["client"].post("/v1/ask", json=q, headers=h(env, "alice")).json()
    assert first["sources"] and first["answer"] and first["query_id"] and not first["cached"]
    assert first["sources"][0]["file"] == "leave-policy.md"
    second = env["client"].post("/v1/ask", json=q, headers=h(env, "alice")).json()
    assert second["cached"] is True


def test_no_evidence_answers_without_calling_llm(env):
    r = env["client"].post("/v1/ask", json={"question": "zzqx vbnm plokij"}, headers=h(env, "alice")).json()
    assert r["answer"] == NO_EVIDENCE and r["sources"] == []


def test_follow_up_question_with_history(env):
    r = env["client"].post("/v1/ask", headers=h(env, "alice"), json={
        "question": "And how long is it for non-birth parents?",
        "history": [{"role": "user", "content": "parental leave"}, {"role": "assistant", "content": "16 weeks"}]})
    assert r.status_code == 200 and r.json()["answer"]


def test_streaming_sends_sources_tokens_and_done(env):
    with env["client"].stream("POST", "/v1/ask/stream", json={"question": "What is the hotel limit in Tokyo?"},
                              headers=h(env, "alice")) as r:
        assert r.status_code == 200
        text = "".join(r.iter_text())
    events = [line[7:] for line in text.splitlines() if line.startswith("event: ")]
    assert events[0] == "sources" and "token" in events and events[-1] == "done"


def test_invalid_question_is_rejected(env):
    r = env["client"].post("/v1/ask", json={"question": "x" * 3000}, headers=h(env, "alice"))
    assert r.status_code == 422


def test_feedback_only_on_own_queries(env):
    qid = env["client"].post("/v1/ask", json={"question": "When is salary paid?"}, headers=h(env, "alice")).json()["query_id"]
    ok = env["client"].post("/v1/feedback", json={"query_id": qid, "rating": 1}, headers=h(env, "alice"))
    other = env["client"].post("/v1/feedback", json={"query_id": qid, "rating": -1}, headers=h(env, "hana"))
    assert ok.status_code == 200 and other.status_code == 404


# ------------------------------------------------------------------ admin
def test_upload_and_delete_document(env):
    client, admin = env["client"], h(env, "admin")
    r = client.post("/v1/admin/documents", headers=admin,
                    files={"file": ("cafeteria.txt", b"The cafeteria serves lunch from 11:30 to 14:00.", "text/plain")})
    assert r.status_code == 201 and r.json()["status"] == "added"
    hits = client.post("/v1/search", json={"query": "cafeteria lunch"}, headers=h(env, "alice")).json()
    assert hits[0]["file"] == "uploads/cafeteria.txt"
    doc_id = hits[0]["document_id"]
    assert client.delete(f"/v1/admin/documents/{doc_id}", headers=admin).status_code == 200
    bad = client.post("/v1/admin/documents", headers=admin, files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 415


def test_ingest_job_runs_in_background(env):
    r = env["client"].post("/v1/admin/ingest", json={"prune": True}, headers=h(env, "admin"))
    assert r.status_code == 202
    job = env["client"].get(f"/v1/admin/jobs/{r.json()['job_id']}", headers=h(env, "admin")).json()
    assert job["status"] == "succeeded"


def test_admin_stats_and_query_log(env):
    stats = env["client"].get("/v1/admin/stats", headers=h(env, "admin")).json()
    assert stats["documents"] >= 7 and stats["last_7_days"]["questions"] >= 1
    assert env["client"].get("/v1/admin/queries", headers=h(env, "admin")).json()


# ------------------------------------------------------------------ ops + quality
def test_health_ready_metrics(env):
    client = env["client"]
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}
    metrics = client.get("/metrics").text
    assert "rag_answers_total" in metrics and "rag_http_requests_total" in metrics


def test_citation_check_removes_invalid_numbers():
    text, used = fix_citations("Twenty days [1]. Also [7].", n_sources=3)
    assert "[7]" not in text and used == [1]


def test_retrieval_quality_gate(env):
    assert run_eval(env["c"], "samples/company-docs-eval.json", min_hit_rate=0.8) == 0


def test_web_ui_is_served_with_security_headers(env):
    client = env["client"]
    page = client.get("/")
    assert page.status_code == 200 and "Knowledge Assistant" in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    for asset in ("/static/app.js", "/static/app.css"):
        assert client.get(asset).status_code == 200
