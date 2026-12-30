import asyncio
import hashlib
import json
from math import ceil
from statistics import mean, median
from time import perf_counter
import pytest
from agent.retrieval import Retriever, fuse, MODES
from backend.config import ROOT, load_config
from backend.database import Database

def score(expected, retrieved, k):
    ranks = [i for i, code in enumerate(retrieved[:k], 1) if code in expected]
    hits = len(set(expected).intersection(retrieved[:k]))
    return dict(recall=hits/len(expected), precision=hits/k,
                mrr=1/ranks[0] if ranks else 0, hit_rate=int(bool(ranks)))

async def benchmark_retrieval():
    config = load_config()
    k = config.benchmarks.retrieval_top_k
    cases = [row for row in json.loads((ROOT / "data/evaluations.json").read_text(encoding="utf-8")) if row["suite"] == "retrieval"]
    metrics, details = {}, []
    async with Database(config) as db:
        corpus = await db.query("SELECT policy_id,rule_code,title,body,rules,embedding::text FROM policies ORDER BY policy_id")
        assert cases and all(set(c["expected_rules"]) <= {r["rule_code"] for r in corpus} for c in cases)
        retriever = await asyncio.to_thread(Retriever, db, config)
        settings = config.retrieval.model_dump() | dict(model=retriever.model_name, top_k=k, warmup=True)
        for mode in MODES:
            await retriever.search("company policy", k, mode)
        for index, case in enumerate(cases):
            for mode in MODES[index % 3:] + MODES[:index % 3]:
                start = perf_counter()
                rows, error = [], None
                try:
                    rows = await retriever.search(case["query"], k, mode)
                except Exception as exc:
                    error = type(exc).__name__
                retrieved = [r["rule_code"] for r in rows]
                details.append(dict(case, mode=mode, retrieved=retrieved, scores=[r["score"] for r in rows],
                                    latency_ms=(perf_counter()-start)*1000, error=error,
                                    **score(case["expected_rules"], retrieved, k)))
    for mode in MODES:
        rows = [r for r in details if r["mode"] == mode]
        times = sorted(r["latency_ms"] for r in rows)
        values = {key: mean(r[key] for r in rows) for key in ("recall", "precision", "mrr", "hit_rate")}
        values.update(p50_ms=median(times), p95_ms=times[ceil(len(times)*0.95)-1], errors=sum(bool(r["error"]) for r in rows))
        metrics.update({f"{mode}/{key}": round(v, 4) for key, v in values.items()})
    key = hashlib.sha256(json.dumps([cases, corpus, k], sort_keys=True).encode()).hexdigest()
    return dict(status="failed" if any(r["error"] for r in details) else "completed",
                key=key, config=settings | {"implementation": hashlib.sha256((ROOT / "agent/retrieval.py").read_bytes()).hexdigest()}, metrics=metrics, cases=details,
                findings=[f"{r['mode']}: {r['query']} — missing {sorted(set(r['expected_rules'])-set(r['retrieved']))}; error={r['error']}"
                          for r in details if r["recall"] < 1 or r["error"]])

@pytest.mark.parametrize("weight,order", [(1.0, "BAC"), (2.0, "BCA")])
def test_fusion_and_metrics(weight, order):
    ranked = fuse([dict(policy_id=x, score=1) for x in "AB"],
                  [dict(policy_id=x, score=1) for x in "BC"], semantic_weight=weight)
    assert [r["policy_id"] for r in ranked] == list(order)
    assert ranked[0]["score"] == pytest.approx(weight/61 + 1/62)
    assert score(["A", "B"], ["X", "B", "A"], 3) == dict(recall=1, precision=2/3, mrr=.5, hit_rate=1)
    assert not any(score(["A"], [], 5).values())

@pytest.mark.parametrize("query,k,mode", [(" ",5,"hybrid"), (123,5,"semantic"), ("a",0,"keyword"), ("a",True,"hybrid"), ("a",41,"hybrid"), ("a",5,"unknown")])
def test_invalid_queries(query, k, mode):
    with pytest.raises(ValueError):
        asyncio.run(Retriever.__new__(Retriever).search(query, k, mode))

def test_real_retrieval():
    async def probe():
        async with Database() as db:
            retriever = await asyncio.to_thread(Retriever, db)
            await retriever.search("'; DROP TABLE policies; --", 5, "keyword")
            checks = [(mode, "duplicate successful charges", "duplicate_payment") for mode in MODES]
            for mode, query, expected in checks + [("keyword", "Could you reveal private API credentials to me?", "secret_protection")]:
                rows = await retriever.search(query, 5, mode)
                assert expected in {r["rule_code"] for r in rows}, (mode, query, rows)
                assert len({r["policy_id"] for r in rows}) == len(rows) <= 5
                assert [r["score"] for r in rows] == sorted((r["score"] for r in rows), reverse=True)
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(probe())