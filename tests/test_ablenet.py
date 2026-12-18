"""Japanese support, crawler, service filter and PII masking.
The website is a small fake site served by httpx.MockTransport (no network); its text is test data only."""
import json
import os

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from ragservice.api import create_app
from ragservice.container import Container
from ragservice.crawler import CrawlConfig, Crawler, html_to_page, url_to_relpath
from ragservice.guardrails import mask_pii
from ragservice.settings import ServiceSettings
from ragservice.textproc import keyword_terms, split_front_matter, splitter

DB_URL = os.getenv("TEST_DATABASE_URL", "postgresql://rag:rag@localhost:5432/rag_test")
BASE = "https://www.example.jp"


# ------------------------------------------------------------------ text helpers
def test_keyword_terms_handle_japanese_and_plan_names():
    terms = keyword_terms("Win4プランのメモリは何GBですか？")
    assert {"win4", "プラン", "メモリ", "gb"} <= set(terms)
    assert not any(t in terms for t in ("の", "は", "ですか", "何"))
    assert {"解約", "手続"} <= set(keyword_terms("VPSの解約手続きを教えて"))  # long kanji run -> 2-char parts
    assert keyword_terms("ｗｉｎ４") == ["win4"]  # full-width -> half-width (NFKC)
    assert keyword_terms("How do I cancel my VPS?") == ["cancel", "vps"]


def test_splitter_breaks_japanese_at_sentence_ends():
    text = "これは一つ目の文です。" * 30
    chunks = splitter(100, 0).split_text(text)
    assert len(chunks) > 1 and all(c.endswith("。") for c in chunks)


def test_front_matter():
    meta, body = split_front_matter("---\nurl: https://x.jp/a.html\ntitle: A\n---\n# A\n\ntext")
    assert meta == {"url": "https://x.jp/a.html", "title": "A"} and body.startswith("# A")


def test_mask_pii():
    masked = mask_pii("サーバー 203.0.113.5 に root パスワード：Secr3t! でログインできません。連絡先 taro@example.com 090-1234-5678")
    assert "203.0.113.5" not in masked and "Secr3t" not in masked and "taro@example.com" not in masked
    assert "090-1234-5678" not in masked and "[IP]" in masked and "[MASKED]" in masked


# ------------------------------------------------------------------ fake website
PAGES = {
    "/robots.txt": ("text/plain", "User-agent: *\nDisallow: /secret/\n"),
    "/": ("text/html", """<html><head><title>トップ｜サンプルVPS</title></head><body>
        <header id="header"><a href="/vps/">VPS</a> メニュー</header>
        <main><h1>サンプル ホスティング</h1><p>個人から法人まで使えるホスティングサービスです。</p>
        <a href="/vps/">VPS</a> <a href="/faq/cancel.html">解約</a> <a href="/vps/plan.html">料金</a>
        <a href="/docs/form.pdf">申請書</a> <a href="/vps/index_en.html">English</a>
        <a href="/secret/admin.html">admin</a> <a href="https://other.example.com/">外部</a></main>
        <footer class="footer">Copyright サンプル</footer></body></html>"""),
    "/vps/": ("text/html", """<html><head><title>VPS｜サンプル</title></head><body><main>
        <h1>サンプルVPS</h1><p>WindowsとLinuxのVPSを提供しています。10日間の無料試用があります。</p>
        <a href="/vps/plan.html">料金</a></main></body></html>"""),
    "/vps/plan.html": ("text/html", """<html><head><title>料金プラン｜サンプルVPS</title></head><body><main>
        <h2>Windowsプラン</h2>
        <table><tr><th>プラン</th><th>メモリ</th><th>月額</th></tr>
        <tr><td>Win1</td><td>2GB</td><td>1,500円</td></tr><tr><td>Win4</td><td>10GB</td><td>5,000円</td></tr></table>
        </main></body></html>"""),
    "/faq/cancel.html": ("text/html; charset=Shift_JIS", """<html><head><title>解約について｜よくある質問</title></head>
        <body><div id="contents"><h2>解約の手続き</h2>
        <p>解約はコントロールパネルの「解約申請」から、解約希望月の前月末日までにお手続きください。</p>
        <p>お支払い済みの料金の返金はできません。</p></div><div class="sidebar">関連リンク</div></body></html>"""),
    "/docs/form.pdf": ("application/pdf", "%PDF-1.4 fake"),
    "/vps/index_en.html": ("text/html", "<html><body><main>English page that is denied.</main></body></html>"),
    "/secret/admin.html": ("text/html", "<html><body><main>robots.txt forbids this page.</main></body></html>"),
}


