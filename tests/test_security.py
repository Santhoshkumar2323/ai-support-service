import asyncio
from time import perf_counter
from uuid import uuid4
from backend.database import Database, trace_queries
from backend.schemas import ExecutionContext
from backend.telemetry import elapsed_ms, record_event, read_events


def test_telemetry_security(monkeypatch):
    secret = "test-private-secret-12345"
    monkeypatch.setenv("GROQ_API_KEY", secret)

    async def probe():
        async with Database() as db:
            customer = await db.query("SELECT customer_id FROM customers LIMIT 1", mode="one")
            context = ExecutionContext(session_id=uuid4(), ticket_id=uuid4(),
                                       customer_id=customer["customer_id"])
            async with db.connection() as conn:
                await db.query("""INSERT INTO demo_sessions (session_id,customer_id)
                    VALUES (%s,%s)""", (context.session_id, context.customer_id),
                    mode="execute", conn=conn)
                await db.query("""INSERT INTO tickets
                    (ticket_id,session_id,customer_id,complaint) VALUES (%s,%s,%s,%s)""",
                    (context.ticket_id, context.session_id, context.customer_id, "Test"),
                    mode="execute", conn=conn)
            try:
                started = perf_counter()
                with trace_queries() as trace:
                    row = await db.query("""
                        SELECT order_id,amount_paise FROM orders
                        WHERE customer_id=%s LIMIT 1
                    """, (context.customer_id,), mode="one",
                        trace_params=[context.customer_id])
                event = await record_event(
                    db, context, kind="tool", name="find_orders", status="success",
                    duration_ms=elapsed_ms(started),
                    arguments={"customer_id": context.customer_id, "api_key": secret},
                    result=row | {"email": "private@example.test", "detail": secret},
                    sql_trace=trace)
                stored = await read_events(db, context)
                assert stored == [event]
                assert stored[0].event_id is not None
                assert stored[0].result["amount_paise"] == row["amount_paise"]
                assert stored[0].sql_trace[0].params == [context.customer_id]
                assert stored[0].duration_ms >= stored[0].sql_trace[0].duration_ms
                serialized = stored[0].model_dump_json()
                assert secret not in serialized
                assert "private@example.test" not in serialized
                assert "[redacted]" in serialized
                other = context.model_copy(update={"session_id": uuid4()})
                assert await read_events(db, other) == []
            finally:
                async with db.connection() as conn:
                    for table, column, value in [
                        ("tool_events", "ticket_id", context.ticket_id),
                        ("tickets", "ticket_id", context.ticket_id),
                        ("demo_sessions", "session_id", context.session_id),
                    ]:
                        await db.query(f"DELETE FROM {table} WHERE {column}=%s",
                                       (value,), mode="execute", conn=conn)

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(probe())