import asyncio
import json
import re
from time import perf_counter
from pydantic_core import to_jsonable_python
from backend.actions import request_refund, request_return
from backend.config import ROOT, load_config
from backend.database import trace_queries
from backend.schemas import ToolResult
from backend.telemetry import elapsed_ms, record_event

class Tools:
    def __init__(self, db, retriever, config=None):
        self.db, self.retriever = db, retriever
        self.settings = (config or load_config()).tools
        self.definitions = json.loads((ROOT / "agent/tool_definitions.json").read_text(encoding="utf-8"))
        self.schemas = {t["function"]["name"]: t["function"]["parameters"] for t in self.definitions}

    def validate(self, name, args):
        schema = self.schemas[name]
        if not isinstance(args, dict) or not set(schema["required"]) <= args.keys() <= schema["properties"].keys():
            return False
        return all(
            type(v) is int and 1 <= v <= self.settings.max_order_search_limit if k == "limit"
            else isinstance(v, str) and bool(v.strip()) and len(v) <= self.settings.max_argument_length
            for k, v in args.items())

    async def _dispatch(self, context, name, args):
        order_id = args.get("order_id")
        if name in ("find_orders", "get_order_details"):
            rows = await self.db.query("""SELECT o.*,p.name AS product_name,p.return_window_days
                FROM orders o JOIN products p USING (product_id) WHERE o.customer_id=%s
                AND (%s::text IS NULL OR o.order_id=%s) ORDER BY o.ordered_at DESC,o.order_id LIMIT %s""", (context.customer_id, order_id, order_id, args.get("limit", self.settings.order_search_limit)))
            if name == "get_order_details" and not rows:
                return ToolResult(status="blocked", data={"code": "order_unavailable"})
            data = rows[0] if name == "get_order_details" else rows
        elif name == "get_payments":
            rows = await self.db.query("""SELECT p.* FROM orders o LEFT JOIN payments p USING (order_id)
                WHERE o.customer_id=%s AND o.order_id=%s ORDER BY p.created_at,p.payment_id""",
                (context.customer_id, order_id))
            if not rows:
                return ToolResult(status="blocked", data={"code": "order_unavailable"})
            data = [row for row in rows if row["payment_id"] is not None]
        elif name == "search_policies":
            data = await self.retriever.search(args["query"])
        elif name == "request_refund":
            return await request_refund(self.db, context, order_id, args["payment_id"])
        elif name == "request_return":
            return await request_return(self.db, context, order_id)
        elif name in ("request_clarification", "escalate_ticket"):
            data = {"signal": name, **args}
        else:
            return ToolResult(status="blocked", data={"code": "unsupported_tool"})
        return ToolResult(status="success", data=to_jsonable_python(data))

    async def execute(self, context, name, args):
        started = perf_counter()
        with trace_queries() as trace:
            owned = await self.db.query("SELECT status FROM tickets WHERE ticket_id=%s AND session_id=%s AND customer_id=%s",
                (context.ticket_id, context.session_id, context.customer_id), mode="one")
            if not owned:
                return ToolResult(status="blocked", data={"code": "ticket_unavailable"})
            known = isinstance(name, str) and name in self.schemas
            valid = known and self.validate(name, args)
            if not valid:
                result = ToolResult(status="blocked", data={"code": "invalid_tool_or_arguments"})
            elif owned["status"] not in ("open", "running", "awaiting_approval"):
                result = ToolResult(status="blocked", data={"code": "ticket_inactive"})
            else:
                try:
                    result = await asyncio.wait_for(self._dispatch(context, name, args), self.settings.execution_timeout)
                except Exception as exc:
                    code = "tool_timeout" if isinstance(exc, TimeoutError) else "tool_execution_failed"
                    result = ToolResult(status="error", data={"code": code, "exception_type": type(exc).__name__})
        audit_args = {k: v if k == 'limit' or (k in ('order_id', 'payment_id') and re.fullmatch(r'(ORD|PAY)-[0-9]{4}', v))
                      else '[redacted]' for k, v in args.items()} if valid else {'redacted': True}
        audit_result = {"signal": name} if result.status == "success" and name in ("request_clarification", "escalate_ticket") else result.data
        await record_event(self.db, context, kind="tool", name=name if known else "unknown_tool",
            status=result.status, duration_ms=elapsed_ms(started), arguments=audit_args, result=audit_result, sql_trace=trace)
        return result
