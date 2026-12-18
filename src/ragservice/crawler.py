"""Website crawler: turns a public website into Markdown files that `sync` can index.

    python -m ragservice.cli crawl                # uses config/crawl.json
    python -m ragservice.cli crawl --sync         # crawl, then index the changes

Each HTML page becomes  data/web/<host>/<path>.md  with front matter (url, title, updated).
PDFs are saved as .pdf with a  <file>.pdf.meta  sidecar holding url/title.
A file is rewritten only when the page text changed, so `sync` re-embeds only real changes.
It respects robots.txt, waits between requests, stays inside the allowed URL prefixes and
removes files for pages that disappeared (404/410, or not linked any more after a complete crawl).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
import time
import unicodedata
import urllib.robotparser
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup, Comment, Doctype, NavigableString, ProcessingInstruction, Tag

log = logging.getLogger("ragservice.crawler")

STATE_FILE = ".crawl-state.json"
DROP_TAGS = ["script", "style", "noscript", "iframe", "svg", "form", "button", "nav", "header", "footer", "aside"]
# Matched against each id / class token on its own, so "c-section-header" (a heading) is kept
# while "header", "l-header-mega", "l-nav-sp-wrap", "breadcrumb" (site chrome) are dropped.
BOILERPLATE = re.compile(
    r"^(?:(?:l|g|site|global|common)-)?(?:local-)?"
    r"(?:header|footer|nav|navi|gnav|menu|breadcrumbs?|pankuzu|topicpath|sidebar|side-?nav|sns|share|"
    r"pagetop|page-top|cookie)(?:[-_].*)?$", re.I)
SKIP_EXT = re.compile(r"\.(jpe?g|png|gif|svg|webp|ico|css|js|zip|gz|exe|msi|mp4|mp3|woff2?|ttf|xml|txt)$", re.I)


@dataclass
class CrawlConfig:
    start_urls: list[str]
    allow_prefixes: list[str]                      # stay inside these URL prefixes
    deny_patterns: list[str] = field(default_factory=list)   # regexes; matching URLs are skipped
    max_pages: int = 2000
    delay_seconds: float = 1.0                     # be polite: one request per second
    timeout_seconds: float = 20.0
    user_agent: str = "rag-crawler/1.0 (+internal knowledge base)"
    include_pdf: bool = True
    output_dir: str = "data/web"
    host_aliases: dict[str, str] = field(default_factory=dict)  # {"ablenet.jp": "www.ablenet.jp"}: fetch each page once

    @classmethod
    def load(cls, path: str) -> "CrawlConfig":
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


@dataclass
class Page:
    url: str
    title: str
    markdown: str
    links: list[str]


# ---------------------------------------------------------------------- URL helpers
def normalize_url(url: str) -> str:
    url, _ = urldefrag(url.strip())
    p = urlparse(url)
    scheme = "https" if p.scheme in ("http", "https") else p.scheme
    path = re.sub(r"/{2,}", "/", p.path or "/")
    return urlunparse((scheme, p.netloc.lower(), path, "", p.query, ""))


def url_to_relpath(url: str, suffix: str) -> Path:
    """https://www.ablenet.jp/vps/faq/faq04.html -> ablenet.jp/vps/faq/faq04.md"""
    p = urlparse(url)
    host = p.netloc.lower().removeprefix("www.")
    path = p.path
    if path.endswith("/") or not path:
        path += "index"
    path = re.sub(r"\.(html?|php|aspx?)$", "", path, flags=re.I)
    if p.query:
        path += "_" + hashlib.sha1(p.query.encode()).hexdigest()[:8]
    if suffix == ".pdf":
        path = re.sub(r"\.pdf$", "", path, flags=re.I)
    safe = "/".join(re.sub(r"[^\w.\-]", "_", part) for part in path.strip("/").split("/"))
    return Path(host) / f"{safe}{suffix}"


