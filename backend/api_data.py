import asyncio
import json
from uuid import UUID
from fastapi import APIRouter, HTTPException, Request
from backend.config import ROOT
from backend.schemas import SessionCreate
from backend.telemetry import SENSITIVE, redact_text, sanitize

router = APIRouter(tags=['Data and benchmarks'])

async def get_session(db, session_id):
    row = await db.query('SELECT * FROM demo_sessions WHERE session_id=%s', (session_id,), mode='one')
    if not row:
        raise HTTPException(404, 'Session unavailable')
    return row

@router.get('/customers')
async def customers(request: Request):
    return await request.app.state.db.query('SELECT customer_id,name FROM customers ORDER BY customer_id')

@router.post('/sessions', status_code=201)
async def create_session(body: SessionCreate, request: Request):
    row = await request.app.state.db.query('''INSERT INTO demo_sessions(customer_id)
        SELECT customer_id FROM customers WHERE customer_id=%s RETURNING *''', (body.customer_id,), mode='one')
    if not row:
        raise HTTPException(404, 'Customer unavailable')
    return row

@router.get('/sessions/{session_id}/data')
async def dataset(session_id: UUID, request: Request):
    db = request.app.state.db
    session = await get_session(db, session_id)
    customer = (session['customer_id'],)
    orders = await db.query('''SELECT o.*,p.name AS product_name,p.return_window_days FROM orders o
        JOIN products p USING(product_id) WHERE o.customer_id=%s ORDER BY o.ordered_at DESC''', customer)
    payments = await db.query('''SELECT p.* FROM payments p JOIN orders o USING(order_id)
        WHERE o.customer_id=%s ORDER BY p.created_at,p.payment_id''', customer)
    policies = await db.query('SELECT policy_id,rule_code,title,body,rules FROM policies ORDER BY policy_id')
    return {'session': session, 'orders': orders, 'payments': payments, 'policies': policies}

@router.get('/dataset')
async def counts(request: Request):
    db = request.app.state.db
    row = await db.query('''SELECT (SELECT count(*) FROM customers) AS customers,
        (SELECT count(*) FROM products) AS products,(SELECT count(*) FROM orders) AS orders,
        (SELECT count(*) FROM payments) AS payments,(SELECT count(*) FROM policies) AS policies''', mode='one')
    return {**row, 'tools': len(request.app.state.tools.definitions)}

@router.get('/tools')
async def tools(request: Request):
    return request.app.state.tools.definitions


def archive_value(value):
    numeric = {'errors','input_tokens','output_tokens','tokens','max_output_tokens','max_total_tokens','grounded_response'}
    if isinstance(value, dict):
        return {redact_text(k): v if type(v) in (int, float) and k.split('/')[-1] in numeric
                else '[redacted]' if any(s in k.lower().replace('-', '_') for s in SENSITIVE)
                else archive_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [archive_value(v) for v in value]
    return sanitize(value)


def history(path):
    if not path.exists():
        return []
    runs = [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    if any(not isinstance(run['suites'], dict) for run in runs):
        raise ValueError('Invalid benchmark archive')
    return archive_value(runs)

@router.get('/benchmarks')
async def benchmarks(request: Request):
    path = ROOT / request.app.state.config.benchmarks.directory / 'history.jsonl'
    try:
        return {'runs': await asyncio.to_thread(history, path)}
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, 'Benchmark archive unavailable or invalid') from None
