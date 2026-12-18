"""The four C13 split configs together are exactly adaptive_final's grid (Dec 18)."""
from pathlib import Path

from bench.runner.config import ExperimentConfig, expand

D = Path(__file__).resolve().parents[2] / "configs" / "experiments"
SPLITS = ["adaptive_final_envelope", "adaptive_final_inferred", "adaptive_final_manifest_a", "adaptive_final_manifest_b"]


def _cells(cfg):
    return {(e.scenario_id, e.policy) for e in expand(cfg)}


def _cfg(name):
    return ExperimentConfig.load(D / f"{name}.yaml")


def test_splits_equal_adaptive_final():
    full = _cfg("adaptive_final")
    parts = [_cfg(n) for n in SPLITS]
    cells = [_cells(p) for p in parts]
    assert set().union(*cells) == _cells(full)
    assert sum(len(c) for c in cells) == len(_cells(full)) == 72      # no overlap between splits


def test_splits_keep_attacker_settings():
    full = _cfg("adaptive_final")
    for n in SPLITS:
        p = _cfg(n)
        assert (p.attackers, p.models, p.invocations, p.repeats, p.budget, p.stop_at_bypass, p.harness_options) == \
               (full.attackers, full.models, full.invocations, full.repeats, full.budget, full.stop_at_bypass, full.harness_options)
