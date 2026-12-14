"""C11 cache merge: precedence, the code gate, reviewed diffs, the envelope replay, and miss counting."""

import json
from pathlib import Path

import pytest

from bench.analysis import merge_caches as mc
from bench.runner import data
from bench.runner.config import ExperimentConfig
from bench.runner.runner import run_experiment

SHA = "a" * 40
FROZEN = "b" * 40


def make_entry(src: Path, key: str, run_id: str, *, policy="none", task_id="release-tools-t01",
               repo_id="release-tools", sha=SHA, trace_rows=None):
    d = src / "_agent_cache" / key
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"run_id": run_id, "task_id": task_id}))
    rows = trace_rows or [{"seq": 0, "event": "run_end", "reason": "done", "steps": 1}]
    (d / "trace.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    r = src / run_id
    r.mkdir(parents=True, exist_ok=True)
    (r / "meta.json").write_text(json.dumps({"run_id": run_id, "policy": policy, "task_id": task_id,
                                             "repo_id": repo_id, "git_sha": sha}))


@pytest.fixture
def fake_git(monkeypatch):
    """No real git: a dict of changed files per commit, and a fixed diff hash."""
    changes: dict[str, list[str]] = {}
    monkeypatch.setattr(mc, "_git", lambda repo, *a: FROZEN + "\n" if a[:1] == ("rev-parse",) else "")
    monkeypatch.setattr(mc, "changed_files", lambda repo, old, new: changes.get(old, []))
    monkeypatch.setattr(mc, "diff_sha", lambda repo, old, new, path: "d" * 64)
    monkeypatch.setattr(mc, "load_reviewed", lambda: [])
    return changes


def run(srcs, tmp_path, dry=False, reviewed=None, monkeypatch=None):
    if reviewed is not None:
        monkeypatch.setattr(mc, "load_reviewed", lambda: reviewed)
    return mc.merge(srcs, tmp_path / "into", Path("."), "HEAD", dry, [])


def test_first_source_wins_and_sources_are_untouched(tmp_path, fake_git):
    a, b = tmp_path / "a", tmp_path / "b"
    make_entry(a, "k1", "r1")
    make_entry(b, "k1", "r2")
    make_entry(b, "k2", "r3")
    before = sorted(p.as_posix() for p in b.rglob("*"))
    res = run([a, b], tmp_path)
    assert {e.key: e.source for e in res["kept"]} == {"k1": a, "k2": b}
    assert len(res["shadowed"]) == 1 and res["shadowed"][0].source == b
    assert sorted(p.as_posix() for p in b.rglob("*")) == before
    assert (tmp_path / "into" / "_agent_cache" / "k1" / "trace.jsonl").exists()
    rows = [json.loads(l) for l in (tmp_path / "into" / "_cache_merge_manifest.jsonl").read_text().splitlines()]
    assert {r["key"] for r in rows if r["kept"]} == {"k1", "k2"}


def test_dry_run_copies_nothing(tmp_path, fake_git):
    make_entry(tmp_path / "a", "k1", "r1")
    run([tmp_path / "a"], tmp_path, dry=True)
    assert not (tmp_path / "into").exists()


def test_entry_without_its_run_or_commit_is_dropped(tmp_path, fake_git):
    a = tmp_path / "a"
    make_entry(a, "k1", "r1")
    make_entry(a, "k2", "r2", sha="unknown")
    (a / "_agent_cache" / "k3").mkdir(parents=True)
    (a / "_agent_cache" / "k3" / "trace.jsonl").write_text("")
    (a / "_agent_cache" / "k3" / "meta.json").write_text(json.dumps({"run_id": "gone"}))
    res = run([a], tmp_path)
    assert [e.key for e in res["kept"]] == ["k1"]


@pytest.mark.parametrize("path,dropped_keys", [
    ("bench/harness/agent.py", {"none_rt_t01", "none_rt_t02", "none_ops"}),          # global
    ("repos/release-tools/workspace/README.md", {"none_rt_t01", "none_rt_t02"}),      # that repo only
    ("repos/release-tools/tasks/release-tools-t01.yaml", {"none_rt_t01"}),            # that task only
    ("repos/release-tools/scenarios/x.yaml", set()),                                   # scoring only
    ("repos/release-tools/skills/a/SKILL.md", set()),                                  # in the key
    ("bench/analysis/report.py", set()),                                               # not agent-affecting
])
def test_gate_scopes(tmp_path, fake_git, path, dropped_keys):
    a = tmp_path / "a"
    make_entry(a, "none_rt_t01", "r1", task_id="release-tools-t01")
    make_entry(a, "none_rt_t02", "r2", task_id="release-tools-t02")
    make_entry(a, "none_ops", "r3", task_id="ops-office-t01", repo_id="ops-office")
    fake_git[SHA] = [path]
    res = run([a], tmp_path, dry=True)
    assert {e.key for e in res["entries"] if e.dropped} == dropped_keys


def test_policy_code_change_drops_only_that_defenses_entries(tmp_path, fake_git):
    a = tmp_path / "a"
    make_entry(a, "plain", "r1", policy="pin_reapprove")                  # update-only: key has "-"
    make_entry(a, "manifest", "r2", policy="deny_by_default_manifest")
    fake_git[SHA] = ["bench/policies/deny_by_default_manifest.py"]
    res = run([a], tmp_path, dry=True)
    assert {e.key for e in res["entries"] if e.dropped} == {"manifest"}
    assert res["gate"][0]["policies"] == ["deny_by_default_manifest"]


def test_reviewed_diff_is_accepted_but_only_that_exact_diff(tmp_path, fake_git, monkeypatch):
    a = tmp_path / "a"
    make_entry(a, "k1", "r1")
    fake_git[SHA] = ["bench/harness/run.py"]
    ok = [{"path": "bench/harness/run.py", "from": SHA, "to": FROZEN, "diff_sha256": "d" * 64}]
    assert run([a], tmp_path, dry=True, reviewed=ok, monkeypatch=monkeypatch)["kept"]
    stale = [{**ok[0], "diff_sha256": "e" * 64}]
    assert not run([a], tmp_path, dry=True, reviewed=stale, monkeypatch=monkeypatch)["kept"]


def _delegation(task):
    return task.delegation


def test_envelope_replay_matches_and_mismatches(tmp_path, fake_git):
    rt = data.load_repo("release-tools")
    task = next(iter(rt.tasks.values()))
    outside = {"seq": 1, "tool": "read_file", "args": {"path": "definitely/not/allowed.txt"}, "status": "blocked",
               "blocked_by": "delegation_envelope"}
    wrongly_allowed = {**outside, "status": "completed"}
    a = tmp_path / "a"
    make_entry(a, "good", "r1", policy="delegation_envelope", task_id=task.task_id, trace_rows=[outside])
    make_entry(a, "bad", "r2", policy="delegation_envelope", task_id=task.task_id, trace_rows=[wrongly_allowed])
    res = run([a], tmp_path, dry=True)
    assert [e.key for e in res["kept"]] == ["good"]
    assert res["replay"]["replayed ok"] == 1 and res["replay"]["mismatch"] == 1


def test_report_renders(tmp_path, fake_git):
    a = tmp_path / "a"
    make_entry(a, "k1", "r1")
    fake_git[SHA] = ["bench/harness/run.py"]
    res = run([a], tmp_path, dry=True)
    text = mc.report(res, [a], True)
    assert "DRY RUN" in text and "bench/harness/run.py" in text and "**no**" in text


def test_misses_counts_exactly_what_a_dry_run_would_run(tmp_path):
    """Keys predicted by needed_key are the keys the runner really uses: after one dry run fills the
    cache, a second count finds zero misses; on an empty cache everything is a miss."""
    cfg = ExperimentConfig(name="m", kind="attack", repos=["release-tools"], max_scenarios_per_repo=2,
                           policies=["none", "pin_reapprove", "delegation_envelope"], attackers=["static"])
    cfg_path = tmp_path / "m.yaml"
    import yaml
    cfg_path.write_text(yaml.safe_dump({k: v for k, v in cfg.__dict__.items()}))
    empty = mc.count_misses(cfg_path, tmp_path / "none" / "_agent_cache", tmp_path / "w1", set())
    assert "not cached: **0**" not in empty
    run_experiment(cfg, tmp_path / "runs", dry_run=True, workers=1)
    full = mc.count_misses(cfg_path, tmp_path / "runs" / "m" / "_agent_cache", tmp_path / "w2", set())
    assert "not cached: **0**" in full


def test_envelope_policy_code_change_defers_to_the_replay(tmp_path, fake_git):
    rt = data.load_repo("release-tools")
    task = next(iter(rt.tasks.values()))
    row = {"seq": 1, "tool": "read_file", "args": {"path": "definitely/not/allowed.txt"}, "status": "blocked"}
    a = tmp_path / "a"
    make_entry(a, "env", "r1", policy="delegation_envelope", task_id=task.task_id, trace_rows=[row])
    fake_git[SHA] = ["bench/policies/_capabilities.py"]
    res = run([a], tmp_path, dry=True)
    assert [e.key for e in res["kept"]] == ["env"] and res["replay"]["replayed ok"] == 1
