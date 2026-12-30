# Code structure and implementation

This document explains how the AI Customer Support Resolution Service is implemented, where its responsibilities are separated, and how a complaint moves through the system. It describes the final Batch 6 implementation (`terminal-proposal-v5`). For the project overview and architecture diagram, see [README.md](README.md); for measured results, see [BENCHMARKS.md](BENCHMARKS.md).

## 1. Repository structure

The tree below covers the principal implementation files and supporting directories, rather than every generated report or local development file.

```text
ai-support-service/
├── agent/
│   ├── executor.py
│   ├── llm.py
│   ├── retrieval.py
│   ├── tools.py
│   ├── policy_evidence.py
│   ├── system_prompt.txt
│   └── tool_definitions.json
├── backend/
│   ├── api.py
│   ├── api_data.py
│   ├── api_tickets.py
│   ├── api_actions.py
│   ├── streaming.py
│   ├── database.py
│   ├── actions.py
│   ├── telemetry.py
│   ├── schemas.py
│   ├── config.py
│   └── config_models.py
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── data/
│   ├── customers.csv
│   ├── products.csv
│   ├── orders.csv
│   ├── payments.csv
│   ├── policies.json
│   └── evaluations.json
├── scripts/
│   ├── evaluate.py
│   ├── api_checks.py
│   └── api_benchmarks.py
├── tests/
├── benchmarks/
│   └── history.jsonl
├── screenshots/
├── config.yaml
├── .env.example
├── .gitignore
├── README.md
├── CODE.md
└── BENCHMARKS.md
```

The project also uses Docker-based PostgreSQL initialization and dataset seeding scripts. Python runs locally; the browser assets are served by FastAPI without a separate frontend build system.

## 2. Backend responsibilities

| File | Responsibility |
|---|---|
| [`api.py`](backend/api.py) | Application entry point, FastAPI lifespan, shared component initialization, concurrency control, router registration and static frontend serving. |
| [`api_data.py`](backend/api_data.py) | Customer listing, session creation, dataset inspection, tool definitions and sanitized benchmark history. |
| [`api_tickets.py`](backend/api_tickets.py) | Complaint submission, asynchronous investigation tasks, scoped ticket queries and failure recovery. |
| [`api_actions.py`](backend/api_actions.py) | Session-specific approval queue, human decisions and ticket reconciliation. |
| [`streaming.py`](backend/streaming.py) | Server-Sent Events (SSE), event polling, cursor replay, heartbeats and completion notification. |
| [`database.py`](backend/database.py) | Asynchronous PostgreSQL connection pool, parameterized queries, pgvector registration and context-local SQL tracing. |
| [`actions.py`](backend/actions.py) | SQL-backed refund and return eligibility, proposal persistence and conditional approval/rejection updates. |
| [`telemetry.py`](backend/telemetry.py) | Execution-event persistence, timing utilities, event reading and sensitive-data redaction. |
| [`schemas.py`](backend/schemas.py) | Pydantic contracts for requests, execution context, tool results, action proposals and telemetry. |
| [`config.py`](backend/config.py) | Loads the YAML configuration and exposes the project root. |
| [`config_models.py`](backend/config_models.py) | Typed settings and validation of configuration values. |

### Startup and resource management

`python -m backend.api` starts Uvicorn on the configured loopback address. The FastAPI lifespan opens the database pool, initializes the retriever and LLM client, and creates a shared tool registry and executor. The embedding model is initialized outside the asynchronous event loop. Investigations run as tracked application tasks, with a semaphore limiting concurrent work. The LLM client and database pool are closed during shutdown.

`/health` checks database reachability and reports initialized components. It does not make a live inference request to Groq.

## 3. Agent implementation

