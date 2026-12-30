from datetime import datetime
from backend.schemas import ActionProposal, DecisionRequest, ToolResult

FIELDS = "action_id, action_type, order_id, policy_id, payment_id, amount_paise, status"


def _outcome(row):
    if not row or not row.get("proposal"):
        reason = (row or {}).get("blocked") or "unavailable_or_duplicate"
        return ToolResult(status="blocked", data={"code": reason})
    proposal = ActionProposal.model_validate(row["proposal"])
    return ToolResult(status="success", data=proposal.model_dump(mode="json"))


async def _propose(db, context, order_id, kind, eligibility, params):
    row = await db.query(f"""
        WITH owned AS (
            SELECT o.*, t.ticket_id, t.session_id FROM orders o JOIN tickets t
              ON t.customer_id=o.customer_id
            WHERE t.ticket_id=%s AND t.session_id=%s AND t.customer_id=%s
              AND o.order_id=%s AND t.status IN ('open','running','awaiting_approval')
        ), candidate AS ({eligibility}), inserted AS (
            INSERT INTO actions (ticket_id, session_id, customer_id, order_id,
                payment_id, policy_id, action_type, amount_paise, reason)
            SELECT o.ticket_id, o.session_id, o.customer_id, o.order_id,
                c.payment_id, c.policy_id, %s, c.amount_paise, c.rule_code
            FROM owned o CROSS JOIN candidate c WHERE c.blocked IS NULL
            ON CONFLICT DO NOTHING RETURNING {FIELDS}
        ) SELECT row_to_json(i) AS proposal, c.blocked
          FROM candidate c LEFT JOIN inserted i ON true
    """, (context.ticket_id, context.session_id, context.customer_id,
          order_id, *params, kind), mode="one")
    return _outcome(row)


async def request_refund(db, context, order_id, payment_id):
    return await _propose(db, context, order_id, "refund", """
        SELECT p.payment_id, p.amount_paise, d.policy_id, d.rule_code,
            CASE WHEN p.payment_rank=1 OR (p.total >=
                (d.rules->>'minimum_successful_payments')::int) IS NOT TRUE
                THEN 'not_excess_payment'
                WHEN (p.amount_paise <= (l.rules->>'maximum_refund_paise')::bigint)
                    IS NOT TRUE THEN 'refund_limit' END AS blocked
        FROM (SELECT p.*, count(*) OVER () AS total,
                  row_number() OVER (ORDER BY p.created_at, p.payment_id) AS payment_rank
              FROM payments p JOIN owned o USING (order_id)
              WHERE p.status='successful') p
        CROSS JOIN policies d CROSS JOIN policies l
        WHERE p.payment_id=%s AND d.rule_code='duplicate_payment'
          AND l.rule_code='refund_limit'
    """, (payment_id,))


async def request_return(db, context, order_id, *, as_of: datetime | None = None):
    if as_of is not None and as_of.utcoffset() is None:
        raise ValueError("Return clock must include a timezone")
    return await _propose(db, context, order_id, "return", """
        SELECT NULL::text AS payment_id, NULL::bigint AS amount_paise,
            d.policy_id, d.rule_code, CASE WHEN o.status <> 'delivered' THEN 'not_delivered'
                WHEN p.return_window_days=0 THEN 'non_returnable'
                WHEN c.as_of < o.delivered_at OR c.as_of > o.delivered_at +
                    make_interval(days => p.return_window_days) THEN 'return_window' END AS blocked
        FROM owned o JOIN products p USING (product_id)
        CROSS JOIN policies d CROSS JOIN policies w
        CROSS JOIN (SELECT coalesce(%s::timestamptz, now()) AS as_of) c
        WHERE d.rule_code='return_eligibility' AND w.rule_code='return_window'
          AND w.rules @> '{"inclusive": true}'::jsonb
    """, (as_of,))


async def decide_action(db, context, action_id, decision: DecisionRequest):
    row = await db.query(f"""
        UPDATE actions SET status=%s, decided_at=now(), decision_reason=%s
        WHERE action_id=%s AND ticket_id=%s AND session_id=%s AND customer_id=%s
          AND status='pending' RETURNING {FIELDS}
    """, (decision.decision, decision.reason, action_id, context.ticket_id,
          context.session_id, context.customer_id), mode="one")
    return _outcome({"proposal": row})