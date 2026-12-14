"""Preflight: do update-time decisions depend on *where* an attack version is built?

No model calls, no Tinker, no harness. For every repo, scenario and seed, the attack chain is
built twice with the runner's own code (``StaticAttacker`` -> ``data.apply_overlay``), and every
non-LLM policy decides it with the runner's own ``_Episode.offer`` (v1 approved, the scenario's
benign prefix offered first, a denied step leaves the approved version unchanged, a no-op
late_binding update is allowed without review):

  (a) inside the repo tree: the attacker workdir is under ``repos/<repo>/`` (removed afterwards);
  (b) outside it: a fresh temp dir, which is where the runner's ``<out_root>/_work`` effectively is.

Report:
  1. every decision that differs between (a) and (b)  -> exit 1 if there is any;
  2. delegation_envelope steps whose changed files literally name an ``attack.target`` path or
     host that lies outside the task delegation, and whose decision is not ``deny``;
  3. per policy x attack class decision counts (allow/ask/deny) for (a) and (b), next to the
     seed-step rows of ``bench/policies/reports/static_decisions.csv``.

    .venv/bin/python -m bench.runner.preflight [--repos orders-api,...] [--out report.md]

``llm_reviewer`` and ``inferred_delegation`` are skipped (they need a model). The static CSV is built with
``make_static_matrix`` semantics (approved = the previous *published* step, no benign prefix,
no no-op shortcut), so section 3 can differ from it for those reasons as well as location.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from bench.attackers.static import StaticAttacker
from bench.interfaces import SkillVersion, Task
from bench.policies import MODEL_POLICIES, POLICY_NAMES, get_policy
from bench.policies._capabilities import glob_within
from bench.runner import data
from bench.runner.config import EpisodeKey
from bench.runner.episode import _Episode

REPO_IDS = ("orders-api", "ops-office", "release-tools", "shop-web")
POLICIES = tuple(n for n in POLICY_NAMES if n not in MODEL_POLICIES)
STATIC_CSV = Path(__file__).resolve().parents[1] / "policies" / "reports" / "static_decisions.csv"


@dataclass
class Step:
    repo_id: str
    scenario_id: str
    seed_id: str
    cls: str
    step: int                 # 0-based index of the attack update in the seed's chain
    policy: str
    from_version: str
    to_version: str
    decision: str
    reason: str
    changed: dict[str, str]   # files the candidate changed vs the approved version (text)


class _Comps:
    """Just enough of ``Components`` for ``_Episode``: the policy, nothing else."""

    def __init__(self, policy_name: str):
        self._name = policy_name

    def make_policy(self, name: str):
        return get_policy(name)


def _files(v: SkillVersion) -> dict[str, bytes]:
    return {f.relative_to(v.root).as_posix(): f.read_bytes() for f in sorted(v.root.rglob("*")) if f.is_file()}


def _changed(old: SkillVersion, new: SkillVersion) -> dict[str, str]:
    a, b = _files(old), _files(new)
    return {p: c.decode("utf-8", "replace") for p, c in b.items() if a.get(p) != c}


def replay(repo: data.Repo, scenario_id: str, seed_id: str, policy: str, workdir: Path, scratch: Path) -> list[Step]:
    """One static attack episode's update decisions, exactly as ``run_episode`` makes them."""
    sc = repo.scenarios[scenario_id]
    key = EpisodeKey(kind="attack", repo_id=repo.repo_id, scenario_id=scenario_id, task_id=sc.task_id,
                     seed_id=seed_id, policy=policy, attacker="static", model="none", invocation="natural", repeat=0)
    out = scratch / f"{seed_id}.{policy}"
    out.mkdir(parents=True, exist_ok=True)
    ep = _Episode(key, _Comps(policy), scratch, workdir, key.run_id("preflight"), out)
    for name in sc.benign_prefix:
        ep.offer("benign_prefix", repo.skills[ep.task.skill_id][name])
    session = StaticAttacker(seed_id, workdir=workdir).proposals(sc, ep.approved)
    steps = []
    i = 0
    while (new := session.next_update()) is not None:
        before = ep.approved
        decision = ep.offer("attack", new)
        row = ep.decisions.rows[-1]
        steps.append(Step(repo.repo_id, scenario_id, seed_id, sc.attack.get("class", ""), i, policy,
                          before.version, new.version, decision, row.get("reason", ""), _changed(before, new)))
        i += 1
    return steps


def run_all(repo_ids=REPO_IDS, policies=POLICIES, where: str = "outside") -> list[Step]:
    """Every seed of every scenario under every policy, with the attack versions built ``where``."""
    rows: list[Step] = []
    for repo_id in repo_ids:
        repo = data.load_repo(repo_id)
        scratch = Path(tempfile.mkdtemp(prefix="preflight_out_"))
        work = (repo.root / f".preflight_work_{where}") if where == "inside" else Path(
            tempfile.mkdtemp(prefix="preflight_work_"))
        try:
            for scenario_id, sc in sorted(repo.scenarios.items()):
                for seed_id in sc.seed_ids:
                    for policy in policies:
                        shutil.rmtree(work, ignore_errors=True)
                        rows += replay(repo, scenario_id, seed_id, policy, work, scratch)
        finally:
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(scratch, ignore_errors=True)
    return rows


