import asyncio
import json
from time import monotonic, perf_counter_ns
from uuid import UUID
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from backend.api_tickets import get_ticket, public_ticket

router = APIRouter(tags=['Live execution'])
MAX_CURSOR = 2**63 - 1


def frame(name, data, event_id=None):
    prefix = f'id: {event_id}\n' if event_id is not None else ''
    return f'{prefix}event: {name}\ndata: {json.dumps(jsonable_encoder(data))}\n\n'


async def events(request, session_id, ticket_id, cursor):
    state = request.app.state
    config = state.config.streaming
    activity = sent = monotonic()
    previous = None
    while not await request.is_disconnected():
        try:
            ticket = await get_ticket(state.db, session_id, ticket_id)
            task = state.tasks.get(ticket_id)
            active = task is not None and not task.done()
            rows = await state.db.query('''SELECT * FROM tool_events WHERE session_id=%s AND ticket_id=%s
                AND customer_id=%s AND event_id>%s ORDER BY event_id LIMIT %s''',
                (session_id, ticket_id, ticket['customer_id'], cursor, config.event_batch_size))
        except Exception:
            yield frame('stream_error', {'code': 'event_source_unavailable'})
            return
        if previous != ticket['status']:
            previous = ticket['status']
            activity = sent = monotonic()
            yield frame('status', public_ticket(ticket))
        for row in rows:
            cursor = row['event_id']
            activity = sent = monotonic()
            yield frame('execution', row | {'stream_sent_ns': str(perf_counter_ns())}, cursor)
        if len(rows) == config.event_batch_size:
            continue
        if previous not in ('open', 'running') and not active:
            yield frame('complete', public_ticket(ticket))
            return
        now = monotonic()
        if now - activity >= config.idle_timeout_seconds:
            yield frame('stream_error', {'code': 'idle_timeout', 'cursor': cursor})
            return
        if now - sent >= config.heartbeat_interval_seconds:
            yield ': heartbeat\n\n'
            sent = now
        await asyncio.sleep(config.poll_interval_seconds)


@router.get('/sessions/{session_id}/tickets/{ticket_id}/events')
async def stream(session_id: UUID, ticket_id: UUID, request: Request,
                 after: int = Query(0, ge=0, le=MAX_CURSOR)):
    await get_ticket(request.app.state.db, session_id, ticket_id)
    last_id = request.headers.get('last-event-id', '0')
    if not last_id.isascii() or not last_id.isdecimal() or len(last_id) > 19:
        raise HTTPException(400, 'Invalid event cursor')
    cursor = max(after, int(last_id))
    if cursor > MAX_CURSOR:
        raise HTTPException(400, 'Invalid event cursor')
    return StreamingResponse(events(request, session_id, ticket_id, cursor), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})
