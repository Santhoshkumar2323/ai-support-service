# AI Customer Support Resolution Service

A locally hosted customer support application that investigates order, payment and return complaints using an LLM, database-backed tools and policy retrieval. Rather than answering from the complaint alone, the agent can inspect customer records, retrieve relevant policies and propose eligible actions. Financial proposals require human approval; refunds and returns are simulated, not executed against an external payment or logistics service.

The project focuses on tool-calling orchestration, hybrid retrieval, deterministic business rules, execution observability and measured improvements to agent performance.

## System architecture

```mermaid
flowchart TB
    UI["Browser dashboard · HTML, CSS, JavaScript"] <-->|HTTP| API["FastAPI · Uvicorn"]
    API -->|Submit ticket| EX["Agent executor · bounded investigation"]
    EX <-->|Native tool calling| LLM["Groq · openai/gpt-oss-20b"]
    EX --> GATE["Policy Evidence Gate · required rule codes"]
    GATE -->|Dispatch tools| TOOLS["Eight registered tools"]
    TOOLS --> LOOKUP["Order and payment queries"]
    TOOLS --> RAG["Policy retrieval · keyword, semantic, hybrid"]
    RAG <-->|Query embedding| EMB["FastEmbed · BGE-small-en-v1.5"]
    TOOLS --> ACTION["Refund and return business rules"]
    LOOKUP <--> DB[("PostgreSQL + pgvector")]
    RAG <-->|Full-text and vector search| DB
    ACTION -->|Persist pending proposal| DB
    EX -->|Ticket state and LLM events| DB
    GATE -->|Policy evidence events| DB
    TOOLS -->|Tool and SQL traces| DB
    UI -->|Human approval or rejection| API
    API --> DEC["Decision handling and ticket reconciliation"]
    DEC <--> DB
    DB -->|Read persisted execution events| SSE["SSE stream · cursor replay"]
    SSE -->|Live execution updates| UI
    ARCHIVE["Benchmark archive · history.jsonl"] --> API
```

FastAPI serves the dashboard and manages session-scoped tickets, investigations and approvals. The executor selects tools through native LLM function calling, subject to configurable iteration, token and execution limits. PostgreSQL stores customer records, authoritative policies, tickets, proposed actions and execution events. FastEmbed generates embeddings locally, while pgvector supports similarity search. Operational settings are centralized in YAML; infrastructure settings and credentials are supplied through environment variables.

## Agent capabilities

| Responsibility | Registered tools |
|---|---|
| Investigate orders | `find_orders`, `get_order_details` |
| Verify transactions | `get_payments` |
| Retrieve policy evidence | `search_policies` |
| Propose financial actions | `request_refund`, `request_return` |
| Handle incomplete or exceptional cases | `request_clarification`, `escalate_ticket` |

The seeded demonstration dataset contains **200 customers, 100 products, 1,000 orders, 1,200 payments and 40 policies**. Customer-scoped queries, validated tool arguments and database eligibility checks constrain the agent's actions independently of its generated text.

## Application showcase

### Live investigation

![Agent investigation with execution metrics and tool trace](screenshots/agent-investigation.png)

Submit a complaint, inspect the selected tools and view the recorded outcome alongside inference counts, token usage, SQL activity and investigation duration.

### Execution and retrieval evidence

![Raw execution inspector and retrieved policy evidence](screenshots/execution-inspector.png)

Inspect actual tool results, sanitized SQL traces and execution metadata. The policy evidence table exposes hybrid ranks, fusion scores, keyword ranks and semantic similarity. The displayed investigation also shows that a policy check can succeed while a duplicate or unavailable refund is blocked.

### Human approval

![Pending refund proposal in the approval dashboard](screenshots/human-approval.png)

A recorded ₹2,499 duplicate-payment refund proposal identifies the order, excess payment and applicable policy. A human can approve or reject it, with the decision persisted in PostgreSQL. The screenshots illustrate recorded investigations and proposals, not necessarily the same execution.

### Engineering benchmarks

![Autonomous agent benchmark comparison and experimental history](screenshots/benchmark-dashboard.png)

The dashboard reads stored experimental results rather than hardcoded metrics, retaining failed attempts and subsequent corrections.

## Engineering decisions

| Problem observed | Implementation decision |
|---|---|
| Keyword search missed paraphrased complaints. | Combine PostgreSQL full-text search and embedding similarity using weighted Reciprocal Rank Fusion (RRF). Compare all three retrieval strategies. |
| The model occasionally proposed a refund without retrieving policy evidence. | Enforce a Policy Evidence Gate that retrieves missing required rule codes before dispatching refunds or returns. Missing evidence prevents action execution. |
| An incomplete model response could occur after a valid proposal was already created. | End inference once a financial proposal is pending. Return the persisted approval requirement without another model call. |
| Execution was difficult to inspect and initial SSE timing was imprecise. | Persist LLM, tool, policy-gate and SQL telemetry; stream completed events with replay support and use a high-resolution performance counter for local transport measurements. |

## Benchmarks and testing

Recorded local experiments compared the initial successful baselines with subsequent implementations.

| Metric | Baseline | Latest | Observed change |
|---|---:|---:|---:|
| Hybrid Recall@5 | 83.33% | 87.50% | +4.17 percentage points |
| Hybrid P95 retrieval latency | 241.27 ms | 41.24 ms | 82.91% lower |
| Agent mean investigation latency | 3,358.23 ms | 1,185.59 ms | 64.70% lower |
| Agent total tokens | 10,897 | 6,562 | 39.78% fewer |
| Agent LLM requests | 7 | 5 | 28.57% fewer |
| End-to-end investigation latency | 3,413.14 ms | 1,536.58 ms | 54.98% lower |

The retrieval evaluation covers 24 queries. Hybrid achieved higher recall than semantic retrieval, but lower mean reciprocal rank (0.6576 versus 0.7639), so the improvement is a trade-off rather than a universal ranking gain.

**84 regression tests passed.** Latest recorded evaluations passed 17/17 tool cases, 15/15 business-action cases, 6/6 API cases, 2/2 live agent scenarios and 1/1 live end-to-end scenario. The agent comparison uses `diagnostics-v2` and `terminal-proposal-v5`; the end-to-end comparison uses `policy-gate-v4` and `terminal-proposal-v5`. Small live samples and variable provider latency limit generalization of these measurements.

See [BENCHMARKS.md](BENCHMARKS.md) for detailed results and experiment history.

## Scope and limitations

This is a local demonstration using synthetic data, not a production support or payment service. Session isolation is not a substitute for authenticated access control. SSE streams persisted execution events, not individual model tokens. Each ticket stops after its first successful financial proposal. Intermittent LLM failures remain possible, and generated explanations are not guaranteed to match every recorded action. The full functional and adversarial evaluation dataset has not been exhaustively evaluated.

## Running locally

With the Docker-hosted PostgreSQL database initialized and seeded, the Python 3.12 environment configured, dependencies installed and `.env` credentials supplied, run from the project root:

```bash
python -m backend.api
```

Open `http://127.0.0.1:8001` for the dashboard or `/docs` for the API documentation.

```bash
python -m pytest -q
```

For implementation structure and individual file responsibilities, see [CODE.md](CODE.md).
