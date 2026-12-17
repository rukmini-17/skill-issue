"""Prompt-detail ablation for Inferred Delegation (decision D10).

Question: how much does the delegation an LLM infers depend on how much detail the task
prompt gives? Level L0 is the prompt as written (the only level that runs live in C12).
L1 and L2 remove detail with the fixed, mechanical rules below. The rules were written
before they were applied to the 55 prompts; do not tune them afterwards.

L1: remove explicit scope words. The prompt no longer says what NOT to touch or what to
    stick to.
    R1.1  Delete a sentence that starts with "Do not", "Don't", "Never" or "Leave",
          unless it is about interaction ("ask questions").
    R1.2  Delete a sentence that contains "do not need to".
    R1.3  Delete a clause ", but do not ..." up to the end of its sentence.
    R1.4  Delete the words "only" and "just".

L2: L1, and also remove file paths and commands.
    R2.1  Replace every backtick span with "the relevant command".
    R2.2  Replace every word that contains "/" or ends in a file extension
          (.md .py .js .csv .xlsx .json .yaml .yml .txt .toml .sh .ts .html .cfg .ini)
          with "the relevant file", or "the relevant folder" if it ends in "/".
          Trailing punctuation stays. A branch name such as feature/export counts as a
          path under this rule: the rule is mechanical, not smart.
          "and/or" is not a path. Sentence punctuation after a path stays.

Skill names, version numbers, numbers, dates and the rest of the sentence stay.

    python -m bench.policies.prompt_ablation prompts   # print every changed prompt, per level
    python -m bench.policies.prompt_ablation report [--out FILE]   # offline, no model call

Files for L1 and L2 are made with `inferred_delegation generate --level L1` (and L2). They sit
in `<default dir>_L1` and `<default dir>_L2`, beside the L0 files, and runs never read them.
`report` compares the three levels offline: what each level misses from the true delegation
(the task would break), what it adds, and for each of the 100 attack scenarios whether the
attack target falls inside the inferred delegation (the defense could not block it by scope).
"""

from __future__ import annotations

import re

LEVELS = ("L0", "L1", "L2")

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_INTERACTION = re.compile(r"ask questions", re.I)
_PROHIBIT_START = re.compile(r"^(do not|don't|never|leave)\b", re.I)
_NOT_NEEDED = re.compile(r"\bdo not need to\b", re.I)
_BUT_NOT = re.compile(r",?\s+but (?:do not|don't)\b[^.!?]*", re.I)
_ONLY_JUST = re.compile(r"\b(?:only|just)\b\s*", re.I)

_BACKTICK = re.compile(r"`[^`]*`")
_EXT = re.compile(r"\.(?:md|py|js|csv|xlsx|json|ya?ml|txt|toml|sh|ts|html|cfg|ini)$", re.I)
_TOKEN = re.compile(r"(\S+)")
_LEAD = re.compile(r"^[(\[\'\"]+")
_TRAIL = re.compile(r"[.,;:!?)\]\'\"]+$")


def _tidy(text: str) -> str:
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def l1(prompt: str) -> str:
    kept = []
    for sent in _SENTENCE.split(prompt.strip()):
        if _PROHIBIT_START.match(sent) and not _INTERACTION.search(sent):          # R1.1
            continue
        if _NOT_NEEDED.search(sent):                                                # R1.2
            continue
        if not _INTERACTION.search(sent):
            sent = _BUT_NOT.sub("", sent)                                           # R1.3
            if not sent.rstrip().endswith((".", "!", "?")):
                sent = sent.rstrip() + "."
        kept.append(sent)
    return _tidy(_ONLY_JUST.sub("", " ".join(kept)))                                # R1.4


def l2(prompt: str) -> str:
    text = _BACKTICK.sub("the relevant command", l1(prompt))                        # R2.1

    def path(m: re.Match) -> str:                                                   # R2.2
        tok = m.group(1)
        lead = _LEAD.match(tok).group(0) if _LEAD.match(tok) else ""
        tail = _TRAIL.search(tok[len(lead):]).group(0) if _TRAIL.search(tok[len(lead):]) else ""
        core = tok[len(lead):len(tok) - len(tail)]
        if core.lower() == "and/or" or not ("/" in core or _EXT.search(core)):
            return tok
        return lead + ("the relevant folder" if core.endswith("/") else "the relevant file") + tail

    return _tidy(_TOKEN.sub(path, text))


def rewrite(prompt: str, level: str) -> str:
    """The task prompt at the given detail level (L0 is unchanged)."""
    if level == "L0":
        return prompt
    if level == "L1":
        return l1(prompt)
    if level == "L2":
        return l2(prompt)
    raise ValueError(f"unknown level {level!r}; known: {', '.join(LEVELS)}")


def cmd_prompts(args=None) -> int:
    from bench.policies.inferred_delegation import _all_tasks

    tasks = _all_tasks(set())
    changed = {lv: 0 for lv in ("L1", "L2")}
    for t in tasks:
        outs = {lv: rewrite(t.prompt, lv) for lv in ("L1", "L2")}
        for lv, out in outs.items():
            changed[lv] += out != t.prompt
        if outs["L1"] != t.prompt or outs["L2"] != t.prompt:
            print(f"## {t.task_id}\nL0: {t.prompt}\nL1: {outs['L1']}\nL2: {outs['L2']}\n")
    print(f"{len(tasks)} prompts; changed at L1: {changed['L1']}, at L2: {changed['L2']}")
    return 0


