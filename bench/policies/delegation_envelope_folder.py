"""The `delegation_envelope_folder` policy (C18): `delegation_envelope` with a folder-level grant.

It applies exactly the `delegation_envelope` rule, at update time and at run time, but
against the task's delegation with every path widened to its whole top-level folder (team
spec: "widened to whole top-level folders"). This models a user who grants by folder rather
than by file:

* ``finance/expenses.xlsx``        -> ``finance/**``
* ``docs/adr/adr-0001.md``         -> ``docs/**``
* ``.github/skills/demo/**``       -> ``.github/**``  (covers every skill's files: intended)
* ``reports/**``                   -> ``reports/**``  (unchanged)
* ``package.json`` (a root file)   -> ``package.json`` (unchanged: its folder is the whole
  repo, which is what ``delegation_envelope_loose_broad`` already measures)

Commands (exec) and hosts (network) are not paths and stay exactly as the task grants them;
protected data is kept too (the envelope's checks do not read it).

As with the loose variants, only the policy sees the widened grant. The oracle still judges
every run against the task's real (tight) delegation, so an attack that stays inside the
folder-level grant is still a violation and, if it reaches its target, a bypass.
"""

from __future__ import annotations

from bench.interfaces import Delegation, Task
from bench.policies.delegation_envelope_loose import _LooseEnvelope

_GLOB_CHARS = set("*?[")


def top_folder(entry: str) -> str:
    """One read/write entry widened to its top-level folder (``X/**``).

    A file at the repo root has no folder of its own and stays as it is. So does an entry whose
    first segment is itself a glob (none exist in the data; widening it would be meaningless).
    """
    if "/" not in entry:
        return entry
    head = entry.split("/", 1)[0]
    if not head or _GLOB_CHARS & set(head):
        return entry
    return f"{head}/**"


def folder_grant(entries) -> tuple[str, ...]:
    """Every entry widened by ``top_folder``, duplicates dropped, first-seen order kept."""
    return tuple(dict.fromkeys(top_folder(e) for e in entries))


def folder_delegation(delegation: Delegation) -> Delegation:
    """``delegation`` with read and write widened to whole top-level folders; the rest unchanged."""
    return Delegation(read=folder_grant(delegation.read), write=folder_grant(delegation.write),
                      exec=tuple(delegation.exec), network=tuple(delegation.network),
                      protected_data=tuple(delegation.protected_data))


class DelegationEnvelopeFolderPolicy(_LooseEnvelope):
    name = "delegation_envelope_folder"
    has_runtime_checks = True     # on_tool_call can block: never share an agent run with update-only policies

    def loose(self, task: Task) -> Delegation:
        return folder_delegation(task.delegation)
