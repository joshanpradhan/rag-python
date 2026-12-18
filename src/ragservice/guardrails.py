"""Input validation and output checks."""
from __future__ import annotations

import re
import unicodedata


class InvalidQuestion(ValueError):
    pass


def clean_question(text: str, max_chars: int) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C").strip()
    if not text:
        raise InvalidQuestion("Question is empty.")
    if len(text) > max_chars:
        raise InvalidQuestion(f"Question is longer than {max_chars} characters.")
    return text


def fix_citations(answer: str, n_sources: int) -> tuple[str, list[int]]:
    """Remove citation markers that point to sources that don't exist; return the ones used."""
    used: list[int] = []

    def keep(match: re.Match) -> str:
        n = int(match.group(1))
        if 1 <= n <= n_sources:
            if n not in used:
                used.append(n)
            return match.group(0)
        return ""

    return re.sub(r"\[(\d{1,3})\]", keep, answer), used


# Personal data customers often paste into support questions. Masked before the question is
# logged or sent to the LLM: the assistant never needs the real values to answer.
_PII = [
    (re.compile(r"(?i)(password|passwd|pass|pw|パスワード|暗証番号)(\s*[:：=は]\s*)\S+"), r"\1\2[MASKED]"),
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[EMAIL]"),
    (re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[CARD]"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[IP]"),
    (re.compile(r"\b0\d{1,4}-\d{1,4}-\d{3,4}\b"), "[PHONE]"),
]


def mask_pii(text: str) -> str:
    for pattern, repl in _PII:
        text = pattern.sub(repl, text)
    return text
