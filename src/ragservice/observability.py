"""JSON logs with request ids, Prometheus metrics, token cost."""
from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

from prometheus_client import Counter, Histogram

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

REQUESTS = Counter("rag_http_requests_total", "HTTP requests", ["route", "status"])
LATENCY = Histogram("rag_http_request_seconds", "HTTP latency", ["route"],
                    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64))
TOKENS = Counter("rag_llm_tokens_total", "LLM tokens", ["kind"])
COST = Counter("rag_llm_cost_usd_total", "LLM cost in USD")
ANSWERS = Counter("rag_answers_total", "Answers by outcome", ["outcome"])  # answered|no_evidence|cached|error
RETRIEVAL_LATENCY = Histogram("rag_retrieval_seconds", "Retrieval latency")
LLM_LATENCY = Histogram("rag_llm_seconds", "LLM latency", buckets=(0.5, 1, 2, 4, 8, 16, 32, 64, 128))


class JsonFormatter(logging.Formatter):
    _skip = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        data.update({k: v for k, v in vars(record).items() if k not in self._skip})
        if record.exc_info:
            data["exc"] = self.formatException(record.exc_info)
        return json.dumps(data, default=str, ensure_ascii=False)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for noisy in ("httpx", "httpcore", "chromadb", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def cost_usd(input_tokens: int, output_tokens: int, price_in: float, price_out: float) -> float:
    return round(input_tokens / 1e6 * price_in + output_tokens / 1e6 * price_out, 6)
