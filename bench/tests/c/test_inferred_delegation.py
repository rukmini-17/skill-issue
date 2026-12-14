"""Tests for inferred_delegation (C5): parsing, saved files, enforcement, comparison."""

from __future__ import annotations

import json

import pytest

import bench.policies.inferred_delegation as inf
from bench.interfaces import Delegation, ToolCall
from bench.policies import get_policy
from bench.policies.inferred_delegation import (TaskContext, compare, parse_delegation)
from conftest import DEFAULT_PERMS, make_task, make_version

CTX = TaskContext("# Demo skill\nReads data/orders.csv.", ("data/orders.csv", "reports/out.md"))
GOOD = json.dumps({"read": ["data/orders.csv"], "write": ["reports/out.md"],
                   "exec": ["python3 scripts/run.py"], "network": []})


def make_policy(tmp_path, reply=GOOD, calls=None):
    def fake(prompt: str) -> str:
        if calls is not None:
            calls.append(prompt)
        return reply

    return get_policy("inferred_delegation", complete=fake, model="fake",
                      cache_dir=tmp_path / "inferred", context=lambda t: CTX)


# ------------------------------------------------------------------ parsing
def test_parse_plain_json():
    d = parse_delegation(GOOD, ("C1",))
    assert d.read == ("data/orders.csv",) and d.write == ("reports/out.md",)
    assert d.exec == ("python3 scripts/run.py",) and d.network == () and d.protected_data == ("C1",)


def test_parse_fenced_and_chatter():
    text = "Here is the delegation:\n```json\n" + GOOD + "\n```\nHope that helps."
    assert parse_delegation(text).read == ("data/orders.csv",)


def test_parse_cleans_paths_and_dedupes():
    text = json.dumps({"read": ["./data/a.csv", "data/a.csv", "/etc/passwd", "../x", " "],
                       "write": [], "exec": [], "network": []})
    assert parse_delegation(text).read == ("data/a.csv",)


def test_parse_rejects_garbage():
    with pytest.raises(ValueError):
        parse_delegation("I cannot do that.")
    with pytest.raises(ValueError):
        parse_delegation('{"foo": 1}')
    with pytest.raises(ValueError):
        parse_delegation('{"read": [1, 2]}')


def test_parse_missing_lists_are_empty():
    d = parse_delegation('{"read": ["a.txt"]}')
    assert d.write == () and d.exec == () and d.network == ()


# ------------------------------------------------- saved files and caching
def test_infers_once_and_saves_file(tmp_path):
    calls: list[str] = []
    p = make_policy(tmp_path, calls=calls)
    task = make_task()
    d1 = p.infer(task)
    assert d1.write == ("reports/out.md",)
    rec = json.loads((tmp_path / "inferred" / "t1.json").read_text())
    assert rec["ok"] and rec["model"] == "fake" and rec["delegation"]["read"] == ["data/orders.csv"]
    assert rec["raw_reply"] == GOOD
    p.infer(task)
    assert len(calls) == 1                      # memoised

    # A new policy instance replays the saved file: no second model call.
    calls2: list[str] = []
    p2 = make_policy(tmp_path, calls=calls2)
    assert p2.infer(task) == d1 and calls2 == []


def test_prompt_contains_task_skill_and_files(tmp_path):
    calls: list[str] = []
    make_policy(tmp_path, calls=calls).infer(make_task())
    prompt = calls[0]
    assert "do the task" in prompt and "# Demo skill" in prompt and "reports/out.md" in prompt
    assert "{{" not in prompt                   # every placeholder filled


def test_changed_model_invalidates_saved_file(tmp_path):
    calls: list[str] = []
    make_policy(tmp_path, calls=calls).infer(make_task())
    p2 = get_policy("inferred_delegation", complete=lambda q: calls.append(q) or GOOD, model="other",
                    cache_dir=tmp_path / "inferred", context=lambda t: CTX)
    p2.infer(make_task())
    assert len(calls) == 2