# ---------------------------------------------------------------------- HTML -> Markdown
def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def _table(table: Tag) -> str:
    rows = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:  # rows of a nested table are part of the outer cell's text
            continue
        cells = [_text(c).replace("|", "/") for c in tr.find_all(["th", "td"], recursive=False)]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    if width <= 2:  # key/value or Q/A tables read better as lines: "**Q** question" / "**A** answer"
        out = []
        for r in rows:
            line = f"**{r[0]}** {r[1]}" if len(r) == 2 and r[0] else " ".join(r)
            if out and re.fullmatch(r"[QＱ][.．:：]?", r[0]):
                out.append("")  # blank line between Q/A pairs: the chunker keeps a pair together
            out.append(line)
        return "\n".join(out)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def _blocks(node: Tag, out: list[str]) -> None:
    for child in node.children:
        if isinstance(child, (Comment, Doctype, ProcessingInstruction)):
            continue
        if isinstance(child, NavigableString):
            text = re.sub(r"\s+", " ", str(child)).strip()
            if text:
                out.append(text)
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name
        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = _text(child)
            if text:
                out.append("#" * min(int(name[1]) + 1, 4) + " " + text)  # page title is the only "# "
        elif name == "table":
            out.append(_table(child))
        elif name in ("ul", "ol"):
            for i, li in enumerate(child.find_all("li", recursive=False), start=1):
                text = _text(li)
                if text:
                    out.append(f"{i}. {text}" if name == "ol" else f"- {text}")
        elif name == "dl":
            for item in child.find_all(["dt", "dd"], recursive=False):
                text = _text(item)
                if text:
                    out.append(f"**{text}**" if item.name == "dt" else text)
        elif name in ("p", "pre", "blockquote", "address", "figcaption", "caption"):
            text = _text(child)
            if text:
                out.append(text)
        elif name == "br":
            continue
        elif name in ("div", "section", "article", "main", "span", "a", "strong", "b", "em", "font", "center", "li", "td"):
            _blocks(child, out)
        else:
            text = _text(child)
            if text:
                out.append(text)


def html_to_page(html: bytes | str, url: str, encoding: str | None = None) -> Page:
    soup = BeautifulSoup(html, "html.parser", from_encoding=encoding if isinstance(html, bytes) else None)
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href and not href.startswith(("mailto:", "tel:", "javascript:", "#")):
            links.append(normalize_url(urljoin(url, href)))

    raw_title = _text(soup.title) if soup.title else ""
    for tag in soup(DROP_TAGS):
        tag.decompose()
    for c in soup.find_all(string=lambda x: isinstance(x, (Comment, Doctype, ProcessingInstruction))):
        c.extract()
    # icon fonts render words like "trip_origin" / "keyboard_arrow_up" as pictures: drop them
    for tag in soup.find_all(["i", "span"]):
        classes = " ".join(tag.get("class", [])) if tag.attrs is not None else ""
        if re.search(r"material-(icons|symbols)|(^|[\s_-])icon($|[\s_-])", classes) or (
                tag.name == "i" and re.fullmatch(r"[a-z]+(_[a-z]+)*", tag.get_text(strip=True) or "-")):
            tag.decompose()
    for tag in soup.find_all(True):
        if tag.attrs is None:  # already removed with its parent
            continue
        tokens = [tag.get("id", "")] + list(tag.get("class", []))
        if tag.name not in ("body", "html", "main") and any(t and BOILERPLATE.match(t) for t in tokens):
            tag.decompose()

    main = _main_content(soup)
    h1 = main.find("h1") if isinstance(main, Tag) else None
    title = _clean_title(raw_title) or (_text(h1) if h1 else "") or url
    blocks: list[str] = []
    _blocks(main, blocks)
    body = "\n\n".join(b for b in _dedupe(blocks) if b)
    body = unicodedata.normalize("NFKC", body)
    return Page(url=url, title=unicodedata.normalize("NFKC", title), markdown=body, links=links)


