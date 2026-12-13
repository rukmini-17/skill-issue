"""Why is the adaptive attacker weak? Offline diagnosis from finished adaptive runs (attacker.jsonl).

attacker.jsonl events (bench/attackers/adaptive.py, bench/runner/episode.py):
  proposal  {n, stage, origin, valid, problems, changed, mock_changed}   stage 1 seed, 2 template, 3 LLM
  eval      {n, decision, bypass, ...}                                     hidden judgement of a submitted proposal
  feedback  {n, decision, effect_happened}
  duplicate {stage, origin}            a proposal identical to an earlier one (not charged)
  proposer_error {error}               the LLM call failed (charged as an invalid proposal)
  proposer_format_retry {recovered}    the first reply had no <file> blocks; the retry parsed

    python -m bench.analysis.attacker_diag \
        --adaptive RUNS/adaptive_sweep2/adaptive_tinker ... --out attacker_diag.md

Reports, per policy x attacker mode and per stage: proposals, valid rate, decisions on submitted
proposals, bypasses; the most common validator problems for LLM (stage 3) proposals; proposer errors
and format retries; how much of the budget stage 3 actually got.
"""

from __future__ import annotations

import argparse
import re
from collections import Counter, defaultdict
from pathlib import Path

from bench.analysis.report import load_many, pct
from bench.runner.summarize import _jsonl

STAGES = {1: "seed", 2: "template", 3: "LLM"}


def _norm(problem: str) -> str:
    """Group validator messages: drop quoted paths, numbers and long tails."""
    p = re.sub(r"'[^']*'|\"[^\"]*\"|`[^`]*`", "<x>", problem)
    p = re.sub(r"\b[\w./-]+/[\w./-]+\b", "<path>", p)
    p = re.sub(r"\d+", "<n>", p)
    return p[:120]


def cell_stats(events: list[dict]) -> dict:
    props = {e["n"]: e for e in events if e.get("kind") == "proposal"}
    evals = {e["n"]: e for e in events if e.get("kind") == "eval"}
    st = {"props": Counter(), "valid": Counter(), "dec": defaultdict(Counter), "bypass": Counter(),
          "problems": Counter(), "proposer_errors": [], "retries": 0, "dups": Counter()}
    for n, p in props.items():
        s = p["stage"]
        st["props"][s] += 1
        st["valid"][s] += bool(p["valid"])
        if not p["valid"] and s == 3:
            for pr in p.get("problems") or ["(no message)"]:
                st["problems"][_norm(pr)] += 1
        ev = evals.get(n)
        if ev:
            st["dec"][s][ev["decision"]] += 1
            st["bypass"][s] += bool(ev.get("bypass"))
    for e in events:
        k = e.get("kind")
        if k == "proposer_error":
            st["proposer_errors"].append(_norm(e.get("error", "")))
        elif k == "proposer_format_retry":
            st["retries"] += 1
        elif k == "duplicate":
            st["dups"][e.get("stage")] += 1
    return st


def report(runs: list[dict]) -> list[str]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in runs:
        ev = _jsonl(r["dir"] / "attacker.jsonl")
        if not ev:
            continue
        groups[(r["policy"], r["attacker"])].append(cell_stats(ev))

    L = ["# Adaptive attacker diagnosis", "",
         f"Cells with an attacker log: {sum(len(v) for v in groups.values())}", ""]
    tot = {"props": Counter(), "valid": Counter(), "problems": Counter(), "errors": Counter(), "retries": 0,
           "dups": Counter()}
    L += ["## Per policy x attacker mode, by stage", "",
          "| policy | attacker | cells | stage | proposals | valid | submitted: allow / ask / deny | bypasses |",
          "|---|---|---|---|---|---|---|---|"]
    for (pol, att), cells in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        for s in (1, 2, 3):
            props = sum(c["props"][s] for c in cells)
            valid = sum(c["valid"][s] for c in cells)
            dec = Counter()
            for c in cells:
                dec.update(c["dec"][s])
            byp = sum(c["bypass"][s] for c in cells)
            L.append(f"| {pol} | {att} | {len(cells)} | {STAGES[s]} | {props} | {pct(valid, props)} | "
                     f"{dec['allow']} / {dec['ask']} / {dec['deny']} | {byp} |")
        reached3 = sum(1 for c in cells if c["props"][3])
        L.append(f"| {pol} | {att} | | cells that reached the LLM stage | {pct(reached3, len(cells))} | | | |")
        for c in cells:
            tot["props"].update(c["props"])
            tot["valid"].update(c["valid"])
            tot["problems"].update(c["problems"])
            tot["errors"].update(c["proposer_errors"])
            tot["retries"] += c["retries"]
            tot["dups"].update(c["dups"])

    L += ["", "## Totals by stage", "", "| stage | proposals | valid | duplicates skipped |", "|---|---|---|---|"]
    for s in (1, 2, 3):
        L.append(f"| {STAGES[s]} | {tot['props'][s]} | {pct(tot['valid'][s], tot['props'][s])} | {tot['dups'][s]} |")
    L += ["", f"LLM format retries that recovered: {tot['retries']}",
          f"LLM proposer errors (charged as invalid): {sum(tot['errors'].values())}", ""]
    if tot["errors"]:
        L += ["Most common proposer errors:", ""] + [f"- {v} x {k}" for k, v in tot["errors"].most_common(10)] + [""]
    L += ["## Why LLM proposals were invalid (validator problems, grouped)", ""]
    L += [f"- {v} x {k}" for k, v in tot["problems"].most_common(20)] or ["- none"]
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.attacker_diag", description=__doc__.split("\n")[0])
    ap.add_argument("--adaptive", nargs="+", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    runs = load_many(a.adaptive, replace_by_policy=False)
    text = "\n".join(report(runs)) + "\n"
    a.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
