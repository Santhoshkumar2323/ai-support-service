import hashlib
import json
import os
from statistics import mean
from time import perf_counter_ns, perf_counter
from uuid import UUID
import httpx
from dotenv import load_dotenv
from backend.config import ROOT

def live_client(config):
    load_dotenv(ROOT / '.env')
    if os.environ['API_HOST'] != '127.0.0.1':
        raise ValueError('Benchmark must use the local demo server')
    timeout = config.agent.execution_timeout + config.streaming.idle_timeout_seconds + config.database.pool_timeout
    return httpx.AsyncClient(base_url=f"http://127.0.0.1:{int(os.environ['API_PORT'])}", timeout=timeout)


async def cleanup(db, sessions):
    async with db.connection() as conn:
        for session in sessions:
            for table in ('tool_events', 'actions', 'tickets', 'demo_sessions'):
                await db.query(f'DELETE FROM {table} WHERE session_id=%s', (UUID(session),), conn=conn, mode='execute')


async def create(client, sessions):
    response = await client.post('/api/sessions', json={'customer_id': 'C-001'})
    assert response.status_code == 201, 'Session creation failed'
    sessions.append(response.json()['session_id'])
    return f'/api/sessions/{sessions[-1]}'


async def stream(client, url, headers=None, *, measure_timing=False):
    started, rows, complete, first, lag = perf_counter(), [], None, None, []
    async with client.stream('GET', url, headers=headers) as response:
        assert response.status_code == 200 and response.headers['content-type'].startswith('text/event-stream')
        name = None
        async for line in response.aiter_lines():
            if line.startswith('event: '):
                name = line[7:]
            if not line.startswith('data: '):
                continue
            value = json.loads(line[6:])
            if name == 'execution':
                rows.append(value)
                if measure_timing:
                    first = first if first is not None else (perf_counter() - started) * 1000
                    lag.append((perf_counter_ns() - int(value['stream_sent_ns'])) / 1_000_000)
            elif name == 'complete':
                complete = value
            elif name == 'stream_error':
                raise AssertionError('Server reported stream error')
    assert complete is not None, 'No completion event'
    return rows, complete, first, lag


async def investigate(client, path, complaint, *, measure_timing=True):
    started = perf_counter()
    response = await client.post(f'{path}/tickets', json={'complaint': complaint})
    assert response.status_code == 202, 'Complaint submission failed'
    ticket = f"{path}/tickets/{response.json()['ticket_id']}"
    rows, final, first, lag = await stream(client, ticket + '/events', measure_timing=measure_timing)
    ids = [row['event_id'] for row in rows]
    assert ids and ids == sorted(set(ids)) and rows[-1]['kind'] == 'agent', 'Event order or final event invalid'
    metrics = dict(investigation_ms=(perf_counter()-started)*1000, events=len(rows),
                   llm_calls=sum(r['kind']=='llm' for r in rows), tool_calls=sum(r['kind']=='tool' for r in rows))
    if measure_timing:
        assert first is not None and len(lag) == len(rows) and all(x >= 0 for x in lag), 'Invalid monotonic event timing'
        metrics.update(first_event_ms=first, mean_transport_ms=mean(lag))
    return ticket, rows, final, metrics


def report(config, suite, cases):
    findings = [c['name'] + ': ' + c.get('failure', 'unexpected outcome') for c in cases if not c['correct']]
    metrics = {k: round(mean(c['metrics'][k] for c in cases if k in c['metrics']), 4)
               for k in sorted({k for c in cases for k in c['metrics']})}
    metrics.update(cases=len(cases), correctness=mean(c['correct'] for c in cases))
    key = hashlib.sha256(json.dumps([suite, [c['name'] for c in cases], {'api':'v1','streaming':'v3','end-to-end':'v4'}[suite]]).encode()).hexdigest()
    return dict(status='failed' if findings else 'completed', key=key, cases=cases,
                findings=findings, config=config.model_dump(), metrics=metrics)