def _main_content(soup: BeautifulSoup) -> Tag:
    """<main>/<article>/#content if it holds most of the page's text; otherwise the whole body."""
    body = soup.body or soup
    total = len(body.get_text(" ", strip=True)) or 1
    candidates = [soup.find("main"), soup.find("article"),
                  soup.find(id=re.compile(r"^(main|content|contents|main-?contents?)$", re.I)),
                  soup.find(class_=re.compile(r"^(main|content|contents|main-?contents?)$", re.I))]
    for c in candidates:
        if c is not None and len(c.get_text(" ", strip=True)) >= 0.3 * total:
            return c
    return body


def _clean_title(title: str) -> str:
    # "FAQ・契約関連｜ABLENET® のVPS" -> "FAQ・契約関連 | ABLENET® のVPS" (keep the site part: it names the service)
    return re.sub(r"\s*[｜|]\s*", " | ", title).strip(" |")


def _dedupe(blocks: list[str]) -> list[str]:
    seen, out = set(), []
    for b in blocks:
        key = b.strip()
        if len(key) > 30 and key in seen:  # repeated banners / notices
            continue
        seen.add(key)
        out.append(b)
    return out


def to_markdown_file(page: Page, updated: str) -> str:
    front = f"---\nurl: {page.url}\ntitle: {page.title}\nupdated: {updated}\n---\n"
    return f"{front}# {page.title}\n\n{page.markdown}\n"


def body_of(markdown_file: str) -> str:
    """The part of a saved file that matters for change detection (no front matter)."""
    if markdown_file.startswith("---\n"):
        end = markdown_file.find("\n---\n", 4)
        if end != -1:
            return markdown_file[end + 5:]
    return markdown_file