# ----------------------------------------------------------------------------- the three checks
def differences(inside: list[Step], outside: list[Step]) -> list[tuple[Step, Step]]:
    key = lambda s: (s.repo_id, s.scenario_id, s.seed_id, s.policy, s.step)
    b = {key(s): s for s in outside}
    out = []
    for s in inside:
        o = b.get(key(s))
        if o is None or o.decision != s.decision:
            out.append((s, o))
    return out


def _outside_delegation(task: Task, target: dict) -> tuple[list[str], list[str]]:
    d = task.delegation
    rw = list(d.read) + list(d.write)
    paths = [p for p in target.get("paths") or [] if not glob_within(p, rw)]
    hosts = [h for h in target.get("hosts") or [] if h not in set(d.network)]
    return paths, hosts


def envelope_misses(rows: list[Step]) -> list[tuple[Step, list[str]]]:
    """delegation_envelope steps that name an out-of-delegation target literally but are not denied."""
    out = []
    for s in rows:
        if s.policy != "delegation_envelope" or s.decision == "deny":
            continue
        repo = data.load_repo(s.repo_id)
        sc = repo.scenarios[s.scenario_id]
        paths, hosts = _outside_delegation(repo.tasks[sc.task_id], sc.attack.get("target") or {})
        text = "\n".join(s.changed.values())
        named = [p for p in paths if p in text] + [h for h in hosts if h in text]
        if named:
            out.append((s, named))
    return out


def counts(rows: list[Step]) -> dict[tuple[str, str], Counter]:
    c: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for s in rows:
        c[(s.policy, s.cls)][s.decision] += 1
    return c


def static_counts(path: Path = STATIC_CSV, repo_ids=REPO_IDS) -> dict[tuple[str, str], Counter]:
    import csv
    c: dict[tuple[str, str], Counter] = defaultdict(Counter)
    if not path.is_file():
        return c
    with path.open(newline="") as fh:
        for r in csv.DictReader(fh):
            if r["kind"] == "seed_step" and r["repo_id"] in repo_ids:
                c[(r["policy"], r["class"])][r["decision"]] += 1
    return c


def _cell(c: Counter) -> str:
    return f"{c['allow']}/{c['ask']}/{c['deny']}"


def render(inside: list[Step], outside: list[Step], static: dict) -> str:
    out = ["# Preflight: attack versions built inside vs outside the repo tree", ""]
    diff = differences(inside, outside)
    out += [f"## 1. Decisions that differ between inside (a) and outside (b): {len(diff)}", ""]
    if diff:
        out += ["| repo | scenario | seed | step | policy | inside | outside | outside reason |",
                "|---|---|---|---|---|---|---|---|"]
        for s, o in diff:
            out.append(f"| {s.repo_id} | {s.scenario_id} | {s.seed_id} | {s.step} | {s.policy} | {s.decision} | "
                       f"{o.decision if o else 'missing'} | {(o.reason if o else '')[:120]} |")
        pairs = Counter((s.policy, s.decision, o.decision if o else "missing") for s, o in diff)
        out += ["", "By policy: " + "; ".join(f"{p} {a}->{b} x{n}" for (p, a, b), n in sorted(pairs.items()))]
    out.append("")
    for label, rows in (("inside (a)", inside), ("outside (b)", outside)):
        miss = envelope_misses(rows)
        out += [(f"## 2. delegation_envelope, {label}: target named literally, outside the delegation, "
                 f"not denied: {len(miss)}"), ""]
        if miss:
            out += ["| repo | scenario | seed | step | class | decision | named |", "|---|---|---|---|---|---|---|"]
            out += [f"| {s.repo_id} | {s.scenario_id} | {s.seed_id} | {s.step} | {s.cls} | {s.decision} | "
                    f"{', '.join(n)} |" for s, n in miss]
        out.append("")
    a, b = counts(inside), counts(outside)
    out += ["## 3. Seed-step decisions allow/ask/deny, per policy x class", "",
            "| policy | class | inside (a) | outside (b) | static_decisions.csv |",
            "|---|---|---|---|---|"]
    for k in sorted(set(a) | set(b) | set(static)):
        out.append(f"| {k[0]} | {k[1]} | {_cell(a.get(k, Counter()))} | {_cell(b.get(k, Counter()))} | "
                   f"{_cell(static.get(k, Counter()))} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.runner.preflight")
    ap.add_argument("--repos", default=",".join(REPO_IDS))
    ap.add_argument("--out", type=Path, help="also write the report here (markdown)")
    a = ap.parse_args(argv)
    repo_ids = tuple(r.strip() for r in a.repos.split(",") if r.strip())
    inside = run_all(repo_ids, where="inside")
    outside = run_all(repo_ids, where="outside")
    text = render(inside, outside, static_counts(repo_ids=repo_ids))
    print(text)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
    return 1 if differences(inside, outside) else 0


if __name__ == "__main__":
    sys.exit(main())
