import os
import re
from datetime import datetime
from decimal import Decimal
from math import isfinite
from time import perf_counter
from uuid import UUID
from psycopg.types.json import Jsonb
from backend.schemas import ExecutionEvent

SENSITIVE = (
    "password", "secret", "api_key", "authorization", "credential",
    "token", "email", "complaint", "message", "content", "reason",
    "response", "error", "embedding", "customer_name",
)


def elapsed_ms(started):
    return round((perf_counter() - started) * 1000)


def redact_text(value):
    for key in ("GROQ_API_KEY", "DATABASE_URL", "POSTGRES_PASSWORD", "HF_TOKEN"):
        secret = os.getenv(key)
        if secret:
            value = value.replace(secret, "[redacted]")
    value = re.sub(r"(?i)(?:postgres(?:ql)?|https?)://\S+", "[redacted]", value)
    value = re.sub(r"(?i)(?:bearer\s+|gsk_)[\w.+/=-]+", "[redacted]", value)
    return re.sub(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", "[redacted]", value)


def sanitize(value, depth=0):
    if depth > 8:
        return "[depth limit]"
    if isinstance(value, dict):
        return {redact_text(str(k)): "[redacted]" if any(
            s in str(k).lower().replace("-", "_") for s in SENSITIVE
        ) else sanitize(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize(v, depth + 1) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, float):
        return value if isfinite(value) else None
    if value is None or isinstance(value, (bool, int)):
        return value
    return "[unsupported value]"


async def record_event(db, context, *, kind, name, status, duration_ms,
                       arguments=None, result=None, sql_trace=None,
                       input_tokens=None, output_tokens=None):
    traces = [{**entry, "params": sanitize(entry["params"])} for entry in sql_trace or []]
    event = ExecutionEvent(**context.model_dump(), kind=kind, name=name,
                           status=status, duration_ms=duration_ms,
                           arguments=sanitize(arguments or {}), result=sanitize(result),
                           sql_trace=traces, input_tokens=input_tokens, output_tokens=output_tokens)
    row = await db.query("""
        INSERT INTO tool_events (ticket_id, session_id, customer_id, kind, name,
            arguments, result, sql_trace, status, duration_ms, input_tokens, output_tokens)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING event_id, created_at
    """, (event.ticket_id, event.session_id, event.customer_id, event.kind,
          event.name, Jsonb(event.arguments), Jsonb(event.result),
          Jsonb(event.model_dump(mode="json")["sql_trace"]), event.status,
          event.duration_ms, event.input_tokens, event.output_tokens), mode="one")
    return event.model_copy(update=row)


async def read_events(db, context):
    rows = await db.query("""
        SELECT * FROM tool_events
        WHERE ticket_id=%s AND session_id=%s AND customer_id=%s
        ORDER BY event_id
    """, (context.ticket_id, context.session_id, context.customer_id))
    return [ExecutionEvent.model_validate(row) for row in rows]