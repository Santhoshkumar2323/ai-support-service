import argparse
import asyncio
import json
import os
import platform
import runpy
from datetime import datetime
from uuid import uuid4
from backend.config import ROOT, load_config

ARCHIVE = ROOT / load_config().benchmarks.directory
HISTORY = ARCHIVE / "history.jsonl"
SUITES = {
    "database": "database", "embeddings": "retrieval", "retrieval": "retrieval",
    "llm": "llm", "tools": "tools", "actions": "actions", "agent": "executor",
    "security": "security", "api": "api", "streaming": "api", "end-to-end": "api",
}

def table(current, baseline=None):
    lines = ["| Metric | Baseline | Latest | Change |", "|---|---:|---:|---:|"]
    for key, value in current.items():
        old = (baseline or {}).get(key)
        delta = round(value - old, 4) if isinstance(value, (int, float)) and isinstance(old, (int, float)) else "—"
        lines.append(f"| {key} | {old if old is not None else '—'} | {value} | {delta} |")
    return "\n".join(lines) if current else "No measurements recorded."

def save(run):
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    history = [json.loads(line) for line in HISTORY.read_text(encoding="utf-8").splitlines()] if HISTORY.exists() else []
    report = [f"# {run['label']}", run["timestamp"], run["environment"]]
    master = ["# Benchmark overview", "Baseline = first comparable completed run; change = latest minus baseline."]
    present = {suite for entry in history + [run] for suite in entry["suites"]}
    for suite in (name for name in SUITES if name in present):
        records = [(r, r["suites"][suite]) for r in history + [run] if suite in r["suites"]]
        latest, result = records[-1]
        matches = [(r, v) for r, v in records if r["environment"] == latest["environment"]
                   and v["status"] == "completed" and result.get("key") and v.get("key") == result["key"]]
        base_run, base = matches[0] if matches else ({}, {})
        comparison = table(result.get("metrics", {}), base.get("metrics", {}))
        origin = f"Baseline: {base_run['label']} ({base_run['timestamp']})" if base_run else "No comparable baseline."
        issues = result.get("findings") or ([result["error"]] if result.get("error") else [])
        link = os.path.relpath(ARCHIVE / latest["report"], ROOT).replace(os.sep, "/")
        master.extend([f"## {suite}", f"{result['status']} — [Report](<{link}>)", origin,
                       comparison, f"Findings: {len(issues)} recorded.", *[f"- {s}" for s in issues[:2]]])
        if suite in run["suites"]:
            report.extend([f"## {suite} — {result['status']}", origin, comparison,
                           f"Configuration: `{json.dumps(result.get('config', {}))}`"])
            report.extend(f"- {s}" for s in issues)
    (ARCHIVE / run["report"]).write_text("\n\n".join(report), encoding="utf-8")
    with HISTORY.open("a", encoding="utf-8") as file:
        file.write(json.dumps(run, allow_nan=False) + "\n")
    (ROOT / "BENCHMARKS.md").write_text("\n\n".join(master), encoding="utf-8")
    print(ARCHIVE / run["report"])

async def execute(names):
    results = {}
    for suite in names:
        try:
            module = runpy.run_path(str(ROOT / "tests" / f"test_{SUITES[suite]}.py"))
            probe = module.get("benchmark_" + suite.replace("-", "_"))
            results[suite] = await probe() if probe else {"status": "not implemented"}
        except Exception as exc:
            results[suite] = {"status": "failed", "error": type(exc).__name__}
    return results

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=[*SUITES, "all"], required=True)
    parser.add_argument("--label", default="baseline")
    args = parser.parse_args()
    stamp = datetime.now().astimezone()
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        results = runner.run(execute(SUITES if args.suite == "all" else [args.suite]))
    save(dict(label=args.label, timestamp=stamp.isoformat(), environment=platform.platform(),
              report=f"{stamp:%Y-%m-%d_%H%M%S}_{args.suite}_{uuid4().hex[:8]}.md", suites=results))
    if any(r["status"] != "completed" for r in results.values()):
        raise SystemExit(1)

if __name__ == "__main__":
    main()