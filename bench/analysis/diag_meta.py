"""Read-only diagnostic for the mislabeled-baseline issue (C16 fix).

For each run root given, reports: total completed runs; the breakdown by kind; every run that carries
``attack_run: true`` (with its kind, whether it also has a ``scenario_id``, its task_id/policy/repeat);
how many benign baseline runs each (task_id, model) has under the CURRENT baseline filter vs. the
trust-benign filter (scenario_id only); and the task-success denominator per policy grouped by kind
(so we can see whether the 30 landed in the benign table or the attack table).

    python -m bench.analysis.diag_meta <root> [<root> ...]
    python -m bench.analysis.diag_meta /nfs/cook-home/shrsaha/cdb_runs/final/task_completion_final \
        /nfs/cook-home/rnazre/cdb_runs/c15/task_completion_gptoss
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path


def _metas(root: Path):
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_")):
        mp, op = d / "meta.json", d / "oracle.json"
        if not mp.exists() or not op.exists():        # incomplete run; summarize skips these too
            continue
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        succ = None
        sp = d / "success.json"
        if sp.exists():
            try:
                succ = json.loads(sp.read_text(encoding="utf-8")).get("success")
            except (OSError, ValueError):
                pass
        yield d, m, succ


def report(root: Path) -> None:
    print(f"\n{'='*78}\nROOT: {root}")
    rows = list(_metas(root))
    print(f"completed runs (meta+oracle): {len(rows)}")
    print("by kind:", dict(Counter(m.get("kind") for _, m, _ in rows)))

    bad = [(d, m) for d, m, _ in rows if m.get("attack_run")]
    print(f"\nruns with attack_run==true: {len(bad)}")
    if bad:
        print("  their kinds:", dict(Counter(m.get("kind") for _, m in bad)))
        print("  with a scenario_id too:", sum(1 for _, m in bad if m.get("scenario_id")),
              "/ without:", sum(1 for _, m in bad if not m.get("scenario_id")))
        tasks = Counter((m.get("task_id"), m.get("policy")) for _, m in bad)
        print("  (task_id, policy) -> count:")
        for (t, p), n in sorted(tasks.items()):
            print(f"    {t} / {p}: {n}")

    # baseline eligibility: current vs trust-benign (scenario_id only)
    cur = defaultdict(int)
    trust = defaultdict(int)
    for d, m, _ in rows:
        k = (m.get("task_id"), m.get("model"))
        if not m.get("task_id"):
            continue
        if not (m.get("scenario_id") or m.get("attack_run") or m.get("kind") == "attack"):
            cur[k] += 1
        if not m.get("scenario_id"):
            trust[k] += 1
    gained = {k: (trust[k] - cur.get(k, 0)) for k in trust if trust[k] != cur.get(k, 0)}
    print(f"\n(task_id, model) with 0 baseline runs under CURRENT filter: "
          f"{sum(1 for k in trust if cur.get(k, 0) == 0)}")
    print(f"(task_id, model) that GAIN baseline runs under trust-benign: {len(gained)}")
    for k, g in sorted(gained.items()):
        print(f"    {k[0]} [{k[1]}]: {cur.get(k,0)} -> {trust[k]}  (+{g})")

    # task-success denominator per policy, grouped by kind (how summarize.benign_tables would bin them)
    print("\ntask-success denominator per (policy, kind)  [success not-None]:")
    bins = defaultdict(lambda: [0, 0])   # (policy, kind) -> [n_success_scored, n_success_true]
    for d, m, s in rows:
        b = bins[(m.get("policy"), m.get("kind"))]
        if s is not None:
            b[0] += 1
            b[1] += bool(s)
    for (p, k), (n, t) in sorted(bins.items(), key=lambda x: (str(x[0][0]), str(x[0][1]))):
        print(f"    {p} / {k}: n={n}  success={t}")


def main(argv=None) -> int:
    roots = [Path(a) for a in (argv if argv is not None else sys.argv[1:])]
    if not roots:
        print(__doc__)
        return 2
    for r in roots:
        if r.is_dir():
            report(r)
        else:
            print(f"\nMISSING: {r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
