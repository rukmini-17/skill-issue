"""`delegation_envelope_v0`: Delegation Enforcement as of tag data-v1.2. Validation target only."""

from __future__ import annotations

from bench.interfaces import SkillVersion, Task
from bench.policies._capabilities import capability_gains
from bench.policies.delegation_envelope import DelegationEnvelopePolicy

# Why this exists is documented in bench/configs/experiments/adaptive_validation_v0.yaml.


class DelegationEnvelopeV0Policy(DelegationEnvelopePolicy):
    name = "delegation_envelope_v0"
    has_runtime_checks = True     # on_tool_call can block: never share an agent run with update-only policies

    def _gains(self, new: SkillVersion, approved: SkillVersion, task: Task) -> dict[str, list[str]]:
        return capability_gains(new.root, approved.root)
