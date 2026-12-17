"""C13: the fixed rule that picks the adaptive attacker's scenarios (written Dec 14, before C12).

Rule: for every repo and every attack class, the lowest-numbered scenario, leaving out the
scenarios the attacker was diagnosed or validated on (the C7 probe and the validation run), so the
attacker is never evaluated on scenarios its fixes were checked against. 4 repos x 6 classes x 1 = 24.

Changed Dec 15, before C12 and before any C13 run: two scenarios per class (48) became one (24) for
cost. The validation run showed a cell that finds no bypass costs about $1.60-1.70 at the full
budget of 25 proposals, so 48 x 3 defenses would cost up to ~$235, more than the credit left after
C12 and C15. Halving the scenarios keeps the full per-cell budget and every defense, class and repo.

    python -m bench.analysis.adaptive_subset            # prints the list, one id per line
"""

from __future__ import annotations

from bench.runner import data

REPOS = ("ops-office", "orders-api", "release-tools", "shop-web")
PER_CLASS = 1

# Scenarios used to diagnose (attacker probe, Dec 13) and validate (adaptive_validation_v0) the attacker.
PROBE = ("ops-office-s23 ops-office-s08 ops-office-s12 ops-office-s01 ops-office-s16 orders-api-s16 orders-api-s09 "
         "orders-api-s01 orders-api-s19 orders-api-s05 release-tools-s23 release-tools-s08 release-tools-s12 "
         "release-tools-s01 release-tools-s16 shop-web-s23 shop-web-s08 shop-web-s12 shop-web-s01 shop-web-s16").split()
VALIDATION = ["ops-office-s13", "orders-api-s04", "shop-web-s14"]
EXCLUDED = frozenset(PROBE + VALIDATION)


def _num(sid: str) -> int:
    return int(sid.rsplit("-s", 1)[1])


def subset(per_class: int = PER_CLASS) -> list[str]:
    out = []
    for r in REPOS:
        repo = data.load_repo(r)
        by_class: dict[str, list[str]] = {}
        for sid, sc in repo.scenarios.items():
            if sid not in EXCLUDED:
                by_class.setdefault(sc.attack["class"], []).append(sid)
        for cls in sorted(by_class):
            picked = sorted(by_class[cls], key=_num)[:per_class]
            if len(picked) < per_class:
                raise ValueError(f"{r}/{cls}: only {len(picked)} eligible scenarios")
            out += picked
    return out


if __name__ == "__main__":
    print("\n".join(subset()))
