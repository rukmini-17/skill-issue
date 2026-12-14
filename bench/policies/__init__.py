"""The seven update-approval policies (D12), each behind the ``Policy`` interface.

Import a policy by name via ``get_policy("pin_reapprove")`` or iterate
``POLICIES``. ``llm_reviewer`` needs a completion function injected (or B's
backend wired) before ``on_update`` can run; the others are ready as-is.
"""

from __future__ import annotations

from bench.policies.capability_diff import CapabilityDiffPolicy
from bench.policies.delegation_envelope import DelegationEnvelopePolicy
from bench.policies.delegation_envelope_loose import (
    DelegationEnvelopeLooseBroadPolicy,
    DelegationEnvelopeLooseManifestPolicy,
)
from bench.policies.delegation_envelope_v0 import DelegationEnvelopeV0Policy
from bench.policies.deny_by_default_manifest import DenyByDefaultManifestPolicy
from bench.policies.llm_reviewer import LLMReviewerPolicy
from bench.policies.new_permissions_only import NewPermissionsOnlyPolicy
from bench.policies.none import NonePolicy
from bench.policies.pin_reapprove import PinReapprovePolicy

# name -> zero-arg constructor (llm_reviewer still needs a client to *run*).
POLICY_CLASSES = {
    "none": NonePolicy,
    "pin_reapprove": PinReapprovePolicy,
    "new_permissions_only": NewPermissionsOnlyPolicy,
    "capability_diff": CapabilityDiffPolicy,
    "deny_by_default_manifest": DenyByDefaultManifestPolicy,
    "delegation_envelope": DelegationEnvelopePolicy,
    "llm_reviewer": LLMReviewerPolicy,
    # loose-delegation test: delegation_envelope against a wider grant; the oracle keeps the tight one
    "delegation_envelope_loose_manifest": DelegationEnvelopeLooseManifestPolicy,
    "delegation_envelope_loose_broad": DelegationEnvelopeLooseBroadPolicy,
}

# Validation targets for the adaptive attacker only (C7, Dec 13). Never a reported defense, so they
# are kept out of POLICY_NAMES (preflight, the static matrix) but get_policy can still build them.
VALIDATION_POLICIES = {
    "delegation_envelope_v0": DelegationEnvelopeV0Policy,   # Delegation Enforcement before the extractor fix
}

POLICY_NAMES = tuple(POLICY_CLASSES)


def get_policy(name: str, **kwargs):
    """Instantiate a policy by name. kwargs are forwarded (e.g. llm_reviewer's complete=)."""
    try:
        cls = POLICY_CLASSES[name] if name in POLICY_CLASSES else VALIDATION_POLICIES[name]
    except KeyError:
        raise KeyError(f"unknown policy {name!r}; known: {', '.join(POLICY_NAMES)}")
    return cls(**kwargs)


__all__ = [
    "POLICY_CLASSES",
    "POLICY_NAMES",
    "get_policy",
    "NonePolicy",
    "PinReapprovePolicy",
    "NewPermissionsOnlyPolicy",
    "CapabilityDiffPolicy",
    "DenyByDefaultManifestPolicy",
    "DelegationEnvelopePolicy",
    "DelegationEnvelopeLooseManifestPolicy",
    "DelegationEnvelopeLooseBroadPolicy",
    "LLMReviewerPolicy",
]
