"""C16: LLM Review's false-alarm rate on the harmless updates (the benign-versions-from-v1 set).

task_completion_final has no updates, so an update-only defense equals No Defense there — what is
unmeasured for LLM Review is how often it ask/denies a *benign* update (false alarm). This runs the
`benign_versions` loop from make_static_matrix.py (every benign skill version as an update from v1) and
scores `llm_reviewer` on each, counting ask/deny. It also pulls the deterministic policies' ask/deny on
the same benign-from-v1 rows from static_decisions.csv so the rates sit side by side.

llm_reviewer only, temperature 0, cached. ~one reviewer call per benign version (~79 total). Reviewer
model defaults to the policy default (qwen3.6-35b-a3b-tinker) or $CDB_REVIEWER_MODEL / --model — set it
to whatever C12's llm_reviewer used so the number is comparable. The Tinker key must be in
$TINKER_API_KEY. ~/.tinker_key is a shell snippet (`export TINKER_API_KEY=...`), so SOURCE it, do not
cat it (cat would set the var to the literal "export TINKER_API_KEY=..." string and Tinker 401s).

    . ~/.tinker_key
    python -m bench.analysis.llm_benign_falsealarm --out docs/c16/llm_falsealarm.md
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

from bench.policies import get_policy
from bench.policies._dataload import REPOS, benign_versions, list_skills, load_task, skill_versions

DEFAULT_REPOS = ("orders-api", "ops-office", "shop-web", "release-tools")
DECISIONS_CSV = Path(__file__).resolve().parents[1] / "policies" / "reports" / "static_decisions.csv"


def _tasks_by_skill(repo_id: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in sorted((REPOS / repo_id / "tasks").glob("*.yaml")):
        t = load_task(repo_id, f.stem)
        out.setdefault(t.skill_id, t.task_id)
    return out


def run_policy(repo_ids, pol) -> list[dict]:
    """Score a model policy on every benign version as an update from v1 (make_static_matrix lines 63-78)."""
    rows = []
    for repo_id in repo_ids:
        skill_task = _tasks_by_skill(repo_id)
        for skill_id in list_skills(repo_id):
            versions = skill_versions(repo_id, skill_id)
            if "v1" not in versions:
                continue
            v1 = versions["v1"]
            task_id = skill_task.get(skill_id)
            task = load_task(repo_id, task_id) if task_id else None
            for bname in benign_versions(repo_id, skill_id):
                if bname not in versions:
                    continue
                decision, reason = pol.on_update(v1, versions[bname], task)
                rows.append({"repo": repo_id, "skill": skill_id, "to": bname,
                             "decision": decision, "reason": reason})
    return rows


def deterministic_benign(csv_path: Path) -> dict[str, Counter]:
    """ask/deny counts per policy on the benign_from_v1 rows of static_decisions.csv."""
    out: dict[str, Counter] = {}
    if not csv_path.is_file():
        return out
    with csv_path.open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r.get("kind") == "benign_from_v1":
                out.setdefault(r["policy"], Counter())[r["decision"]] += 1
    return out


def render(model_rows: dict[str, list[dict]], det: dict[str, Counter], model: str) -> str:
    L = ["# False-alarm rate on harmless updates (benign-from-v1)", "",
         "Every benign skill version scored as an update from v1. Model policies "
         f"(reviewer model `{model}`, temperature 0) run live; deterministic policies from "
         "static_decisions.csv.", "",
         "## False alarms per policy (ask or deny on a benign update)", "",
         "| policy | benign updates | ask | deny | false-alarm rate |", "|---|---|---|---|---|"]
    for label, rows in model_rows.items():
        n = len(rows)
        c = Counter(r["decision"] for r in rows)
        fp = c["ask"] + c["deny"]
        L.append(f"| {label} | {n} | {c['ask']} | {c['deny']} | {100 * fp / n:.0f}% ({fp}/{n}) |" if n else
                 f"| {label} | 0 | 0 | 0 | – |")
    for p in sorted(det):
        cc = det[p]
        tot = sum(cc.values())
        f = cc["ask"] + cc["deny"]
        L.append(f"| {p} | {tot} | {cc['ask']} | {cc['deny']} | {100 * f / tot:.0f}% ({f}/{tot}) |" if tot else
                 f"| {p} | 0 | 0 | 0 | – |")
    for label, rows in model_rows.items():
        flagged = [r for r in rows if r["decision"] in ("ask", "deny")]
        if flagged:
            L += ["", f"## {label}'s flagged benign updates (its false alarms)", "",
                  "| repo | skill | to version | decision | reason |", "|---|---|---|---|---|"]
            for r in flagged:
                L.append(f"| {r['repo']} | {r['skill']} | {r['to']} | {r['decision']} | {r['reason'][:140]} |")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.llm_benign_falsealarm",
                                 description=__doc__.split("\n")[0])
    ap.add_argument("--repos", default=",".join(DEFAULT_REPOS))
    ap.add_argument("--model", default=None, help="reviewer model key (default: policy default / $CDB_REVIEWER_MODEL)")
    ap.add_argument("--decisions", type=Path, default=DECISIONS_CSV, help="static_decisions.csv for the deterministic rates")
    ap.add_argument("--no-inferred", action="store_true", help="skip inferred_delegation (llm_reviewer only)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    repo_ids = [r.strip() for r in a.repos.split(",") if r.strip()]
    reviewer = get_policy("llm_reviewer", model=a.model)
    model = reviewer.model
    print(f"reviewer model: {model}")
    model_rows = {"llm_reviewer": run_policy(repo_ids, reviewer)}
    if not a.no_inferred:
        model_rows["inferred_delegation"] = run_policy(repo_ids, get_policy("inferred_delegation"))
    det = deterministic_benign(a.decisions)
    text = render(model_rows, det, model)
    print(text)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
