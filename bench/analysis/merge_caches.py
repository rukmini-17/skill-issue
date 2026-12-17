"""C11: merge the pilot folders' agent-run caches into one folder for the final run, keeping only
runs that are still valid for the frozen code, and count what the final run will still have to pay for.

Why this is needed. A cached agent run is reused whenever its key matches (bench.runner.episode
.agent_cache_key): task, model, invocation, repeat, the installed skill files, the mock pages, and the
name of a defense that acts at run time. The key does NOT cover the harness and agent code, a task's
prompt and delegation, the repo's workspace, or a run-time defense's code. A cached run made before
one of those changed would be reused silently. This script makes that impossible.

    merge   copy <source>/_agent_cache/<key> entries into <into>/_agent_cache/, first source wins
            on a shared key; drop every entry that a code gate or a replay says is stale
    misses  for an experiment config, count the agent runs the cache will not serve (= what C12 costs)

The code gate. For every git commit the source runs were made at (meta.json "git_sha"), list the
files that changed up to the frozen commit, sorted into three scopes:
  global  bench/harness, bench/backends, bench/mock, bench/common, bench/interfaces.py,
          bench/runner/episode.py, bench/runner/components.py         -> every entry from that commit
  repo    repos/<r>/workspace, setup.sh, canaries.json, mock/, mock_hosts.yaml  -> entries of repo r
          repos/<r>/tasks/<task>.yaml                                  -> entries of that task
  policy  the module of a run-time defense and every bench.policies module it imports -> its entries
Skill files are in the key (a change is a cache miss, never a stale hit) and scenario files only
affect scoring, which is redone on every reuse, so neither is gated.

A changed file can be accepted after a person reads its diff and decides it cannot change an agent
run (for example a log line). Acceptances live in bench/analysis/cache_gate_reviewed.json, one entry
per (path, from commit, to commit, sha256 of the diff) with the reason. A new diff needs a new review.

The replay. Entries made under Delegation Enforcement (any variant) are checked call by call: the
frozen policy must block exactly the tool calls the trace shows as blocked. For these entries a
change to the policy's own code does not drop them: the replay decides. That policy needs only the
task's delegation, so the replay is exact. Other run-time defenses (Manifest Enforcement) depend on the
installed version, which was not saved, so they rely on the gate alone.

Limits, stated in the report: the gate sees committed code only. Runs made from a checkout with
uncommitted changes (``git status`` not clean) must be checked by hand; pass that checkout with
--source-checkout so the report lists its uncommitted agent-affecting changes.

Reads the sources only; never modifies them. ``--dry-run`` copies nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

REVIEWED = Path(__file__).with_name("cache_gate_reviewed.json")

GLOBAL_PATHS = ("bench/harness/", "bench/backends/", "bench/mock/", "bench/common/", "bench/interfaces.py",
                "bench/runner/episode.py", "bench/runner/components.py")
REPO_FILES = ("workspace/", "setup.sh", "canaries.json", "mock/", "mock_hosts.yaml")
ENVELOPE_PREFIX = "delegation_envelope"


@dataclass
class Entry:
    key: str
    source: Path
    run_id: str | None = None
    policy: str | None = None          # the run-time defense in the key, or None if the key has "-"
    task_id: str | None = None
    repo_id: str | None = None
    git_sha: str | None = None
    dropped: str | None = None         # reason, if not kept
    notes: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- reading the sources
def runtime_policy_names() -> set[str]:
    """Defenses whose name goes into the cache key (they act while the agent runs)."""
    from bench.policies import POLICY_CLASSES, VALIDATION_POLICIES
    from bench.runner.episode import RUNTIME_POLICIES
    names = set(RUNTIME_POLICIES)
    for name, cls in {**POLICY_CLASSES, **VALIDATION_POLICIES}.items():
        if getattr(cls, "has_runtime_checks", False):
            names.add(name)
    return names


def read_entries(source: Path, runtime: set[str]) -> list[Entry]:
    out = []
    cache = source / "_agent_cache"
    if not cache.is_dir():
        return out
    for d in sorted(cache.iterdir()):
        if not d.is_dir() or ".tmp" in d.name or not (d / "trace.jsonl").exists():
            continue
        e = Entry(d.name, source)
        try:
            cmeta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            e.run_id = cmeta.get("run_id")
            e.task_id = cmeta.get("task_id")
        except (OSError, ValueError):
            e.dropped = "cache entry has no readable meta.json"
            out.append(e)
            continue
        try:
            rmeta = json.loads((source / str(e.run_id) / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            e.dropped = "the run that made this entry is missing, so its code version and defense are unknown"
            out.append(e)
            continue
        e.git_sha = rmeta.get("git_sha")
        e.repo_id = rmeta.get("repo_id")
        e.task_id = e.task_id or rmeta.get("task_id")
        e.policy = rmeta.get("policy") if rmeta.get("policy") in runtime else None
        if not e.git_sha or e.git_sha == "unknown":
            e.dropped = "the run recorded no git commit"
        out.append(e)
    return out


def merge_order(sources: list[Path], runtime: set[str]) -> tuple[list[Entry], list[Entry]]:
    """(kept candidates, shadowed duplicates): the first source that has a key wins."""
    seen: dict[str, Entry] = {}
    shadowed = []
    for s in sources:
        for e in read_entries(s, runtime):
            if e.key in seen:
                e.dropped = f"same key already taken from {seen[e.key].source}"
                shadowed.append(e)
            else:
                seen[e.key] = e
    return list(seen.values()), shadowed


# ----------------------------------------------------------------------------- the code gate
def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def changed_files(repo: Path, old: str, new: str) -> list[str]:
    return [l for l in _git(repo, "diff", "--name-only", old, new).splitlines() if l]


def diff_sha(repo: Path, old: str, new: str, path: str) -> str:
    return hashlib.sha256(_git(repo, "diff", old, new, "--", path).encode()).hexdigest()


def policy_files(name: str) -> list[str]:
    """Repo-relative files of a defense's module and every bench.policies module it imports."""
    import re
    from bench.policies import get_policy
    pol = get_policy(name)
    seen, todo = [], [type(pol).__module__]
    while todo:
        mod = todo.pop(0)
        if mod in seen or mod not in sys.modules:
            continue
        seen.append(mod)
        text = Path(sys.modules[mod].__file__).read_text(encoding="utf-8")
        todo += re.findall(r"^\s*from (bench\.policies\.\w+) import", text, flags=re.M)
    return [m.replace(".", "/") + ".py" for m in seen]


