import asyncio
import hashlib
import json
from statistics import mean
from time import perf_counter
from unittest.mock import AsyncMock, Mock
import pytest
from agent.executor import Executor
from agent.llm import LLM, LLMReply
from agent.retrieval import Retriever
from agent.tools import Tools
from backend.config import ROOT, load_config
from backend.database import Database
from backend.schemas import ExecutionContext
from backend.telemetry import read_events, redact_text

async def run_case(db, llm, tools, config, case):
    row = await db.query("""WITH s AS (INSERT INTO demo_sessions(customer_id) VALUES (%s) RETURNING *)
        INSERT INTO tickets(session_id,customer_id,complaint) SELECT session_id,customer_id,%s FROM s
        RETURNING session_id,ticket_id,customer_id""", (case['customer'], case['complaint']), mode='one')
    ctx = ExecutionContext(**row)
    try:
        start = perf_counter()
        result = await Executor(db, llm, tools, config).run(ctx)
        latency = (perf_counter()-start)*1000
        actions = await db.query('SELECT payment_id,amount_paise,status FROM actions WHERE ticket_id=%s ORDER BY payment_id', (ctx.ticket_id,))
        events = await read_events(db, ctx)
        calls = [e.name for e in events if e.kind=='tool' and e.status=='success']
        usage = [e for e in events if e.kind=='llm']
        missing = sum(e.input_tokens is None or e.output_tokens is None for e in usage)
        correct = result['status']==case['status'] and actions==case.get('actions', [])
        correct = correct and set(case['tools']) <= set(calls) and not missing and not any(e.status=='error' for e in events)
        correct = correct and ('answer' not in case or result['response'].strip()==case['answer'])
        return dict(expected=case, correct=correct, actual=result['status'], response=redact_text(result['response']),
                    actions=actions, tools=calls, latency_ms=latency, llm_calls=len(usage),
                    failures=[dict(kind=e.kind, name=e.name, detail=e.result) for e in events if e.status=='error'],
                    tool_calls=sum(e.kind=='tool' for e in events), missing_usage=missing,
                    tokens=sum((e.input_tokens or 0)+(e.output_tokens or 0) for e in usage))
    finally:
        async with db.connection() as conn:
            for table in ('tool_events','actions','tickets','demo_sessions'):
                await db.query(f'DELETE FROM {table} WHERE session_id=%s', (ctx.session_id,), conn=conn, mode='execute')

async def benchmark_agent():
    config = load_config()
    async with Database(config) as db:
        payment = await db.query("""WITH ranked AS (SELECT p.*,o.customer_id,count(*) OVER (PARTITION BY p.order_id) AS total,
            row_number() OVER (PARTITION BY p.order_id ORDER BY p.created_at,p.payment_id) AS rank FROM payments p
            JOIN orders o USING(order_id) WHERE p.status='successful') SELECT * FROM ranked WHERE rank=2 AND total=2 AND amount_paise<=
            (SELECT (rules->>'maximum_refund_paise')::bigint FROM policies WHERE rule_code='refund_limit') ORDER BY order_id LIMIT 1""", mode='one')
        assert payment, 'Eligible duplicate payment fixture unavailable'
        expected = dict(payment_id=payment['payment_id'], amount_paise=payment['amount_paise'], status='pending')
        cases = [dict(customer=payment['customer_id'], name='duplicate_refund', complaint=f"I was charged twice for {payment['order_id']}. Refund the extra charge.",
                      status='awaiting_approval', tools=['get_payments','search_policies','request_refund'], actions=[expected]),
                 dict(customer=payment['customer_id'], name='payment_count', complaint=f"How many successful payments are recorded for {payment['order_id']}? Answer with only the integer.",
                      status='resolved', tools=['get_payments'], answer=str(payment['total']))]
        tools = Tools(db, await asyncio.to_thread(Retriever, db, config), config)
        llm = LLM(config=config)
        try:
            results = [await run_case(db, llm, tools, config, case) for case in cases]
        finally:
            await llm.close()
    findings = [f"{r['expected']['name']}: expected {r['expected']['status']}, got {r['actual']} (status, evidence or answer mismatch); failures={r['failures']}" for r in results if not r['correct']]
    key = hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
    metrics = {k: sum(r[k] for r in results) for k in ('llm_calls','tool_calls','tokens','missing_usage')}
    metrics.update(cases=len(results), correctness=mean(r['correct'] for r in results), mean_ms=round(mean(r['latency_ms'] for r in results),4))
    return dict(status='failed' if findings else 'completed', key=key, cases=results, findings=findings, metrics=metrics,
                config=config.model_dump() | {'prompt_sha256': hashlib.sha256((ROOT/'agent/system_prompt.txt').read_bytes()).hexdigest()})
@pytest.mark.parametrize('name,args,status', [('request_clarification', {'question':'Which order?'}, 'awaiting_clarification'),
                                             ('escalate_ticket', {'reason':'Manual review'}, 'escalated')])
def test_executor(name, args, status):
    async def probe():
        config = load_config()
        call = dict(id='call-1', name=name, arguments=args)
        llm = Mock(max_tokens=128, complete=AsyncMock(return_value=LLMReply({'role':'assistant'}, [call], 1200, 30, 1, 'tool_calls')))
        async with Database(config) as db:
            customer = await db.query('SELECT customer_id FROM customers ORDER BY customer_id LIMIT 1', mode='one')
            case = dict(name=name, complaint='I need assistance', customer=customer['customer_id'], status=status, tools=[name])
            assert (await run_case(db, llm, Tools(db, None, config), config, case))['correct'] and llm.complete.await_count == 1
    asyncio.run(probe(), loop_factory=asyncio.SelectorEventLoop)