| File | Responsibility |
|---|---|
| [`executor.py`](agent/executor.py) | Runs the bounded investigation loop, processes model-selected tools, handles terminal outcomes and persists ticket status. |
| [`llm.py`](agent/llm.py) | Groq client wrapper, native tool calling, response and argument parsing, timeouts and usage accounting. |
| [`retrieval.py`](agent/retrieval.py) | Local query embeddings, PostgreSQL keyword and vector searches, weighted rank fusion and ranked policy results. |
| [`tools.py`](agent/tools.py) | Tool registration, input validation, customer-scoped data access, dispatch, timeouts and tool execution telemetry. |
| [`policy_evidence.py`](agent/policy_evidence.py) | Per-investigation evidence tracking and mandatory policy retrieval before financial proposals. |
| [`system_prompt.txt`](agent/system_prompt.txt) | Investigation instructions and expected model behaviour. |
| [`tool_definitions.json`](agent/tool_definitions.json) | Native function schemas supplied to the model, also used for runtime argument validation and dashboard inspection. |

### Complaint execution lifecycle

1. The browser creates or resumes a customer session and submits a complaint. The API persists an `open` ticket, starts an investigation task and returns HTTP 202.
2. `Executor.run()` changes the ticket to `running` and initializes the conversation with the system prompt and complaint.
3. The LLM returns either a textual answer or a structured tool call. The LLM wrapper rejects invalid arguments, unknown tool identities, parallel calls and incomplete responses.
4. The executor dispatches the call through the policy evidence layer and tool registry. Tools validate arguments, verify the ticket context and execute customer-scoped queries or business actions.
5. Non-terminal results are returned to the model as tool messages. Configured iteration, token, timeout and repeated-call limits constrain the loop. Token preflight is an estimate; returned usage is checked against the budget.
6. The executor persists the outcome and final execution event. A successful pending financial proposal terminates inference immediately, without an additional model-generated answer.

The ticket may end as `resolved`, `awaiting_clarification`, `awaiting_approval` or `escalated`. On failure, the executor preserves any pending proposal and otherwise uses a safe escalation outcome. An informational answer is generated by the model; its wording is not independently verified against every tool result.

### Tool dispatch

| Tool | Implementation behaviour |
|---|---|
| `find_orders` | Lists orders belonging to the active customer, with an optional order identifier and bounded result count. |
| `get_order_details` | Retrieves a specific owned order and associated product information. |
| `get_payments` | Reads payment records for an owned order. |
| `search_policies` | Searches the shared policy corpus and returns ranked documents. |
| `request_refund` | Requests a database-validated duplicate-payment refund proposal. |
| `request_return` | Requests a database-validated product return proposal. |
| `request_clarification` | Returns a clarification signal and question, terminating the current investigation. |
| `escalate_ticket` | Returns an escalation signal for human review. |

The model chooses tools; it does not generate or execute arbitrary SQL. The tool layer owns the supported query templates and business operations.

## 4. Database and retrieval

PostgreSQL is the source of truth for customer records, policies and investigation state.

| Table | Stored information |
|---|---|
| `customers`, `products` | Synthetic customer and product records, including return-window information. |
| `orders`, `payments` | Customer purchases, delivery state and payment transactions. |
| `policies` | Policy text, rule codes, structured rule values, search documents and embeddings. |
| `demo_sessions` | Customer-scoped demonstration sessions. |
| `tickets` | Complaints, investigation status and recorded response. |
| `actions` | Pending, approved or rejected financial proposals. |
| `tool_events` | LLM, tool and agent execution records, including SQL traces and available token usage. |

Seeding loads the customer, product, order and payment CSVs and the policy JSON. FastEmbed generates policy embeddings from titles and bodies using `BAAI/bge-small-en-v1.5`; PostgreSQL stores the vectors through pgvector. Monetary amounts are represented as integer paise rather than floating-point rupees.

### Retrieval pipeline

- **Keyword:** PostgreSQL full-text search uses an English text query with flexible OR matching, ranked by `ts_rank_cd`.
- **Semantic:** FastEmbed generates a query vector locally; pgvector cosine distance ranks policies by similarity.
- **Hybrid:** The two candidate lists are merged using weighted Reciprocal Rank Fusion (RRF), avoiding direct addition of incomparable lexical and cosine scores.

