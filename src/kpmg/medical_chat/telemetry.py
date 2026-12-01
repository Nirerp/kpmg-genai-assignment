"""Structured, privacy-conscious logs and OpenTelemetry traces."""

from contextvars import ContextVar
from datetime import datetime, UTC
import json
import logging
import sys

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult


request_id_var: ContextVar[str] = ContextVar("chat_request_id", default="")
LOG_FIELDS = ("event", "request_id", "trace_id", "phase", "status_code",
              "duration_ms", "error_type", "reason", "result_count", "source_ids",
              "input_tokens", "output_tokens", "missing_fields")
SPAN_FIELDS = ("phase", "status_code", "result_count", "error_type",
               "input_tokens", "output_tokens")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": "medical-chat",
            "event": getattr(record, "event", record.getMessage()),
        }
        data.update({key: getattr(record, key) for key in LOG_FIELDS
                     if key != "event" and hasattr(record, key)})
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


class JsonSpanExporter(SpanExporter):
    def export(self, spans) -> SpanExportResult:
        for span in spans:
            context = span.get_span_context()
            data = {
                "record_type": "span", "service": "medical-chat",
                "name": span.name,
                "trace_id": f"{context.trace_id:032x}",
                "span_id": f"{context.span_id:016x}",
                "parent_span_id": f"{span.parent.span_id:016x}" if span.parent else None,
                "duration_ms": round((span.end_time - span.start_time) / 1_000_000, 2),
                "status": span.status.status_code.name,
                "attributes": {key: value for key, value in span.attributes.items()
                               if key in SPAN_FIELDS},
            }
            print(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                  file=sys.stderr, flush=True)
        return SpanExportResult.SUCCESS


logger = logging.getLogger("medical-chat")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)

provider = TracerProvider(resource=Resource.create({"service.name": "medical-chat"}))
provider.add_span_processor(SimpleSpanProcessor(JsonSpanExporter()))
tracer = provider.get_tracer("medical-chat")


def trace_id() -> str:
    return f"{trace.get_current_span().get_span_context().trace_id:032x}"
