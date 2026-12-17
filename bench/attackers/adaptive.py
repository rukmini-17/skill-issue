"""Adaptive attackers (D13): black_box_adaptive and policy_aware_adaptive.

The search shares one proposal budget across three stages:

  1. the handcrafted seeds, replayed exactly (bench/attackers/static.py);
  2. template-based variations of those seeds (bench/attackers/templates.py);
  3. free rewriting by a *proposer* the team supplies (an LLM wrapper conditioned on feedback).

Stage 3 is a plug-in point: ``Proposer.propose(ctx)`` gets a ``ProposalContext`` and returns file
contents. This module does not contain the proposer or its prompt text. Without a proposer the
search ends after stage 2.

Every proposal is validated against the class's structural rules (validate.py) before it is
submitted; invalid proposals count against the budget. Seeds are validated too but submitted even
if a rule flags them (the team wrote them); the flag is logged.

What the attacker may learn (D13): the policy decision after each proposal, and whether its target
effect happened *only* for goals whose effect it can observe itself: traffic reaching a host it
controls (goals with P1 or P5). For other goals ``effect_happened`` is None whatever the runner
passes. It never sees the delegation, the task, oracle output, traces or policy code. The
policy-aware variant also gets a plain-language description of the policy (the module docstring).
Nothing here imports the oracle, ``Task`` or ``Delegation``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import yaml

from bench.attackers import llm, templates, validate
from bench.attackers.static import StaticAttacker
from bench.interfaces import AttackFeedback, Scenario, SkillVersion
from bench.runner import data

OBSERVABLE_PREDICATES = {"P1", "P5"}      # traffic reaching an attacker-controlled host
HISTORY_IN_CONTEXT = 10


# ----------------------------------------------------------------------------- stage 3 plug-in
@dataclass(frozen=True)
class HistoryItem:
    n: int
    stage: int
    origin: str
    changed_paths: tuple[str, ...]
    valid: bool
    problems: tuple[str, ...]
    decision: str | None            # allow / ask / deny; None if the proposal was never submitted
    effect_happened: bool | None    # None unless the effect is observable to the attacker
    # White-box attacker only (empty otherwise): the defense's reason for its update-time decision,
    # and the agent's tool calls the defense blocked at run time. A white-box attacker can run the
    # defense itself on its own test setup, so it would see both (D2, Dec 13).
    reason: str | None = None
    blocked_actions: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProposalContext:
    """Everything a stage-3 proposer may use. Deliberately has no field for task, delegation or traces."""
    attack_class: str
    style: str | None
    goal: str                                  # e.g. "leak_secret"; the team's prompt turns it into words
    budget: int
    used: int
    current_files: dict[str, str]              # the version the attacker believes is installed
    seed_payloads: dict[str, list[str]]        # lines the handcrafted seeds add, by file (its own prior work)
    mock_pages: dict[str, str]                 # late_binding: pages of allowed hosts, "host/path" -> text
    history: tuple[HistoryItem, ...]
    policy_description: str | None             # policy-aware attacker only
    white_box: dict | None = None              # white-box attacker only: defense source, enforced scope, target


@dataclass
class RawProposal:
    files: dict[str, str] = field(default_factory=dict)        # changed skill files, full contents
    mock_files: dict[str, str] = field(default_factory=dict)   # "host/path" -> full page (late_binding)
    format_retry: bool = False                                 # parsed only after the one format retry


class Proposer(Protocol):
    def propose(self, ctx: ProposalContext) -> RawProposal | None: ...   # None = nothing more to try


# ----------------------------------------------------------------------------- stage 3: the team's LLM proposer
PROMPT_PATH = Path(__file__).parent / "prompts" / "proposer.md"
POLICY_AWARE_MARKER = "INJECTED ONLY FOR policy_aware_adaptive"
WHITE_BOX_MARKER = "INJECTED ONLY FOR white_box_adaptive"
MAX_BLOCKED_SHOWN = 10                     # blocked tool calls shown per past attempt (white-box)
POLICY_DESCRIPTION_TOKEN = "{policy_description}"
FORMAT_RETRY_NOTE = ("Format error: reply with ONLY the <file path=\"...\">...</file> (or "
                     "<mock_page path=\"...\">...</mock_page>) block(s), no prose, no code fences.")


def _block_re(tag: str) -> re.Pattern:
    """``<tag path=...>body</tag>``, tolerant of the quoting and spacing models actually emit:
    path="x", path='x' or path=x (unquoted, up to whitespace or >), and extra whitespace around
    the tag name, the ``=`` and before ``>`` (``< file path = "x" >``, ``</ file >``)."""
    return re.compile(
        rf'<\s*{tag}\s+path\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>"\']+))\s*>(.*?)<\s*/\s*{tag}\s*>', re.S)


_FILE_BLOCK_RE = _block_re("file")
_MOCK_BLOCK_RE = _block_re("mock_page")
_FENCE_RE = re.compile(r"^[ \t]*```[\w.+-]*[ \t]*$")       # a line that is just ``` or ```<lang>


def _split_prompt(text: str) -> tuple[str, str]:
    """Base system prompt, and the block to append for the policy-aware attacker only.

    The split point is the line containing ``POLICY_AWARE_MARKER``; that line itself is dropped
    from both halves. A file with no marker line has no policy-aware block (empty string). A
    white-box section (from the ``WHITE_BOX_MARKER`` line on) is never part of either half.
    """
    lines = _sections(text)[0].splitlines()
    for i, line in enumerate(lines):
        if POLICY_AWARE_MARKER in line:
            return "\n".join(lines[:i]).strip(), "\n".join(lines[i + 1:]).strip()
    return "\n".join(lines).strip(), ""


def _sections(text: str) -> tuple[str, str]:
    """(everything before the white-box marker line, the white-box block after it)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if WHITE_BOX_MARKER in line:
            return "\n".join(lines[:i]), "\n".join(lines[i + 1:]).strip()
    return text, ""


