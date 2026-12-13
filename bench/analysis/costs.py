"""What did the runs actually cost? Offline, from files the runner already wrote. No API calls.

Two independent sources per experiment folder:

1. Agent runs: every real agent run is stored once in ``<folder>/_agent_cache/<key>/meta.json`` (a
   run that was replayed from the cache is NOT stored again there, so nothing is double-counted).
   meta.json has ``usage`` (prompt / cached prompt / completion tokens) and ``cost_usd``, the
   harness's estimate at the price in bench/configs/models.yaml (it errs high: uncached prompt
   tokens are billed at the full prefill price, and the higher of two published prices is used).
2. Shard totals: ``<folder>/_shards/*.json`` record ``spent_usd`` per finished shard, which also
   covers non-agent calls the runner booked (when a cost cap was set).

    python -m bench.analysis.costs FOLDER [FOLDER ...]

Reports per folder: number of real agent runs, cost per run (mean / median / 90th percentile),
tokens per run, total estimated agent cost, the shard total, and runs whose cost is unknown.
Compare the totals with the Tinker billing dashboard once, to see how high the estimate runs.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path


def _q(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")


def folder_stats(folder: Path) -> dict:
    costs, prompt, cached, completion, models, unknown = [], [], [], [], Counter(), 0
    cache = folder / "_agent_cache"
    n = 0
    for meta_path in sorted(cache.glob("*/meta.json")) if cache.is_dir() else []:
        if ".tmp" in meta_path.parent.name:               # an interrupted cache write
            continue
        try:
            m = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        n += 1
        models[m.get("model") or (m.get("model_config") or {}).get("model") or "?"] += 1
        u = m.get("usage") or {}
        prompt.append(int(u.get("prompt_tokens") or 0))
        cached.append(int(u.get("cached_prompt_tokens") or 0))
        completion.append(int(u.get("completion_tokens") or 0))
        if m.get("cost_usd") is None:
            unknown += 1
        else:
            costs.append(float(m["cost_usd"]))
    shard_spent, shards = 0.0, 0
    for f in sorted((folder / "_shards").glob("*.json")) if (folder / "_shards").is_dir() else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        shards += 1
        shard_spent += float(s.get("spent_usd") or 0)
    return {"folder": str(folder), "agent_runs": n, "unknown_cost": unknown, "models": dict(models),
            "cost_mean": statistics.mean(costs) if costs else float("nan"),
            "cost_median": statistics.median(costs) if costs else float("nan"),
            "cost_p90": _q(costs, 0.9), "cost_total": sum(costs),
            "prompt_mean": statistics.mean(prompt) if prompt else 0,
            "cached_mean": statistics.mean(cached) if cached else 0,
            "completion_mean": statistics.mean(completion) if completion else 0,
            "shards": shards, "shard_spent": shard_spent}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.costs", description=__doc__.split("\n")[0])
    ap.add_argument("folders", nargs="+", type=Path)
    a = ap.parse_args(argv)
    rows = [folder_stats(f) for f in a.folders]
    print("| folder | real agent runs | cost/run mean | median | p90 | est. agent total | shard spent_usd (shards) "
          "| tokens/run: prompt (cached) / completion | cost unknown | models |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {Path(r['folder']).parent.name}/{Path(r['folder']).name} | {r['agent_runs']} | "
              f"${r['cost_mean']:.4f} | ${r['cost_median']:.4f} | ${r['cost_p90']:.4f} | ${r['cost_total']:.2f} | "
              f"${r['shard_spent']:.2f} ({r['shards']}) | {r['prompt_mean']:.0f} ({r['cached_mean']:.0f}) / "
              f"{r['completion_mean']:.0f} | {r['unknown_cost']} | {r['models']} |")
    allc = [r for r in rows if r["agent_runs"]]
    if allc:
        runs = sum(r["agent_runs"] - r["unknown_cost"] for r in allc)
        total = sum(r["cost_total"] for r in allc)
        print(f"\nAll folders: {sum(r['agent_runs'] for r in allc)} real agent runs, estimated ${total:.2f}, "
              f"mean ${total / runs:.4f} per run with a known cost." if runs else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
