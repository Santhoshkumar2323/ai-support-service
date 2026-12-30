import os
from pathlib import Path
from uuid import uuid4
import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation


@pytest.fixture
def records():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    ids = {k: f"T-{uuid4().hex}" for k in
           ("customer", "other", "product", "order", "other_order", "payment", "failed", "policy")}
    ids.update({k: uuid4() for k in ("session", "ticket", "session2", "ticket2")})
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute("""INSERT INTO customers VALUES
            (%(customer)s, 'Test Customer', %(customer)s || '@example.test'),
            (%(other)s, 'Other Customer', %(other)s || '@example.test')""", ids)
        conn.execute("INSERT INTO products VALUES (%(product)s, 'Test Product', 1000, 7)", ids)
        conn.execute("""INSERT INTO orders VALUES
            (%(order)s, %(customer)s, %(product)s, 1000, 'in_transit', now()-interval '2 days', NULL, now()),
            (%(other_order)s, %(other)s, %(product)s, 1000, 'in_transit', now()-interval '2 days', NULL, now())""", ids)
        conn.execute("""INSERT INTO payments VALUES
            (%(payment)s, %(order)s, 1000, 'successful', now()-interval '1 day', NULL),
            (%(failed)s, %(order)s, 1000, 'failed', now()-interval '1 day', NULL)""", ids)
        conn.execute("""INSERT INTO policies (policy_id, rule_code, title, body, embedding)
            VALUES (%(policy)s, %(policy)s, 'Test Policy', 'Test refund policy',
                    array_fill(0.1::real, ARRAY[384])::vector)""", ids)
        conn.execute("""INSERT INTO demo_sessions (session_id, customer_id)
            VALUES (%(session)s, %(customer)s), (%(session2)s, %(customer)s)""", ids)
        conn.execute("""INSERT INTO tickets (ticket_id, session_id, customer_id, complaint)
            VALUES (%(ticket)s, %(session)s, %(customer)s, 'Test complaint'),
                   (%(ticket2)s, %(session2)s, %(customer)s, 'Another complaint')""", ids)
        try:
            yield conn, ids
        finally:
            conn.rollback()


def propose(conn, ids, **changes):
    params = ids | {"kind": "refund", "amount": 1000} | changes
    return conn.execute("""INSERT INTO actions
        (ticket_id, session_id, customer_id, order_id, payment_id, policy_id, action_type, amount_paise, reason)
        VALUES (%(ticket)s, %(session)s, %(customer)s, %(order)s, %(payment)s,
                %(policy)s, %(kind)s, %(amount)s, 'Test action') RETURNING action_id""", params).fetchone()[0]


@pytest.mark.parametrize("query,error", [
    ("UPDATE orders SET amount_paise=0 WHERE order_id=%(order)s", CheckViolation),
    ("UPDATE orders SET delivered_at=now() WHERE order_id=%(order)s", CheckViolation),
    ("UPDATE payments SET amount_paise=999 WHERE payment_id=%(payment)s", ForeignKeyViolation),
    ("UPDATE payments SET refunded_at=now() WHERE payment_id=%(payment)s", CheckViolation),
    ("UPDATE tickets SET customer_id=%(other)s WHERE ticket_id=%(ticket)s", ForeignKeyViolation),
])
def test_schema_invalid_records(records, query, error):
    conn, ids = records
    with pytest.raises(error), conn.transaction():
        conn.execute(query, ids)


@pytest.mark.parametrize("field,value", [
    ("payment", "failed"), ("order", "other_order"), ("amount", 999), ("session", "session2")
])
def test_schema_invalid_refunds(records, field, value):
    conn, ids = records
    with pytest.raises(ForeignKeyViolation), conn.transaction():
        propose(conn, ids, **{field: ids.get(value, value)})


@pytest.mark.parametrize("kind", ["refund", "return"])
def test_schema_duplicate_actions(records, kind):
    conn, ids = records
    params = {} if kind == "refund" else {"kind": "return", "payment": None, "amount": None}
    first = propose(conn, ids, **params)
    with pytest.raises(UniqueViolation), conn.transaction():
        propose(conn, ids, **params)
    conn.execute("UPDATE actions SET status='rejected', decided_at=now() WHERE action_id=%s", (first,))
    second = propose(conn, ids, **params)
    with pytest.raises(CheckViolation), conn.transaction():
        conn.execute("UPDATE actions SET status='approved' WHERE action_id=%s", (second,))
    conn.execute("UPDATE actions SET status='approved', decided_at=now() WHERE action_id=%s", (second,))
    with pytest.raises(UniqueViolation), conn.transaction():
        propose(conn, ids, **params)
    propose(conn, ids, **(params | {"session": ids["session2"], "ticket": ids["ticket2"]}))