def fake_site(pages: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        page = pages.get(request.url.path)
        if page is None:
            return httpx.Response(404)
        ctype, body = page
        data = body.encode("shift_jis") if "Shift_JIS" in ctype else body.encode()
        return httpx.Response(200, headers={"content-type": ctype}, content=data)
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def crawl_config(out) -> CrawlConfig:
    return CrawlConfig(start_urls=[BASE + "/"], allow_prefixes=[BASE + "/"], deny_patterns=[r"_en\.html?$"],
                       delay_seconds=0, output_dir=str(out))


def test_html_to_markdown_keeps_content_and_drops_boilerplate():
    page = html_to_page(PAGES["/"][1], BASE + "/")
    assert "ホスティングサービスです" in page.markdown
    assert "Copyright" not in page.markdown and "メニュー" not in page.markdown
    table = html_to_page(PAGES["/vps/plan.html"][1], BASE + "/vps/plan.html").markdown
    assert "| Win4 | 10GB | 5,000円 |" in table


def test_url_to_relpath():
    assert url_to_relpath("https://www.ablenet.jp/vps/faq/faq04.html", ".md").as_posix() == "ablenet.jp/vps/faq/faq04.md"
    assert url_to_relpath("https://www.ablenet.jp/vps/", ".md").as_posix() == "ablenet.jp/vps/index.md"


def test_crawler_saves_pages_and_detects_changes(tmp_path):
    out = tmp_path / "web"
    stats = Crawler(crawl_config(out), client=fake_site(PAGES), sleep=lambda s: None).run()
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and not p.name.startswith("."))
    assert files == ["example.jp/docs/form.pdf", "example.jp/docs/form.pdf.meta", "example.jp/faq/cancel.md",
                     "example.jp/index.md", "example.jp/vps/index.md", "example.jp/vps/plan.md"]
    cancel = (out / "example.jp/faq/cancel.md").read_text(encoding="utf-8")
    assert cancel.startswith("---\nurl: https://www.example.jp/faq/cancel.html\n")
    assert "前月末日" in cancel and "関連リンク" not in cancel          # Shift_JIS decoded, sidebar dropped
    assert json.loads((out / "example.jp/docs/form.pdf.meta").read_text())["url"].endswith("form.pdf")
    assert stats["new"] == 5 and stats["errors"] == 0

    again = Crawler(crawl_config(out), client=fake_site(PAGES), sleep=lambda s: None).run()
    assert again["unchanged"] == 5 and again["new"] == again["changed"] == 0

    changed = dict(PAGES)
    changed["/vps/"] = ("text/html", PAGES["/vps/"][1].replace("10日間", "14日間"))
    del changed["/faq/cancel.html"]  # page removed from the site -> 404
    third = Crawler(crawl_config(out), client=fake_site(changed), sleep=lambda s: None).run()
    assert third["changed"] == 1 and third["removed"] == 1
    assert not (out / "example.jp/faq/cancel.md").exists()


# ------------------------------------------------------------------ end to end (needs Postgres)
def _db_available() -> bool:
    try:
        psycopg.connect(DB_URL, connect_timeout=3).close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def ja(tmp_path_factory):
    if not _db_available():
        pytest.skip("PostgreSQL test database not available")
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, documents, query_log, ingest_jobs, schema_meta CASCADE")
    tmp = tmp_path_factory.mktemp("ja")
    data = tmp / "data"
    Crawler(crawl_config(data / "web"), client=fake_site(PAGES), sleep=lambda s: None).run()
    (data / "internal").mkdir()
    (data / "internal" / "reply-templates.md").write_text(
        "# 返信テンプレート\n\n解約のお問い合わせには、解約申請の締切日を必ず案内してください。社内専用。\n", encoding="utf-8")
    (data / "web/example.jp/docs/form.pdf").unlink()  # the fake PDF bytes are not a real PDF
    (tmp / "services.json").write_text(json.dumps({
        "default": "general", "labels": {"vps": "VPS", "faq": "よくある質問"},
        "rules": [{"pattern": "web/example.jp/vps/*", "service": "vps"},
                  {"pattern": "web/example.jp/faq/*", "service": "faq"},
                  {"pattern": "internal/*", "service": "internal"}]}), encoding="utf-8")
    (tmp / "assistant.json").write_text(json.dumps({
        "language": "ja", "name": "テストアシスタント", "company": "サンプル社",
        "escalation": "サポートまでご連絡ください。", "no_evidence": "資料に記載が見つかりませんでした。"}), encoding="utf-8")
    settings = ServiceSettings(
        _env_file=None, llm_provider="fake", embedding_provider="hashing", embedding_dim=768,
        database_url=DB_URL, data_dir=str(data), access_file="config/access.json",
        services_file=str(tmp / "services.json"), assistant_file=str(tmp / "assistant.json"),
        api_keys_file=str(tmp / "keys.json"), min_vector_score=0.99, rate_limit_per_minute=1000,
        chunk_size=300, chunk_overlap=50, log_level="WARNING")
    container = Container.build(settings)
    keys = {"customer": container.auth.create_key("customer", ["public"]),
            "staff": container.auth.create_key("staff", ["public", "support"])}
    sync = container.ingestion.sync(str(data))
    client = TestClient(create_app(settings, container))
    client.__enter__()
    yield {"c": container, "client": client, "keys": keys, "sync": sync}
    client.__exit__(None, None, None)
    container.close()


