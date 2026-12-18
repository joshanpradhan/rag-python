"""End-to-end tests that run offline (fake LLM + hashing embeddings, no API keys)."""
import pytest

from rag.chunking import compare_splitters, split_documents
from rag.config import Settings
from rag.evaluate import evaluate_answers, evaluate_retrieval, load_questions
from rag.loaders import load_path
from rag.patterns import reciprocal_rank_fusion
from rag.pipeline import MODES, RagApp
from rag.retrievers import RETRIEVERS
from rag.vectorstore import all_chunks, delete_by_source


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    s = Settings(llm_provider="fake", embedding_provider="hashing", chroma_dir=str(tmp_path_factory.mktemp("chroma")),
                 collection="test", data_dir="samples/company-docs", chunk_size=400, chunk_overlap=60, top_k=4,
                 score_threshold=0.1)  # hashing embeddings give low scores
    rag = RagApp(s)
    rag.ingest()
    return rag


def test_loaders_read_every_file_type():
    docs = load_path("samples/company-docs")
    types = {d.metadata["doc_type"] for d in docs}
    assert {"md", "txt", "csv", "json"} <= types
    assert all("version" in d.metadata for d in docs)


def test_splitters_give_stable_ids():
    docs = load_path("samples/company-docs/leave-policy.md")
    a = split_documents(docs, "recursive", 200, 40)
    b = split_documents(docs, "recursive", 200, 40)
    assert len(a) > 1
    assert [c.metadata["chunk_id"] for c in a] == [c.metadata["chunk_id"] for c in b]
    ok = {r["splitter"] for r in compare_splitters(docs, 200, 40) if isinstance(r["chunks"], int)}
    assert {"recursive", "character", "markdown"} <= ok  # "token" needs to download its tokenizer once


def test_reingest_does_not_duplicate(app):
    before = len(all_chunks(app.vs))
    app.ingest()
    assert len(all_chunks(app.vs)) == before


@pytest.mark.parametrize("kind", RETRIEVERS)
def test_every_retriever_returns_documents(app, kind):
    docs = app.search("How long must a password be?", kind)
    assert docs, kind


def test_hybrid_finds_right_file(app):
    docs = app.search("How long must a password be?", "hybrid")
    assert docs[0].metadata["file_name"] == "it-security.txt"


@pytest.mark.parametrize("mode", [m for m in MODES if m != "agent"])  # agent needs a real tool-calling model
def test_every_mode_answers_with_sources(app, mode):
    result = app.ask("How many sick days do employees get?", "hybrid", mode)
    assert result["answer"]
    assert result["sources"]


def test_follow_up_question_uses_history(app):
    history = [{"role": "user", "content": "Tell me about leave"}, {"role": "assistant", "content": "..."}]
    assert app.ask("What about sick leave?", "hybrid", history=history)["answer"]


def test_rrf_prefers_documents_ranked_in_many_lists():
    from langchain_core.documents import Document

    a, b, c = (Document(page_content=x, metadata={"chunk_id": x}) for x in "abc")
    assert reciprocal_rank_fusion([[a, b], [b, c], [b, a]])[0].page_content == "b"


def test_evaluation_runs(app):
    questions = load_questions()[:4]
    row = evaluate_retrieval(app, "hybrid", questions)
    assert 0 <= row["hit_rate"] <= 1
    assert "answer_accuracy" in evaluate_answers(app, "hybrid", "simple", questions[:2])


def test_delete_by_source(app):
    source = next(c.metadata["source"] for c in all_chunks(app.vs) if c.metadata["file_name"] == "products.csv")
    delete_by_source(app.vs, source)
    assert all(c.metadata["file_name"] != "products.csv" for c in all_chunks(app.vs))
    app.ingest()
