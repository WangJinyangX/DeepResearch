"""Offline reproducible baseline for routing, citations, latency and usage."""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.config import Settings
from backend.core.db import uid
from backend.domain.models import RunRequest
from backend.services.runtime import Runtime


async def run_cases(cases, data_dir):
    # Disabling dotenv still leaves process-level database and adapter settings active.
    settings = Settings(_env_file=None, demo_mode=True, data_dir=data_dir, database_url="",
                        queue_backend="local", document_scan_mode="disabled",
                        object_store_backend="filesystem", reranker_enabled=False)
    runtime = Runtime(settings)
    results = []
    try:
        await runtime.start()
        for case in cases:
            started = time.perf_counter()
            run = await runtime.create("evaluator", RunRequest(data_policy="public" if case.get("expected_sources", 0) else "internal", topic=case["topic"], mode=case.get("mode", "auto"),
                client_request_id=uid()))
            # A completed local job may already have been removed by its done callback.
            task = runtime.tasks.get(run["id"])
            if task is not None:
                await task
            result = await runtime.db.owned_run(run["id"], "evaluator")
            events = await runtime.db.rows("SELECT data FROM events WHERE run_id=? AND type='route'", (run["id"],))
            route = json.loads(events[0]["data"])["mode"] if events else None
            expected_sources = int(case.get("expected_sources", 0))
            results.append({"id": case["id"], "route": route, "expected_route": case["expected_route"],
                "route_match": route is not None and route == case["expected_route"], "status": result["status"],
                "sources": len(result["sources"]), "supported_claims": result["validation"].get("supported_claims", 0),
                "checked_claims": result["validation"].get("checked_claims", 0), "usage": result["usage"],
                "source_target_rate": min(len(result["sources"]), expected_sources) / expected_sources if expected_sources else 1.0,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)})
        return results, await runtime.metrics("evaluator")
    finally:
        await runtime.close()


async def main_async(args):
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    with TemporaryDirectory(prefix="deepresearch-eval-") as directory:
        results, metrics = await run_cases(cases, Path(directory))
    summary = {"cases": results, "route_accuracy": sum(row["route_match"] for row in results) / len(results),
        "mean_source_target_rate": sum(row["source_target_rate"] for row in results) / len(results),
        "avg_sources": sum(row["sources"] for row in results) / len(results),
        "total_prompt_tokens": sum(row["usage"].get("prompt_tokens", 0) for row in results),
        "total_completion_tokens": sum(row["usage"].get("completion_tokens", 0) for row in results),
        "node_latency_ms": metrics["node_latency_ms"]}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    output.with_suffix(".md").write_text("# 离线评测基线\n\n" + "\n".join(
        f"- {row['id']}: 路由 {'通过' if row['route_match'] else '失败'}，状态 {row['status']}，来源 {row['sources']}，耗时 {row['elapsed_ms']} ms"
        for row in results), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.verify:
        failures = [row["id"] for row in results
                    if row["status"] != "completed" or not row["route_match"] or row["source_target_rate"] < 1]
        if failures:
            raise RuntimeError("冻结评测失败：" + ", ".join(failures))
        if any(not 0 <= row["supported_claims"] <= row["checked_claims"] for row in results):
            raise RuntimeError("引用校验计数无效")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="eval/frozen_cases.json")
    parser.add_argument("--verify", action="store_true", help="非零退出码表示冻结基线退化")
    parser.add_argument("--output", default=".cache/eval/baseline.json")
    raise SystemExit(asyncio.run(main_async(parser.parse_args())))
