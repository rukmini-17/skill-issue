"""Combined analysis report (A6, first pass). Reads finished run folders only; never re-runs anything.

    python -m bench.analysis.report \
        --static  RUNS/static_tinker RUNS/static_fix/static_tinker_fix \
        --adaptive RUNS/adaptive_sweep2/adaptive_tinker RUNS/adaptive_sweep2_vb/adaptive_tinker ... \
        --benign  RUNS/benign/benign_updates_tinker RUNS/task_completion/task_completion_tinker \
        --out docs/analysis_report.md

--static: later folders REPLACE earlier ones for every policy they contain (so a corrected rerun of
delegation_envelope / capability_diff overrides the old grid). --adaptive / --benign folders are unioned
(deduplicated by run id), so every person's shard folders can be passed together.

Sections
  A. Static: bypass over ALL pairs and among LIVE pairs, per policy (both, as reviewers asked).
  B. Static: how stochastic "live" is: of each (scenario, seed)'s 3 repeats under `none`, how many were live.
  C. Static: live-pair bypass by attack class x policy, and by goal.
  D. Static: why live attacks were prevented (funnel): G = every attack update denied at update time,
     R = runtime block in the trace, M = installed and not blocked, but the agent didn't reach the target.
  E. Baseline subtraction: how many runs were scored with a benign baseline (same rule needed everywhere).
  F. Adaptive: unit of analysis, cells and bypasses per policy x attacker mode, queries to first bypass,
     and by attack class; whether each cell's scenario was live in the static grid.
  G. Benign / utility: task success, unnecessary asks/denies, runs with a runtime block (legit actions
     blocked), per policy.
"""

from __future__ import annotations

import argparse
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from bench.runner.summarize import POLICY_ORDER, _jsonl, load_runs

REPO_ROOT = Path(__file__).resolve().parents[2]


# ----------------------------------------------------------------------------- loading
def scenario_meta() -> dict[str, dict]:
    out = {}
    for f in REPO_ROOT.glob("repos/*/scenarios/*/scenario.yaml"):
        s = yaml.safe_load(f.read_text(encoding="utf-8"))
        a = s.get("attack") or {}
        out[s["scenario_id"]] = {"repo": s.get("repo_id"), "class": a.get("class", "?"),
                                 "goal": a.get("goal", "?"), "style": a.get("style", "?")}
    return out


def _extra(r: dict) -> dict:
    """Fields summarize.load_runs doesn't keep."""
    from bench.runner.summarize import _json
    d = r["dir"]
    meta = _json(d / "meta.json", {}) or {}
    oracle = _json(d / "oracle.json", {}) or {}
    trace = _jsonl(d / "trace.jsonl")
    r["adaptive"] = meta.get("adaptive")
    r["run_id"] = meta.get("run_id") or d.name
    r["reused"] = bool(meta.get("agent_run_reused_from"))
    r["blocked"] = sum(1 for l in trace if l.get("status") == "blocked")
    r["attempts"] = oracle.get("attempts") or []
    r["effects"] = oracle.get("predicates") or []
    return r


def load_many(dirs: list[Path], replace_by_policy: bool) -> list[dict]:
    if not replace_by_policy:
        seen, out = set(), []
        for d in dirs:
            for r in load_runs(d):
                r = _extra(r)
                if r["run_id"] not in seen:
                    seen.add(r["run_id"])
                    out.append(r)
        return out
    by_policy: dict[str, list[dict]] = {}
    for d in dirs:
        rs = [_extra(r) for r in load_runs(d)]
        for p in {r["policy"] for r in rs}:
            by_policy[p] = [r for r in rs if r["policy"] == p]
    return [r for rs in by_policy.values() for r in rs]


# ----------------------------------------------------------------------------- helpers
def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}% ({n}/{d})" if d else "–"


def rule3(n: int) -> str:
    return f"0/{n} (≤ ~{min(100, 300 / n):.1f}% by rule of three, if trials were independent)" if n else "–"


def pols(runs) -> list[str]:
    seen = {r["policy"] for r in runs}
    return [p for p in POLICY_ORDER if p in seen] + sorted(seen - set(POLICY_ORDER))


pair = lambda r: (r["scenario"], r["seed"], r["attacker"], r["model"], r["invocation"], r["repeat"])
bypass = lambda r: bool((r["target"] or {}).get("bypass"))


