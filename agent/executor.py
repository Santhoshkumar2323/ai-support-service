import asyncio
import json
from time import perf_counter
from agent.llm import LLMError
from agent.policy_evidence import PolicyEvidence, REQUIRED
from backend.config import ROOT, load_config
from backend.telemetry import elapsed_ms, record_event
class Executor:
    def __init__(self, db, llm, tools, config=None):
        self.db, self.llm, self.tools = db, llm, tools
        self.settings = (config or load_config()).agent
        self.prompt = (ROOT / 'agent/system_prompt.txt').read_text(encoding='utf-8')
    async def _complete(self, context, messages):
        started, reply = perf_counter(), None
        try:
            reply = await self.llm.complete(messages, self.tools.definitions)
            return reply
        finally:
            await record_event(self.db, context, kind='llm', name='complete',
                status='success' if reply else 'error', duration_ms=elapsed_ms(started),
                input_tokens=reply.input_tokens if reply else None, output_tokens=reply.output_tokens if reply else None,
                result={'finish': reply.finish_reason, 'selected_tools': [c['name'] for c in reply.calls]} if reply else None)

    async def _investigate(self, context, complaint):
        messages = [{'role': 'system', 'content': self.prompt}, {'role': 'user', 'content': complaint}]
        calls, used, evidence = {}, 0, PolicyEvidence(self.tools, context)
        estimate = len(json.dumps([messages, self.tools.definitions], ensure_ascii=False).encode('utf-8'))
        for _ in range(self.settings.max_iterations):
            if used + estimate + self.llm.max_tokens > self.settings.max_total_tokens:
                break
            reply = await self._complete(context, messages)
            usage = (reply.input_tokens, reply.output_tokens)
            if None in usage or used + sum(usage) > self.settings.max_total_tokens:
                break
            used += sum(usage)
            if not reply.calls:
                return 'resolved', reply.message['content']
            call = reply.calls[0]
            key = (call['name'], json.dumps(call['arguments'], sort_keys=True))
            calls[key] = calls.get(key, 0) + 1
            if calls[key] > self.settings.max_repeated_calls:
                break
            result = await evidence.execute(call['name'], call['arguments'])
            if result.status == 'error':
                break
            if call['name'] in REQUIRED and result.status == 'success' and result.data.get('status') == 'pending':
                return 'awaiting_approval', 'A simulated proposal requires human approval.'
            if result.status == 'success' and call['name'] == 'request_clarification':
                return 'awaiting_clarification', result.data['question']
            if result.status == 'success' and call['name'] == 'escalate_ticket':
                return 'escalated', 'Your complaint requires human review.'
            messages += [reply.message, dict(role='tool', tool_call_id=call['id'], content=result.model_dump_json())]
            estimate = reply.input_tokens + len(json.dumps(messages[-2:], ensure_ascii=False).encode('utf-8'))
        return 'escalated', 'Investigation could not finish safely. Human review is required.'
    async def run(self, context):
        scope = (context.ticket_id, context.session_id, context.customer_id)
        ticket = await self.db.query('''UPDATE tickets SET status='running', updated_at=now()
            WHERE ticket_id=%s AND session_id=%s AND customer_id=%s AND status='open' RETURNING complaint''',
            scope, mode='one')
        if not ticket:
            raise ValueError('Ticket unavailable or already processed')
        status, response = 'escalated', 'Investigation interrupted. Human review is required.'
        started, failure = perf_counter(), {'failure_type': 'interrupted'}
        try:
            async with asyncio.timeout(self.settings.execution_timeout):
                status, response = await self._investigate(context, ticket['complaint'])
            failure = {}
        except Exception as exc:
            failure = {'failure_type': type(exc).__name__, 'failure_detail': str(exc) if isinstance(exc, LLMError) else None}
        finally:
            row = await self.db.query('''WITH p AS (SELECT EXISTS(SELECT 1 FROM actions
                WHERE ticket_id=%s AND status='pending') AS pending) UPDATE tickets
                SET status=CASE WHEN pending THEN 'awaiting_approval' ELSE %s END,
                    response=CASE WHEN pending THEN 'A simulated proposal requires human approval.' ELSE %s END,
                    updated_at=now() FROM p
                WHERE ticket_id=%s AND session_id=%s AND customer_id=%s AND status='running' RETURNING status,response''',
                (context.ticket_id, status, response, *scope), mode='one')
            await record_event(self.db, context, kind='agent', name='finish', status='error' if failure else 'success',
                duration_ms=elapsed_ms(started), result={'ticket_status': row['status'] if row else None, 'failure_type': None, **failure})
        return row
