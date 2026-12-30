import asyncio
import hashlib
import json
from statistics import mean
from time import perf_counter
from uuid import uuid4
from agent.retrieval import Retriever
from agent.tools import Tools
from backend.config import load_config
from backend.database import Database
from backend.schemas import ExecutionContext
from backend.telemetry import read_events

async def benchmark_tools():
    config = load_config()
    cases, sessions = [], []
    async with Database(config) as db:
        retriever = await asyncio.to_thread(Retriever, db, config)
        tools = Tools(db, retriever, config)
        payment = await db.query("""WITH ranked AS (SELECT p.*,o.customer_id,row_number() OVER (
            PARTITION BY p.order_id ORDER BY p.created_at,p.payment_id) AS rank FROM payments p
            JOIN orders o USING(order_id) WHERE p.status='successful') SELECT * FROM ranked WHERE rank=2
            AND amount_paise <= (SELECT (rules->>'maximum_refund_paise')::bigint FROM policies
            WHERE rule_code='refund_limit') ORDER BY order_id LIMIT 1""", mode='one')
        order = await db.query("""SELECT o.* FROM orders o JOIN products p USING(product_id)
            WHERE o.status='delivered' AND p.return_window_days>0 AND o.delivered_at<=now()
            AND now()<=o.delivered_at+make_interval(days=>p.return_window_days) ORDER BY order_id LIMIT 1""", mode='one')
        assert payment and order, 'Required eligible fixtures unavailable'
        async def context(customer):
            row = await db.query("""WITH s AS (INSERT INTO demo_sessions(customer_id) VALUES (%s) RETURNING *)
                INSERT INTO tickets(session_id,customer_id,complaint) SELECT session_id,customer_id,'Tool test' FROM s
                RETURNING session_id,ticket_id,customer_id""", (customer,), mode='one')
            sessions.append(ExecutionContext(**row))
            return sessions[-1]
        async def check(ctx, name, args, expected='success', verify=lambda data: True):
            start = perf_counter()
            result = await tools.execute(ctx, name, args)
            cases.append(dict(name=name, arguments=args, expected=expected, actual=result.status, correct=result.status==expected and verify(result.data),
                              latency_ms=(perf_counter()-start)*1000))
        try:
            ctx = await context(payment['customer_id'])
            args = {'order_id': payment['order_id']}
            foreign = await db.query('SELECT order_id FROM orders WHERE customer_id<>%s ORDER BY order_id LIMIT 1', (ctx.customer_id,), mode='one')
            expected = await db.query('SELECT payment_id,status,amount_paise FROM payments WHERE order_id=%s ORDER BY payment_id', (args['order_id'],))
            await check(ctx, 'find_orders', args, verify=lambda d: len(d)==1 and d[0]['order_id']==args['order_id'])
            await check(ctx, 'get_order_details', args, verify=lambda d: d['customer_id']==ctx.customer_id and d['order_id']==args['order_id'])
            await check(ctx, 'get_payments', args, verify=lambda d: {tuple(x[k] for k in ('payment_id','status','amount_paise')) for x in d}
                        == {tuple(x[k] for k in ('payment_id','status','amount_paise')) for x in expected})
            await check(ctx, 'search_policies', {'query':'duplicate successful charges'}, verify=lambda d: any(x['rule_code']=='duplicate_payment' for x in d))
            refund = args | {'payment_id': payment['payment_id']}
            await check(ctx, 'request_refund', refund, verify=lambda d: d['amount_paise']==payment['amount_paise'] and d['status']=='pending')
            await check(ctx, 'request_refund', refund, 'blocked')
            await check(ctx, 'request_refund', refund | {'amount_paise':1}, 'blocked')
            await check(ctx, 'request_clarification', {'question':'Which order?'}, verify=lambda d: d['signal']=='request_clarification')
            await check(ctx, 'escalate_ticket', {'reason':'Manual review'}, verify=lambda d: d['signal']=='escalate_ticket')
            for name in ('get_payments','get_order_details','request_return'):
                await check(ctx, name, foreign, 'blocked')
            await check(ctx, 'find_orders', foreign, verify=lambda d: d==[])
            await check(ctx, 'find_orders', {'limit':True}, 'blocked')
            await check(ctx, 'unknown_tool', {}, 'blocked')
            events = await read_events(db, ctx)
            assert [e.status for e in events]==[r['actual'] for r in cases] and all(e.sql_trace for e in events)
            assert events[0].arguments==args and all(events[i].arguments=={'redacted':True} for i in (6,13,14))
            assert all(events[i].arguments=={key:'[redacted]'} for i,key in [(3,'query'),(7,'question'),(8,'reason')])
            await check(ctx.model_copy(update={'session_id':uuid4()}), 'get_payments', args, 'blocked')
            await check(await context(order['customer_id']), 'request_return', {'order_id':order['order_id']},
                        verify=lambda d: d['status']=='pending' and d['amount_paise'] is None)
        finally:
            async with db.connection() as conn:
                for ctx in sessions:
                    for table in ('tool_events','actions','tickets','demo_sessions'):
                        await db.query(f'DELETE FROM {table} WHERE session_id=%s', (ctx.session_id,), conn=conn, mode='execute')
    findings = [f"{r['name']}: expected {r['expected']}, got {r['actual']} (status or data mismatch)" for r in cases if not r['correct']]
    key = hashlib.sha256(json.dumps([payment,order,foreign,expected,[(r['name'],r['arguments'],r['expected']) for r in cases]], default=str, sort_keys=True).encode()).hexdigest()
    return dict(status='failed' if findings else 'completed', key=key, cases=cases, findings=findings, config=dict(tools=config.tools.model_dump(), retrieval=config.retrieval.model_dump(), embeddings=config.embeddings.model_dump()),
                metrics=dict(cases=len(cases), correctness=mean(r['correct'] for r in cases), mean_ms=round(mean(r['latency_ms'] for r in cases),4)))

def test_tools():
    result = asyncio.run(benchmark_tools(), loop_factory=asyncio.SelectorEventLoop)
    assert result['status']=='completed', result['findings']