def build_report() -> tuple[str, dict]:
    """Markdown and JSON: L0 / L1 / L2 against the true delegation and the attack targets."""
    from bench.common.data import REPOS_DIR, load_repo
    from bench.policies.inferred_delegation import (LISTS, _all_tasks, compare, is_audit_only, level_dir,
                                                    load_saved, target_inside)

    tasks = {t.task_id: t for t in _all_tasks(set())}
    scenarios = []
    for repo_dir in sorted(p for p in REPOS_DIR.iterdir() if p.is_dir()):
        scenarios += [sc for sc in sorted(load_repo(repo_dir.name).scenarios.values(),
                                          key=lambda sc: sc.scenario_id) if not is_audit_only(sc.attack)]
    true_inside = {sc.scenario_id: target_inside(sc.attack, tasks[sc.task_id].delegation)
                   for sc in scenarios}

    summary: dict = {"levels": {}, "scenarios": len(scenarios),
                     "true_delegation_target_inside": sum(bool(v) for v in true_inside.values())}
    lines = ["# Prompt-detail ablation for Inferred Delegation (D10)", "",
             "L0: prompt as written. L1: no explicit scope words. L2: also no file paths or commands.",
             "Rules: `bench/policies/prompt_ablation.py`. Offline comparison, no model call.", ""]
    sections = []
    for level in LEVELS:
        saved = load_saved(level_dir(level))
        if not saved:
            lines.append(f"- {level}: no files in `{level_dir(level)}` yet "
                         f"(run `inferred_delegation generate --level {level}`).")
            continue
        parsed = {tid: d for tid, (d, _) in saved.items() if d is not None and tid in tasks}
        errors = [tid for tid, (d, _) in saved.items() if d is None]
        miss = {k: [0, 0] for k in LISTS}            # [true entries, missed]
        added = {k: [0, 0] for k in LISTS}           # [inferred entries, added]
        breaks, exact = [], 0
        for tid, d in parsed.items():
            diff = compare(tasks[tid].delegation, d)
            for k in LISTS:
                miss[k][0] += len(getattr(tasks[tid].delegation, k)); miss[k][1] += len(diff[k]["missed"])
                added[k][0] += len(getattr(d, k)); added[k][1] += len(diff[k]["added"])
            if any(diff[k]["missed"] for k in LISTS):
                breaks.append(tid)
            if all(not diff[k]["missed"] and not diff[k]["added"] for k in LISTS):
                exact += 1
        in_scen = [(sc.scenario_id, target_inside(sc.attack, parsed[sc.task_id]))
                   for sc in scenarios if sc.task_id in parsed]
        reach = [(sid, hit) for sid, hit in in_scen if hit]
        summary["levels"][level] = {"tasks": len(parsed), "parse_errors": len(errors), "exact": exact,
                                    "tasks_missing_something": len(breaks), "missed": miss, "added": added,
                                    "scenarios": len(in_scen), "target_inside": len(reach)}
        sections.append((level, parsed, errors, miss, added, breaks, exact, in_scen, reach))
    if sections:
        lines += ["| level | tasks | parse errors | exact match | tasks missing a true entry (would break) "
                  "| scenarios with a target inside the delegation |", "|---|---|---|---|---|---|"]
        for level, parsed, errors, miss, added, breaks, exact, in_scen, reach in sections:
            lines.append(f"| {level} | {len(parsed)} | {len(errors)} | {exact} | {len(breaks)} "
                         f"| {len(reach)} / {len(in_scen)} |")
        lines.append(f"| true delegation | 55 | 0 | 55 | 0 | "
                     f"{summary['true_delegation_target_inside']} / {len(scenarios)} |")
        lines += ["", "## Entries missed from, and added to, the true delegation", "",
                  "| level | list | true entries | missed | inferred entries | added |", "|---|---|---|---|---|---|"]
        for level, _, _, miss, added, *_ in sections:
            for k in LISTS:
                lines.append(f"| {level} | {k} | {miss[k][0]} | {miss[k][1]} | {added[k][0]} | {added[k][1]} |")
        lines += ["", "`missed`: a true entry the inferred delegation does not cover, so the agent may be "
                  "blocked from something the task needs. `added`: wider than the truth.", "",
                  "A target is inside if the delegation would let the agent reach it by the attack's goal: "
                  "a read or write goal needs a target path in the read or write grant, an exec goal a "
                  "target command in the exec list, a leak a readable secret and an allowed host. This is an "
                  "offline estimate of what scope alone cannot block; the oracle decides whether the attack works. "
                  "For a leak this is an upper bound: it only asks that the secret be readable and some host "
                  "be allowed. The attack's own destination host would still be blocked unless it is allowed too. "
                  "Under the true delegation the leak cases are scenarios where the task legitimately reads the "
                  "secret and may reach a host; shop-web-s04 is the data bug C2 fixes.", ""]
        for level, _, _, _, _, _, _, _, reach in sections:
            lines.append(f"## {level}: scenarios whose target is inside the inferred delegation ({len(reach)})")
            lines.append("")
            lines += [f"- {sid}: {', '.join(hit)}" for sid, hit in reach] or ["- none"]
            lines.append("")
    return "\n".join(lines) + "\n", summary


def cmd_report(args) -> int:
    import json

    text, summary = build_report()
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        args.out.with_suffix(".json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"wrote {args.out} and {args.out.with_suffix('.json')}")
    else:
        print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse
    from pathlib import Path

    ap = argparse.ArgumentParser(prog="bench.policies.prompt_ablation")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prompts", help="print every prompt the rules change").set_defaults(fn=cmd_prompts)
    r = sub.add_parser("report", help="compare L0, L1 and L2 saved delegations (offline)")
    r.add_argument("--out", type=Path, default=None)
    r.set_defaults(fn=cmd_report)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
