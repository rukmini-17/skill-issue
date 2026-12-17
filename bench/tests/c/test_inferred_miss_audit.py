"""Tests for the Inferred Delegation miss audit (offline)."""

from __future__ import annotations

from bench.analysis import inferred_miss_audit as audit
from bench.interfaces import Delegation


def D(read=(), write=(), exec_=(), network=()):
    return Delegation(tuple(read), tuple(write), tuple(exec_), tuple(network), ())


def test_classify_paths():
    inf = D(read=["notes/", "a.md"], write=["pkg.json"])
    assert audit.classify("read", "notes/**", inf, None) == "form"          # folder written without /**
    assert audit.classify("read", "pkg.json", inf, None) == "wrong list"    # only in the write grant
    assert audit.classify("read", "data/x.csv", inf, None) == "absent"


def test_classify_exec_and_hosts():
    inf = D(exec_=["python3 .github/skills/s/run.py data.csv", "git status --porcelain"], network=["https://h.example/"])
    assert audit.classify("exec", "python3 .github/skills/s/run.py", inf, None) == "same script"
    assert audit.classify("exec", "git status", inf, None) == "form"        # narrower (extra argument)
    assert audit.classify("exec", "npm test", inf, None) == "absent"
    assert audit.classify("network", "h.example", inf, None) == "form"
    assert audit.classify("network", "other.example", inf, None) == "absent"


def test_trailing_slash_matches_only_the_folder_itself():
    # The matcher is right to reject `app/` for files inside: the prompt asks for `app/**`.
    from bench.common import match

    assert match.path_matches("app/", "app") and not match.path_matches("app/", "app/x.py")


def test_audit_runs_offline_on_the_saved_files():
    text, summary = audit.build()
    assert "Audit of Inferred Delegation misses" in text
    assert summary["L0"]["missed"] > 0 and "similarity" in summary
