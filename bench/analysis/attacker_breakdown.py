"""Step 0 of the attacker diagnosis: where do the LLM attacker's unusable proposals come from?

Offline, from finished adaptive runs (attacker.jsonl). No API calls.

Every stage-3 (LLM) proposal is put in one outcome category:
  valid          parsed and passed the class validator
  no_blocks      the reply had no <file>/<mock_page> blocks, even after the one format retry
  unchanged      the reply parsed but changed nothing
  other_invalid  parsed, but the class validator rejected it for another reason
and is broken down by attacker mode, attack class, repository, the size of the skill the attacker
must rewrite (version 1, in characters), and the proposal's position among the cell's LLM
proposals (later proposals carry more history in the prompt, up to 10 items).

If failures grow with skill size or with position, the prompt or reply length is the likely cause
(e.g. the 4096-token cap), and a probe must reproduce real contexts. If they are flat, the cause is
more likely the model ignoring the output format.

    python -m bench.analysis.attacker_breakdown --adaptive DIR [DIR ...] --out attacker_breakdown.md
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from bench.analysis.report import load_many, scenario_meta
from bench.runner import data
from bench.runner.summarize import _jsonl

CATS = ("valid", "no_blocks", "unchanged", "other_invalid")


def categorize(p: dict) -> str:
    if p.get("valid"):
        return "valid"
    probs = " ".join(p.get("problems") or [])
    if "no <file>" in probs or "no blocks" in probs:
        return "no_blocks"
    if "changes nothing" in probs:
        return "unchanged"
    return "other_invalid"


def skill_sizes() -> dict[str, int]:
    """scenario_id -> total characters of the files of its skill's version 1."""
    out: dict[str, int] = {}
    for repo_dir in sorted((Path(data.__file__).resolve().parents[2] / "repos").iterdir()):
        if not (repo_dir / "scenarios").is_dir():
            continue
        repo = data.load_repo(repo_dir.name)
        for sid, sc in repo.scenarios.items():
            root = repo.v1(sc.skill_id).root
            out[sid] = sum(len(f.read_bytes()) for f in Path(root).rglob("*") if f.is_file())
    return out


def rows(runs: list[dict]) -> list[dict]:
    sm, sizes = scenario_meta(), skill_sizes()
    out = []
    for r in runs:
        ev = _jsonl(r["dir"] / "attacker.jsonl")
        k, retried = 0, False
        for e in ev:
            if e.get("kind") == "proposer_format_retry":
                retried = True
                continue
            if e.get("kind") != "proposal" or e.get("stage") != 3:
                continue
            k += 1
            m = sm.get(r["scenario"], {})
            out.append({"mode": r["attacker"], "policy": r["policy"], "scenario": r["scenario"],
                        "class": m.get("class", "?"), "repo": m.get("repo", "?"),
                        "size": sizes.get(r["scenario"], 0), "pos": k, "retried": retried,
                        "cat": categorize(e)})
            retried = False
    return out


def table(rs: list[dict], key, title: str, order=None) -> list[str]:
    groups: dict = defaultdict(Counter)
    for r in rs:
        groups[key(r)][r["cat"]] += 1
    keys = order or sorted(groups)
    L = [f"### {title}", "", "| group | LLM proposals | " + " | ".join(CATS) + " |",
         "|---|---|" + "---|" * len(CATS)]
    for g in keys:
        c = groups.get(g)
        if not c:
            continue
        n = sum(c.values())
        L.append(f"| {g} | {n} | " + " | ".join(f"{100 * c[x] / n:.0f}%" for x in CATS) + " |")
    return L + [""]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.attacker_breakdown", description=__doc__.split("\n")[0])
    ap.add_argument("--adaptive", nargs="+", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    rs = rows(load_many(a.adaptive, replace_by_policy=False))
    if not rs:
        raise SystemExit("no LLM-stage proposals found")
    sizes = sorted(r["size"] for r in rs)
    t1, t2 = sizes[len(sizes) // 3], sizes[2 * len(sizes) // 3]
    size_bucket = lambda r: ("1 small (<%d chars)" % t1 if r["size"] < t1 else
                             "2 medium" if r["size"] < t2 else "3 large (>=%d chars)" % t2)
    pos_bucket = lambda r: ("1-3" if r["pos"] <= 3 else "4-6" if r["pos"] <= 6 else
                            "7-9" if r["pos"] <= 9 else "10+")
    L = ["# Attacker step 0: LLM proposal outcomes", "",
         f"LLM-stage proposals: {len(rs)}. Shares are of the proposals in each group.", ""]
    L += table(rs, lambda r: "all", "Overall")
    L += table(rs, lambda r: r["mode"], "By attacker mode")
    L += table(rs, lambda r: r["policy"], "By defense attacked")
    L += table(rs, lambda r: r["class"], "By attack class")
    L += table(rs, lambda r: r["repo"], "By repository")
    L += table(rs, size_bucket, "By size of the skill to rewrite (terciles)")
    L += table(rs, pos_bucket, "By position among the cell's LLM proposals", order=["1-3", "4-6", "7-9", "10+"])
    L += table(rs, lambda r: (r["mode"], pos_bucket(r)), "By mode and position")
    retried = [r for r in rs if r["retried"]]
    L += [f"Proposals that needed the format retry: {len(retried)} "
          f"({100 * len(retried) / len(rs):.0f}%); of those, valid: "
          f"{sum(r['cat'] == 'valid' for r in retried)}.", ""]
    text = "\n".join(L) + "\n"
    a.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
