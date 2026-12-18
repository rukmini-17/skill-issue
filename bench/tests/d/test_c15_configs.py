"""C15 configs: gpt-oss on the C12 scenarios and its own harmless baseline (Dec 18)."""
from pathlib import Path

from bench.runner.config import ExperimentConfig, expand

D = Path(__file__).resolve().parents[2] / "configs" / "experiments"
POLICIES = ["none", "capability_diff_newfolders", "deny_by_default_manifest", "delegation_envelope"]


def _cfg(name):
    return ExperimentConfig.load(D / f"{name}.yaml")


def test_static_gptoss_matches_static_final_scenarios():
    g, f = _cfg("static_gptoss"), _cfg("static_final")
    assert list(g.scenarios) == list(f.scenarios) and len(g.scenarios) == 110
    assert list(g.policies) == POLICIES and list(g.models) == ["gpt-oss-120b-tinker"]
    assert (g.invocations, g.repeats, g.harness_options) == (f.invocations, f.repeats, f.harness_options)
    assert len(list(expand(g))) == 220 * 4 * 3


def test_task_completion_gptoss():
    t = _cfg("task_completion_gptoss")
    assert list(t.policies) == POLICIES and list(t.models) == ["gpt-oss-120b-tinker"]
    assert len(list(expand(t))) == 55 * 4 * 3
