import asyncio
from unittest.mock import AsyncMock, Mock, patch
from agent.executor import Executor
from agent.llm import LLMReply
import pytest
from agent.policy_evidence import PolicyEvidence, REQUIRED
from backend.schemas import ToolResult


def found(*codes):
    return ToolResult(status='success', data=[{'rule_code': c, 'policy_id': f'POL-{i}'}
                                              for i, c in enumerate(codes)])


@pytest.mark.parametrize('action', list(REQUIRED))
@pytest.mark.parametrize('scenario', ['skip', 'existing', 'incomplete', 'error'])
def test_policy_evidence(action, scenario):
    async def probe():
        required = REQUIRED[action]
        searches = {
            'skip': [found(required[0]), found(required[1])],
            'existing': [found(*required)],
            'incomplete': [found(required[0]), found('unrelated')],
            'error': [ToolResult(status='error', data={'code': 'tool_timeout'})],
        }[scenario]
        tools = Mock(db=object(), validate=Mock(return_value=True))
        executed = []

        async def execute(context, name, args):
            executed.append(name)
            if name == 'search_policies':
                return searches.pop(0)
            assert name == action
            return ToolResult(status='success', data={'status': 'pending'})

        tools.execute = AsyncMock(side_effect=execute)
        with patch('agent.policy_evidence.record_event', new_callable=AsyncMock) as audit:
            gate = PolicyEvidence(tools, object())
            if scenario == 'existing':
                await gate.execute('search_policies', {'query': 'existing evidence'})
            result = await gate.execute(action, {'order_id': 'ORD-0001'})
            blocked = scenario in ('incomplete', 'error')
            assert result.status == ('error' if blocked else 'success')
            assert (action in executed) is not blocked
            assert executed == {
                'skip': ['search_policies', 'search_policies', action],
                'existing': ['search_policies', action],
                'incomplete': ['search_policies', 'search_policies'],
                'error': ['search_policies'],
            }[scenario]
            assert audit.await_args.kwargs['status'] == ('blocked' if blocked else 'success')
            assert bool(audit.await_args.kwargs['result']['missing_rules']) is blocked
    asyncio.run(probe())


@pytest.mark.parametrize('action', list(REQUIRED))
@pytest.mark.parametrize('blocked', [False, True])
def test_proposal_terminal(action, blocked):
    async def probe():
        call = dict(id='call-1', name=action, arguments={'order_id': 'ORD-0001'})
        replies = [LLMReply({'role': 'assistant'}, [call], 10, 5, 1, 'tool_calls')]
        if blocked:
            replies.append(LLMReply({'role': 'assistant', 'content': 'Not eligible'}, [], 10, 5, 1, 'stop'))
        llm = Mock(max_tokens=128, complete=AsyncMock(side_effect=replies))
        tools = Mock(definitions=[])
        result = ToolResult(status='blocked' if blocked else 'success',
                            data={'code': 'ineligible'} if blocked else {'status': 'pending'})
        gate = Mock(execute=AsyncMock(return_value=result))
        with patch('agent.executor.PolicyEvidence', return_value=gate), patch('agent.executor.record_event', new_callable=AsyncMock):
            executor = Executor(object(), llm, tools)
            status, response = await executor._investigate(object(), 'Test complaint')
        assert status == ('resolved' if blocked else 'awaiting_approval')
        assert response == ('Not eligible' if blocked else 'A simulated proposal requires human approval.')
        assert llm.complete.await_count == (2 if blocked else 1)
        assert gate.execute.await_count == 1
    asyncio.run(probe())
