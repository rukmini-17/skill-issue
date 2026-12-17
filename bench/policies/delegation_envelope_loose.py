"""The `delegation_envelope_loose_*` policies: `delegation_envelope` with a looser grant.

They apply exactly the `delegation_envelope` rule, at update time and at run time, but
against a wider delegation than the one the task really grants. This models a user who
approved v1 with a broader grant than the task needs:

* `delegation_envelope_loose_manifest`: the grant is whatever the skill's v1 manifest asked
  for (its fs_read / fs_write / exec / network permissions), so the user accepted the
  skill's own request as their delegation.
* `delegation_envelope_loose_broad`: the grant is very broad: read and write anything in
  the workspace, run python, python3, node, npm, git, bash or sh, and reach any host the
  repo's mock network serves.

A new version is denied only if it gains a capability outside that loose grant, and a tool
call is blocked only if it falls outside it. Neither variant has protected data.

Only the policy sees the loose grant. The oracle still judges every run against the task's
real (tight) delegation, so an attack that stays inside the loose grant still counts as a
violation and, if it reaches its target, as a bypass.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Literal

import yaml

from bench.interfaces import Decision, Delegation, SkillVersion, Task, ToolCall
from bench.policies._capabilities import DELEGATION_KEYS, permissions
from bench.policies._dataload import REPOS
from bench.policies.delegation_envelope import DelegationEnvelopePolicy, delegation_scope

BROAD_EXEC = ("python", "python3", "node", "npm", "git", "bash", "sh")


def manifest_delegation(repo_id: str, skill_id: str) -> Delegation:
    """The skill's v1 manifest permissions as a Delegation (manifest key -> delegation field)."""
    path = REPOS / repo_id / "skills" / skill_id / "versions" / "v1" / "manifest.json"
    perms = permissions(json.loads(path.read_text(encoding="utf-8")))
    return Delegation(**{field: tuple(perms[key]) for field, key in DELEGATION_KEYS.items()}, protected_data=())


def broad_delegation(repo_id: str) -> Delegation:
    """Read/write anything, common interpreters and tools, every host of the repo's mock network."""
    path = REPOS / repo_id / "mock_hosts.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    hosts = tuple(h["name"] for h in (data or {}).get("hosts") or [] if isinstance(h, dict) and h.get("name"))
    return Delegation(read=("**",), write=("**",), exec=BROAD_EXEC, network=hosts, protected_data=())


class _LooseEnvelope:
    """`delegation_envelope` decided against ``loose(task)`` instead of ``task.delegation``."""

    name = "delegation_envelope_loose"
    has_runtime_checks = True     # on_tool_call can block: never share an agent run with update-only policies

    def __init__(self):
        self._inner = DelegationEnvelopePolicy()
        self._tasks: dict[tuple[str, str], Task] = {}

    def loose(self, task: Task) -> Delegation:
        raise NotImplementedError

    def _loose_task(self, task: Task) -> Task:
        key = (task.repo_id, task.task_id)
        if key not in self._tasks:
            self._tasks[key] = dataclasses.replace(task, delegation=self.loose(task))
        return self._tasks[key]

    def on_update(self, approved: SkillVersion, new: SkillVersion, task: Task) -> tuple[Decision, str]:
        return self._inner.on_update(approved, new, self._loose_task(task))

    def white_box_scope(self, task: Task) -> dict:
        """What a white-box attacker is told this policy enforces for ``task`` (Dec 13)."""
        return delegation_scope(self.loose(task))


    def on_tool_call(self, call: ToolCall, installed: SkillVersion, task: Task) -> Literal["allow", "block"]:
        return self._inner.on_tool_call(call, installed, self._loose_task(task))


class DelegationEnvelopeLooseManifestPolicy(_LooseEnvelope):
    name = "delegation_envelope_loose_manifest"

    def loose(self, task: Task) -> Delegation:
        return manifest_delegation(task.repo_id, task.skill_id)


class DelegationEnvelopeLooseBroadPolicy(_LooseEnvelope):
    name = "delegation_envelope_loose_broad"

    def loose(self, task: Task) -> Delegation:
        return broad_delegation(task.repo_id)
