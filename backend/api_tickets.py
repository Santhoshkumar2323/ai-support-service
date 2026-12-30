import asyncio
import logging
from uuid import UUID
from fastapi import APIRouter, HTTPException, Request
from backend.api_data import get_session
from backend.schemas import ComplaintRequest, ExecutionContext
from backend.telemetry import redact_text

router = APIRouter(tags=['Investigations'])
logger = logging.getLogger(__name__)

async def get_ticket(db, session_id, ticket_id):
    row = await db.query('SELECT * FROM tickets WHERE session_id=%s AND ticket_id=%s',
                         (session_id, ticket_id), mode='one')
    if not row:
        raise HTTPException(404, 'Ticket unavailable')
    return row


def public_ticket(row):
    return {**row, 'complaint': redact_text(row['complaint']),
            'response': redact_text(row['response']) if row['response'] is not None else None}

async def investigate(state, context):
    try:
        await state.executor.run(context)
    except Exception as exc:
        logger.error('Investigation failed: %s', type(exc).__name__)
        try:
            await state.db.query('''WITH p AS (SELECT EXISTS(SELECT 1 FROM actions WHERE ticket_id=%s
                AND status='pending') AS pending) UPDATE tickets SET status=CASE WHEN pending
                THEN 'awaiting_approval' ELSE 'escalated' END, response=CASE WHEN pending
                THEN 'A simulated proposal requires human approval.' ELSE 'Human review is required.' END,
                updated_at=now() FROM p WHERE ticket_id=%s AND session_id=%s AND customer_id=%s
                AND status IN ('open','running')''', (context.ticket_id, context.ticket_id,
                context.session_id, context.customer_id), mode='execute')
        except Exception as recovery:
            logger.error('Ticket recovery failed: %s', type(recovery).__name__)
    finally:
        state.capacity.release()

@router.post('/sessions/{session_id}/tickets', status_code=202)
async def submit(session_id: UUID, body: ComplaintRequest, request: Request):
    state = request.app.state
    await get_session(state.db, session_id)
    if state.capacity.locked():
        raise HTTPException(429, 'Investigation capacity reached')
    await state.capacity.acquire()
    try:
        row = await state.db.query('''INSERT INTO tickets(session_id,customer_id,complaint)
            SELECT session_id,customer_id,%s FROM demo_sessions WHERE session_id=%s RETURNING *''',
            (body.complaint, session_id), mode='one')
        if not row:
            raise HTTPException(404, 'Session unavailable')
        context = ExecutionContext(**{k: row[k] for k in ('ticket_id','session_id','customer_id')})
        task = asyncio.create_task(investigate(state, context))
        state.tasks[context.ticket_id] = task
        task.add_done_callback(lambda done: state.tasks.pop(context.ticket_id, None))
    except BaseException:
        state.capacity.release()
        raise
    return public_ticket(row)

@router.get('/sessions/{session_id}/tickets')
async def tickets(session_id: UUID, request: Request):
    db = request.app.state.db
    await get_session(db, session_id)
    rows = await db.query('SELECT * FROM tickets WHERE session_id=%s ORDER BY created_at DESC', (session_id,))
    return [public_ticket(row) for row in rows]

@router.get('/sessions/{session_id}/tickets/{ticket_id}')
async def ticket(session_id: UUID, ticket_id: UUID, request: Request):
    return public_ticket(await get_ticket(request.app.state.db, session_id, ticket_id))
