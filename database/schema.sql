CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    price_paise BIGINT NOT NULL CHECK (price_paise > 0),
    return_window_days INTEGER NOT NULL CHECK (return_window_days >= 0)
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
    status TEXT NOT NULL CHECK (
        status IN ('delivered', 'in_transit', 'cancelled', 'payment_failed')
    ),
    ordered_at TIMESTAMPTZ NOT NULL,
    delivered_at TIMESTAMPTZ,
    expected_delivery_at TIMESTAMPTZ NOT NULL,
    CHECK (expected_delivery_at > ordered_at),
    CHECK (delivered_at > ordered_at),
    CHECK ((status = 'delivered') = (delivered_at IS NOT NULL)),
    UNIQUE (order_id, customer_id),
    UNIQUE (order_id, amount_paise)
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
    status TEXT NOT NULL CHECK (
        status IN ('successful', 'failed', 'refunded')
    ),
    created_at TIMESTAMPTZ NOT NULL,
    refunded_at TIMESTAMPTZ,
    CHECK ((status = 'refunded') = (refunded_at IS NOT NULL)),
    CHECK (refunded_at > created_at),
    FOREIGN KEY (order_id, amount_paise)
        REFERENCES orders(order_id, amount_paise),
    UNIQUE (payment_id, order_id, amount_paise, status)
);

CREATE TABLE IF NOT EXISTS policies (
    policy_id TEXT PRIMARY KEY,
    rule_code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    rules JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding VECTOR(384) NOT NULL,
    search_document TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('english'::regconfig, title || ' ' || body)
    ) STORED,
    CHECK (jsonb_typeof(rules) = 'object')
);

CREATE TABLE IF NOT EXISTS demo_sessions (
    session_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (session_id, customer_id)
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL,
    customer_id TEXT NOT NULL,
    complaint TEXT NOT NULL CHECK (length(trim(complaint)) > 0),
    status TEXT NOT NULL DEFAULT 'open' CHECK (
        status IN ('open', 'running', 'awaiting_clarification',
                   'awaiting_approval', 'resolved', 'escalated', 'failed')
    ),
    response TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (session_id, customer_id)
        REFERENCES demo_sessions(session_id, customer_id),
    UNIQUE (ticket_id, session_id, customer_id)
);

CREATE TABLE IF NOT EXISTS actions (
    action_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL,
    session_id UUID NOT NULL,
    customer_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    payment_id TEXT,
    policy_id TEXT NOT NULL REFERENCES policies(policy_id),
    action_type TEXT NOT NULL CHECK (action_type IN ('refund', 'return')),
    amount_paise BIGINT,
    required_payment_status TEXT GENERATED ALWAYS AS (
        CASE WHEN action_type = 'refund' THEN 'successful' ELSE NULL END
    ) STORED,
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'approved', 'rejected')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ,
    decision_reason TEXT,
    CHECK (
        (action_type = 'refund' AND payment_id IS NOT NULL
            AND amount_paise IS NOT NULL AND amount_paise > 0)
        OR
        (action_type = 'return' AND payment_id IS NULL
            AND amount_paise IS NULL)
    ),
    CHECK ((status = 'pending') = (decided_at IS NULL)),
    CHECK (decided_at >= created_at),
    FOREIGN KEY (ticket_id, session_id, customer_id)
        REFERENCES tickets(ticket_id, session_id, customer_id),
    FOREIGN KEY (order_id, customer_id)
        REFERENCES orders(order_id, customer_id),
    FOREIGN KEY (payment_id, order_id, amount_paise, required_payment_status)
        REFERENCES payments(payment_id, order_id, amount_paise, status)
);

CREATE TABLE IF NOT EXISTS tool_events (
    event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id UUID NOT NULL,
    session_id UUID NOT NULL,
    customer_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('llm', 'tool', 'agent')),
    name TEXT NOT NULL,
    arguments JSONB NOT NULL DEFAULT '{}'::jsonb,
    result JSONB,
    sql_trace JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL CHECK (status IN ('success', 'error', 'blocked')),
    duration_ms INTEGER NOT NULL CHECK (duration_ms >= 0),
    input_tokens INTEGER CHECK (input_tokens >= 0),
    output_tokens INTEGER CHECK (output_tokens >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(sql_trace) = 'array'),
    FOREIGN KEY (ticket_id, session_id, customer_id)
        REFERENCES tickets(ticket_id, session_id, customer_id)
);

CREATE INDEX IF NOT EXISTS idx_orders_customer
    ON orders(customer_id, ordered_at DESC);

CREATE INDEX IF NOT EXISTS idx_payments_order
    ON payments(order_id, created_at);

CREATE INDEX IF NOT EXISTS idx_policies_text
    ON policies USING GIN(search_document);

CREATE INDEX IF NOT EXISTS idx_policies_vector
    ON policies USING HNSW(embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS idx_tickets_session
    ON tickets(session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_actions_ticket
    ON actions(ticket_id);

CREATE INDEX IF NOT EXISTS idx_events_ticket
    ON tool_events(ticket_id, event_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_refund
    ON actions(session_id, payment_id)
    WHERE action_type = 'refund' AND status IN ('pending', 'approved');

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_return
    ON actions(session_id, order_id)
    WHERE action_type = 'return' AND status IN ('pending', 'approved');