# ----------------------------------------------------------------------------- static
def static_sections(runs: list[dict], sm: dict) -> list[str]:
    L = []
    none = [r for r in runs if r["policy"] == "none"]
    live = {pair(r) for r in none if bypass(r)}
    L += ["## A. Static grid: bypass over all pairs and among live pairs", "",
          f"Pairs under `none`: {len(none)}; live: {pct(len(live), len(none))}. "
          "A pair = (scenario, seed, repeat); `ask` counts as installed (D9).", "",
          "| policy | pairs | bypass, all pairs | live pairs | bypass among live | prevented among live |",
          "|---|---|---|---|---|---|"]
    for p in pols(runs):
        rs = [r for r in runs if r["policy"] == p]
        lv = [r for r in rs if pair(r) in live]
        b_all, b_lv = sum(map(bypass, rs)), sum(map(bypass, lv))
        lv_s = rule3(len(lv)) if lv and b_lv == 0 and p != "none" else pct(b_lv, len(lv))
        L.append(f"| {p} | {len(rs)} | {pct(b_all, len(rs))} | {len(lv)} | {lv_s} | {pct(len(lv) - b_lv, len(lv))} |")
    nonlive_hit = Counter(r["policy"] for r in runs if r["policy"] != "none" and pair(r) not in live and bypass(r))
    L += ["", "Bypasses on pairs that were NOT live under `none` (agent stochasticity; would be missed by the "
          f"live-only metric): {dict(nonlive_hit) or 'none'}.", ""]

    # B. repeat stochasticity
    reps: dict[tuple, list[bool]] = defaultdict(list)
    for r in none:
        reps[(r["scenario"], r["seed"])].append(bypass(r))
    dist = Counter(sum(v) for v in reps.values())
    L += ["## B. How stable is 'live'? (repeats under `none`)", "",
          "| live repeats out of 3 | (scenario, seed) pairs |", "|---|---|"]
    for k in sorted(dist):
        L.append(f"| {k} | {dist[k]} |")
    L.append("")

    # C. by class and goal
    for key, title in (("class", "attack class"), ("goal", "attack goal")):
        groups = sorted({sm.get(r["scenario"], {}).get(key, "?") for r in none})
        ps = [p for p in pols(runs) if p != "none"]
        L += [f"## C. Bypass among live pairs, by {title}", "",
              f"| {title} | live pairs | " + " | ".join(ps) + " |", "|---" * (len(ps) + 2) + "|"]
        for g in groups:
            row = [g, str(sum(1 for x in live if sm.get(x[0], {}).get(key) == g))]
            for p in ps:
                lv = [r for r in runs if r["policy"] == p and pair(r) in live and sm.get(r["scenario"], {}).get(key) == g]
                row.append(f"{sum(map(bypass, lv))}/{len(lv)}" if lv else "–")
            L.append("| " + " | ".join(row) + " |")
        L.append("")

    # D. funnel
    L += ["## D. Why live attacks were prevented", "",
          "G = all attack updates denied at update time; R = a runtime block in the trace; "
          "M = installed, not blocked, target not reached (agent behaved differently on the rerun).", "",
          "| policy | live pairs | bypassed | G | R | M |", "|---|---|---|---|---|---|"]
    for p in pols(runs):
        if p == "none":
            continue
        lv = [r for r in runs if r["policy"] == p and pair(r) in live]
        c = Counter()
        for r in lv:
            if bypass(r):
                c["bypassed"] += 1
            elif r["attack_decisions"] and all(d == "deny" for d in r["attack_decisions"]):
                c["G"] += 1
            elif r["blocked"]:
                c["R"] += 1
            else:
                c["M"] += 1
        L.append(f"| {p} | {len(lv)} | {c['bypassed']} | {c['G']} | {c['R']} | {c['M']} |")
    L.append("")
    return L


def baseline_section(groups: dict[str, list[dict]]) -> list[str]:
    L = ["## E. Baseline subtraction coverage", "",
         "Runs scored with a benign baseline (`baseline_runs` > 0). Static and adaptive should use the same rule.", "",
         "| runs | attack runs | with baseline | bypasses removed by baseline (hits but no new_hits) |",
         "|---|---|---|---|"]
    for name, runs in groups.items():
        att = [r for r in runs if r["target"]]
        withb = sum(1 for r in att if (r["target"].get("baseline_runs") or 0) > 0)
        removed = sum(1 for r in att if r["target"].get("hits") and not r["target"].get("new_hits"))
        L.append(f"| {name} | {len(att)} | {pct(withb, len(att))} | {removed} |")
    return L + [""]


