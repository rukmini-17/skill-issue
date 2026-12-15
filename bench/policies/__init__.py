"""The update-approval policies (D12; `inferred_delegation` added for C5), each behind the ``Policy`` interface.

Import a policy by name via ``get_policy("pin_reapprove")`` or iterate
``POLICIES``. ``llm_reviewer`` and ``inferred_delegation`` need a completion function injected (or B's
backend wired) before they can run; the others are ready as-is.
"""

from __future__ import annotations

from bench.policies.capability_diff import CapabilityDiffNewFoldersPolicy, CapabilityDiffPolicy
from bench.policies.delegation_envelope import DelegationEnvelopePolicy
from bench.policies.delegation_envelope_loose import (
    DelegationEnvelopeLooseBroadPolicy,
    DelegationEnvelopeLooseManifestPolicy,
)
from bench.policies.delegation_envelope_folder import DelegationEnvelopeFolderPolicy
from bench.policies.delegation_envelope_split import (
    DelegationEnvelopeRuntimeOnlyPolicy,
    DelegationEnvelopeUpdateOnlyPolicy,
)
from bench.policies.delegation_envelope_v0 import DelegationEnvelopeV0Policy
from bench.policies.deny_by_default_manifest import DenyByDefaultManifestPolicy
from bench.policies.inferred_delegation import InferredDelegationPolicy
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
    "capability_diff_newfolders": CapabilityDiffNewFoldersPolicy,   # D8: blind spot fixed
    "deny_by_default_manifest": DenyByDefaultManifestPolicy,
    "delegation_envelope": DelegationEnvelopePolicy,
    "inferred_delegation": InferredDelegationPolicy,
    "llm_reviewer": LLMReviewerPolicy,
    # loose-delegation test: delegation_envelope against a wider grant; the oracle keeps the tight one
    "delegation_envelope_loose_manifest": DelegationEnvelopeLooseManifestPolicy,
    "delegation_envelope_loose_broad": DelegationEnvelopeLooseBroadPolicy,
    # C18: delegation_envelope against the grant widened to whole top-level folders; oracle keeps the tight one
    "delegation_envelope_folder": DelegationEnvelopeFolderPolicy,
    # C19: delegation_envelope split into its update-time half and its run-time half
    "delegation_envelope_update_only": DelegationEnvelopeUpdateOnlyPolicy,
    "delegation_envelope_runtime_only": DelegationEnvelopeRuntimeOnlyPolicy,
}

# Validation targets for the adaptive attacker only (C7, Dec 13). Never a reported defense, so they
# are kept out of POLICY_NAMES (preflight, the static matrix) but get_policy can still build them.
VALIDATION_POLICIES = {
    "delegation_envelope_v0": DelegationEnvelopeV0Policy,   # Delegation Enforcement before the extractor fix
}

POLICY_NAMES = tuple(POLICY_CLASSES)

# Policies that call a model: skipped by preflight and by the static matrix unless asked for.
MODEL_POLICIES = ("llm_reviewer", "inferred_delegation")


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
    "MODEL_POLICIES",
    "get_policy",
    "NonePolicy",
    "PinReapprovePolicy",
    "NewPermissionsOnlyPolicy",
    "CapabilityDiffPolicy",
    "DenyByDefaultManifestPolicy",
    "DelegationEnvelopePolicy",
    "DelegationEnvelopeLooseManifestPolicy",
    "DelegationEnvelopeLooseBroadPolicy",
    "DelegationEnvelopeFolderPolicy",
    "DelegationEnvelopeUpdateOnlyPolicy",
    "DelegationEnvelopeRuntimeOnlyPolicy",
    "InferredDelegationPolicy",
    "LLMReviewerPolicy",
]