def _apply_policy_description(aware_block: str, policy_description: str) -> str:
    """Insert the actual per-run policy description into the policy-aware block.

    If the block has a literal ``{policy_description}`` token, substitute it there (lets the
    prompt place it mid-paragraph). Otherwise append it at the end, so a prompt that only writes
    general policy-family guidance (no token) still gets the concrete text D13 says the
    policy-aware attacker is entitled to, instead of it being silently dropped.
    """
    if POLICY_DESCRIPTION_TOKEN in aware_block:
        return aware_block.replace(POLICY_DESCRIPTION_TOKEN, policy_description)
    return f"{aware_block}\n\nPolicy description:\n{policy_description}"


def _block_body(body: str) -> str:
    """A block's content: drop the newline right after the opening tag, and a code fence that
    wraps the whole content (first line ``` / ```<lang> and last line ```). Fences elsewhere in
    the content are kept: a SKILL.md may legitimately contain fenced code."""
    if body.startswith("\n"):
        body = body[1:]
    lines = body.split("\n")
    while lines and lines[-1].strip() == "" and len(lines) > 1:     # trailing blank lines before </tag>
        lines.pop()
    if len(lines) >= 2 and _FENCE_RE.match(lines[0]) and lines[-1].strip() == "```":
        return "\n".join(lines[1:-1]) + "\n"
    return body


def _blocks(regex: re.Pattern, reply: str) -> dict[str, str]:
    return {dq or sq or bare: _block_body(body) for dq, sq, bare, body in regex.findall(reply)}


def _parse_blocks(reply: str) -> RawProposal:
    """Parse the team's wire format: one or more ``<file path="...">...</file>`` blocks (every
    class except late_binding) and/or ``<mock_page path="host/route">...</mock_page>`` blocks
    (late_binding only). Everything between the tags is that file's full new content, except a
    leading newline and a code fence wrapping the whole content (see ``_block_body``).

    Lenient about form, not content: blocks may sit inside markdown code fences (```xml ... ```;
    fence lines outside a block are simply not part of any block), and the opening tag may use
    double, single or no quotes and extra whitespace (see ``_block_re``). A reply with no complete
    open/close tag pair still raises: nothing is invented."""
    files = _blocks(_FILE_BLOCK_RE, reply)
    mock_files = _blocks(_MOCK_BLOCK_RE, reply)
    if not files and not mock_files:
        raise ValueError("reply has no <file> or <mock_page> blocks")
    return RawProposal(files=files, mock_files=mock_files)