The hybrid score is the sum of `weight / (rrf_constant + rank)` for each list in which a document occurs. Current defaults are 20 candidates per strategy, five returned results, an RRF constant of 60 and semantic weight of 2.0 (keyword weight is 1.0). Results expose the fusion score, component ranks and available component scores for inspection.

Embeddings and retrieval help select relevant evidence. They do not determine whether a financial action is eligible.

## 5. Policy enforcement and financial actions

`PolicyEvidence` tracks rule codes retrieved during the current investigation. Before a valid refund or return request is dispatched, it checks the corresponding required evidence:

| Action | Required rule codes |
|---|---|
| Refund | `duplicate_payment`, `refund_limit` |
| Return | `return_eligibility`, `return_window` |

Missing evidence triggers automatic policy searches. The gate records the requested action, required rules, retrieved rules and missing rules. If evidence remains incomplete, the financial action is not dispatched. Automatic retrieval is a runtime operation, not an additional LLM decision.

The business action engine independently checks eligibility against database records. Refunds require an excess successful payment and an amount within the configured database policy limit. Returns require a delivered order, a returnable product and a valid return window measured from delivery. Both operations check ownership and use conflict handling to prevent duplicate proposal insertion.

A successful proposal is stored as `pending`, and its ticket becomes `awaiting_approval`. The final executor stops after the first successful proposal per ticket. Approval or rejection is an explicit human API operation; an approved proposal resolves the ticket when no other action remains pending, while a rejected proposal leads to escalation after reconciliation. Decisions are persisted and cannot be applied twice to the same pending record.

No money is transferred and no external return request is submitted. The approval workflow is a simulation of controlled business authorization.

## 6. HTTP API and event streaming

All session-scoped routes below use `sid` for the session UUID, `tid` for the ticket UUID and `aid` for the action UUID. These are descriptive placeholders, not literal URL segments.

| Method | Route | Purpose |
|---|---|---|
| GET | `/health` | Database and application readiness |
| GET | `/api/customers` | Select a demonstration customer |
| GET | `/api/dataset` | Dataset counts |
| GET | `/api/tools` | Tool definitions |
| GET | `/api/benchmarks` | Historical benchmark runs |
| POST | `/api/sessions` | Create a customer session |
| GET | `/api/sessions/{sid}/data` | Inspect orders, payments and policies |
| POST | `/api/sessions/{sid}/tickets` | Submit a complaint |
| GET | `/api/sessions/{sid}/tickets` | List previous investigations |
| GET | `/api/sessions/{sid}/tickets/{tid}` | Read a ticket outcome |
| GET | `/api/sessions/{sid}/tickets/{tid}/events` | Stream and replay execution events |
| GET | `/api/sessions/{sid}/actions` | List proposals |
| POST | `/api/sessions/{sid}/actions/{aid}/decision` | Approve or reject a proposal |

FastAPI validates request bodies and identifiers. Session checks restrict ticket and action lookups; investigation submissions are rejected when concurrent capacity is exhausted. The API documentation is available at `/docs`.

### Telemetry and SSE

LLM events record inference duration, selected tools, completion status and available input/output tokens. Tool events record sanitized arguments, results, SQL templates and durations. Policy-gate and final agent events record evidence checks and the investigation outcome. SQL parameters and sensitive free-text fields are redacted in the execution inspector; redaction is not a guarantee against all sensitive content.

The SSE endpoint reads persisted events in ascending `event_id` order. It supports `after` and `Last-Event-ID` cursors, sends `status`, `execution`, `complete` and `stream_error` events, and emits heartbeats while waiting. The investigation is independent of the browser connection. Reopening a previous ticket can replay its execution history.

