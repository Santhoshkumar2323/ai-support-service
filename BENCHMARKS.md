# Benchmark overview

Baseline = first comparable completed run; change = latest minus baseline.

## retrieval

completed — [Report](<benchmarks/2026-12-30_165122_retrieval_0222ce8c.md>)

Baseline: baseline-v1 (2026-12-30T15:41:08.215483+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| keyword/recall | 0.0 | 0.5208 | 0.5208 |
| keyword/precision | 0.0 | 0.1083 | 0.1083 |
| keyword/mrr | 0 | 0.4375 | 0.4375 |
| keyword/hit_rate | 0 | 0.5417 | 0.5417 |
| keyword/p50_ms | 27.2392 | 7.1076 | -20.1316 |
| keyword/p95_ms | 114.2289 | 26.9124 | -87.3165 |
| keyword/errors | 0 | 0 | 0 |
| semantic/recall | 0.8333 | 0.8333 | 0.0 |
| semantic/precision | 0.175 | 0.175 | 0.0 |
| semantic/mrr | 0.7639 | 0.7639 | 0.0 |
| semantic/hit_rate | 0.875 | 0.875 | 0.0 |
| semantic/p50_ms | 85.9604 | 19.3307 | -66.6297 |
| semantic/p95_ms | 193.5266 | 44.3853 | -149.1413 |
| semantic/errors | 0 | 0 | 0 |
| hybrid/recall | 0.8333 | 0.875 | 0.0417 |
| hybrid/precision | 0.175 | 0.1833 | 0.0083 |
| hybrid/mrr | 0.7639 | 0.6576 | -0.1063 |
| hybrid/hit_rate | 0.875 | 0.9167 | 0.0417 |
| hybrid/p50_ms | 114.3306 | 26.3538 | -87.9768 |
| hybrid/p95_ms | 241.2665 | 41.2415 | -200.025 |
| hybrid/errors | 0 | 0 | 0 |

Findings: 21 recorded.

- keyword: Money left my account twice for the same purchase. — missing ['duplicate_payment']; error=None

- keyword: The first transaction was declined but the second worked. — missing ['payment_retry']; error=None

## llm

completed — [Report](<benchmarks/2026-12-30_165131_llm_71e80614.md>)

Baseline: baseline-v1 (2026-12-30T15:41:33.126849+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| correct_call | 1 | 1 | 0 |
| grounded_response | 1 | 1 | 0 |
| errors | 0 | 0 | 0 |
| completed_requests | 2 | 2 | 0 |
| latency_ms | 1321.77 | 1315.04 | -6.73 |
| input_tokens | 356 | 356 | 0 |
| output_tokens | 86 | 86 | 0 |

Findings: 0 recorded.

## tools

completed — [Report](<benchmarks/2026-12-30_173501_tools_0ebf9f3f.md>)

Baseline: baseline-v1 (2026-12-30T17:35:01.664721+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| cases | 17 | 17 | 0 |
| correctness | 1 | 1 | 0 |
| mean_ms | 19.9031 | 19.9031 | 0.0 |

Findings: 0 recorded.

## actions

completed — [Report](<benchmarks/2026-12-30_173456_actions_8d39d075.md>)

Baseline: baseline-v1 (2026-12-30T17:34:56.380604+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| cases | 15 | 15 | 0 |
| correctness | 1 | 1 | 0 |
| mean_ms | 11.6821 | 11.6821 | 0.0 |

Findings: 0 recorded.

## agent

completed — [Report](<benchmarks/2026-12-30_201004_agent_488dadc5.md>)

Baseline: diagnostics-v2 (2026-12-30T18:16:22.731713+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| llm_calls | 7 | 5 | -2 |
| tool_calls | 5 | 6 | 1 |
| tokens | 10897 | 6562 | -4335 |
| missing_usage | 0 | 0 | 0 |
| cases | 2 | 2 | 0 |
| correctness | 1 | 1 | 0 |
| mean_ms | 3358.2285 | 1185.5863 | -2172.6422 |

Findings: 0 recorded.

## api

completed — [Report](<benchmarks/2026-12-30_194001_api_d8524fe5.md>)

Baseline: baseline-v1 (2026-12-30T19:40:01.095368+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| latency_ms | 83.9649 | 83.9649 | 0.0 |
| cases | 6 | 6 | 0 |
| correctness | 1 | 1 | 0 |

Findings: 0 recorded.

## streaming

completed — [Report](<benchmarks/2026-12-30_194354_streaming_d3f247dc.md>)

Baseline: clock-precision-v3 (2026-12-30T19:43:54.104502+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| events | 4 | 4 | 0 |
| first_event_ms | 1171.3651 | 1171.3651 | 0.0 |
| investigation_ms | 1724.964 | 1724.964 | 0.0 |
| llm_calls | 2 | 2 | 0 |
| mean_transport_ms | 0.7421 | 0.7421 | 0.0 |
| tool_calls | 1 | 1 | 0 |
| cases | 1 | 1 | 0 |
| correctness | 1 | 1 | 0 |

Findings: 0 recorded.

## end-to-end

completed — [Report](<benchmarks/2026-12-30_201034_end-to-end_b5e86021.md>)

Baseline: policy-gate-v4 (2026-12-30T20:02:58.245634+05:30)

| Metric | Baseline | Latest | Change |
|---|---:|---:|---:|
| decision_ms | 27.524 | 27.0254 | -0.4986 |
| events | 11 | 10 | -1 |
| first_event_ms | 1229.7444 | 734.8007 | -494.9437 |
| investigation_ms | 3413.1428 | 1536.5794 | -1876.5634 |
| llm_calls | 5 | 3 | -2 |
| mean_transport_ms | 0.7621 | 0.5215 | -0.2406 |
| tool_calls | 4 | 5 | 1 |
| cases | 1 | 1 | 0 |
| correctness | 1 | 1 | 0 |

Findings: 0 recorded.