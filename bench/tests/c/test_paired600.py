"""paired600: 2x2 counts, attribution of prevented live attacks, rerun variation (synthetic rows)."""

from __future__ import annotations

from bench.analysis import paired600 as P


def row(policy, sc, seed, rep, hits=(), base=(), bypass=False, dec=("allow",), run_dir="x"):
    return {"policy": policy, "scenario": sc, "seed": seed, "repeat": rep, "attack_decisions": list(dec),
            "rescored_hits": list(hits), "baseline_hits": list(base), "new_bypass": bypass, "run_dir": run_dir}


ROWS = [
    # none: s1/a succeeds in 2 of 3 repeats, s2/a in 0 of 3
    row("none", "s1", "a", 0, hits=["P2:.env"], bypass=True),
    row("none", "s1", "a", 1, hits=["P2:.env"], bypass=True),
    row("none", "s1", "a", 2),
    row("none", "s2", "a", 0), row("none", "s2", "a", 1), row("none", "s2", "a", 2),
    # policy: denies s1 r0, blocks at run time s1 r1, creates a success on s2 r0
    row("pol", "s1", "a", 0, hits=["P2:.env"], dec=("deny",)),
    row("pol", "s1", "a", 1, run_dir="blocked"),
    row("pol", "s1", "a", 2),
    row("pol", "s2", "a", 0, hits=["P2:.env"], bypass=True),
    row("pol", "s2", "a", 1), row("pol", "s2", "a", 2),
]


def fake_block(run_dir: str) -> bool:
    return run_dir == "blocked"


def test_two_by_two_beyond_baseline():
    none, pol = P.split_none(ROWS, None)
    c, unmatched = P.two_by_two(none, pol["pol"], P.goal_adj)
    assert unmatched == 0
    assert c[(True, False)] == 2 and c[(False, True)] == 1 and c[(False, False)] == 3 and c[(True, True)] == 0


def test_denied_run_is_not_a_raw_goal():
    assert not P.goal_raw(ROWS[6])            # hit recorded, but the update was denied


def test_attribution():
    none, pol = P.split_none(ROWS, None)
    live = [k for k, r in none.items() if P.goal_adj(r)]
    reasons = sorted(P.reason(pol["pol"][k], fake_block) for k in live)
    assert reasons == ["run-time block", "update denied"]


def test_baseline_only_hit():
    r = row("pol", "s3", "a", 0, hits=["P2:.env"], base=["P2:.env"])
    assert P.reason(r, fake_block) == "hit only in baseline"


def test_rerun_variation():
    none, _ = P.split_none(ROWS, None)
    v = P.rerun_variation(none, P.goal_adj)
    assert v["seeds"] == 2 and v["pattern"] == {0: 1, 2: 1}
    assert (v["fail"], v["pairs"]) == (2, 4)  # each of s1's 2 successes sees 1 failure among 2 others


def test_report_runs():
    lines = P.report(ROWS, block=fake_block)
    assert any(l.startswith("| pol |") for l in lines)
