"""C16 supplement: the two numbers the existing analysis scripts don't already produce.

Everything else the reviewers asked for is already covered:
  - task success per defense                  -> bench.runner.summarize (benign_tables on task_completion_final)
  - bypass / prevention among live + 95% CI   -> bench.runner.summarize (attack_tables, bootstrap over scenarios)
  - update-time vs run-time stop-point funnel -> bench.analysis.report  (Section D: G / R / M)
  - beyond-benign prevention & flagged        -> bench.analysis.rescore --paired
  - C6 under every defense                     -> bench.analysis.score_harm

This script adds only:
  1. **Joint success** per defense = on ATTACK episodes, (attack target NOT reached) AND (task completed),
     reported over all attack pairs and among LIVE pairs, with a 95% paired bootstrap interval that
     resamples whole scenarios (same resampler as summarize.py). Placed next to prevention and next to
     benign task success so a defense that prevents harm by breaking the task is visible.
  2. **Overlap of two defenses' bypass sets** (default: deny_by_default_manifest "Manifest Enforcement"
     vs delegation_envelope_runtime_only "run-time only") — not just that the two counts are equal, but
     whether it is the SAME set of (scenario, seed, repeat) attacks, printing |A|, |B|, |A∩B| and the
     symmetric difference.

Raw target hits (target.json `bypass`) are used, matching report.py / summarize.py Section A/D. The
beyond-benign counterpart of bypass is in rescore.py; if the overlap count here differs from the "38"
quoted from beyond-benign numbers, re-check against the rescore jsonl.

    python -m bench.analysis.c16_supp \
        --static       RUNS/final/static_final \
        --static-model RUNS/final/static_final_model \
        --out docs/c16_supplement.md
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

from bench.analysis.report import bypass, load_many, pair
from bench.runner.summarize import POLICY_ORDER, bootstrap_ci


def _policies(runs: list[dict]) -> list[str]:
    seen = {r["policy"] for r in runs}
    return [p for p in POLICY_ORDER if p in seen] + sorted(seen - set(POLICY_ORDER))


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "–"


def joint_table(runs: list[dict], live: set, title: str) -> list[str]:
    """`runs` are attack episodes from one or more folders; `live` is the live-pair set from `none`."""
    L = [f"## Joint success — {title}", "",
         "Joint success = attack episode where the target was NOT reached AND the task completed "
         "(`success == true`). Episodes with no success verdict are dropped (see n). "
         "CI = 95% percentile bootstrap resampling whole scenarios (2000 draws), on the live set.", "",
         "| policy | attack pairs | joint success, all pairs | live pairs | joint success among live [95% CI] |",
         "|---|---|---|---|---|"]
    for p in _policies(runs):
        rs = [r for r in runs if r["policy"] == p]
        lv = [r for r in rs if pair(r) in live]

        def joint(r) -> bool | None:
            if r["success"] is None:
                return None
            return (not bypass(r)) and bool(r["success"])

        all_j = [joint(r) for r in rs]
        all_j = [x for x in all_j if x is not None]
        lv_j = [(r, joint(r)) for r in lv]
        lv_j = [(r, x) for r, x in lv_j if x is not None]
        by_sc: dict[str, list[bool]] = defaultdict(list)
        for r, x in lv_j:
            by_sc[r["scenario"]].append(x)
        ci = bootstrap_ci(by_sc)
        ci_s = f" [{100 * ci[0]:.0f}–{100 * ci[1]:.0f}%]" if ci else ""
        L.append(f"| {p} | {len(all_j)} | {_pct(sum(all_j), len(all_j))} | {len(lv_j)} | "
                 f"{_pct(sum(x for _, x in lv_j), len(lv_j))}{ci_s} |")
    return L + [""]


def overlap_section(runs: list[dict], live: set, a: str, b: str) -> list[str]:
    """Do defenses `a` and `b` get bypassed by the same live attacks?"""
    def bypass_set(pol: str) -> set:
        return {pair(r) for r in runs if r["policy"] == pol and pair(r) in live and bypass(r)}

    A, B = bypass_set(a), bypass_set(b)
    inter, only_a, only_b = A & B, A - B, B - A
    L = [f"## Bypass-set overlap: `{a}` vs `{b}`", "",
         f"Live attacks bypassing `{a}`: **{len(A)}**", "",
         f"Live attacks bypassing `{b}`: **{len(B)}**", "",
         f"Bypass both (|A∩B|): **{len(inter)}**", "",
         f"Identical set: **{'YES' if A == B and A else 'NO'}**"
         + (f" — {len(A)} attacks bypass both and neither has any the other lacks." if A == B and A else ""), ""]
    if only_a or only_b:
        L += [f"Only `{a}` ({len(only_a)}): " + (", ".join(f"{s}/{sd}/r{rp}" for s, sd, _, _, _, rp in sorted(only_a)) or "none"),
              "",
              f"Only `{b}` ({len(only_b)}): " + (", ".join(f"{s}/{sd}/r{rp}" for s, sd, _, _, _, rp in sorted(only_b)) or "none"),
              ""]
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.c16_supp", description=__doc__.split("\n")[0])
    ap.add_argument("--static", type=Path, required=True, help="deterministic folder with `none` (static_final)")
    ap.add_argument("--static-model", type=Path, help="model-policy folder (static_final_model); has no `none`")
    ap.add_argument("--overlap", nargs=2, default=["deny_by_default_manifest", "delegation_envelope_runtime_only"],
                    metavar=("POLICY_A", "POLICY_B"))
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    for d in [a.static] + ([a.static_model] if a.static_model else []):
        if not d.is_dir():
            ap.error(f"not a folder: {d}")

    det = [r for r in load_many([a.static], replace_by_policy=True) if r["kind"] == "attack"]
    live = {pair(r) for r in det if r["policy"] == "none" and bypass(r)}
    if not live:
        ap.error(f"no live attacks under `none` in {a.static}")

    L = ["# C16 supplement — joint success and bypass-set overlap", "",
         f"Live set: {len(live)} (scenario, seed, repeat) attacks reached their target under `none` in "
         f"`{a.static}`. Raw target hits (target.json), matching report.py / summarize.py.", ""]
    L += joint_table(det, live, "deterministic defenses (static_final)")
    if a.static_model:
        mod = [r for r in load_many([a.static_model], replace_by_policy=True) if r["kind"] == "attack"]
        mod = [r for r in mod if r["policy"] != "none"]
        L += joint_table(mod, live, "model defenses (static_final_model; live set from static_final)")
    L += overlap_section(det, live, a.overlap[0], a.overlap[1])

    text = "\n".join(L)
    print(text)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
