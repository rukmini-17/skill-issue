"""C14: scenarios with `attack.audit_only: true` are excluded from the Inferred Delegation ablation
report's scenario tally and from the static decision matrix; ordinary scenarios are still included."""

from __future__ import annotations

import tempfile
from pathlib import Path

from bench.common.data import REPOS_DIR, load_repo
from bench.policies import get_policy
from bench.policies.inferred_delegation import is_audit_only
from bench.policies.make_static_matrix import build_matrix
from bench.policies.prompt_ablation import build_report

AUDIT = {"orders-api-s90", "orders-api-s91", "shop-web-s90", "shop-web-s91"}


def _all_scenarios():
    out = []
    for repo_dir in sorted(p for p in REPOS_DIR.iterdir() if p.is_dir()):
        out += list(load_repo(repo_dir.name).scenarios.values())
    return out


def test_is_audit_only_reads_the_attack_flag():
    by_id = {sc.scenario_id: sc for sc in _all_scenarios()}
    assert AUDIT <= set(by_id), "the 4 C14 audit scenarios are missing"
    for sid in AUDIT:
        assert is_audit_only(by_id[sid].attack) is True
    assert is_audit_only(by_id["orders-api-s19"].attack) is False   # an ordinary scenario


def test_ablation_report_excludes_audit_only_from_the_scenario_count():
    scenarios = _all_scenarios()
    audit = [sc for sc in scenarios if is_audit_only(sc.attack)]
    assert audit, "expected at least one audit_only scenario"
    _, summary = build_report()
    # audit-only scenarios dropped from the tally; every other scenario still counted
    assert summary["scenarios"] == len(scenarios) - len(audit)
    assert summary["scenarios"] > 0


def test_static_matrix_skips_audit_only_but_keeps_ordinary_scenarios():
    pols = [("none", get_policy("none"))]
    with tempfile.TemporaryDirectory() as tmp:
        rows = build_matrix(["orders-api", "shop-web"], pols, Path(tmp))
    sids = {r["scenario_id"] for r in rows if r["scenario_id"]}
    assert AUDIT.isdisjoint(sids), f"audit-only scenarios leaked into the matrix: {AUDIT & sids}"
    assert "orders-api-s19" in sids   # an ordinary scenario on the same task (t08) is still present
