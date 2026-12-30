from uuid import UUID
from fastapi import APIRouter, HTTPException, Request
from backend.actions import decide_action
from backend.api_data import get_session
from backend.schemas import DecisionRequest, ExecutionContext
from backend.telemetry import redact_text

router = APIRouter(tags=['Human approvals'])

@router.get('/sessions/{session_id}/actions')
async def actions(session_id: UUID, request: Request):
    db = request.app.state.db
    await get_session(db, session_id)
    rows = await db.query('''SELECT a.*,p.title AS policy_title FROM actions a JOIN policies p USING(policy_id)
        WHERE a.session_id=%s ORDER BY a.created_at DESC,a.action_id''', (session_id,))
    for row in rows:
        for key in ('reason','decision_reason'):
            if row[key] is not None:
                row[key] = redact_text(row[key])
    return rows

async def reconcile(db, context):
    return await db.query('''UPDATE tickets SET status=CASE WHEN EXISTS(SELECT 1 FROM actions
        WHERE ticket_id=%s AND status='rejected') THEN 'escalated' ELSE 'resolved' END,
        response=CASE WHEN EXISTS(SELECT 1 FROM actions WHERE ticket_id=%s AND status='rejected')
        THEN 'A proposal was rejected. Human review is required.' ELSE 'All proposals were approved in simulation.' END,
        updated_at=now() WHERE ticket_id=%s AND session_id=%s AND customer_id=%s AND status='awaiting_approval'
        AND NOT EXISTS(SELECT 1 FROM actions WHERE ticket_id=%s AND status='pending') RETURNING status,response''',
        (context.ticket_id, context.ticket_id, context.ticket_id, context.session_id,
         context.customer_id, context.ticket_id), mode='one')

@router.post('/sessions/{session_id}/actions/{action_id}/decision')
async def decision(session_id: UUID, action_id: UUID, body: DecisionRequest, request: Request):
    state = request.app.state
    async with state.decisions:
        row = await state.db.query('''SELECT a.ticket_id,a.session_id,a.customer_id,t.status AS ticket_status
            FROM actions a JOIN tickets t USING(ticket_id,session_id,customer_id)
            WHERE a.session_id=%s AND a.action_id=%s''', (session_id, action_id), mode='one')
        if not row:
            raise HTTPException(404, 'Action unavailable')
        if row.pop('ticket_status') != 'awaiting_approval':
            raise HTTPException(409, 'Ticket is not awaiting approval')
        context = ExecutionContext(**row)
        result = await decide_action(state.db, context, action_id, body)
        if result.status == 'error':
            raise HTTPException(503, 'Decision could not be verified; inspect action status')
        await reconcile(state.db, context)
        if result.status != 'success':
            raise HTTPException(409, 'Action is no longer pending')
        return result.data
