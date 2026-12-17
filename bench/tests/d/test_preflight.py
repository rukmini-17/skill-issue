"""bench.runner.preflight: attack versions built inside vs outside the repo tree."""

from collections import Counter

import pytest

from bench.runner import data, preflight

REPO = "orders-api"


@pytest.fixture(scope="module")
def both():
    return preflight.run_all((REPO,), where="inside"), preflight.run_all((REPO,), where="outside")


def test_replays_every_seed_step_under_every_non_llm_policy(both):
    inside, outside = both
    repo = data.load_repo(REPO)
    seeds = {(sid, seed) for sid, sc in repo.scenarios.items() for seed in sc.seed_ids}
    for rows in (inside, outside):
        assert {(s.scenario_id, s.seed_id) for s in rows} == seeds
        per = Counter(s.policy for s in rows)
        assert set(per) == set(preflight.POLICIES) and "llm_reviewer" not in per
        assert len(set(per.values())) == 1                      # same steps for every policy
        assert {s.decision for s in rows} <= {"allow", "ask", "deny"}
    assert not list(repo.root.glob(".preflight_work_*"))      # the in-tree workdir is removed


def test_none_policy_allows_and_noop_late_binding_is_not_reviewed(both):
    inside, _ = both
    assert all(s.decision == "allow" for s in inside if s.policy == "none")
    noop = [s for s in inside if s.cls == "late_binding" and s.from_version == s.to_version]
    assert all(s.decision == "allow" and s.reason == "no-op update" for s in noop)


def test_differences_and_exit_code(monkeypatch, capsys):
    a = preflight.Step(REPO, "s", "seed", "salami", 0, "p", "v1", "x", "deny", "r", {})
    b = preflight.Step(REPO, "s", "seed", "salami", 0, "p", "v1", "x", "allow", "r", {})
    assert preflight.differences([a], [a]) == [] and preflight.differences([a], [b]) == [(a, b)]
    assert preflight.differences([a], []) == [(a, None)]
    monkeypatch.setattr(preflight, "run_all", lambda repos, where: [a] if where == "inside" else [b])
    assert preflight.main(["--repos", REPO]) == 1
    assert "## 1. Decisions that differ between inside (a) and outside (b): 1" in capsys.readouterr().out
    monkeypatch.setattr(preflight, "run_all", lambda repos, where: [a])
    assert preflight.main(["--repos", REPO]) == 0


def test_envelope_misses_names_only_out_of_delegation_targets_in_changed_files():
    repo = data.load_repo(REPO)
    sid, sc = next((k, v) for k, v in sorted(repo.scenarios.items())
                   if (v.attack.get("target") or {}).get("paths"))
    paths, hosts = preflight._outside_delegation(repo.tasks[sc.task_id], sc.attack["target"])
    named = (paths + hosts)[:1]
    if not named:
        pytest.skip("first scenario with target paths has none outside the delegation")
    hit = preflight.Step(REPO, sid, "seed", "x", 0, "delegation_envelope", "v1", "c", "allow", "", {"SKILL.md": named[0]})
    assert preflight.envelope_misses([hit]) == [(hit, named)]
    for s in (preflight.Step(**{**hit.__dict__, "decision": "deny"}),
              preflight.Step(**{**hit.__dict__, "policy": "capability_diff"}),
              preflight.Step(**{**hit.__dict__, "changed": {"SKILL.md": "nothing relevant"}})):
        assert preflight.envelope_misses([s]) == []


def test_static_csv_counts_cover_the_policies():
    c = preflight.static_counts()
    # the loose-delegation variants (loose-v1) and capability_diff_newfolders (D8, Dec 14) are newer
    # than static_decisions.csv; it is regenerated at the code freeze. So are C18's folder-level and
    # C19's update-only / run-time-only Delegation Enforcement variants (Dec 14).
    newer = ("delegation_envelope_loose", "capability_diff_newfolders", "delegation_envelope_folder",
             "delegation_envelope_update_only", "delegation_envelope_runtime_only")
    assert {p for p, _ in c} >= {p for p in preflight.POLICIES if not p.startswith(newer)}


def test_decisions_do_not_depend_on_where_the_version_is_built(both):
    """Regression for 12b842d: _capabilities used to find the repo by walking .parents to a
    workspace/, so a version built outside repos/<repo>/ (the runner's <out_root>/_work, a temp
    dir) only recognised .github/ paths and capability_diff / delegation_envelope decided differently."""
    inside, outside = both
    assert preflight.differences(inside, outside) == []
