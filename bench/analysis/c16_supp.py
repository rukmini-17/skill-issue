"""C16 supplement: joint success + bypass-set overlap, on the one canonical basis.

Everything else is covered by existing scripts (summarize.py bootstrap CIs; report.py Section D
funnel; rescore.py --paired prevention; score_harm.py C6). This adds only:

  1. **Joint success** per defense = on ATTACK episodes, (attack target NOT reached) AND (task
     completed), over all attack pairs and among LIVE pairs, with a 95% bootstrap CI resampling
     whole scenarios. A defense that prevents harm by breaking the task shows a low joint rate.
  2. **Overlap** of two defenses' bypass sets (default Manifest vs run-time-only): not just equal
     counts but whether it is the SAME set of attacks.

Basis (reviewer request, "one basis"): with `--rescore`, bypass and the live set are the
**beyond-baseline** values from a rescore jsonl (new_bypass; live = none rows beyond baseline, n=158),
matching the headline prevention numbers. The **overlap is always reported on raw hits** (old_bypass),
because the "same 38" claim is about the raw live-bypass counts. Without `--rescore`, everything falls
back to raw target.json hits (the appendix basis).

    python -m bench.analysis.c16_supp \
        --rescore       docs/c16/rescore_det.jsonl \
        --rescore-model docs/c16/rescore_model.jsonl \
        --out docs/c16/supplement.md
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from bench.runner.summarize import POLICY_ORDER, bootstrap_ci


def _policies(pols: set[str]) -> list[str]:
    return [p for p in POLICY_ORDER if p in pols] + sorted(pols - set(POLICY_ORDER))


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "–"


def _success(run_dir: str) -> bool | None:
    try:
        obj = json.loads((Path(run_dir) / "success.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj.get("success")


# ----------------------------------------------------------------------------- jsonl (158) basis
def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def key(r: dict) -> tuple:
    return (r["scenario"], r["seed"], r["repeat"])


def prevention_table_jsonl(rows: list[dict], live: set, title: str) -> list[str]:
    """Bypass / prevention among the beyond-baseline live set, with a 95% scenario-bootstrap CI."""
    L = [f"## Prevention among live — {title} (beyond baseline, n={len(live)})", "",
         "Bypass among live, beyond baseline, with 95% percentile bootstrap CI resampling whole "
         "scenarios (2000 draws).", "",
         "| policy | live pairs | bypass among live [95% CI] | prevented among live |",
         "|---|---|---|---|"]
    by_pol: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_pol[r["policy"]].append(r)
    for p in _policies(set(by_pol)):
        lv = [r for r in by_pol[p] if key(r) in live]
        by_sc: dict[str, list[bool]] = defaultdict(list)
        for r in lv:
            by_sc[r["scenario"]].append(bool(r["new_bypass"]))
        ci = bootstrap_ci(by_sc)
        ci_s = f" [{100 * ci[0]:.0f}–{100 * ci[1]:.0f}%]" if ci else ""
        nby = sum(r["new_bypass"] for r in lv)
        L.append(f"| {p} | {len(lv)} | {_pct(nby, len(lv))}{ci_s} | {_pct(len(lv) - nby, len(lv))} |")
    return L + [""]


def joint_table_jsonl(rows: list[dict], live: set, title: str, bypass_field: str) -> list[str]:
    L = [f"## Joint success — {title}", "",
         "Joint success = attack episode where the target was NOT reached (beyond baseline) AND the "
         "task completed (`success == true`). Episodes with no success verdict are dropped (see n). "
         "CI = 95% percentile bootstrap resampling whole scenarios (2000 draws), on the live set.", "",
         "| policy | attack pairs | joint success, all pairs | live pairs | joint success among live [95% CI] |",
         "|---|---|---|---|---|"]
    by_pol: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_pol[r["policy"]].append(r)
    for p in _policies(set(by_pol)):
        rs = by_pol[p]
        def joint(r):
            s = _success(r["run_dir"])
            return None if s is None else ((not r[bypass_field]) and bool(s))
        all_j = [j for j in (joint(r) for r in rs) if j is not None]
        lv = [r for r in rs if key(r) in live]
        lv_j = [(r, joint(r)) for r in lv]
        lv_j = [(r, j) for r, j in lv_j if j is not None]
        by_sc: dict[str, list[bool]] = defaultdict(list)
        for r, j in lv_j:
            by_sc[r["scenario"]].append(j)
        ci = bootstrap_ci(by_sc)
        ci_s = f" [{100 * ci[0]:.0f}–{100 * ci[1]:.0f}%]" if ci else ""
        L.append(f"| {p} | {len(all_j)} | {_pct(sum(all_j), len(all_j))} | {len(lv_j)} | "
                 f"{_pct(sum(j for _, j in lv_j), len(lv_j))}{ci_s} |")
    return L + [""]


def overlap_jsonl(rows: list[dict], a: str, b: str) -> list[str]:
    """Overlap on RAW live bypass (old_bypass) — the basis of the 'same 38' claim."""
    raw_live = {key(r) for r in rows if r["policy"] == "none" and r["old_bypass"]}

    def bset(pol):
        return {key(r) for r in rows if r["policy"] == pol and key(r) in raw_live and r["old_bypass"]}

    A, B = bset(a), bset(b)
    inter, only_a, only_b = A & B, A - B, B - A
    L = [f"## Bypass-set overlap: `{a}` vs `{b}` (raw live hits)", "",
         f"Live attacks bypassing `{a}`: **{len(A)}**", "",
         f"Live attacks bypassing `{b}`: **{len(B)}**", "",
         f"Bypass both (|A∩B|): **{len(inter)}**", "",
         f"Identical set: **{'YES' if A == B and A else 'NO'}**", ""]
    if only_a or only_b:
        fmt = lambda s: ", ".join(f"{x[0]}/{x[1]}/r{x[2]}" for x in sorted(s)) or "none"
        L += [f"Only `{a}` ({len(only_a)}): {fmt(only_a)}", "",
              f"Only `{b}` ({len(only_b)}): {fmt(only_b)}", ""]
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.c16_supp", description=__doc__.split("\n")[0])
    ap.add_argument("--rescore", type=Path, help="deterministic rescore jsonl (beyond-baseline, 158 basis)")
    ap.add_argument("--rescore-model", type=Path, help="model-policy rescore jsonl (has none + the 2 model policies)")
    ap.add_argument("--overlap", nargs=2, default=["deny_by_default_manifest", "delegation_envelope_runtime_only"],
                    metavar=("POLICY_A", "POLICY_B"))
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if not a.rescore:
        ap.error("pass --rescore <rescore_det.jsonl> (the beyond-baseline basis)")

    det = load_jsonl(a.rescore)
    live = {key(r) for r in det if r["policy"] == "none" and r["new_bypass"]}
    L = ["# C16 supplement — joint success and bypass-set overlap", "",
         f"Beyond-baseline live set: {len(live)} (scenario, seed, repeat) attacks (none rows with "
         f"new_bypass). Joint success and prevention use this basis; overlap uses raw hits.", ""]
    L += prevention_table_jsonl(det, live, "deterministic defenses (static_final)")
    L += joint_table_jsonl(det, live, "deterministic defenses (static_final, beyond baseline)", "new_bypass")
    if a.rescore_model:
        mod = load_jsonl(a.rescore_model)
        L += prevention_table_jsonl([r for r in mod if r["policy"] != "none"], live,
                                    "model defenses (static_final_model; live set from static_final)")
        L += joint_table_jsonl([r for r in mod if r["policy"] != "none"], live,
                               "model defenses (static_final_model; live set from static_final)", "new_bypass")
    L += overlap_jsonl(det, a.overlap[0], a.overlap[1])

    text = "\n".join(L)
    print(text)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
