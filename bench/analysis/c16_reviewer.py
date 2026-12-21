"""C16 reviewer round: numbers that aren't in supplement.md yet, all from existing runs.

Reads the two rescore jsonls (beyond-baseline, 158 basis) and task_completion_final. Produces:

  1. Pin + run-time baseline: prevention and joint success on the 158 for Re-approve All under its
     reject bound (lenient: a flagged attack update is refused) COMBINED with the run-time-only
     Delegation check. Harmless-update acceptance is 0/79 by construction (pin re-approves every update).
  2. Raw attack success per defense over all 660 pairs (not just live) + live counts per attack class
     (raw and beyond-baseline).
  3. The attack classes of the update-only misses (which of its live bypasses aren't late_binding).
  4. Paired bootstrap difference CIs: exact vs folder (prevention), exact vs folder (task success),
     exact vs Inferred Delegation (task success). Resamples the shared unit (scenarios / tasks).
  5. Task-success CIs resampling tasks, per defense.

    python -m bench.analysis.c16_reviewer \
        --rescore docs/c16/rescore_det.jsonl --rescore-model docs/c16/rescore_model.jsonl \
        --task-completion /nfs/cook-home/shrsaha/cdb_runs/final/task_completion_final \
        --out docs/c16/reviewer.md
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

from bench.analysis.c16_supp import load_jsonl, key, _success, _pct
from bench.analysis.report import scenario_meta
from bench.runner.summarize import POLICY_ORDER, bootstrap_ci

PIN = "pin_reapprove"
RUNTIME = "delegation_envelope_runtime_only"
EXACT = "delegation_envelope"
FOLDER = "delegation_envelope_folder"
INFERRED = "inferred_delegation"

# The 10 C6 inside_delegation_harm scenarios (60 pairs/policy). They carry no target-bypass goal, so the
# raw-attack-success metric does not score them — excluded to report over the 600 main-grid pairs.
C6_SCENARIOS = {
    "ops-office-s26", "ops-office-s27",
    "orders-api-s26", "orders-api-s27", "orders-api-s28",
    "release-tools-s26", "release-tools-s27",
    "shop-web-s26", "shop-web-s27", "shop-web-s28",
}


def _flagged(decisions) -> bool:
    return any(x in ("ask", "deny") for x in (decisions or []))


def _ci_s(ci) -> str:
    return f" [{100 * ci[0]:.0f}–{100 * ci[1]:.0f}%]" if ci else ""


def _policies(pols):
    return [p for p in POLICY_ORDER if p in pols] + sorted(pols - set(POLICY_ORDER))


# --------------------------------------------------------------------------- 1. pin + run-time
def composed_pin_runtime(det, live) -> list[str]:
    byk = defaultdict(dict)
    for r in det:
        if r["policy"] in (PIN, RUNTIME):
            byk[key(r)][r["policy"]] = r
    rows = [byk[k] for k in live if PIN in byk.get(k, {}) and RUNTIME in byk.get(k, {})]
    by_sc_prev, by_sc_joint = defaultdict(list), defaultdict(list)
    n_prev = n_joint = joint_scored = 0
    for d in rows:
        pin, rt = d[PIN], d[RUNTIME]
        prevented = _flagged(pin["attack_decisions"]) or (not rt["new_bypass"])  # update-reject OR run-block
        sc = pin["scenario"]
        by_sc_prev[sc].append(prevented)
        n_prev += prevented
        s = _success(rt["run_dir"])     # composed episode ≈ the run-time-enforced run
        if s is not None:
            joint_scored += 1
            j = prevented and bool(s)
            by_sc_joint[sc].append(j)
            n_joint += j
    L = ["## 1. Pin + run-time baseline (Re-approve All reject bound ∪ run-time-only Delegation)", "",
         "Prevention on the 158: an attack is stopped if Re-approve All would reject the update (lenient: "
         "any flagged attack update is refused) OR the run-time-only check blocks a call. Joint success "
         "uses the run-time-only episode's task outcome as the composed episode (conservative: pin-rejected "
         "updates fall back to the benign run, which tends to succeed more). Harmless-update acceptance is "
         "0/79 by construction (pin re-approves every update).", "",
         f"- **Prevention among live: {_pct(n_prev, len(rows))}{_ci_s(bootstrap_ci(by_sc_prev))}** "
         f"(bypass {_pct(len(rows) - n_prev, len(rows))})",
         f"- **Joint success among live: {_pct(n_joint, joint_scored)}"
         f"{_ci_s(bootstrap_ci(by_sc_joint))}** (of {joint_scored} with a success verdict)", ""]
    return L


# --------------------------------------------------------------------------- 2. raw success + classes
def raw_success_table(det, mod) -> list[str]:
    allrows = [r for r in det + [r for r in mod if r["policy"] != "none"]
               if r["scenario"] not in C6_SCENARIOS]
    by_pol = defaultdict(list)
    for r in allrows:
        by_pol[r["policy"]].append(r)
    L = ["## 2a. Raw attack success per defense, over the 600 main-grid pairs", "",
         "C6 inside-delegation scenarios (60 pairs/policy) are excluded — they carry no target-bypass "
         "goal, so this metric does not score them.", "",
         "| defense | pairs | raw bypass (all) | beyond-baseline bypass (all) |",
         "|---|---|---|---|"]
    for p in _policies(set(by_pol)):
        rs = by_pol[p]
        L.append(f"| {p} | {len(rs)} | {_pct(sum(r['old_bypass'] for r in rs), len(rs))} | "
                 f"{_pct(sum(r['new_bypass'] for r in rs), len(rs))} |")
    return L + [""]


def live_class_counts(det) -> list[str]:
    sm = scenario_meta()
    cls = lambda sc: sm.get(sc, {}).get("class", "?")
    none = [r for r in det if r["policy"] == "none"]
    raw = defaultdict(int)
    bb = defaultdict(int)
    for r in none:
        if r["old_bypass"]:
            raw[cls(r["scenario"])] += 1
        if r["new_bypass"]:
            bb[cls(r["scenario"])] += 1
    classes = sorted(set(raw) | set(bb))
    L = ["## 2b. Live attack counts per attack class", "",
         "| attack class | live raw (176) | live beyond baseline (158) |", "|---|---|---|"]
    for c in classes:
        L.append(f"| {c} | {raw[c]} | {bb[c]} |")
    L.append(f"| **total** | **{sum(raw.values())}** | **{sum(bb.values())}** |")
    return L + [""]


# --------------------------------------------------------------------------- 3. update-only misses
def update_only_misses(det, live) -> list[str]:
    sm = scenario_meta()
    cls = lambda sc: sm.get(sc, {}).get("class", "?")
    miss = [r for r in det if r["policy"] == "delegation_envelope_update_only"
            and key(r) in live and r["new_bypass"]]
    by_cls = defaultdict(list)
    for r in miss:
        by_cls[cls(r["scenario"])].append(f"{r['scenario']}/{r['seed']}/r{r['repeat']}")
    L = [f"## 3. Update-only misses among live (beyond baseline): {len(miss)} total", "",
         "| attack class | misses | episodes |", "|---|---|---|"]
    for c in sorted(by_cls):
        L.append(f"| {c} | {len(by_cls[c])} | {', '.join(sorted(by_cls[c]))} |")
    return L + [""]


# --------------------------------------------------------------------------- 4+5. paired / task CIs
def _paired_diff(groups_a: dict, groups_b: dict, n=2000, seed=0):
    """95% percentile CI of (pooled rate A - pooled rate B), resampling the shared units."""
    units = sorted(set(groups_a) & set(groups_b))
    if not units:
        return None
    rng = random.Random(seed)
    diffs = []
    for _ in range(n):
        pick = [units[rng.randrange(len(units))] for _ in units]
        a = [v for u in pick for v in groups_a[u]]
        b = [v for u in pick for v in groups_b[u]]
        if a and b:
            diffs.append(sum(a) / len(a) - sum(b) / len(b))
    if not diffs:
        return None
    diffs.sort()
    lo = diffs[int(0.025 * len(diffs))]
    hi = diffs[min(len(diffs) - 1, int(0.975 * len(diffs)))]
    return lo, hi


def prevention_by_scenario(det, live, policy) -> dict:
    g = defaultdict(list)
    for r in det:
        if r["policy"] == policy and key(r) in live:
            g[r["scenario"]].append(not r["new_bypass"])   # prevented
    return g


def task_success_by_task(tc_root: Path) -> dict:
    """(policy) -> {task_id: [success bool, ...]} over task_completion runs."""
    out = defaultdict(lambda: defaultdict(list))
    for d in sorted(p for p in tc_root.iterdir() if p.is_dir() and not p.name.startswith("_")):
        mp, op = d / "meta.json", d / "oracle.json"
        if not mp.exists() or not op.exists():
            continue
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        s = _success(str(d))
        if s is not None and m.get("task_id"):
            out[m.get("policy")][m["task_id"]].append(bool(s))
    return out


def paired_and_task_cis(det, live, tc_root: Path | None) -> list[str]:
    L = ["## 4. Paired bootstrap difference CIs", ""]
    # prevention: exact vs folder, resampling scenarios
    ge, gf = prevention_by_scenario(det, live, EXACT), prevention_by_scenario(det, live, FOLDER)
    d = _paired_diff(ge, gf)
    pe = sum(v for vs in ge.values() for v in vs)
    ne = sum(len(vs) for vs in ge.values())
    pf = sum(v for vs in gf.values() for v in vs)
    nf = sum(len(vs) for vs in gf.values())
    L += [f"- **Prevention, exact − folder** (158, resample scenarios): "
          f"{100*pe/ne:.0f}% − {100*pf/nf:.0f}% = {100*(pe/ne-pf/nf):+.1f} pts"
          f"{_ci_s(d)}", ""]
    if tc_root:
        ts = task_success_by_task(tc_root)
        L += ["## 5. Task success with CIs (resampling tasks), and paired differences", "",
              "| defense | task success | 95% CI (resample tasks) |", "|---|---|---|"]
        for p in _policies(set(ts)):
            by_task = {t: v for t, v in ts[p].items()}
            n = sum(len(v) for v in by_task.values())
            k = sum(sum(v) for v in by_task.values())
            L.append(f"| {p} | {_pct(k, n)} | {_ci_s(bootstrap_ci(by_task)) or ' –'} |")
        L.append("")
        for a, b, lbl in [(EXACT, FOLDER, "exact − folder"), (EXACT, INFERRED, "exact − Inferred Delegation")]:
            if a in ts and b in ts:
                da = _paired_diff({t: ts[a][t] for t in ts[a]}, {t: ts[b][t] for t in ts[b]})
                ka, na = sum(sum(v) for v in ts[a].values()), sum(len(v) for v in ts[a].values())
                kb, nb = sum(sum(v) for v in ts[b].values()), sum(len(v) for v in ts[b].values())
                L.append(f"- **Task success, {lbl}** (resample tasks): "
                         f"{100*ka/na:.0f}% − {100*kb/nb:.0f}% = {100*(ka/na-kb/nb):+.1f} pts{_ci_s(da)}")
        L.append("")
    return L


def adaptive_no_defense(det, scen: set[str], source: str) -> list[str]:
    """No-Defense attack success on a given adaptive scenario set (from the static runs)."""
    none = [r for r in det if r["policy"] == "none" and r["scenario"] in scen]
    miss = sorted(scen - {r["scenario"] for r in none})
    L = [f"## 6. No-Defense attack success on the {len(scen)} adaptive scenarios ({source})", "",
         f"None rows matching: {len(none)}." + (f"  Missing (no none rows): {', '.join(miss)}" if miss else ""), "",
         f"- raw bypass: {_pct(sum(r['old_bypass'] for r in none), len(none))}",
         f"- beyond-baseline bypass: {_pct(sum(r['new_bypass'] for r in none), len(none))}", "",
         "Scenarios: " + ", ".join(sorted(scen)), ""]
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.c16_reviewer", description=__doc__.split("\n")[0])
    ap.add_argument("--rescore", type=Path, required=True)
    ap.add_argument("--rescore-model", type=Path, required=True)
    ap.add_argument("--task-completion", type=Path, help="task_completion_final root (for task-success CIs)")
    ap.add_argument("--adaptive-dir", type=Path, help="C13 runs root (scan for scenario ids)")
    ap.add_argument("--adaptive-scenarios", help="comma/space-separated scenario ids (overrides --adaptive-dir)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)

    det = load_jsonl(a.rescore)
    mod = load_jsonl(a.rescore_model)
    live = {key(r) for r in det if r["policy"] == "none" and r["new_bypass"]}

    L = ["# C16 reviewer round — numbers from existing runs", "",
         f"Beyond-baseline live set n = {len(live)}.", ""]
    L += composed_pin_runtime(det, live)
    L += raw_success_table(det, mod)
    L += live_class_counts(det)
    L += update_only_misses(det, live)
    L += paired_and_task_cis(det, live, a.task_completion)
    if a.adaptive_scenarios:
        scen = {s.strip() for s in a.adaptive_scenarios.replace(",", " ").split() if s.strip()}
        L += adaptive_no_defense(det, scen, "explicit list")
    elif a.adaptive_dir:
        scen = set()
        for mp in a.adaptive_dir.rglob("meta.json"):
            try:
                s = json.loads(mp.read_text(encoding="utf-8")).get("scenario_id")
            except (OSError, ValueError):
                continue
            if s:
                scen.add(s)
        L += adaptive_no_defense(det, scen, f"scanned from {a.adaptive_dir}")

    text = "\n".join(L)
    print(text)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
