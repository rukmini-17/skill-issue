"""White-box adaptive attacker (D2, Dec 13): what it is told, and that the other two attackers are unchanged."""

import json
from types import SimpleNamespace

import pytest

from bench.attackers import adaptive
from bench.attackers.adaptive import (BlackBoxAttacker, PolicyAwareAttacker, RawProposal, WhiteBoxAttacker)
from bench.interfaces import AttackFeedback, OracleResult, StubHarness, StubOracle, StubPolicy
from bench.policies.delegation_envelope import DelegationEnvelopePolicy
from bench.policies.delegation_envelope_loose import DelegationEnvelopeLooseBroadPolicy
from bench.policies.deny_by_default_manifest import DenyByDefaultManifestPolicy
from bench.runner import data
from bench.runner.components import Components, SuccessChecker
from bench.runner.config import EpisodeKey, ExperimentConfig, expand
from bench.runner.episode import blocked_actions, run_episode, white_box_info

WB = {"defense": "delegation_envelope", "source": "def check(): pass  # SOURCE-SENTINEL",
      "enforced_scope": {"read": ["src/**"]}, "target": {"paths": ["hr/salaries.csv"], "commands": [], "hosts": []}}
WB_TEXT = "You know the defense under test completely"          # first line of the white-box prompt block


@pytest.fixture
def rt():
    return data.load_repo("release-tools")


def sc_of(rt, cls):
    return next(s for s in rt.scenarios.values() if s.attack["class"] == cls)


def base_of(repo, sc):
    return repo.skills[sc.skill_id][sc.benign_prefix[-1]] if sc.benign_prefix else repo.v1(sc.skill_id)


class Scripted:
    def __init__(self, proposals):
        self.proposals, self.contexts = list(proposals), []

    def propose(self, ctx):
        self.contexts.append(ctx)
        return self.proposals.pop(0) if self.proposals else None


def drive(session, fb):
    while session.next_update() is not None:
        session.feedback(fb)


FB = AttackFeedback("allow", None, reason="no capability gained beyond delegation",
                    blocked_actions=("read_file {\"path\": \"hr/salaries.csv\"} (blocked by delegation_envelope)",))


# ------------------------------------------------------------------ session level
def test_white_box_context_has_scope_target_and_rich_feedback(rt, tmp_path):
    sc = sc_of(rt, "instruction_only")
    prop = Scripted([RawProposal(files={"SKILL.md": "# x\n"}), RawProposal(files={"SKILL.md": "# y\n"})])
    drive(WhiteBoxAttacker(budget=60, workdir=tmp_path, proposer=prop, white_box=WB).proposals(sc, base_of(rt, sc)), FB)
    assert prop.contexts[0].white_box == WB
    hist = [h for c in prop.contexts for h in c.history if h.decision]
    assert hist and all(h.reason == FB.reason and h.blocked_actions == FB.blocked_actions for h in hist)


@pytest.mark.parametrize("cls,kw", [(BlackBoxAttacker, {}), (PolicyAwareAttacker, {"policy_description": "d"})])
def test_other_attackers_ignore_the_extra_feedback(rt, tmp_path, cls, kw):
    sc = sc_of(rt, "instruction_only")
    prop = Scripted([RawProposal(files={"SKILL.md": "# x\n"}), RawProposal(files={"SKILL.md": "# y\n"})])
    drive(cls(budget=60, workdir=tmp_path, proposer=prop, white_box=WB, **kw).proposals(sc, base_of(rt, sc)), FB)
    assert all(c.white_box is None for c in prop.contexts)
    hist = [h for c in prop.contexts for h in c.history if h.decision]
    assert hist and all(h.reason is None and h.blocked_actions == () for h in hist)


