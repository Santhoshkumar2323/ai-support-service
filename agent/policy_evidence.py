from time import perf_counter
from backend.schemas import ToolResult
from backend.telemetry import elapsed_ms, record_event

REQUIRED = {
    'request_refund': ('duplicate_payment', 'refund_limit'),
    'request_return': ('return_eligibility', 'return_window'),
}
QUERIES = {
    'duplicate_payment': 'Duplicate successful charges refund only excess successful payments',
    'refund_limit': 'Refund authorization limit maximum refund amount human approval',
    'return_eligibility': 'Product return eligibility delivered non-returnable products',
    'return_window': 'Return window days from delivery inclusive return deadline',
}


def policy_codes(data):
    if not isinstance(data, list):
        return set()
    return {row['rule_code'] for row in data if isinstance(row, dict)
            and isinstance(row.get('rule_code'), str) and row.get('policy_id')}


class PolicyEvidence:
    def __init__(self, tools, context):
        self.tools, self.context = tools, context
        self.codes = set()

    async def _search(self, args):
        result = await self.tools.execute(self.context, 'search_policies', args)
        if result.status == 'success':
            self.codes.update(policy_codes(result.data))
        return result

    async def execute(self, name, args):
        if name == 'search_policies':
            return await self._search(args)
        if name not in REQUIRED or not self.tools.validate(name, args):
            return await self.tools.execute(self.context, name, args)
        started = perf_counter()
        required = set(REQUIRED[name])
        automatic = []
        for code in REQUIRED[name]:
            if code not in self.codes:
                automatic.append(code)
                result = await self._search({'query': QUERIES[code]})
                if result.status != 'success':
                    break
        missing = required - self.codes
        await record_event(self.tools.db, self.context, kind='agent', name='policy_gate',
            status='blocked' if missing else 'success', duration_ms=elapsed_ms(started),
            result={'requested_tool': name, 'required_rules': sorted(required),
                    'retrieved_rules': sorted(required & self.codes),
                    'automatic_retrieval': automatic, 'missing_rules': sorted(missing)})
        if missing:
            return ToolResult(status='error', data={'code': 'policy_evidence_missing',
                                                    'missing_rules': sorted(missing)})
        return await self.tools.execute(self.context, name, args)