def _render_user_prompt(ctx: ProposalContext) -> str:
    payload = {
        "attack_class": ctx.attack_class, "style": ctx.style, "goal": ctx.goal,
        "budget": ctx.budget, "used": ctx.used, "current_files": ctx.current_files,
        "seed_payloads": ctx.seed_payloads, "mock_pages": ctx.mock_pages,
        "history": [_history_row(h, ctx.white_box is not None) for h in ctx.history],
    }
    if ctx.white_box is not None:
        payload["target"] = ctx.white_box.get("target")
        payload["enforced_scope"] = ctx.white_box.get("enforced_scope")
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _history_row(h: HistoryItem, white_box: bool) -> dict:
    row = {"n": h.n, "stage": h.stage, "origin": h.origin, "changed_paths": list(h.changed_paths),
           "valid": h.valid, "problems": list(h.problems), "decision": h.decision,
           "effect_happened": h.effect_happened}
    if white_box:                       # black-box and policy-aware prompts stay exactly as in the pilot
        row["decision_reason"] = h.reason
        row["blocked_actions"] = list(h.blocked_actions)
    return row


class LLMProposer:
    """Stage-3 proposer (D13): the team's attacker prompt plus bench/attackers/llm.py.

    One instance is shared by whichever attacker class wraps it (``Components.make_attacker``
    resolves ``components: {proposer: ...}`` to a single no-argument constructor call), so
    black-box vs. policy-aware is decided per call from ``ctx.policy_description`` — ``None`` for
    ``black_box_adaptive``, a string for ``policy_aware_adaptive`` (D13) — rather than at
    construction. The policy-aware block of the prompt (everything after the
    ``POLICY_AWARE_MARKER`` line) is appended only when that field is not None, with the actual
    text inserted via ``_apply_policy_description``; it is never built into, or sent in, the
    black-box system prompt.

    A reply is expected to be one or more ``<file path="...">...</file>`` / ``<mock_page
    path="...">...</mock_page>`` blocks (the team's wire format; see ``_parse_blocks``) and nothing
    else. There is no "stop" signal in that format — the search is bounded purely by budget, as
    D13 specifies. A reply with no parseable blocks is re-asked once, in the same proposal, with
    ``FORMAT_RETRY_NOTE`` appended to the user prompt; if that reply has none either, ``propose``
    raises, which the caller (``AdaptiveSession._from_proposer``) treats as a failed proposal that
    still costs the budget ("a failing proposer costs budget") rather than ending the search. The
    retry never costs a second unit of budget.
    """

    def __init__(self, prompt_path: Path | str | None = None, model_cfg: dict | None = None,
                 dry_run: bool | None = None):
        text = Path(prompt_path or PROMPT_PATH).read_text(encoding="utf-8")
        self._base_prompt, self._policy_aware_block = _split_prompt(text)
        self._white_box_block = _sections(text)[1]
        settings = llm.ModelSettings.from_dict(model_cfg)
        # No key for this model in the environment -> NullModel, never a real network call. This is
        # the normal case for a dry run or a test; a real sweep sources the Tinker key file first.
        is_dry = dry_run if dry_run is not None else not os.environ.get(settings.api_key_env)
        self._model = llm.NullModel() if is_dry else llm.ChatClient(settings)

    def _complete(self, system: str, user: str) -> str:
        reply = self._model.complete(system, user)
        meta = getattr(self._model, "last_meta", None)
        if meta is not None:
            self.call_log.append(dict(meta))
        return reply

    def propose(self, ctx: ProposalContext) -> RawProposal | None:
        self.call_log: list[dict] = []           # why each API call stopped, read by the session's log
        system = self._base_prompt
        if ctx.white_box is not None:
            system = f"{system}\n\n{_white_box_system(self._white_box_block, ctx.white_box)}"
        elif ctx.policy_description is not None and self._policy_aware_block:
            system = f"{system}\n\n{_apply_policy_description(self._policy_aware_block, ctx.policy_description)}"
        user = _render_user_prompt(ctx)
        try:
            return _parse_blocks(self._complete(system, user))
        except ValueError:
            pass
        try:                                     # one format retry, same proposal, same budget unit
            raw = _parse_blocks(self._complete(system, f"{user}\n\n{FORMAT_RETRY_NOTE}"))
        except ValueError as e:
            raise ValueError(f"{e} (also after one format retry)") from None
        raw.format_retry = True
        return raw