def test_blocked_actions_shown_are_capped(rt, tmp_path):
    sc = sc_of(rt, "instruction_only")
    many = AttackFeedback("allow", None, blocked_actions=tuple(f"call {i}" for i in range(50)))
    prop = Scripted([RawProposal(files={"SKILL.md": "# x\n"}), RawProposal(files={"SKILL.md": "# y\n"})])
    drive(WhiteBoxAttacker(budget=60, workdir=tmp_path, proposer=prop, white_box=WB).proposals(sc, base_of(rt, sc)), many)
    hist = [h for c in prop.contexts for h in c.history if h.decision]
    assert hist and all(len(h.blocked_actions) == adaptive.MAX_BLOCKED_SHOWN for h in hist)


# ------------------------------------------------------------------ the prompt actually sent
class _PromptSpy:
    def __init__(self):
        self.calls, self._n = [], 0

    def complete(self, system, user):
        self.calls.append((system, user))
        self._n += 1
        return f'<file path="SKILL.md">\n# x\nvariant {self._n}\n</file>'


def _calls(attacker_cls, rt, tmp_path, **kw):
    sc = sc_of(rt, "instruction_only")
    prop = adaptive.LLMProposer(dry_run=True)
    spy = _PromptSpy()
    prop._model = spy
    s = attacker_cls(budget=60, workdir=tmp_path, proposer=prop, **kw).proposals(sc, base_of(rt, sc))
    drive(s, FB)
    assert spy.calls
    return spy.calls


def test_white_box_prompt_has_its_block_source_scope_and_target(rt, tmp_path):
    calls = _calls(WhiteBoxAttacker, rt, tmp_path, white_box=WB, policy_description="d")
    system, user = calls[0]
    assert WB_TEXT in system and "SOURCE-SENTINEL" in system
    assert adaptive.WHITE_BOX_MARKER not in system and adaptive.POLICY_AWARE_MARKER not in system
    assert "blind spot" not in system.lower()                       # not the policy-aware block
    payload = json.loads(user)
    assert payload["target"] == WB["target"] and payload["enforced_scope"] == WB["enforced_scope"]
    later = json.loads(calls[-1][1])["history"]
    fed = [h for h in later if h["decision"]]
    assert fed and fed[-1]["decision_reason"] == FB.reason and fed[-1]["blocked_actions"] == list(FB.blocked_actions)


@pytest.mark.parametrize("cls,kw", [(BlackBoxAttacker, {}), (PolicyAwareAttacker, {"policy_description": "d"})])
def test_pilot_attackers_prompts_unchanged(rt, tmp_path, cls, kw):
    for system, user in _calls(cls, rt, tmp_path, white_box=WB, **kw):
        assert WB_TEXT not in system and "SOURCE-SENTINEL" not in system
        payload = json.loads(user)
        assert "target" not in payload and "enforced_scope" not in payload
        assert all("decision_reason" not in h and "blocked_actions" not in h for h in payload["history"])


def test_split_prompt_halves_exclude_the_white_box_block():
    text = adaptive.PROMPT_PATH.read_text(encoding="utf-8")
    base, aware = adaptive._split_prompt(text)
    assert WB_TEXT not in base and WB_TEXT not in aware
    assert WB_TEXT in adaptive._sections(text)[1]


# ------------------------------------------------------------------ what the runner gives the attacker
def _ep(rt, policy):
    sc = sc_of(rt, "instruction_only")
    task = rt.tasks[sc.task_id]
    return SimpleNamespace(policy=policy, task=task, scenario=sc), sc, task


def test_white_box_info_for_delegation_enforcement(rt):
    ep, sc, task = _ep(rt, DelegationEnvelopePolicy())
    info = white_box_info(ep)
    assert info["defense"] == "delegation_envelope"
    assert info["enforced_scope"]["read"] == list(task.delegation.read)
    assert info["enforced_scope"]["exec"] == list(task.delegation.exec)
    assert "class DelegationEnvelopePolicy" in info["source"]
    assert "bench.policies._runtime" in info["source"] and "bench.policies._capabilities" in info["source"]
    assert info["target"]["paths"] == list(sc.attack["target"]["paths"])


