"""Language helpers that work for Japanese and English: keyword terms, chunking, front matter."""
from __future__ import annotations

import re
import unicodedata

from langchain_text_splitters import RecursiveCharacterTextSplitter

# Split on structure first, then Japanese and English sentence ends, then clause marks.
SEPARATORS = ["\n# ", "\n## ", "\n### ", "\n#### ", "\n\n", "\n", "。", "！", "？", ". ", "! ", "? ", "、", "，", " ", ""]

EN_STOPWORDS = set("""
a an and are as at be by can could do does for from get got had has have how i if in into is it its me my no
not of on or our should so than that the their them then there these they this to us was we what when where
which who why will with would you your about any much many please tell
""".split())
JA_STOPWORDS = {"について", "ください", "教えて", "場合", "方法", "こと", "もの", "とき", "ため", "よう", "どこ", "なに", "何"}

_TERM = re.compile(
    r"[a-z0-9][a-z0-9.+\-_/]*"           # latin words, plan names: win4, l2-ai, windows, 2025
    r"|[\u30a1-\u30fa\u30fc]{2,}"        # katakana words: プラン, メモリ, キャンペーン
    r"|[\u4e00-\u9fff\u3005]+"           # kanji runs: 解約, 支払方法, 初期費用
)


def normalize(text: str) -> str:
    """NFKC: full-width ASCII -> half-width, half-width katakana -> full-width; lower-case."""
    return unicodedata.normalize("NFKC", text or "").lower()


# kanji + one okurigana kana + kanji (申し込, 支払方, 取り扱). Particles are not okurigana.
_OKURIGANA = re.compile(r"([\u4e00-\u9fff])([\u3041-\u3093])(?<![をのはがにでとへもや])([\u4e00-\u9fff])")


def keyword_terms(query: str, max_terms: int = 12) -> list[str]:
    """Search terms for n-gram keyword search. Hiragana (particles, endings) is dropped;
    long kanji runs also contribute their 2-character parts, so 解約手続き matches 解約.
    Okurigana variants: 申し込み also searches 申込 and 申?込 ('?' = any one character),
    so 申し込み / 申込み / 申込 all match."""
    text = normalize(query)
    terms: list[str] = []
    for m in _OKURIGANA.finditer(text):
        a, kana, b = m.groups()
        terms += [a + b, a + "?" * len(kana) + b]
    for m in _TERM.finditer(text):
        t = m.group(0).strip(".-_/+")
        if not t or t in EN_STOPWORDS or t in JA_STOPWORDS:
            continue
        is_kanji = "\u4e00" <= t[0] <= "\u9fff"
        if is_kanji and len(t) == 1:
            continue
        if t.isascii() and len(t) < 2:
            continue
        terms.append(t)
        if is_kanji and len(t) >= 4:
            terms.extend(t[i:i + 2] for i in range(len(t) - 1))
    unique = list(dict.fromkeys(t for t in terms if t not in JA_STOPWORDS))
    return unique[:max_terms]


def splitter(chunk_size: int, chunk_overlap: int) -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap,
                                          separators=SEPARATORS, keep_separator="end")


def split_front_matter(text: str) -> tuple[dict, str]:
    """'---\\nurl: ...\\ntitle: ...\\n---\\n<body>' -> ({'url': ..., 'title': ...}, body)"""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    meta = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip():
            meta[key.strip().lower()] = value.strip()
    return meta, text[end + 5:]
