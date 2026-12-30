from time import perf_counter
from backend.config import load_config
from backend.database import Database
from scripts.api_checks import cleanup, live_client, report


async def checks(client):
    predicates = {
        '/health': lambda r: r.json()['database']=='reachable',
        '/api/dataset': lambda r: all(r.json()[k]>0 for k in ('customers','orders','payments','policies')),
        '/api/tools': lambda r: len(r.json())==8,
        '/api/customers': lambda r: any(c['customer_id']=='C-001' for c in r.json()),
        '/api/benchmarks': lambda r: isinstance(r.json()['runs'], list),
        '/': lambda r: 'Support Resolution Service' in r.text,
    }
    cases = []
    for path, validate in predicates.items():
        started = perf_counter()
        response = await client.get(path)
        elapsed = (perf_counter()-started)*1000
        try:
            correct = response.status_code==200 and bool(validate(response))
        except (KeyError, TypeError, ValueError):
            correct = False
        cases.append(dict(name=path, correct=correct, actual=response.status_code,
                          metrics={'latency_ms':elapsed}, failure='HTTP status or payload mismatch'))
    return cases


async def benchmark_api():
    config = load_config()
    async with live_client(config) as client:
        cases = await checks(client)
    return report(config,'api',cases)


async def benchmark_resolution(probe, refund):
    config = load_config()
    suite = 'end-to-end' if refund else 'streaming'
    name = 'duplicate_refund_approval' if refund else 'payment_count_stream_replay'
    sessions = []
    async with live_client(config) as client:
        try:
            metrics = await probe(client,sessions,refund)
            case = dict(name=name,correct=True,metrics=metrics)
        except Exception as exc:
            failure = str(exc) if isinstance(exc, AssertionError) and str(exc) else type(exc).__name__
            case = dict(name=name,correct=False,metrics={},failure=failure,retained_sessions=sessions)
    if case['correct']:
        async with Database(config) as db:
            await cleanup(db,sessions)
    return report(config,suite,[case])