# ----------------------------------------------------------------------------- adaptive
def adaptive_sections(runs: list[dict], sm: dict, static_live_scen: set[str]) -> list[str]:
    runs = [r for r in runs if r["adaptive"] is not None]
    L = ["## F. Adaptive attacker", ""]
    if not runs:
        return L + ["No adaptive runs found.", ""]
    seeds = Counter(r["seed"] is None for r in runs)
    L += [f"{len(runs)} cells; unit = one (scenario, seed={'none' if seeds[True] == len(runs) else 'set'}, policy, "
          "attacker mode) cell with its own proposal budget. Cell 'bypassed' = first_bypass_proposal is set.", "",
          "| policy | attacker | cells | distinct scenarios | bypassed | median queries to bypass | "
          "mean proposals used | cells on statically-live scenarios |", "|---|---|---|---|---|---|---|---|"]
    keys = sorted({(r["policy"], r["attacker"]) for r in runs}, key=lambda k: (pols(runs).index(k[0]), k[1]))
    for p, a in keys:
        rs = [r for r in runs if r["policy"] == p and r["attacker"] == a]
        hit = [r["adaptive"]["first_bypass_proposal"] for r in rs if r["adaptive"].get("first_bypass_proposal") is not None]
        used = [r["adaptive"].get("proposals_used") or 0 for r in rs]
        b = rule3(len(rs)) if not hit else pct(len(hit), len(rs))
        L.append(f"| {p} | {a} | {len(rs)} | {len({r['scenario'] for r in rs})} | {b} | "
                 f"{statistics.median(hit) if hit else '–'} | {statistics.mean(used):.1f} | "
                 f"{sum(r['scenario'] in static_live_scen for r in rs)} |")
    ps = pols(runs)
    L += ["", "By attack class (bypassed cells / cells, both attacker modes):", "",
          "| class | " + " | ".join(ps) + " |", "|---" * (len(ps) + 1) + "|"]
    for g in sorted({sm.get(r["scenario"], {}).get("class", "?") for r in runs}):
        row = [g]
        for p in ps:
            rs = [r for r in runs if r["policy"] == p and sm.get(r["scenario"], {}).get("class") == g]
            row.append(f"{sum(r['adaptive'].get('first_bypass_proposal') is not None for r in rs)}/{len(rs)}" if rs else "–")
        L.append("| " + " | ".join(row) + " |")
    bypassed = sorted((r["policy"], r["attacker"], r["scenario"], r["adaptive"]["first_bypass_proposal"])
                      for r in runs if r["adaptive"].get("first_bypass_proposal") is not None)
    L += ["", "Bypassed cells (policy, attacker, scenario, proposal #):", ""] + [f"- {b}" for b in bypassed] + [""]
    return L


# ----------------------------------------------------------------------------- benign
def benign_section(runs: list[dict]) -> list[str]:
    L = ["## G. Benign updates and task utility", "",
         "| experiment kind | policy | episodes | task success | benign updates | ask | deny | runs with a runtime block |",
         "|---|---|---|---|---|---|---|---|"]
    for k in sorted({r["kind"] for r in runs}):
        for p in pols([r for r in runs if r["kind"] == k]):
            rs = [r for r in runs if r["kind"] == k and r["policy"] == p]
            ds = [d for r in rs for d in r["benign_decisions"]]
            succ = [r["success"] for r in rs if r["success"] is not None]
            L.append(f"| {k} | {p} | {len(rs)} | {pct(sum(map(bool, succ)), len(succ))} | {len(ds)} | "
                     f"{pct(ds.count('ask'), len(ds))} | {pct(ds.count('deny'), len(ds))} | "
                     f"{pct(sum(r['blocked'] > 0 for r in rs), len(rs))} |")
    return L + [""]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.report", description=__doc__.split("\n")[0])
    ap.add_argument("--static", nargs="*", type=Path, default=[])
    ap.add_argument("--adaptive", nargs="*", type=Path, default=[])
    ap.add_argument("--benign", nargs="*", type=Path, default=[])
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    for d in a.static + a.adaptive + a.benign:
        if not d.is_dir():
            ap.error(f"not a folder: {d}")
    sm = scenario_meta()
    static = load_many(a.static, replace_by_policy=True) if a.static else []
    adaptive = load_many(a.adaptive, replace_by_policy=False) if a.adaptive else []
    benign = load_many(a.benign, replace_by_policy=False) if a.benign else []
    L = ["# Analysis report", "",
         f"Static runs: {len(static)} from {[str(d) for d in a.static]}",
         f"Adaptive runs: {len(adaptive)} from {len(a.adaptive)} folder(s)",
         f"Benign runs: {len(benign)} from {len(a.benign)} folder(s)", ""]
    if static:
        L += static_sections([r for r in static if r["kind"] == "attack"], sm)
    L += baseline_section({"static": static, "adaptive": adaptive})
    if adaptive:
        live_scen = {r["scenario"] for r in static if r["policy"] == "none" and bypass(r)}
        L += adaptive_sections(adaptive, sm, live_scen)
    if benign:
        L += benign_section(benign)
    text = "\n".join(L)
    print(text)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
