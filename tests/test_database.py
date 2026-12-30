import asyncio
import csv
import json
import os
import psycopg
import pytest
from dotenv import load_dotenv
from backend.config import ROOT, load_config
from backend.database import Database, trace_queries

@pytest.fixture
def connection():
    load_dotenv(ROOT / ".env")
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        yield conn

@pytest.mark.parametrize("table,key,count", [
    ("customers", "customer_id", 200), ("products", "product_id", 100),
    ("orders", "order_id", 1000), ("payments", "payment_id", 1200),
])
def test_seeded_records(connection, table, key, count):
    with (ROOT / "data" / f"{table}.csv").open(encoding="utf-8", newline="") as file:
        expected = {row[key]: row for row in csv.DictReader(file)}
    cursor = connection.execute(f"SELECT * FROM {table}")
    columns = [column.name for column in cursor.description]
    actual = {row[columns.index(key)]: dict(zip(columns, row)) for row in cursor}
    assert len(actual) == count and actual.keys() == expected.keys()
    for identifier, record in expected.items():
        for field, value in record.items():
            stored = actual[identifier][field]
            serialized = (stored.isoformat() if stored else "") if field.endswith("_at") else str(stored)
            assert serialized == value, (identifier, field)

def test_seeded_policies(connection):
    expected = json.loads((ROOT / "data/policies.json").read_text(encoding="utf-8"))
    rows = connection.execute("""SELECT policy_id, rule_code, title, body, rules,
        vector_dims(embedding), vector_norm(embedding) FROM policies""").fetchall()
    actual = {row[0]: row for row in rows}
    assert len(actual) == len(expected) == 40
    for policy in expected:
        row = actual[policy["policy_id"]]
        assert row[1:5] == tuple(policy[k] for k in ("rule_code", "title", "body", "rules"))
        assert row[5] == 384 and 0.9 < row[6] < 1.1

def test_policy_searchable(connection):
    rows = connection.execute("""SELECT rule_code, embedding <=> embedding FROM policies
        WHERE search_document @@ plainto_tsquery('english', 'duplicate successful charges')""").fetchall()
    assert any(code == "duplicate_payment" and abs(distance) < 1e-6 for code, distance in rows)

def test_async_pool():
    config = load_config()
    config.database.pool_min = config.database.pool_max = 2

    async def probe():
        async with Database(config) as db:
            rows = await asyncio.gather(*(db.query(
                "SELECT pg_backend_pid() AS pid, pg_sleep(0.05)", mode="one"
            ) for _ in range(4)))
            assert len({row["pid"] for row in rows}) == 2
            original = await db.query("SELECT customer_id,name FROM customers LIMIT 1", mode="one")
            with pytest.raises(RuntimeError, match="rollback probe"):
                async with db.connection() as conn:
                    await db.query("UPDATE customers SET name=%s WHERE customer_id=%s",
                                   ("Temporary name", original["customer_id"]), mode="execute", conn=conn)
                    raise RuntimeError("rollback probe")
            restored = await db.query("SELECT customer_id,name FROM customers WHERE customer_id=%s",
                                      (original["customer_id"],), mode="one")
            assert restored == original
            payload = "' OR 1=1 --"
            with trace_queries() as trace:
                assert await db.query("SELECT %s::text AS value", (payload,), mode="one") == {"value": payload}
                with pytest.raises(psycopg.errors.DivisionByZero):
                    await db.query("SELECT 1/0", mode="one")
            assert trace[0]["params"] == "[redacted]"
            assert [t["status"] for t in trace] == ["success", "error"]
            assert all(t["duration_ms"] >= 0 for t in trace)
            assert await db.query("SELECT 1 AS value", mode="one") == {"value": 1}

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(probe())