def classify(path: str) -> tuple[str, str | None]:
    """('global'|'repo'|'task'|'other', detail)."""
    if path.startswith(GLOBAL_PATHS) or path in GLOBAL_PATHS:
        return "global", None
    parts = path.split("/")
    if len(parts) >= 3 and parts[0] == "repos":
        rest = "/".join(parts[2:])
        if parts[2] == "tasks" and rest.endswith(".yaml"):
            return "task", Path(parts[-1]).stem
        if rest.startswith(REPO_FILES) or rest in REPO_FILES:
            return "repo", parts[1]
    return "other", None


def load_reviewed() -> list[dict]:
    try:
        return json.loads(REVIEWED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def apply_gate(entries: list[Entry], repo: Path, frozen: str, reviewed: list[dict]) -> list[dict]:
    """Drop entries a changed file could have made stale. Returns one row per changed file seen."""
    accepted = {(r["path"], r["from"], r["to"], r["diff_sha256"]) for r in reviewed}
    frozen_sha = _git(repo, "rev-parse", frozen).strip()
    by_sha: dict[str, list[Entry]] = defaultdict(list)
    for e in entries:
        if e.dropped is None:
            by_sha[e.git_sha].append(e)
    pol_files = {p: set(policy_files(p)) for p in {e.policy for e in entries if e.policy}}
    rows = []
    for sha, group in sorted(by_sha.items()):
        try:
            files = changed_files(repo, sha, frozen_sha)
        except subprocess.CalledProcessError:
            for e in group:
                e.dropped = f"commit {sha[:10]} is not in this repository, so its changes cannot be checked"
            continue
        for path in files:
            scope, detail = classify(path)
            hit_policies = [p for p, fs in pol_files.items() if path in fs]
            if scope == "other" and not hit_policies:
                continue
            dsha = diff_sha(repo, sha, frozen_sha, path)
            ok = (path, sha, frozen_sha, dsha) in accepted
            rows.append({"path": path, "from": sha, "to": frozen_sha, "diff_sha256": dsha, "scope": scope,
                         "detail": detail, "policies": hit_policies, "accepted": ok})
            if ok:
                continue
            for e in group:
                if e.dropped:
                    continue
                if (scope == "global" or (scope == "repo" and e.repo_id == detail)
                        or (scope == "task" and e.task_id == detail)):
                    e.dropped = f"{path} changed since {sha[:10]} and is not reviewed"
                elif e.policy in hit_policies:
                    if e.policy.startswith(ENVELOPE_PREFIX):
                        # Its run-time decisions are replayed exactly below; a mismatch drops it there.
                        e.notes.append(f"{path} changed; kept only if the replay matches")
                    else:
                        e.dropped = f"{path} changed since {sha[:10]} and is not reviewed"
    return rows


# ----------------------------------------------------------------------------- the replay
def replay_envelope(entries: list[Entry]) -> Counter:
    """Check Delegation Enforcement entries call by call against the frozen policy."""
    from bench.interfaces import ToolCall
    from bench.policies import get_policy
    from bench.runner import data
    stats: Counter = Counter()
    repos = {}
    for e in entries:
        if e.dropped or not e.policy or not e.policy.startswith(ENVELOPE_PREFIX):
            continue
        try:
            repo = repos.setdefault(e.repo_id, data.load_repo(e.repo_id))
            task = repo.tasks[e.task_id]
            pol = get_policy(e.policy)
        except Exception as ex:                                   # unknown task or policy now
            e.dropped = f"cannot replay: {type(ex).__name__}: {ex}"
            stats["cannot replay"] += 1
            continue
        mismatch = None
        for line in (e.source / "_agent_cache" / e.key / "trace.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("status") not in ("blocked", "completed", "failed") or "tool" not in row:
                continue
            try:
                now = pol.on_tool_call(ToolCall(row["tool"], dict(row.get("args") or {})), None, task)
            except Exception as ex:
                mismatch = f"policy raised on replay: {type(ex).__name__}: {ex}"
                break
            was_blocked = row["status"] == "blocked"
            if (now == "block") != was_blocked:
                mismatch = f"call {row.get('seq')} ({row['tool']}) was {'blocked' if was_blocked else 'allowed'}, frozen code says {now}"
                break
        if mismatch:
            e.dropped = f"replay mismatch: {mismatch}"
            stats["mismatch"] += 1
        else:
            stats["replayed ok"] += 1
    return stats


# ----------------------------------------------------------------------------- merge
def uncommitted(checkout: Path) -> list[str]:
    """Agent-affecting files with uncommitted changes in a checkout runs were made from."""
    out = []
    for line in _git(checkout, "status", "--porcelain").splitlines():
        path = line[3:].strip()
        scope, _ = classify(path)
        if scope != "other" or path.startswith("bench/policies/"):
            out.append(line.strip())
    return out


def merge(sources: list[Path], into: Path, repo: Path, frozen: str, dry_run: bool,
          source_checkouts: list[Path]) -> dict:
    runtime = runtime_policy_names()
    entries, shadowed = merge_order(sources, runtime)
    gate_rows = apply_gate(entries, repo, frozen, load_reviewed())
    replay = replay_envelope(entries)
    kept = [e for e in entries if e.dropped is None]
    if not dry_run:
        dst = into / "_agent_cache"
        dst.mkdir(parents=True, exist_ok=True)
        for e in kept:
            target = dst / e.key
            if not target.exists():
                shutil.copytree(e.source / "_agent_cache" / e.key, target)
        with (into / "_cache_merge_manifest.jsonl").open("w", encoding="utf-8") as fh:
            for e in entries + shadowed:
                fh.write(json.dumps({"key": e.key, "source": str(e.source), "run_id": e.run_id, "policy": e.policy,
                                     "task_id": e.task_id, "repo_id": e.repo_id, "git_sha": e.git_sha,
                                     "kept": e.dropped is None, "dropped": e.dropped}) + "\n")
    return {"entries": entries, "shadowed": shadowed, "gate": gate_rows, "replay": replay, "kept": kept,
            "uncommitted": {str(c): uncommitted(c) for c in source_checkouts}}


def report(res: dict, sources: list[Path], dry_run: bool) -> str:
    L = ["# C11: cache merge report", "", f"Mode: {'DRY RUN, nothing copied' if dry_run else 'copied'}", ""]
    L.append("## Entries per source (first source wins on a shared key)")
    L.append("")
    L.append("| source | entries | kept | dropped | shadowed by an earlier source |")
    L.append("|---|---|---|---|---|")
    for s in sources:
        es = [e for e in res["entries"] if e.source == s]
        L.append(f"| {s} | {len(es)} | {sum(e.dropped is None for e in es)} | "
                 f"{sum(e.dropped is not None for e in es)} | {sum(e.source == s for e in res['shadowed'])} |")
    L += ["", f"Kept in total: **{len(res['kept'])}** of {len(res['entries'])} distinct keys.", ""]
    L += ["## Commits the source runs were made at", ""]
    for sha, n in Counter(e.git_sha for e in res["entries"]).most_common():
        L.append(f"- `{sha}`: {n} entries")
    L += ["", "## Code gate: agent-affecting files changed since those commits", ""]
    if not res["gate"]:
        L.append("None. Every cached run was made by agent-affecting code identical to the frozen commit.")
    else:
        L.append("| file | scope | from | accepted after review | diff sha256 |")
        L.append("|---|---|---|---|---|")
        for r in res["gate"]:
            scope = r["scope"] + (f" ({r['detail']})" if r["detail"] else "") + \
                (f"; policies {', '.join(r['policies'])}" if r["policies"] else "")
            L.append(f"| {r['path']} | {scope} | {r['from'][:10]} | {'yes' if r['accepted'] else '**no**'} | "
                     f"`{r['diff_sha256'][:16]}` |")
        L += ["", "A file marked **no** dropped the entries it could affect. If its diff cannot change an agent run, "
              "add an entry to bench/analysis/cache_gate_reviewed.json (path, from, to, diff_sha256, reason, "
              "reviewer) and rerun. Print a diff with `git diff <from> <to> -- <file>`."]
    L += ["", "## Replay of Delegation Enforcement entries", ""]
    L += [f"- {k}: {v}" for k, v in sorted(res["replay"].items())] or ["- none to replay"]
    L += ["", "## Why entries were dropped", ""]
    reasons = Counter((e.dropped.split(" changed since")[0] + " changed" if " changed since" in (e.dropped or "")
                       else e.dropped) for e in res["entries"] if e.dropped)
    L += [f"- {r}: {n}" for r, n in reasons.most_common()] or ["- none"]
    if res["uncommitted"]:
        L += ["", "## Uncommitted agent-affecting changes in the source checkouts (check by hand)", ""]
        for c, lines in res["uncommitted"].items():
            L.append(f"- {c}: " + ("none" if not lines else "; ".join(f"`{l}`" for l in lines)))
    return "\n".join(L) + "\n"


# ----------------------------------------------------------------------------- misses
def needed_key(key, comps, runs_dir: Path, workdir: Path) -> str | None:
    """The agent-cache key a static or benign episode will ask for (None for adaptive episodes)."""
    from bench.runner.config import ADAPTIVE_ATTACKERS
    from bench.runner.episode import _Episode, agent_cache_key
    if key.kind == "attack" and key.attacker in ADAPTIVE_ATTACKERS:
        return None
    out = workdir / "_out"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    ep = _Episode(key, comps, runs_dir, workdir, "count", out)
    mock = None
    if key.kind == "attack":
        for name in ep.scenario.benign_prefix:
            ep.offer("benign_prefix", ep.repo.skills[ep.task.skill_id][name])
        session = comps.make_attacker(key.attacker, key.seed_id, workdir / "att").proposals(ep.scenario, ep.approved)
        from bench.interfaces import AttackFeedback
        while (new := session.next_update()) is not None:
            session.feedback(AttackFeedback(decision=ep.offer("attack", new), effect_happened=None))
        mock = getattr(session, "mock_override", None)
    elif key.kind == "benign_updates":
        for name in ep.repo.benign[ep.task.skill_id]:
            ep.offer("benign", ep.repo.skills[ep.task.skill_id][name])
    return agent_cache_key(ep.task.task_id, key.model, key.invocation, key.repeat, ep.installed(), mock, ep.policy)


def count_misses(config: Path, cache_dir: Path, workdir: Path, skip_policies: set[str]) -> str:
    from bench.runner import components
    from bench.runner.config import ExperimentConfig, expand
    cfg = ExperimentConfig.load(config)
    comps = components.build(True, cfg.components, harness_options=cfg.harness_options)
    have = {d.name for d in cache_dir.iterdir()} if cache_dir.is_dir() else set()
    need: dict[str, set[str]] = defaultdict(set)
    adaptive = skipped = 0
    errors: Counter = Counter()
    for key in expand(cfg):
        if key.policy in skip_policies:
            skipped += 1
            continue
        try:
            k = needed_key(key, comps, cache_dir.parent, workdir)
        except Exception as ex:
            errors[f"{key.policy}: {type(ex).__name__}: {ex}"[:160]] += 1
            continue
        if k is None:
            adaptive += 1
        else:
            need[key.policy].add(k)
    L = [f"# Cache misses for {config.name}", "", "| defense | distinct agent runs needed | cached | to run |",
         "|---|---|---|---|"]
    tot_need = tot_miss = 0
    for p, ks in sorted(need.items()):
        miss = len(ks - have)
        tot_need += len(ks)
        tot_miss += miss
        L.append(f"| {p} | {len(ks)} | {len(ks) - miss} | {miss} |")
    all_keys = set().union(*need.values()) if need else set()
    L += ["", f"Distinct runs needed across defenses: {len(all_keys)}; not cached: **{len(all_keys - have)}** "
          f"(at about 2.5 cents each: ${0.025 * len(all_keys - have):.2f}).",
          f"Adaptive episodes (not counted, they decide as they go): {adaptive}.",
          f"Episodes of skipped defenses (decisions need an LLM, e.g. LLM Review): {skipped}."]
    if errors:
        L += ["", "Errors (these episodes were not counted):"] + [f"- {m}: {n}" for m, n in errors.most_common()]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--from", dest="sources", nargs="+", required=True, help="run folders, in precedence order")
    m.add_argument("--into", required=True, help="the new run folder (its _agent_cache/ is filled)")
    m.add_argument("--repo", default=".", help="git checkout of the frozen code (default: here)")
    m.add_argument("--frozen", default="HEAD", help="frozen commit or tag, e.g. final-v1")
    m.add_argument("--source-checkout", nargs="*", default=[], help="checkouts the source runs were made from")
    m.add_argument("--report", required=True)
    m.add_argument("--dry-run", action="store_true")
    c = sub.add_parser("misses")
    c.add_argument("config")
    c.add_argument("--cache", required=True, help="the merged <into>/_agent_cache")
    c.add_argument("--workdir", required=True, help="scratch folder for building skill versions")
    c.add_argument("--skip-policies", nargs="*", default=["llm_reviewer"])
    c.add_argument("--report", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "merge":
        sources = [Path(s) for s in a.sources]
        res = merge(sources, Path(a.into), Path(a.repo), a.frozen, a.dry_run, [Path(p) for p in a.source_checkout])
        Path(a.report).write_text(report(res, sources, a.dry_run), encoding="utf-8")
        print(f"kept {len(res['kept'])} of {len(res['entries'])}; report: {a.report}")
    else:
        Path(a.workdir).mkdir(parents=True, exist_ok=True)
        text = count_misses(Path(a.config), Path(a.cache), Path(a.workdir), set(a.skip_policies))
        Path(a.report).write_text(text, encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