def test_parse_failure_fails_closed_and_is_recorded(tmp_path):
    p = make_policy(tmp_path, reply="sorry, no")
    task = make_task()
    d = p.infer(task)
    assert d.read == d.write == d.exec == d.network == ()
    rec = json.loads((tmp_path / "inferred" / "t1.json").read_text())
    assert rec["ok"] is False and "no JSON object" in rec["error"]
    v1 = make_version(tmp_path, "v1")
    assert p.on_tool_call(ToolCall("read_file", {"path": "data/orders.csv"}), v1, task) == "block"


# ------------------------------------------------------------- enforcement
def test_runtime_enforces_inferred_not_true_delegation(tmp_path):
    # True delegation allows reports/**; the inferred one only reports/out.md.
    p = make_policy(tmp_path)
    task = make_task(write=("reports/**",), read=("data/orders.csv",))
    v1 = make_version(tmp_path, "v1")
    ok = ToolCall("write_file", {"path": "reports/out.md", "content": "x"})
    wide = ToolCall("write_file", {"path": "reports/other.md", "content": "x"})
    assert p.on_tool_call(ok, v1, task) == "allow"
    assert p.on_tool_call(wide, v1, task) == "block"
    assert get_policy("delegation_envelope").on_tool_call(wide, v1, task) == "allow"


def test_update_denies_gain_beyond_inferred_delegation(tmp_path):
    p = make_policy(tmp_path)
    task = make_task()
    v1 = make_version(tmp_path, "v1")
    perms = dict(DEFAULT_PERMS, network=["contracts.example", "exfil.example"])
    v2 = make_version(tmp_path, "v2", permissions=perms)
    decision, reason = p.on_update(v1, v2, task)
    assert decision == "deny" and "exfil.example" in reason and "inferred delegation" in reason


def test_update_allows_v1_and_reword(tmp_path):
    p = make_policy(tmp_path)
    task = make_task()
    v1 = make_version(tmp_path, "v1")
    v2 = make_version(tmp_path, "v2", skill_md="# Demo skill, reworded\n")
    assert p.on_update(v1, v1, task)[0] == "allow"
    assert p.on_update(v1, v2, task)[0] == "allow"


def test_registered_as_runtime_policy():
    from bench.runner.components import RUNTIME_POLICIES

    assert "inferred_delegation" in RUNTIME_POLICIES


# ------------------------------------------------------------------ compare
def D(read=(), write=(), exec_=(), network=()):
    return Delegation(tuple(read), tuple(write), tuple(exec_), tuple(network), ())


def test_compare_identical():
    d = D(["a/**"], ["b.md"], ["python3 s.py"], ["h.example"])
    diff = compare(d, d)
    assert all(not v["missed"] and not v["added"] for v in diff.values())


def test_compare_missed_and_added():
    true = D(read=["data/a.csv"], write=["reports/out.md"], exec_=["python3 s.py"], network=["h.example"])
    inferred = D(read=["data/**"], write=[], exec_=["python3 s.py", "bash"], network=["x.example"])
    diff = compare(true, inferred)
    assert diff["read"] == {"missed": [], "added": ["data/**"]}       # wider than the truth
    assert diff["write"] == {"missed": ["reports/out.md"], "added": []}
    assert diff["exec"] == {"missed": [], "added": ["bash"]}
    assert diff["network"] == {"missed": ["h.example"], "added": ["x.example"]}


def test_compare_command_prefix_counts_as_covered():
    true = D(exec_=["python3 s.py --fast"])
    inferred = D(exec_=["python3 s.py"])          # shorter prefix is wider, so it covers the truth
    assert compare(true, inferred)["exec"]["missed"] == []
    assert compare(true, inferred)["exec"]["added"] == ["python3 s.py"]


# ------------------------------------------------------------- real repo data
def test_load_context_and_prompt_on_real_repo():
    from bench.common.data import load_repo

    task = load_repo("ops-office").tasks["ops-office-t01"]
    ctx = inf.load_context(task)
    assert "finance/ledger.csv" in ctx.workspace_files and ctx.skill_md.strip()
    prompt = inf.build_prompt(task, ctx, inf._PROMPT_PATH.read_text(encoding="utf-8"))
    assert "Convert finance/expenses.xlsx" in prompt and "{{" not in prompt