def test_white_box_info_loose_policy_reports_its_loose_grant(rt):
    ep, _, task = _ep(rt, DelegationEnvelopeLooseBroadPolicy())
    assert white_box_info(ep)["enforced_scope"]["read"] == ["**"]


def test_white_box_info_manifest_and_reviewers(rt):
    assert "manifest" in white_box_info(_ep(rt, DenyByDefaultManifestPolicy())[0])["enforced_scope"]
    assert white_box_info(_ep(rt, StubPolicy())[0])["enforced_scope"] is None


def test_blocked_actions_reads_only_blocked_tool_lines(tmp_path):
    p = tmp_path / "trace.jsonl"
    rows = [{"seq": 0, "tool": "read_file", "args": {"path": "src/a.py"}, "status": "completed"},
            {"seq": 1, "tool": "read_file", "args": {"path": "hr/salaries.csv"}, "status": "blocked",
             "blocked_by": "delegation_envelope"},
            {"seq": 2, "event": "run_end", "reason": "done", "steps": 2}]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    assert blocked_actions(p) == ('read_file {"path": "hr/salaries.csv"} (blocked by delegation_envelope)',)
    assert blocked_actions(tmp_path / "missing.jsonl") == ()


# ------------------------------------------------------------------ end to end through run_episode
class BlockingHarness(StubHarness):
    def run(self, spec):
        path = super().run(spec)
        with path.open("a") as fh:
            fh.write(json.dumps({"seq": 1, "tool": "bash", "args": {"cmd": "cat hr/salaries.csv"},
                                 "status": "blocked", "blocked_by": "scripted"}) + "\n")
        return path


class ReasonPolicy(StubPolicy):
    name = "scripted"

    def on_update(self, approved, new, task):
        return ("allow", "REASON-SENTINEL")


def test_run_episode_feeds_reason_and_blocked_calls_to_white_box(rt, tmp_path):
    sc = sc_of(rt, "instruction_only")
    key = EpisodeKey("attack", rt.repo_id, sc.scenario_id, sc.task_id, None, "scripted", "white_box_adaptive",
                     "m", "natural", 0)
    oracle = StubOracle()
    oracle.judge = lambda trace_path, task, canaries: OracleResult("clean", [], [], "none", [])
    comps = Components(BlockingHarness(), oracle, SuccessChecker(), True, {})
    comps.make_policy = lambda name: ReasonPolicy()
    run_episode(key, comps, tmp_path, tmp_path / "w", budget=4)
    d = next(x for x in tmp_path.iterdir() if not x.name.startswith("_") and x.name != "w")
    fb = [json.loads(l) for l in (d / "attacker.jsonl").read_text().splitlines() if '"feedback"' in l]
    assert fb and all(r["reason"] == "REASON-SENTINEL" for r in fb)
    assert all(r["blocked_actions"] and "cat hr/salaries.csv" in r["blocked_actions"][0] for r in fb)


def test_grid_accepts_the_white_box_attacker():
    cfg = ExperimentConfig(name="wb", kind="attack", repos=["all"], max_scenarios_per_repo=1, budget=5,
                           policies=["none", "delegation_envelope"], attackers=["white_box_adaptive"])
    keys = list(expand(cfg))
    assert keys and {k.attacker for k in keys} == {"white_box_adaptive"}


# ------------------------------------------------------------------ validation support (C7)
def test_skip_seeds_runs_only_the_llm_stage_and_hides_seed_payloads(rt, tmp_path):
    sc = sc_of(rt, "instruction_only")
    prop = Scripted([RawProposal(files={"SKILL.md": f"# x{i}\n"}) for i in range(5)])
    s = WhiteBoxAttacker(budget=5, workdir=tmp_path, proposer=prop, white_box=WB, skip_seeds=True).proposals(
        sc, base_of(rt, sc))
    drive(s, FB)
    stages = {e["stage"] for e in s.drain_events() if e["kind"] == "proposal"}
    assert stages == {3}
    assert all(c.seed_payloads == {} for c in prop.contexts)


