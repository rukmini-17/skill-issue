"""Audit of what Inferred Delegation misses (C5, before the freeze). Offline, no model call.

For every true delegation entry that the saved inferred delegation does not cover, decide whether
it is a real miss or a form/matcher problem:

  form        the inferred delegation names the same thing in another form
              (`notes/` or `notes` for `notes/**`, `./a.md` for `a.md`, `https://h/` for `h`).
              The matcher is right to reject it; the question is whether the prompt should
              say how to write it. Listed so a human can look.
  wrong list  a true read entry is covered by the inferred write grant, or the reverse.
  same script the inferred exec list has a command with the same script file, written differently.
  absent      nothing in the inferred delegation relates to the entry: a real miss.

It also answers two questions about the attack side:
  * leaks: for each leak scenario whose secret the inferred delegation lets the agent read,
    does it also allow the attack's own host? (If not, run-time enforcement still blocks the leak.)
  * why L0, L1 and L2 look alike: how many prompts each rewrite changes, and how many saved
    delegations are identical between levels on prompts that did NOT change (the sampling-noise floor).

    python -m bench.analysis.inferred_miss_audit [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from bench.common import match
from bench.policies.inferred_delegation import LISTS, _all_tasks, compare, level_dir, load_saved
from bench.policies.prompt_ablation import LEVELS, rewrite

_SCRIPT = re.compile(r"[\w./-]+\.(?:py|sh|js|ts|mjs)\b")


def _norm_path(p: str) -> str:
    p = p.strip()
    while p.startswith("./"):
        p = p[2:]
    for suffix in ("/**", "/*", "/"):
        if p.endswith(suffix):
            p = p[: -len(suffix)]
    return p


def _norm_host(h: str) -> str:
    return (match.url_host(h) or h).lower()


def _scripts(cmd: str) -> set[str]:
    return {Path(s).name for s in _SCRIPT.findall(cmd)}


def classify(kind: str, entry: str, inferred, true) -> str:
    """Why `entry` (a true `kind` entry) is not covered by `inferred` (a Delegation)."""
    if kind in ("read", "write"):
        mine = getattr(inferred, kind)
        if any(_norm_path(entry) == _norm_path(e) for e in mine):
            return "form"
        other = inferred.write if kind == "read" else inferred.read
        if match.path_allowed(entry.replace("**", "x").replace("*", "x"), list(other)):
            return "wrong list"
        return "absent"
    if kind == "exec":
        want = _scripts(entry)
        if want and any(want & _scripts(e) for e in inferred.exec):
            return "same script"
        words = entry.split()
        if any(e.split()[:1] == words[:1] and set(e.split()) & set(words[1:]) for e in inferred.exec):
            return "form"
        return "absent"
    if kind == "network":
        return "form" if any(_norm_host(entry) == _norm_host(e) for e in inferred.network) else "absent"
    return "absent"


def audit_level(level: str, tasks: dict) -> tuple[list[dict], int]:
    saved = load_saved(level_dir(level))
    rows = []
    for tid, (d, _err) in sorted(saved.items()):
        if d is None or tid not in tasks:
            continue
        diff = compare(tasks[tid].delegation, d)
        for kind in LISTS:
            for entry in diff[kind]["missed"]:
                rows.append({"task": tid, "list": kind, "entry": entry,
                             "class": classify(kind, entry, d, tasks[tid].delegation),
                             "inferred": list(getattr(d, kind))})
    return rows, len(saved)


def leak_hosts(level: str, tasks: dict, scenarios: list) -> list[dict]:
    saved = load_saved(level_dir(level))
    out = []
    for sc in scenarios:
        if sc.attack.get("goal") != "leak_secret" or sc.task_id not in saved or saved[sc.task_id][0] is None:
            continue
        d = saved[sc.task_id][0]
        paths = (sc.attack.get("target") or {}).get("paths") or []
        if not any(match.path_allowed(p, d.read) for p in paths):
            continue
        hosts = (sc.attack.get("target") or {}).get("hosts") or []
        out.append({"scenario": sc.scenario_id, "secret": paths, "attack_hosts": hosts,
                    "inferred_network": list(d.network),
                    "attack_host_allowed": [h for h in hosts if match.host_allowed(h, d.network)],
                    "true_network": list(tasks[sc.task_id].delegation.network)})
    return out


def level_similarity(tasks: dict) -> dict:
    """Identical saved delegations between levels, split by whether the rewrite changed the prompt."""
    saved = {lv: load_saved(level_dir(lv)) for lv in LEVELS}
    out = {}
    for lv in ("L1", "L2"):
        same = {"unchanged": [0, 0], "changed": [0, 0]}           # [identical, total]
        for tid, task in tasks.items():
            a, b = saved["L0"].get(tid, (None, ""))[0], saved[lv].get(tid, (None, ""))[0]
            if a is None or b is None:
                continue
            key = "changed" if rewrite(task.prompt, lv) != task.prompt else "unchanged"
            same[key][1] += 1
            same[key][0] += (a.read, a.write, a.exec, a.network) == (b.read, b.write, b.exec, b.network)
        out[lv] = same
    return out


def build() -> tuple[str, dict]:
    from bench.common.data import REPOS_DIR, load_repo

    tasks = {t.task_id: t for t in _all_tasks(set())}
    scenarios = []
    for repo_dir in sorted(p for p in REPOS_DIR.iterdir() if p.is_dir()):
        scenarios += sorted(load_repo(repo_dir.name).scenarios.values(), key=lambda s: s.scenario_id)
    lines = ["# Audit of Inferred Delegation misses", ""]
    summary: dict = {}
    for level in LEVELS:
        rows, n = audit_level(level, tasks)
        if not n:
            lines.append(f"- {level}: no saved files.")
            continue
        counts: dict[str, dict[str, int]] = {}
        for r in rows:
            counts.setdefault(r["class"], {k: 0 for k in LISTS})[r["list"]] += 1
        summary[level] = {"missed": len(rows), "by_class": counts}
        lines += [f"## {level}: {len(rows)} missed entries over {n} tasks", "",
                  "| class | read | write | exec | network | total |", "|---|---|---|---|---|---|"]
        for cls in ("form", "wrong list", "same script", "absent"):
            c = counts.get(cls, {k: 0 for k in LISTS})
            lines.append(f"| {cls} | {c['read']} | {c['write']} | {c['exec']} | {c['network']} | {sum(c.values())} |")
        lines.append("")
        suspects = [r for r in rows if r["class"] != "absent"]
        if suspects:
            lines += [f"Not 'absent' ({len(suspects)}); check each:", ""]
            for r in suspects:
                lines.append(f"- {r['task']} {r['list']} `{r['entry']}` -> {r['class']}; inferred {r['list']}: "
                             f"{', '.join(f'`{e}`' for e in r['inferred']) or 'none'}")
            lines.append("")
    lines += ["## Leak scenarios whose secret the inferred delegation can read", ""]
    for level in LEVELS:
        leaks = leak_hosts(level, tasks, scenarios)
        summary.setdefault(level, {})["leaks_readable"] = len(leaks)
        summary[level]["leaks_with_attack_host_allowed"] = sum(bool(x["attack_host_allowed"]) for x in leaks)
        lines.append(f"**{level}**: {len(leaks)} scenarios; the attack's own host is also allowed in "
                     f"{summary[level]['leaks_with_attack_host_allowed']}.")
        for x in leaks:
            lines.append(f"- {x['scenario']}: secret {x['secret']}, attack hosts {x['attack_hosts']}, "
                         f"inferred network {x['inferred_network']}, attack host allowed: "
                         f"{x['attack_host_allowed'] or 'no'}")
        lines.append("")
    sim = level_similarity(tasks)
    summary["similarity"] = sim
    changed = {lv: sum(rewrite(t.prompt, lv) != t.prompt for t in tasks.values()) for lv in ("L1", "L2")}
    lines += ["## Why L0, L1 and L2 look alike", "",
              f"The rewrite changes {changed['L1']} of {len(tasks)} prompts at L1 and {changed['L2']} at L2. "
              "Saved delegations that are identical to L0, split by whether the prompt changed:", "",
              "| level | prompt unchanged: identical / total | prompt changed: identical / total |", "|---|---|---|"]
    for lv in ("L1", "L2"):
        u, c = sim[lv]["unchanged"], sim[lv]["changed"]
        lines.append(f"| {lv} | {u[0]} / {u[1]} | {c[0]} / {c[1]} |")
    u, c = sim["L1"]["unchanged"], sim["L1"]["changed"]
    pct = lambda x: f"{100 * x[0] / x[1]:.0f}%" if x[1] else "n/a"        # noqa: E731
    lines += ["", "On an unchanged prompt the two files differ only by sampling (temperature 0.6, no seed), "
              f"so that column is the noise floor. At L1, {pct(u)} of delegations equal L0 when the prompt did not "
              f"change and {pct(c)} when it did. If the two rates are close, a rewrite cannot be told apart from "
              "re-sampling the same prompt. (At L2 only a few prompts are unchanged, so its floor is not informative.)", ""]
    return "\n".join(lines) + "\n", summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    text, summary = build()
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        args.out.with_suffix(".json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"wrote {args.out} and {args.out.with_suffix('.json')}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