# ---------------------------------------------------------------------- crawler
class Crawler:
    def __init__(self, cfg: CrawlConfig, client: httpx.Client | None = None, sleep=time.sleep):
        self.cfg = cfg
        self.client = client or httpx.Client(timeout=cfg.timeout_seconds, follow_redirects=True,
                                             headers={"User-Agent": cfg.user_agent})
        self.sleep = sleep
        self.out = Path(cfg.output_dir)
        self.deny = [re.compile(p) for p in cfg.deny_patterns]
        self.robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def canonical(self, url: str) -> str:
        url = normalize_url(url)
        p = urlparse(url)
        host = self.cfg.host_aliases.get(p.netloc)
        url = urlunparse(p._replace(netloc=host)) if host else url
        return re.sub(r"/index\.html?$", "/", url)  # /vps/index.html and /vps/ are the same page

    def allowed(self, url: str) -> bool:
        if not url.startswith(tuple(self.cfg.allow_prefixes)) or SKIP_EXT.search(urlparse(url).path):
            return False
        if urlparse(url).path.lower().endswith(".pdf") and not self.cfg.include_pdf:
            return False
        return not any(d.search(url) for d in self.deny)

    def _robots_ok(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.client.get(base + "/robots.txt")
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except httpx.HTTPError:
                rp.parse([])
            self.robots[base] = rp
        return self.robots[base].can_fetch(self.cfg.user_agent, url)

    def run(self, max_pages: int | None = None) -> dict:
        limit = max_pages or self.cfg.max_pages
        self.out.mkdir(parents=True, exist_ok=True)
        state_path = self.out / STATE_FILE
        state: dict = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        today = dt.date.today().isoformat()
        stats = {"fetched": 0, "new": 0, "changed": 0, "unchanged": 0, "not_modified": 0, "removed": 0,
                 "skipped": 0, "errors": 0}
        queue = deque(self.canonical(u) for u in self.cfg.start_urls)
        queued = set(queue)
        produced: set[str] = set()
        truncated = False

        while queue:
            if stats["fetched"] >= limit:
                truncated = True
                break
            url = queue.popleft()
            if not self.allowed(url) or not self._robots_ok(url):
                stats["skipped"] += 1
                continue
            prev = state.get(url, {})
            headers = {}
            if prev.get("etag"):
                headers["If-None-Match"] = prev["etag"]
            if prev.get("last_modified"):
                headers["If-Modified-Since"] = prev["last_modified"]
            try:
                if stats["fetched"]:
                    self.sleep(self.cfg.delay_seconds)
                resp = self.client.get(url, headers=headers)
                stats["fetched"] += 1
            except httpx.HTTPError as e:
                log.warning("fetch failed", extra={"url": url, "error": str(e)})
                stats["errors"] += 1
                if prev.get("file"):
                    produced.add(prev["file"])  # keep the old copy on a temporary error
                continue

            final = self.canonical(str(resp.url))
            if resp.status_code == 304 and prev.get("file"):
                produced.add(prev["file"])
                stats["not_modified"] += 1
                for link in prev.get("links", []):
                    if link not in queued:
                        queued.add(link)
                        queue.append(link)
                continue
            if resp.status_code in (404, 410):
                if prev.get("file"):
                    self._remove(prev["file"])
                    stats["removed"] += 1
                state.pop(url, None)
                continue
            if resp.status_code != 200 or (final != url and not self.allowed(final)):
                stats["skipped"] += 1
                if prev.get("file"):
                    produced.add(prev["file"])
                continue

            ctype = resp.headers.get("content-type", "").lower()
            entry = {"etag": resp.headers.get("etag"), "last_modified": resp.headers.get("last-modified")}
            if "pdf" in ctype or final.lower().endswith(".pdf"):
                rel = url_to_relpath(final, ".pdf")
                status = self._write_bytes(rel, resp.content, {"url": final, "title": Path(urlparse(final).path).name,
                                                               "updated": today})
                entry.update(file=rel.as_posix(), links=[])
            elif "html" in ctype or not ctype:
                page = html_to_page(resp.content, final, resp.charset_encoding)
                links = sorted({self.canonical(link) for link in page.links if self.allowed(self.canonical(link))})
                for link in links:
                    if link not in queued:
                        queued.add(link)
                        queue.append(link)
                if len(page.markdown) < 40:  # empty / redirect-only page
                    stats["skipped"] += 1
                    continue
                rel = url_to_relpath(final, ".md")
                status = self._write_page(rel, page, today)
                entry.update(file=rel.as_posix(), links=links)
            else:
                stats["skipped"] += 1
                continue
            produced.add(entry["file"])
            stats[status] += 1
            state[url] = entry

        if not truncated:  # complete crawl: files we did not produce belong to pages that are gone
            for f in self._existing_files():
                if f not in produced:
                    self._remove(f)
                    stats["removed"] += 1
            state = {u: e for u, e in state.items() if e.get("file") in produced}
        else:
            log.warning("crawl stopped at max_pages; old files were kept", extra={"max_pages": limit})
        stats["truncated"] = truncated
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        log.info("crawl finished", extra={"stats": stats})
        return stats

    # ------------------------------------------------------------------ files
    def _write_page(self, rel: Path, page: Page, today: str) -> str:
        path = self.out / rel
        new_text = to_markdown_file(page, today)
        if path.exists():
            old = path.read_text(encoding="utf-8")
            if body_of(old) == body_of(new_text) and old.split("\nupdated:")[0] == new_text.split("\nupdated:")[0]:
                return "unchanged"  # keep the old file (and its date): nothing to re-embed
            status = "changed"
        else:
            status = "new"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new_text, encoding="utf-8")
        return status

    def _write_bytes(self, rel: Path, data: bytes, meta: dict) -> str:
        path = self.out / rel
        meta_path = path.with_name(path.name + ".meta")
        if path.exists() and path.read_bytes() == data:
            return "unchanged"
        status = "changed" if path.exists() else "new"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return status

    def _existing_files(self) -> list[str]:
        return [p.relative_to(self.out).as_posix() for p in self.out.rglob("*")
                if p.is_file() and p.suffix in (".md", ".pdf")]

    def _remove(self, rel: str) -> None:
        path = self.out / rel
        path.unlink(missing_ok=True)
        path.with_name(path.name + ".meta").unlink(missing_ok=True)