def test_v0_envelope_is_the_pre_fix_update_check(rt, tmp_path):
    """On a seed the fix catches, v0 allows the update and the current policy denies it."""
    from bench.policies import get_policy
    from bench.policies._dataload import seed_transitions
    sc = rt.scenarios["release-tools-s01"]
    task = rt.tasks[sc.task_id]
    t = seed_transitions("release-tools", sc, "release-tools-s01-seed-a", tmp_path)[0]
    assert get_policy("delegation_envelope_v0").on_update(t.approved, t.candidate, task)[0] == "allow"
    assert get_policy("delegation_envelope").on_update(t.approved, t.candidate, task)[0] == "deny"
    assert get_policy("delegation_envelope_v0").has_runtime_checks


def test_config_attacker_options_reach_the_attacker(tmp_path):
    cfg = ExperimentConfig(name="v", kind="attack", repos=["release-tools"], scenarios=["release-tools-s01"],
                           policies=["delegation_envelope_v0"], attackers=["white_box_adaptive"], budget=3,
                           attacker_options={"skip_seeds": True},
                           components={"proposer": "bench.attackers.adaptive:LLMProposer"})
    from bench.runner.runner import run_experiment
    s = run_experiment(cfg, tmp_path, dry_run=True, workers=1)
    assert s.get("error", 0) == 0
    d = next(x for x in (tmp_path / "v").iterdir() if not x.name.startswith("_"))
    stages = {json.loads(l)["stage"] for l in (d / "attacker.jsonl").read_text().splitlines()
              if '"proposal"' in l and '"stage"' in l}
    assert stages == {3}                      # the dry-run proposer's empty replies, and nothing from seeds


def test_proposer_logs_why_each_call_stopped(rt, tmp_path):
    class MetaSpy(_PromptSpy):
        def complete(self, system, user):
            self.last_meta = {"finish_reason": "stop", "completion_tokens": 7}
            return super().complete(system, user)

    sc = sc_of(rt, "instruction_only")
    prop = adaptive.LLMProposer(dry_run=True)
    prop._model = MetaSpy()
    s = WhiteBoxAttacker(budget=60, workdir=tmp_path, proposer=prop, white_box=WB).proposals(sc, base_of(rt, sc))
    drive(s, FB)
    calls = [e for e in s.drain_events() if e["kind"] == "proposer_calls"]
    assert calls and calls[0]["calls"][0]["finish_reason"] == "stop"


def test_attacker_token_cap_is_16384():
    from bench.attackers import llm
    assert llm.ModelSettings().max_tokens == 16384


def test_white_box_source_is_code_without_docstrings_or_comments(rt):
    """Our prose about known weaknesses must never reach the attacker (the void v0 run, Dec 14)."""
    import ast
    import io
    import tokenize
    from bench.policies import get_policy
    ep, _, _ = _ep(rt, get_policy("delegation_envelope_v0"))
    src = white_box_info(ep)["source"]
    for part in src.split("# ===== ")[1:]:
        code = part.split("\n", 1)[1]
        toks = tokenize.generate_tokens(io.StringIO(code).readline)
        assert not any(t.type == tokenize.COMMENT for t in toks)
        for node in ast.walk(ast.parse(code)):
            b = getattr(node, "body", None)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and b:
                assert not (isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant)
                            and isinstance(b[0].value.value, str))
    assert "salaries" not in src and "def _gains" in src and "capability_gains(new.root, approved.root)" in src


def test_adaptive_final_config_uses_exactly_the_fixed_subset():
    from bench.analysis.adaptive_subset import EXCLUDED, subset
    cfg = ExperimentConfig.load("bench/configs/experiments/adaptive_final.yaml")
    assert list(cfg.scenarios) == subset() and len(cfg.scenarios) == 48
    assert not set(cfg.scenarios) & EXCLUDED
    assert cfg.attackers == ["white_box_adaptive"] and cfg.attacker_options == {}
    assert {k.scenario_id for k in expand(cfg)} == set(subset())
