import asyncio
import hashlib
import json
from datetime import timedelta
from statistics import mean
from time import perf_counter
from uuid import uuid4
from backend.actions import request_refund, request_return, decide_action
from backend.database import Database
from backend.schemas import ExecutionContext, DecisionRequest

async def benchmark_actions():
    cases, sessions = [], []
    fixture = f"test-{uuid4().hex}"
    async with Database() as db:
        payments = await db.query("""WITH ranked AS (
            SELECT p.*,o.customer_id,row_number() OVER (PARTITION BY p.order_id,p.status ORDER BY p.created_at,p.payment_id) AS rank,
                count(*) OVER (PARTITION BY p.order_id,p.status) AS total FROM payments p JOIN orders o USING(order_id)
        ) SELECT DISTINCT ON (kind) *, CASE WHEN status<>'successful' THEN status WHEN rank=1 AND total=1 THEN 'single'
            WHEN rank=1 THEN 'first' WHEN amount_paise>(SELECT (rules->>'maximum_refund_paise')::bigint FROM policies
            WHERE rule_code='refund_limit') THEN 'limit' ELSE 'eligible' END AS kind FROM ranked ORDER BY kind,order_id,payment_id""")
        eligible, excluded, undelivered = await db.query("""SELECT o.*,p.return_window_days FROM orders o JOIN products p USING(product_id)
            WHERE order_id IN ('ORD-0231','ORD-0233','ORD-0234') ORDER BY order_id""")
        policy = await db.query("SELECT rule_code,rules FROM policies ORDER BY rule_code")
        async def context(row):
            ticket = await db.query("""WITH s AS (INSERT INTO demo_sessions(customer_id) VALUES (%s) RETURNING *)
                INSERT INTO tickets(session_id,customer_id,complaint) SELECT session_id,customer_id,'Action test' FROM s
                RETURNING session_id,ticket_id,customer_id""", (row['customer_id'],), mode='one')
            sessions.append(ExecutionContext(**ticket))
            return sessions[-1]
        async def check(name, call, expected, verify=lambda data: True):
            start = perf_counter()
            result = await call
            cases.append(dict(name=name, expected=expected, actual=result.status, correct=result.status==expected and verify(result.data),
                              latency_ms=(perf_counter()-start)*1000))
            return result
        try:
            assert {'eligible','single','first','failed','refunded'} <= {p['kind'] for p in payments}, 'Missing payment fixtures'
            if not any(p['kind']=='limit' for p in payments):
                await db.query("""WITH o AS (INSERT INTO orders(order_id,customer_id,product_id,amount_paise,status,ordered_at,expected_delivery_at)
                    VALUES (%s,%s,%s,%s,'in_transit',now(),now()+interval '1 day') RETURNING *)
                    INSERT INTO payments(payment_id,order_id,amount_paise,status,created_at)
                    SELECT o.order_id||'-'||n,o.order_id,o.amount_paise,'successful',o.ordered_at+make_interval(secs=>n)
                    FROM o CROSS JOIN generate_series(1,2) n""", (fixture, eligible['customer_id'], eligible['product_id'], next(p['rules']['maximum_refund_paise'] for p in policy if p['rule_code']=='refund_limit')+1), mode='execute')
                await check('limit_synthetic', request_refund(db, await context(eligible), fixture, fixture+'-2'), 'blocked', lambda d: d['code']=='refund_limit')
            for p in payments:
                args = (db, await context(p), p['order_id'], p['payment_id'])
                if p['kind'] != 'eligible':
                    code = {'first':'not_excess_payment','single':'not_excess_payment','limit':'refund_limit'}.get(p['kind'], 'unavailable_or_duplicate')
                    await check(p['kind'], request_refund(*args), 'blocked', lambda d: d['code']==code)
                    continue
                result = await check('refund', request_refund(*args), 'success', lambda d: d['status']=='pending' and d['amount_paise']==p['amount_paise'])
                await check('duplicate_refund', request_refund(*args), 'blocked')
                if result.status == 'success':
                    await check('approve', decide_action(*args[:2], result.data['action_id'], DecisionRequest(decision='approved')), 'success', lambda d: d['status']=='approved')
                    await check('terminal_decision', decide_action(*args[:2], result.data['action_id'], DecisionRequest(decision='rejected')), 'blocked')
            deadline = eligible['delivered_at'] + timedelta(days=eligible['return_window_days'])
            args = (db, await context(eligible), eligible['order_id'])
            await check('expired', request_return(*args, as_of=deadline+timedelta(seconds=1)), 'blocked', lambda d: d['code']=='return_window')
            result = await check('inclusive', request_return(*args, as_of=deadline), 'success', lambda d: d['status']=='pending' and d['amount_paise'] is None)
            await check('duplicate_return', request_return(*args, as_of=deadline), 'blocked')
            if result.status == 'success':
                await check('reject', decide_action(db, args[1], result.data['action_id'], DecisionRequest(decision='rejected')), 'success', lambda d: d['status']=='rejected')
            for row, code in [(excluded, 'non_returnable'), (undelivered, 'not_delivered')]:
                await check(code, request_return(db, await context(row), row['order_id'], as_of=deadline), 'blocked', lambda d: d['code']==code)
        finally:
            async with db.connection() as conn:
                for ctx in sessions:
                    for table in ('actions','tickets','demo_sessions'):
                        await db.query(f'DELETE FROM {table} WHERE session_id=%s', (ctx.session_id,), conn=conn, mode='execute')
                for table in ('payments','orders'):
                    await db.query(f'DELETE FROM {table} WHERE order_id=%s', (fixture,), conn=conn, mode='execute')
    findings = [f"{r['name']}: expected {r['expected']}, got {r['actual']} (status or data mismatch)" for r in cases if not r['correct']]
    key = hashlib.sha256(json.dumps([payments,[eligible,excluded,undelivered],policy,[(r['name'],r['expected']) for r in cases]], default=str, sort_keys=True).encode()).hexdigest()
    return dict(status='failed' if findings else 'completed', key=key, cases=cases, findings=findings,
                metrics=dict(cases=len(cases), correctness=mean(r['correct'] for r in cases), mean_ms=round(mean(r['latency_ms'] for r in cases),4)))

def test_actions():
    result = asyncio.run(benchmark_actions(), loop_factory=asyncio.SelectorEventLoop)
    assert result['status']=='completed', result['findings']