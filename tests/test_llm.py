import asyncio
import hashlib
import json
from time import perf_counter
from types import SimpleNamespace
import httpx
from groq import AsyncGroq
import pytest
from agent.llm import LLM, LLMError, parse_arguments, parse_reply
from backend.config import ROOT, load_config
from backend.database import Database

TOOL = [{"type": "function", "function": {"name": "get_payments",
         "description": "Count successful payments for an order",
         "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}},
                        "required": ["order_id"], "additionalProperties": False}}}]

async def benchmark_llm():
    config = load_config()
    async with Database(config) as db:
        actual = await db.query("""SELECT order_id, count(*) AS count FROM payments
            WHERE status='successful' GROUP BY order_id ORDER BY order_id LIMIT 1""", mode="one")
    messages = [{"role": "system", "content": "Call get_payments, then answer with only the integer count."},
                {"role": "user", "content": f"How many successful payments exist for {actual['order_id']}?"}]
    key = hashlib.sha256(json.dumps([TOOL, messages, actual], sort_keys=True).encode()).hexdigest()
    llm = LLM(config=config)
    settings = dict(**config.llm.model_dump(), implementation=hashlib.sha256((ROOT / "agent/llm.py").read_bytes()).hexdigest())
    replies, correct, grounded, error = [], False, False, None
    started = perf_counter()
    try:
        first = await llm.complete(messages, TOOL)
        replies.append(first)
        correct = len(first.calls) == 1 and first.calls[0]["arguments"] == {"order_id": actual["order_id"]}
        if correct:
            messages.extend([first.message, {"role": "tool", "tool_call_id": first.calls[0]["id"],
                                             "content": json.dumps(actual)}])
            final = await llm.complete(messages, TOOL, "none")
            replies.append(final)
            grounded = not final.calls and final.message.get("content", "").strip() == str(actual["count"])
    except LLMError as exc:
        error = str(exc)
    finally:
        await llm.close()
    metrics = dict(correct_call=int(correct), grounded_response=int(grounded), errors=int(error is not None),
                   completed_requests=len(replies), latency_ms=round((perf_counter()-started)*1000, 2))
    for field in ("input_tokens", "output_tokens"):
        values = [getattr(r, field) for r in replies]
        metrics[field] = sum(values) if values and None not in values else None
    return dict(status="completed" if correct and grounded else "failed", key=key, config=settings,
                metrics=metrics, cases=[dict(expected=actual, replies=[r._asdict() for r in replies], error=error)],
                findings=[] if correct and grounded else [error or "Incorrect tool call or final answer"])

@pytest.mark.parametrize("raw", ["{broken", "[]", "null", '{"n":NaN}', '{"n":1e999}', '{"n":1,"n":2}'])
def test_invalid_arguments(raw):
    with pytest.raises(LLMError):
        parse_arguments(raw)

@pytest.mark.parametrize("name,finish", [("unknown", "tool_calls"), ("get_payments", "stop"), ("get_payments", "length")])
def test_reply(name, finish):
    raw = dict(role="assistant", tool_calls=[dict(id="call-1", type="function",
               function=dict(name=name, arguments='{"order_id":"ORD-0001"}'))])
    message = SimpleNamespace(content=None, model_dump=lambda **kwargs: raw)
    response = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish)], usage=None)
    with pytest.raises(LLMError):
        parse_reply(response, {"get_payments"}, perf_counter())

@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 503])
async def test_transport_failure(status):
    config = load_config()
    config.llm.timeout = 2.0 if status == 200 else 10.0
    attempts = []
    async def handler(request):
        attempts.append(request)
        await asyncio.sleep(10 if status == 200 else 0)
        return httpx.Response(status, json={"error": {"message": "private-error"}}, headers={"retry-after": "0.1"})
    async with AsyncGroq(api_key="test-key", max_retries=1, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))) as client:
        with pytest.raises(LLMError, match="timed out" if status == 200 else "HTTP 503"):
            await LLM(client, config).complete([{"role": "user", "content": "Test"}])
    assert len(attempts) == (1 if status == 200 else 2)