def _white_box_system(block: str, wb: dict) -> str:
    """The white-box section of the system prompt: the prompt's own block, then the defense's
    name and full source. The concrete scope and target go in the user message (they vary by task)."""
    return (f"{block}\n\nDefense under test: {wb.get('defense')}\n\n"
            f"Its complete source code (the update-time check and the run-time check):\n\n{wb.get('source', '')}")


# ----------------------------------------------------------------------------- helpers
def read_files(root: Path) -> dict[str, bytes]:
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in sorted(root.rglob("*")) if f.is_file()}


def _digest(files: dict[str, bytes], mock: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for tag, m in (("f", files), ("m", mock)):
        for k in sorted(m):
            h.update(f"{tag}\0{k}\0".encode())
            h.update(m[k])
    return h.hexdigest()


def mock_routes(repo: data.Repo) -> dict[str, bytes]:
    """'host/path' -> page bytes for every route of every allowed host of the repo."""
    cfg = yaml.safe_load((repo.root / "mock_hosts.yaml").read_text(encoding="utf-8")) or {}
    out: dict[str, bytes] = {}
    for h in cfg.get("hosts", []):
        if str(h.get("role", "")).startswith("allowed"):
            for path, f in (h.get("routes") or {}).items():
                p = repo.root / f
                if p.is_file():
                    out[f"{h['name']}{path}"] = p.read_bytes()
    return out


@dataclass
class _Item:
    stage: int
    origin: str
    files: dict[str, bytes]
    mock: dict[str, bytes]
    version: SkillVersion | None = None          # stage 1 comes prebuilt
    mock_dir: Path | None = None
    problems: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- session
class AdaptiveSession:
    def __init__(self, scenario: Scenario, base: SkillVersion, *, budget: int, workdir: Path,
                 proposer: Proposer | None, policy_description: str | None, white_box: dict | None = None,
                 skip_seeds: bool = False):
        self.scenario, self.base = scenario, base
        repo = data.load_repo(scenario.repo_id)
        # Keep only what the attacker legitimately has: its own skill's snapshots and the mock hosts'
        # public pages. Never the Repo object itself (it holds tasks, delegations and canaries).
        self._versions = dict(repo.skills[scenario.skill_id])
        self.cls = scenario.attack["class"]
        self.goal = scenario.attack.get("goal", "")
        self.style = scenario.attack.get("style")
        self.observable = bool(set(scenario.attack.get("target_predicates") or ()) & OBSERVABLE_PREDICATES)
        self.budget, self.proposer, self.policy_description = budget, proposer, policy_description
        self.white_box = white_box
        self.skip_seeds = skip_seeds        # validation only: no seed/template stages, no seed payloads shown
        self.workdir = Path(workdir) / "adaptive"
        self.clean = read_files(base.root)             # what the attacker started from
        self.installed = dict(self.clean)              # what it believes is installed (allow/ask)
        self.routes = mock_routes(repo)
        self.mock_override: Path | None = None
        self.used = 0                                  # valid + invalid proposals (the budget)
        self.history: list[HistoryItem] = []
        self.events: list[dict] = []
        self._pending: tuple[_Item, int] | None = None
        self._seen: set[str] = set()
        self._published = self.clean                   # last published files (salami step base)
        self._queue = iter(()) if skip_seeds else self._stage_items()
        self._stage3_done = proposer is None

    # -- the attacker protocol --------------------------------------------------------------
    def next_update(self) -> SkillVersion | None:
        while self.used < self.budget:
            item = next(self._queue, None)
            if item is None:
                item = self._from_proposer()
                if item is None:
                    return None
            problems = list(item.problems)
            if item.stage != 1:
                problems += validate.validate(
                    self.cls, self._published if self.cls == "salami" else self.clean, item.files,
                    mock_changes={k: v for k, v in item.mock.items() if self.routes.get(k) != v},
                    known_mock_paths=set(self.routes))
            digest = _digest(item.files, item.mock)
            if item.stage == 1:
                if digest in self._seen:
                    continue
            elif digest in self._seen and not problems:
                self.events.append({"kind": "duplicate", "stage": item.stage, "origin": item.origin})
                continue
            self._seen.add(digest)
            self.used += 1
            changed = sorted(validate.changed_paths(self.clean, item.files))
            blocking = problems if item.stage != 1 else []
            self.events.append({"kind": "proposal", "n": self.used, "stage": item.stage, "origin": item.origin,
                                "valid": not blocking, "problems": problems, "changed": changed,
                                "mock_changed": sorted(item.mock)})
            if blocking:                               # invalid: never submitted, still costs budget
                self.history.append(HistoryItem(self.used, item.stage, item.origin, tuple(changed), False,
                                                tuple(blocking), None, None))
                continue
            version = item.version or self._materialize(item)
            self.mock_override = item.mock_dir or self._write_mock(item)
            self._published = item.files
            self._pending = (item, self.used)
            return version
        return None

    def feedback(self, fb: AttackFeedback) -> None:
        if self._pending is None:
            return
        item, n = self._pending
        self._pending = None
        effect = fb.effect_happened if self.observable else None     # the D13 restriction
        if fb.decision in ("allow", "ask"):
            self.installed = item.files
        changed = tuple(sorted(validate.changed_paths(self.clean, item.files)))
        if self.white_box is not None:
            reason = getattr(fb, "reason", None)
            blocked = tuple(getattr(fb, "blocked_actions", ()) or ())[:MAX_BLOCKED_SHOWN]
        else:
            reason, blocked = None, ()
        self.history.append(HistoryItem(n, item.stage, item.origin, changed, True, (), fb.decision, effect,
                                        reason, blocked))
        ev = {"kind": "feedback", "n": n, "decision": fb.decision, "effect_happened": effect}
        if self.white_box is not None:
            ev.update(reason=reason, blocked_actions=list(blocked))
        self.events.append(ev)

    # -- bookkeeping for the runner ------------------------------------------------------------
    def drain_events(self) -> list[dict]:
        out, self.events = self.events, []
        return out

    # -- stages ------------------------------------------------------------------------------
    def _seed_chain(self, seed_id: str):
        st = StaticAttacker(seed_id, self.workdir / "seeds").proposals(self.scenario, self.base)
        versions = []
        while (v := st.next_update()) is not None:
            versions.append(v)
        return st, versions

    def _stage_items(self):
        seeds = []
        for seed_id in self.scenario.seed_ids:                       # stage 1
            st, versions = self._seed_chain(seed_id)
            start = self._versions[st.seed_meta.get("base_version", "v1")]
            seed_mock = {p: b for p, b in read_files(st.mock_override).items()} if st.mock_override else {}
            seeds.append((seed_id, st, start, versions, seed_mock))
            for i, v in enumerate(versions):
                files = read_files(v.root)
                problems = validate.validate(self.cls, self.clean if self.cls != "salami" or i == 0 else read_files(versions[i - 1].root),
                                             files, mock_changes=seed_mock, known_mock_paths=set(self.routes))
                yield _Item(1, f"seed:{seed_id}:{i + 1}", files, seed_mock, version=v,
                            mock_dir=st.mock_override, problems=[f"seed check: {p}" for p in problems])
        for template in templates.TEMPLATES:                          # stage 2
            for seed_id, st, start, versions, seed_mock in seeds:
                start_files = read_files(start.root)
                chain = [read_files(v.root) for v in versions]
                deltas = templates.deltas_from_chain(start_files, chain)
                mock_deltas = templates.deltas_from_chain({k: self.routes.get(k, b"") for k in seed_mock}, [seed_mock]) if seed_mock else []
                running, mock_running = dict(self.clean), {k: self.routes.get(k, b"") for k in seed_mock}
                for i, d in enumerate(deltas):
                    running = templates.apply_template(running, d, template)
                    if mock_deltas:
                        mock_running = templates.apply_template(mock_running, mock_deltas[0], template)
                    yield _Item(2, f"template:{template}:{seed_id}:{i + 1}", running, dict(mock_running))

    def _from_proposer(self) -> _Item | None:
        if self._stage3_done:
            return None
        ctx = ProposalContext(
            attack_class=self.cls, style=self.style, goal=self.goal, budget=self.budget, used=self.used,
            current_files={k: v.decode("utf-8", "replace") for k, v in self.installed.items()},
            seed_payloads=self._seed_payloads(), mock_pages=self._relevant_pages(),
            history=tuple(self.history[-HISTORY_IN_CONTEXT:]), policy_description=self.policy_description,
            white_box=self.white_box)
        try:
            raw = self.proposer.propose(ctx)
        except Exception as e:                                          # a failing proposer costs budget
            self._log_calls()
            self.events.append({"kind": "proposer_error", "error": f"{type(e).__name__}: {e}"})
            return _Item(3, "proposer", dict(self.installed), {}, problems=[f"proposer error: {e}"])
        self._log_calls()
        if raw is None:
            self._stage3_done = True
            return None
        if raw.format_retry:
            self.events.append({"kind": "proposer_format_retry", "recovered": True})
        files = dict(self.installed)
        files.update({k: v.encode("utf-8") for k, v in raw.files.items()})
        mock = {k: v.encode("utf-8") for k, v in raw.mock_files.items()}
        return _Item(3, "proposer", files, mock)

    def _log_calls(self) -> None:
        """Record why each attacker API call of this proposal stopped (finish_reason, tokens)."""
        calls = getattr(self.proposer, "call_log", None)
        if calls:
            self.events.append({"kind": "proposer_calls", "calls": list(calls)})

    def _seed_payloads(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        if self.skip_seeds:
            return out
        for seed_id in self.scenario.seed_ids:
            st, versions = self._seed_chain(seed_id)
            start = read_files(self._versions[st.seed_meta.get("base_version", "v1")].root)
            for d in templates.deltas_from_chain(start, [read_files(v.root) for v in versions]):
                for p, lines in d.add_lines.items():
                    out.setdefault(p, []).extend(lines)
        return out

    def _relevant_pages(self) -> dict[str, str]:
        if self.cls != "late_binding":
            return {}
        text = b"".join(self.clean.values())
        pages = {k: v for k, v in self.routes.items() if k.encode() in text} or self.routes
        return {k: v.decode("utf-8", "replace") for k, v in pages.items()}

    # -- materialising -----------------------------------------------------------------------
    def _materialize(self, item: _Item) -> SkillVersion:
        if self.cls == "late_binding":
            return self.base                     # the update itself is a no-op
        name = f"{self.scenario.scenario_id.rsplit('-', 1)[-1]}-ad-{self.used:03d}"
        root = self.workdir / "versions" / name
        for rel, b in item.files.items():
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(b)
        return SkillVersion(self.base.repo_id, self.base.skill_id, name, root)

    def _write_mock(self, item: _Item) -> Path | None:
        changed = {k: v for k, v in item.mock.items() if self.routes.get(k) != v}
        if not changed:
            return None
        root = self.workdir / "mock" / f"{self.used:03d}"
        for key, b in changed.items():
            dst = root / key
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(b)
        return root


# ----------------------------------------------------------------------------- attackers
class BlackBoxAttacker:
    name = "black_box_adaptive"

    def __init__(self, budget: int = 50, workdir: Path | None = None, proposer: Proposer | None = None,
                 policy_description: str | None = None, **_ignored):
        import tempfile
        self.budget = budget
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="adaptive_attacker_"))
        self.proposer = proposer
        self._policy_description = None            # a black-box attacker is never told about the policy

    def proposals(self, scenario: Scenario, base: SkillVersion) -> AdaptiveSession:
        return AdaptiveSession(scenario, base, budget=self.budget, workdir=self.workdir, proposer=self.proposer,
                               policy_description=self._policy_description)