def auth(ja, user):
    return {"Authorization": f"Bearer {ja['keys'][user]}"}


def test_crawled_pages_are_indexed_with_url_and_service(ja):
    assert ja["sync"]["added"] == 5 and ja["sync"]["failed"] == 0
    docs = {d["source"]: d for d in ja["c"].store.list_documents()}
    cancel = docs["web/example.jp/faq/cancel.md"]
    assert cancel["url"] == "https://www.example.jp/faq/cancel.html"
    assert cancel["service"] == "faq" and cancel["allowed_groups"] == ["public"]
    assert docs["web/example.jp/vps/plan.md"]["service"] == "vps"
    assert docs["internal/reply-templates.md"]["allowed_groups"] == ["support"]


def test_japanese_question_finds_the_right_page(ja):
    hits = ja["client"].post("/v1/search", headers=auth(ja, "customer"),
                             json={"query": "解約の締め切りはいつですか？"}).json()
    assert hits[0]["file"] == "web/example.jp/faq/cancel.md"
    assert hits[0]["url"] == "https://www.example.jp/faq/cancel.html" and hits[0]["keyword_score"] > 0
    plan = ja["client"].post("/v1/search", headers=auth(ja, "customer"), json={"query": "Win4のメモリ"}).json()
    assert plan[0]["file"] == "web/example.jp/vps/plan.md"


def test_service_filter(ja):
    hits = ja["client"].post("/v1/search", headers=auth(ja, "customer"),
                             json={"query": "解約 料金 VPS", "services": ["vps"]}).json()
    assert hits and all(h["service"] == "vps" for h in hits)
    services = ja["client"].get("/v1/services", headers=auth(ja, "customer")).json()
    assert [s["id"] for s in services][:2] == ["vps", "faq"] and services[0]["label"] == "VPS"


def test_internal_documents_only_for_support_staff(ja):
    q = {"query": "返信テンプレート 締切日"}
    customer = ja["client"].post("/v1/search", headers=auth(ja, "customer"), json=q).json()
    staff = ja["client"].post("/v1/search", headers=auth(ja, "staff"), json=q).json()
    assert all(not h["file"].startswith("internal/") for h in customer)
    assert staff[0]["file"] == "internal/reply-templates.md"


def test_japanese_profile_and_no_evidence(ja):
    r = ja["client"].post("/v1/ask", headers=auth(ja, "customer"), json={"question": "量子コンピュータの寿命は？"}).json()
    assert r["answer"] == "資料に記載が見つかりませんでした。" and r["sources"] == []
    r = ja["client"].post("/v1/ask", headers=auth(ja, "customer"), json={"question": "解約の締め切りを教えて"}).json()
    assert r["sources"] and r["sources"][0]["url"] and "[1]" in r["answer"]
    assert "日本語で回答" in ja["c"].qa.profile.system_prompt
    stats = ja["client"].get("/v1/admin/stats", headers=auth(ja, "staff"))
    assert stats.status_code == 403  # staff are not admins


def test_questions_are_masked_before_logging(ja):
    ja["client"].post("/v1/ask", headers=auth(ja, "customer"),
                      json={"question": "203.0.113.9 のVPSを解約したい。パスワード: hunter2"})
    with ja["c"].store.pool.connection() as conn:
        logged = conn.execute("SELECT question FROM query_log ORDER BY created_at DESC LIMIT 1").fetchone()[0]
    assert "hunter2" not in logged and "203.0.113.9" not in logged


def test_okurigana_variants_and_particles():
    assert {"申込", "申?込"} <= set(keyword_terms("申し込みの流れ"))
    assert not any("流" in t and "教" in t for t in keyword_terms("流れを教えて"))  # not across particles


def test_short_latin_terms_match_whole_words_only(ja):
    store = ja["c"].store
    with store.pool.connection() as conn:
        conn.execute("INSERT INTO documents (id, source, title, content_hash, allowed_groups) VALUES "
                     "('t-os', 't/os.md', 'OS', 'x', '{public}') ON CONFLICT DO NOTHING")
    from ragservice.store import _term_condition
    sql, params = _term_condition("x", "os")
    with store.pool.connection() as conn:
        check = lambda text: conn.execute(f"SELECT {sql.replace('lower(x)', 'lower(%s)')}",
                                          [text, params[0], text, params[1]]).fetchone()[0]
        assert check("対応OS一覧") and check("os: ubuntu") and not check("postgresql") and not check("hosting")