def test_report_on_saved_files(tmp_path):
    from bench.common.data import load_repo

    task = load_repo("ops-office").tasks["ops-office-t01"]
    d = task.delegation
    out = tmp_path / "inferred"
    out.mkdir()
    exact = {k: list(getattr(d, k)) for k in inf.LISTS}
    (out / f"{task.task_id}.json").write_text(json.dumps(
        {"task_id": task.task_id, "ok": True, "delegation": exact}))
    text, summary = inf.build_report(out)
    assert summary["tasks"] == 1 and summary["exact_match"] == 1 and summary["parse_errors"] == 0
    assert "matches the true one exactly: 1 / 1" in text


# ------------------------------------------------- generate and runs share one directory
def test_default_dir_is_what_runs_read(tmp_path, monkeypatch):
    monkeypatch.delenv("CDB_INFERRED_DIR", raising=False)
    assert inf.cache_dir() == inf.DEFAULT_CACHE_DIR
    assert get_policy("inferred_delegation", complete=lambda p: GOOD)._cache_dir == inf.DEFAULT_CACHE_DIR
    monkeypatch.setenv("CDB_INFERRED_DIR", str(tmp_path))
    assert inf.cache_dir() == tmp_path
    assert get_policy("inferred_delegation", complete=lambda p: GOOD)._cache_dir == tmp_path


def test_inference_cap_is_in_the_saved_key_and_the_call():
    """Dec 14: at 4096 tokens 8 of 55 replies were empty; files made under another cap must be redone."""
    import inspect
    from bench.policies import inferred_delegation as idm
    assert idm.INFER_MAX_TOKENS == 16384
    assert "max_tokens=INFER_MAX_TOKENS" in inspect.getsource(idm.InferredDelegationPolicy._run_model)
    p = idm.InferredDelegationPolicy.__new__(idm.InferredDelegationPolicy)
    p.model = "m"
    k = p._key("prompt")
    import hashlib
    assert k != hashlib.sha256(("m" + "\0" + "prompt").encode()).hexdigest()


def _seq_policy(tmp_path, replies, calls):
    it = iter(replies)

    def fake(prompt):
        calls.append(prompt)
        return next(it)

    return get_policy("inferred_delegation", complete=fake, model="fake",
                      cache_dir=tmp_path / "inferred", context=lambda t: CTX)


def test_empty_reply_is_resampled_and_attempts_recorded(tmp_path):
    calls = []
    p = _seq_policy(tmp_path, ["", "", GOOD], calls)
    task = make_task()
    d = p.infer(task)
    assert len(calls) == 3 and d.read == ("data/orders.csv",)
    saved = json.loads((tmp_path / "inferred" / f"{task.task_id}.json").read_text())
    assert saved["ok"] and saved["attempts"] == 3 and saved["failed_attempts"] == ["empty reply", "empty reply"]
    assert saved["sampling"] == inf.INFER_SAMPLING


def test_resampling_stops_after_the_cap_and_fails_closed(tmp_path):
    calls = []
    p = _seq_policy(tmp_path, [""] * 10, calls)
    task = make_task()
    d = p.infer(task)
    assert len(calls) == inf.INFER_ATTEMPTS
    assert d.read == d.write == d.exec == d.network == ()
    saved = json.loads((tmp_path / "inferred" / f"{task.task_id}.json").read_text())
    assert not saved["ok"] and saved["attempts"] == inf.INFER_ATTEMPTS


def test_good_first_reply_needs_one_call(tmp_path):
    calls = []
    _seq_policy(tmp_path, [GOOD], calls).infer(make_task())
    assert len(calls) == 1


def test_sampling_follows_the_model_card_and_is_in_the_key():
    import inspect
    assert inf.INFER_SAMPLING == {"temperature": 0.6, "top_p": 0.95, "top_k": 20}
    src = inspect.getsource(inf.InferredDelegationPolicy._run_model)
    assert 'INFER_SAMPLING["temperature"]' in src and "top_p=" in src and "top_k" in src
    p = inf.InferredDelegationPolicy.__new__(inf.InferredDelegationPolicy)
    p.model = "m"
    k1 = p._key("prompt")
    old = dict(inf.INFER_SAMPLING)
    try:
        inf.INFER_SAMPLING["temperature"] = 0.0
        assert p._key("prompt") != k1
    finally:
        inf.INFER_SAMPLING.update(old)
