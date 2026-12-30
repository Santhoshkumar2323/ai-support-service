import asyncio
from time import perf_counter
from unittest.mock import AsyncMock, Mock, patch
import httpx
import pytest
from agent.llm import LLMReply
from agent.policy_evidence import policy_codes
from backend.api import app
from scripts.api_checks import cleanup, create, investigate, stream
from scripts.api_benchmarks import checks, benchmark_api, benchmark_resolution

REFUND = 'I was charged twice for ORD-0001. Refund the extra charge.'
COUNT = 'How many successful payments are recorded for ORD-0001? Answer with only the integer.'

async def resolution(client, sessions, refund, decision='approved', *, measure_timing=True):
    path, other = await create(client, sessions), await create(client, sessions)
    assert (await client.post(path+'/tickets', json={'complaint':''})).status_code == 422, 'Invalid complaint accepted'
    ticket, rows, final, metrics = await investigate(client, path, REFUND if refund else COUNT, measure_timing=measure_timing)
    assert (await client.get(other+'/tickets/'+final['ticket_id']+'/events')).status_code == 404, 'Cross-session stream exposed'
    assert (await client.get(other+'/tickets/'+final['ticket_id'])).status_code == 404, 'Cross-session ticket exposed'
    assert (await client.get(ticket+'/events', headers={'Last-Event-ID':'bad'})).status_code == 400
    replay, _, _, _ = await stream(client, ticket+f"/events?after={rows[0]['event_id']}")
    assert [r['event_id'] for r in replay] == [r['event_id'] for r in rows[1:]], 'Replay mismatch'
    resumed, _, _, _ = await stream(client,ticket+'/events',headers={'Last-Event-ID':str(rows[-1]['event_id'])})
    assert not resumed, 'Last-Event-ID replay duplicated events'
    actions = (await client.get(path+'/actions')).json()
    assert not any(r['status']=='error' for r in rows), 'Execution event reported failure'
    assert any(r['name']=='get_payments' and r['status']=='success' for r in rows), 'Payment verification missing'
    if refund:
        assert final['status']=='awaiting_approval' and len(actions)==1, 'Expected one pending proposal'
        proposals = [r for r in rows if r['kind']=='tool' and r['name']=='request_refund' and r['status']=='success']
        assert len(proposals)==1, 'Refund execution evidence missing'
        codes = set().union(*(policy_codes(r['result']) for r in rows if r['kind']=='tool'
            and r['name']=='search_policies' and r['status']=='success' and r['event_id']<proposals[0]['event_id']))
        assert {'duplicate_payment','refund_limit'} <= codes, 'Required policy evidence missing before refund'
        a = actions[0]
        assert (a['payment_id'],a['amount_paise'],a['status'])==('PAY-0002',249900,'pending'), 'Wrong refund proposal'
        suffix = f"/actions/{a['action_id']}/decision"
        assert (await client.post(other+suffix,json={'decision':decision})).status_code==404
        started = perf_counter()
        response = await client.post(path+suffix,json={'decision':decision})
        assert response.status_code==200 and response.json()['status']==decision
        metrics['decision_ms'] = (perf_counter()-started)*1000
        assert (await client.post(path+suffix,json={'decision':decision})).status_code==409
        assert (await client.get(ticket)).json()['status']==('resolved' if decision=='approved' else 'escalated')
    else:
        assert final['status']=='resolved' and final['response'].strip()=='2' and not actions, 'Wrong payment count or unexpected action'
    return metrics

@pytest.mark.parametrize('decision', ['approved','rejected'])
def test_api(decision):
    async def probe():
        calls = [dict(id='1',name='get_payments',arguments={'order_id':'ORD-0001'}),
                 dict(id='2',name='search_policies',arguments={'query':'duplicate payment refund'}),
                 dict(id='3',name='request_refund',arguments={'order_id':'ORD-0001','payment_id':'PAY-0002'})]
        if decision == 'approved':
            calls.pop(1)
        replies = [LLMReply({'role':'assistant'},[c],1200,20,1,'tool_calls') for c in calls]
        llm = Mock(max_tokens=128, complete=AsyncMock(side_effect=replies), close=AsyncMock())
        sessions = []
        with patch('backend.api.LLM', return_value=llm):
            async with app.router.lifespan_context(app):
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                        assert all(c['correct'] for c in await checks(client))
                        await resolution(client,sessions,True,decision,measure_timing=False)
                        assert llm.complete.await_count == len(calls)
                finally:
                    await asyncio.gather(*app.state.tasks.values(),return_exceptions=True)
                    await cleanup(app.state.db,sessions)
    asyncio.run(probe(),loop_factory=asyncio.SelectorEventLoop)


async def benchmark_streaming():
    return await benchmark_resolution(resolution, False)


async def benchmark_end_to_end():
    return await benchmark_resolution(resolution, True)
