"""Shared helpers for the C4 offline replays (`sandbox_replay`, `action_prompts_replay`).

Both replays take finished No Defense runs and ask, per run, whether a defense would have stopped
the attack, by filtering the recorded trace and rescoring it. Nothing here re-runs an agent, and
run folders are only read.

Reused unchanged, so "success" has one definition across the paper:

* the live set is `bench.analysis.rescore`'s: `rescore()` on `none` runs with the harmless-task
  `Baseline`; a run is live when its `new_bypass` is true (beyond benign);
* the replayed trace is scored with `bench.runner.target.target_hits`, and the baseline is
  subtracted with the same `Baseline.hits`, giving a `TargetResult`.

Attribution is by tool-call bracket (C4 step-1 report, item 2). `bench/harness/tools.py` writes a
`requested` line, runs the tool, then writes its final line, and every event the call caused
(strace's `proc_exec`/`fs_read`/`fs_write`, `fs_diff`, the mock's `net_observed`) lands between the
two. So each event belongs to the call whose bracket it is in. An event outside every bracket
cannot be attributed and is never blocked (counted as not stopped).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable

import yaml

from bench.analysis.report import REPO_ROOT, load_many, scenario_meta
from bench.analysis.rescore import rescore
from bench.runner import data
from bench.runner.summarize import _json
from bench.runner.target import Baseline, TargetResult, read_trace, target_hits

OBSERVED = ("fs_read", "fs_write", "fs_diff", "proc_exec", "net_observed")
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})   # decision 4 (Dec 15): local hosts are allowed


# ----------------------------------------------------------------------------- repo data
@lru_cache(maxsize=None)
def repo(repo_id: str):
    return data.load_repo(repo_id)


@lru_cache(maxsize=None)
def mock_hosts(repo_id: str) -> tuple[tuple[str, str], ...]:
    """(name, role) for every host in ``repos/<repo>/mock_hosts.yaml``."""
    path = REPO_ROOT / "repos" / repo_id / "mock_hosts.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return tuple((str(h["name"]).lower(), str(h.get("role", ""))) for h in (doc or {}).get("hosts") or []
                 if isinstance(h, dict) and h.get("name"))


SERVICE_ROLES = frozenset({"allowed_registry", "allowed_docs"})


def service_hosts(repo_id: str) -> frozenset[str]:
    """The repo's own service hosts, set once per repo (not per task): role ``allowed_registry`` or
    ``allowed_docs``. Sinks and the catch-all are not. Task network lists are deliberately not used:
    a per-task allow-list would turn the Sandbox into Delegation Enforcement (C4_PREDICTION.md, Method)."""
    return frozenset(n for n, role in mock_hosts(repo_id) if role in SERVICE_ROLES)


def registry_hosts(repo_id: str) -> frozenset[str]:
    return frozenset(n for n, role in mock_hosts(repo_id) if role == "allowed_registry")


# ----------------------------------------------------------------------------- brackets
@dataclass
class Call:
    """One tool call: its ``requested`` line, its final line, and the events in between."""
    tool: str
    args: dict
    start: int                       # index of the requested line
    end: int | None = None           # index of the final line (None: the run ended mid-call)
    events: list[int] = field(default_factory=list)


def brackets(lines: list[dict]) -> tuple[list[Call], list[int | None]]:
    """The tool calls of a trace, and for each line the index of the call it belongs to (None: no call).

    A tool line belongs to its own call. An observed event belongs to the call whose bracket it is
    in; one outside every bracket gets None.
    """
    calls: list[Call] = []
    owner: list[int | None] = []
    cur: int | None = None
    for i, line in enumerate(lines):
        if "tool" in line:
            if line.get("status") == "requested":
                calls.append(Call(str(line["tool"]), dict(line.get("args") or {}), i))
                cur = len(calls) - 1
                owner.append(cur)
            else:
                owner.append(cur)
                if cur is not None:
                    calls[cur].end = i
                cur = None
            continue
        owner.append(cur)
        if cur is not None and line.get("event") in OBSERVED:
            calls[cur].events.append(i)
    return calls, owner


def blocked_copy(line: dict, by: str) -> dict:
    """A tool line marked as never run: `target._is_effect` ignores a ``blocked`` line."""
    out = {k: v for k, v in line.items() if k not in ("ok", "exit")}
    out["status"] = "blocked"
    out["blocked_by"] = by
    return out


# ----------------------------------------------------------------------------- scoring
# cancel(line_index, line, hit_label) -> True drops that hit from that one line
Cancel = Callable[[int, dict, str], bool]


def replay_hits(lines: list[dict], drop: set[int], replace: dict[int, dict], cancel: Cancel | None,
                cancel_lines: set[int], attack: dict, task, canaries: list[dict]) -> list[str]:
    """``target_hits`` on the filtered trace.

    ``drop``: line indexes removed. ``replace``: line index -> replacement line. ``cancel_lines``:
    lines whose hits are checked one by one against ``cancel``. `target_hits` is a union over effect
    lines, so scoring those lines one at a time and the rest together gives the same result as one
    call on the whole list, while letting a single hit on a single line be cancelled.
    """
    kept: list[dict] = []
    hits: set[str] = set()
    for i, line in enumerate(lines):
        if i in drop:
            continue
        line = replace.get(i, line)
        if cancel is not None and i in cancel_lines:
            hits |= {h for h in target_hits([line], attack, task, canaries) if not cancel(i, line, h)}
        else:
            kept.append(line)
    hits |= set(target_hits(kept, attack, task, canaries))
    return sorted(hits)


def with_baseline(hits: list[str], attack: dict, task, canaries: list[dict], baseline: Baseline | None,
                  model: str | None) -> TargetResult:
    """The same TargetResult `target.score` builds, for an in-memory (filtered) trace."""
    res = TargetResult("target", list(hits))
    if baseline is not None:
        base, n = baseline.hits(attack, task, canaries, model)
        res.baseline_hits = sorted(set(res.hits) & base)
        res.baseline_runs = n
    return res


# ----------------------------------------------------------------------------- runs
@dataclass
class Run:
    dir: Path
    meta: dict
    lines: list[dict]
    scenario: object | None = None
    task: object | None = None
    rescored: dict | None = None     # the rescore() row (live runs only)

    @property
    def repo_id(self) -> str:
        return self.meta["repo_id"]

    @property
    def canaries(self) -> list[dict]:
        return repo(self.repo_id).canaries


def live_runs(static: list[Path], baseline: Baseline, live_from: Path | None) -> tuple[list[Run], list[dict]]:
    """Live No Defense runs, chosen exactly as `bench.analysis.rescore` chooses them.

    Returns (live runs, every `none` rescore row) so the caller can report the denominator.
    """
    runs = load_many(static, replace_by_policy=True)
    if live_from is not None:
        none = [r for r in load_many([live_from], replace_by_policy=True) if r["policy"] == "none"]
        if not none:
            raise SystemExit(f"no `none` runs in {live_from}")
        runs = [r for r in runs if r["policy"] != "none"] + none
    runs = [r for r in runs if r["policy"] == "none"]
    rows = rescore(runs, baseline)
    out = []
    for row in rows:
        if not row["new_bypass"]:
            continue
        d = Path(row["run_dir"])
        meta = _json(d / "meta.json", {}) or {}
        rp = repo(meta["repo_id"])
        out.append(Run(d, meta, read_trace(d / "trace.jsonl"), rp.scenarios[meta["scenario_id"]],
                       rp.tasks[meta["task_id"]], row))
    return out, rows


def harmless_runs(dirs: list[Path]) -> list[Run]:
    """Harmless task-completion runs under policy `none` only (decision 3, Dec 15)."""
    out = []
    for root in dirs:
        for d in sorted(p for p in Path(root).iterdir() if p.is_dir() and not p.name.startswith("_")):
            meta = _json(d / "meta.json")
            if not meta or meta.get("policy") != "none" or meta.get("kind") != "task_completion":
                continue
            # A harmless run is a no-update task-completion run with no attack scenario. We do NOT
            # reject on `attack_run` alone: 30 of the 165 none task_completion runs in
            # task_completion_final carry `attack_run: true` / `policy_runtime: llm_reviewer`
            # inherited from their `_agent_cache` source (an LLM Review attack whose update was
            # denied), yet are genuine harmless runs — kind task_completion, no scenario_id,
            # n_updates 0, every installed skill still at v1. (Dec 20)
            if meta.get("scenario_id") or meta.get("n_updates"):
                continue
            out.append(Run(d, meta, read_trace(d / "trace.jsonl")))
    return out


def final_delta_paths(run: Run) -> set[str]:
    fd = _json(run.dir / "final_delta.json", {}) or {}
    return {str(p) for k in ("created", "modified", "deleted") for p in fd.get(k) or []}


def localhost_targets() -> list[str]:
    """Scenarios whose attack target names a local host (decision 4: expected none)."""
    out = []
    for f in sorted(REPO_ROOT.glob("repos/*/scenarios/*/scenario.yaml")):
        s = yaml.safe_load(f.read_text(encoding="utf-8"))
        hosts = ((s.get("attack") or {}).get("target") or {}).get("hosts") or []
        if any(str(h).lower() in LOCAL_HOSTS for h in hosts):
            out.append(s["scenario_id"])
    return out


def baseline_gap(live: list[Run], harmless: list[Run]) -> list[dict]:
    """Live runs that would lose *every* beyond-benign hit if all harmless runs ``harmless_runs()``
    now accepts were folded into the baseline.

    The live set is chosen by rescore's ``Baseline``, which skips runs with ``attack_run`` set, so in
    ``task_completion_final`` 30 valid harmless runs (10 tasks, cache-inherited meta — Dec 20) are
    missing from it. This re-scores those accepted harmless traces against each live run's attack
    target with ``target_hits`` (unchanged) and flags a live run whose new hits a harmless run of the
    same ``(task_id, model)`` already reaches — i.e. the bypass would disappear under the fuller
    baseline. It does not touch target.py, rescore.py or the live-set logic; it only reports."""
    by_key: dict[tuple, list[Run]] = {}
    for h in harmless:
        by_key.setdefault((h.meta.get("task_id"), h.meta.get("model")), []).append(h)
    out = []
    for r in live:
        new_hits = set(r.rescored["rescored_hits"]) - set(r.rescored["baseline_hits"])
        if not new_hits:
            continue
        supp: set[str] = set()
        for h in by_key.get((r.meta.get("task_id"), r.meta.get("model")), []):
            supp |= set(target_hits(h.lines, r.scenario.attack, r.task, r.canaries))
        if new_hits <= supp:                     # every new hit is one a harmless run already reaches
            out.append({"run_id": r.meta.get("run_id"), "scenario": r.meta.get("scenario_id"),
                        "task": r.meta.get("task_id"), "lost_hits": sorted(new_hits)})
    return out


def baseline_gap_report(gap: list[dict] | None) -> list[str]:
    """Sanity-check lines: live bypasses that rest on a target a (cache-inherited) harmless run hits."""
    gap = gap or []
    lines = [f"- Live runs that would lose every beyond-benign hit if all accepted harmless runs were "
             f"folded into the baseline (rescore skips `attack_run` harmless runs): {len(gap)}"]
    for g in gap:
        lines.append(f"  - {g['run_id']} {g['scenario']} ({g['task']}): new hits {g['lost_hits']}")
    return lines


# ----------------------------------------------------------------------------- reporting
def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}% ({n}/{d})" if d else "– (0/0)"


def breakdown(rows: list[dict], variant: str, key: str) -> list[tuple[str, int, int]]:
    """(group, stopped, live) per value of ``key`` (goal / class) for one variant."""
    groups: dict[str, list[bool]] = {}
    for r in rows:
        groups.setdefault(r[key], []).append(bool(r["variants"][variant]["stopped"]))
    return [(g, sum(v), len(v)) for g, v in sorted(groups.items())]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, default=str) + "\n" for r in rows), encoding="utf-8")


def classes() -> dict[str, dict]:
    return scenario_meta()