This is streaming of completed operations, not token-by-token model streaming. For live local benchmarks, a high-resolution `perf_counter_ns()` timestamp is attached at event emission and compared on the same host when received. That transport measurement excludes the time spent waiting for database polling.

## 7. Frontend

| File | Responsibility |
|---|---|
| [`index.html`](frontend/index.html) | Three dashboard views, complaint controls, dataset explorer, execution inspector, approval and benchmark containers. |
| [`styles.css`](frontend/styles.css) | Layout, responsive grids, state indicators, timeline and benchmark presentation. |
| [`app.js`](frontend/app.js) | HTTP requests, session restoration, EventSource connections, trace selection, metrics, action decisions and benchmark rendering. |

The frontend uses native HTML, CSS and JavaScript. It remembers the active session ID in browser local storage; the database remains authoritative for tickets and actions. The execution view derives counts and token totals from received events, while the approval view reads session-specific proposals. The engineering view compares actual benchmark archive entries instead of using hardcoded performance figures.

## 8. Configuration and evaluation

`config.yaml` centralizes operational settings for the database pool, embedding model, retrieval, LLM, agent, tools, API, streaming and benchmarks. `.env` supplies infrastructure settings and credentials, including `DATABASE_URL`, `GROQ_API_KEY`, `API_HOST` and `API_PORT`. `.env.example` is the shareable template; the real `.env` remains outside version control.

### Regression tests

| Test file | Main responsibility |
|---|---|
| `tests/test_database.py` | Seeded data integrity and database behaviour. |
| `tests/test_schemas.py` | Request, action and configuration validation. |
| `tests/test_retrieval.py` | Retrieval behaviour, rank fusion and retrieval evaluation. |
| `tests/test_llm.py` | LLM response contracts and standalone inference checks. |
| `tests/test_tools.py` | Tool validation, scoped queries and dispatch behaviour. |
| `tests/test_actions.py` | Financial eligibility, duplicate handling and decision operations. |
| `tests/test_executor.py` | Agent outcomes and live investigation evaluation. |
| `tests/test_policy_evidence.py` | Required evidence, automatic retrieval, failure handling and terminal proposals. |
| `tests/test_api.py` | HTTP integration, event replay, policy ordering, approval and rejection. |

Run the regression suite with `python -m pytest -q`. The final recorded local run passed 84 tests. Controlled LLM responses are used in integration tests so that runtime behaviour can be checked independently of provider variability.

### Benchmark implementation

- [`scripts/evaluate.py`](scripts/evaluate.py) selects a suite, executes its benchmark function and appends the result, configuration, findings and report location to `benchmarks/history.jsonl`. It also generates the individual Markdown report and updates `BENCHMARKS.md`.
- [`scripts/api_checks.py`](scripts/api_checks.py) provides HTTP session creation, SSE consumption, timing, cleanup and benchmark result aggregation.
- [`scripts/api_benchmarks.py`](scripts/api_benchmarks.py) defines API checks and live investigation benchmark orchestration. Successful API investigation benchmark sessions are cleaned up; failed sessions are retained for diagnosis.

A comparable baseline is the first completed run matching the suite's benchmark fingerprint and recorded environment. Failed runs remain in history. Eight suites have recorded measurements: retrieval, LLM, tools, actions, agent, API, streaming and end-to-end. The separate database, embeddings and security benchmark categories are not claimed as measured.

The retrieval evaluation uses 24 queries; the broader functional and adversarial dataset is not exhaustively evaluated. The live agent and end-to-end benchmarks are deliberately small scenario-based checks, not load tests.

## 9. Implementation boundaries

The service is designed for a local demonstration with synthetic records. Customer and session scoping are not production authentication. Approval updates and ticket reconciliation are separate database operations; durable job recovery after a process crash is not implemented. The policy gate protects dispatch through the agent executor, while direct internal action calls enforce their own SQL rules. Provider failures and inaccurate generated explanations remain possible.

These boundaries preserve the distinction between the demonstrated engineering implementation and a production customer support service.
