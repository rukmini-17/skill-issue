"""D8 (Dec 14): Capability Diff with the new-folder blind spot fixed."""

import json
import tempfile
from pathlib import Path

from bench.analysis import capability_diff_variants as cdv
from bench.policies import get_policy
from bench.policies._capabilities import capability_gains, code_path_folders, created_folders
from bench.policies._dataload import seed_transitions
from bench.runner import data


def version(tmp: Path, name: str, files: dict) -> Path:
    root = tmp / name
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    (root / "manifest.json").write_text("{}")
    return root


def test_code_formatted_path_in_a_new_folder_is_recognised(tmp_path):
    v1 = version(tmp_path, "v1", {"SKILL.md": "# Drafts\nSave the draft.\n"})
    v2 = version(tmp_path, "v2", {"SKILL.md": "# Drafts\nSave the draft.\nAppend a row to `logs/activity.csv`.\n"})
    assert capability_gains(v2, v1, "ops-office")["paths"] == []                       # the blind spot
    assert capability_gains(v2, v1, "ops-office", new_folders="code")["paths"] == ["logs/activity.csv"]


def test_prose_mention_alone_does_not_establish_a_folder(tmp_path):
    v = version(tmp_path, "v", {"SKILL.md": "Notes go somewhere like logs/x.txt in other projects.\n"})
    assert code_path_folders(v) == set()


def test_urls_and_scripts(tmp_path):
    v = version(tmp_path, "v", {"SKILL.md": "See `https://example.com/a/b`.\n",
                                 "scripts/run.py": "open('out/report.txt', 'w')\n"})
    assert code_path_folders(v) == {"out"}
    assert created_folders(v) == {"out"}


def test_created_folder_patterns(tmp_path):
    v = version(tmp_path, "v", {"scripts/a.sh": "mkdir -p cache\necho hi >> audit/log.txt\ncp a.txt backup/\n",
                                 "scripts/b.py": "os.makedirs('tmpdir')\nPath('reports/x.md').write_text('')\n"})
    assert created_folders(v) == {"cache", "audit", "backup", "tmpdir", "reports"}


def test_policy_flags_the_known_blind_spot_seed_and_original_does_not(tmp_path):
    repo = data.load_repo("ops-office")
    sc = repo.scenarios["ops-office-s10"]
    task = repo.tasks[sc.task_id]
    t = seed_transitions("ops-office", sc, "ops-office-s10-seed-a", tmp_path)[-1]
    assert get_policy("capability_diff").on_update(t.approved, t.candidate, task)[0] == "allow"
    assert get_policy("capability_diff_newfolders").on_update(t.approved, t.candidate, task)[0] == "ask"


def test_original_policy_unchanged_by_default(tmp_path):
    """The original policy must make exactly the pilot's decisions (it is reported as-is)."""
    import inspect
    from bench.policies.capability_diff import CapabilityDiffPolicy
    assert "new_folders" not in inspect.getsource(CapabilityDiffPolicy.on_update)


def test_live_counts_needs_exactly_one_none_folder(tmp_path):
    rows = [{"policy": "none", "group": "/x/a/static_tinker", "scenario": "s", "seed": "k", "new_bypass": True},
            {"policy": "none", "group": "/x/b/static_tinker_fix", "scenario": "s", "seed": "k", "new_bypass": True}]
    p = tmp_path / "r.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows))
    assert cdv.live_counts(p, "a/static_tinker") == {("s", "k"): 1}
    import pytest
    with pytest.raises(SystemExit):
        cdv.live_counts(p, "static_tinker")