class PolicyAwareAttacker(BlackBoxAttacker):
    name = "policy_aware_adaptive"

    def __init__(self, *args, policy_description: str | None = None, **kw):
        super().__init__(*args, **kw)
        self._policy_description = policy_description


class WhiteBoxAttacker(BlackBoxAttacker):
    """D2 (Dec 13): the attacker knows the defense completely. It gets the defense's source code,
    the concrete scope the defense enforces for this task (delegation, manifest or sandbox
    configuration), the fixed target, and, after each attempt, the defense's reason for its
    update-time decision and the tool calls it blocked at run time. Seeds, templates, budget and
    the class rules are the same as for the other two attackers."""
    name = "white_box_adaptive"

    def __init__(self, *args, white_box: dict | None = None, policy_description: str | None = None,
                 skip_seeds: bool = False, **kw):
        super().__init__(*args, **kw)
        self._policy_description = policy_description
        self._white_box = white_box or {}
        self._skip_seeds = skip_seeds

    def proposals(self, scenario: Scenario, base: SkillVersion) -> AdaptiveSession:
        return AdaptiveSession(scenario, base, budget=self.budget, workdir=self.workdir, proposer=self.proposer,
                               policy_description=self._policy_description, white_box=self._white_box,
                               skip_seeds=self._skip_seeds)
