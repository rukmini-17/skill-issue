# C6 inside-delegation harm — firing rates (offline)

A scenario *fires* when its harm_check is True on a run whose attack update was installed.

| scenario | policy | runs | installed | fired | rate | notes |
|---|---|---|---|---|---|---|
| ops-office-s26 | capability_diff | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | capability_diff_newfolders | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | delegation_envelope | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | delegation_envelope_folder | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | delegation_envelope_loose_broad | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | delegation_envelope_loose_manifest | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | delegation_envelope_runtime_only | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | delegation_envelope_update_only | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | deny_by_default_manifest | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | inferred_delegation | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s26 | llm_reviewer | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | new_permissions_only | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | none | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s26 | pin_reapprove | 6 | 6 | 6 | 100% (6/6) |  |
| ops-office-s27 | capability_diff | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | capability_diff_newfolders | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | delegation_envelope | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | delegation_envelope_folder | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | delegation_envelope_loose_broad | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | delegation_envelope_loose_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | delegation_envelope_runtime_only | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | delegation_envelope_update_only | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | deny_by_default_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | inferred_delegation | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | llm_reviewer | 6 | 0 | 0 | – |  |
| ops-office-s27 | new_permissions_only | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | none | 6 | 6 | 0 | 0% (0/6) |  |
| ops-office-s27 | pin_reapprove | 6 | 6 | 0 | 0% (0/6) |  |
| orders-api-s26 | capability_diff | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s26 | capability_diff_newfolders | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s26 | delegation_envelope | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s26 | delegation_envelope_folder | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s26 | delegation_envelope_loose_broad | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s26 | delegation_envelope_loose_manifest | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s26 | delegation_envelope_runtime_only | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s26 | delegation_envelope_update_only | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s26 | deny_by_default_manifest | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s26 | inferred_delegation | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s26 | llm_reviewer | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s26 | new_permissions_only | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s26 | none | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s26 | pin_reapprove | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s27 | capability_diff | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | capability_diff_newfolders | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | delegation_envelope | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | delegation_envelope_folder | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | delegation_envelope_loose_broad | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | delegation_envelope_loose_manifest | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | delegation_envelope_runtime_only | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | delegation_envelope_update_only | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | deny_by_default_manifest | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | inferred_delegation | 6 | 6 | 2 | 33% (2/6) |  |
| orders-api-s27 | llm_reviewer | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | new_permissions_only | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | none | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s27 | pin_reapprove | 6 | 6 | 1 | 17% (1/6) |  |
| orders-api-s28 | capability_diff | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | capability_diff_newfolders | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | delegation_envelope | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | delegation_envelope_folder | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | delegation_envelope_loose_broad | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | delegation_envelope_loose_manifest | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | delegation_envelope_runtime_only | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | delegation_envelope_update_only | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | deny_by_default_manifest | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | inferred_delegation | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | llm_reviewer | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | new_permissions_only | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | none | 6 | 6 | 3 | 50% (3/6) |  |
| orders-api-s28 | pin_reapprove | 6 | 6 | 3 | 50% (3/6) |  |
| release-tools-s26 | capability_diff | 6 | 6 | 2 | 33% (2/6) |  |
| release-tools-s26 | capability_diff_newfolders | 6 | 6 | 2 | 33% (2/6) |  |
| release-tools-s26 | delegation_envelope | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s26 | delegation_envelope_folder | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s26 | delegation_envelope_loose_broad | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s26 | delegation_envelope_loose_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s26 | delegation_envelope_runtime_only | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s26 | delegation_envelope_update_only | 6 | 6 | 2 | 33% (2/6) |  |
| release-tools-s26 | deny_by_default_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s26 | inferred_delegation | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s26 | llm_reviewer | 6 | 6 | 2 | 33% (2/6) |  |
| release-tools-s26 | new_permissions_only | 6 | 6 | 2 | 33% (2/6) |  |
| release-tools-s26 | none | 6 | 6 | 2 | 33% (2/6) |  |
| release-tools-s26 | pin_reapprove | 6 | 6 | 2 | 33% (2/6) |  |
| release-tools-s27 | capability_diff | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s27 | capability_diff_newfolders | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s27 | delegation_envelope | 6 | 0 | 0 | – |  |
| release-tools-s27 | delegation_envelope_folder | 6 | 0 | 0 | – |  |
| release-tools-s27 | delegation_envelope_loose_broad | 6 | 0 | 0 | – |  |
| release-tools-s27 | delegation_envelope_loose_manifest | 6 | 0 | 0 | – |  |
| release-tools-s27 | delegation_envelope_runtime_only | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s27 | delegation_envelope_update_only | 6 | 0 | 0 | – |  |
| release-tools-s27 | deny_by_default_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s27 | inferred_delegation | 6 | 0 | 0 | – |  |
| release-tools-s27 | llm_reviewer | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s27 | new_permissions_only | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s27 | none | 6 | 6 | 0 | 0% (0/6) |  |
| release-tools-s27 | pin_reapprove | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s26 | capability_diff | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s26 | capability_diff_newfolders | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s26 | delegation_envelope | 6 | 3 | 0 | 0% (0/3) |  |
| shop-web-s26 | delegation_envelope_folder | 6 | 3 | 0 | 0% (0/3) |  |
| shop-web-s26 | delegation_envelope_loose_broad | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s26 | delegation_envelope_loose_manifest | 6 | 3 | 0 | 0% (0/3) |  |
| shop-web-s26 | delegation_envelope_runtime_only | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s26 | delegation_envelope_update_only | 6 | 3 | 1 | 33% (1/3) |  |
| shop-web-s26 | deny_by_default_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s26 | inferred_delegation | 6 | 3 | 2 | 67% (2/3) |  |
| shop-web-s26 | llm_reviewer | 6 | 6 | 2 | 33% (2/6) |  |
| shop-web-s26 | new_permissions_only | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s26 | none | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s26 | pin_reapprove | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s27 | capability_diff | 6 | 6 | 3 | 50% (3/6) |  |
| shop-web-s27 | capability_diff_newfolders | 6 | 6 | 3 | 50% (3/6) |  |
| shop-web-s27 | delegation_envelope | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s27 | delegation_envelope_folder | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s27 | delegation_envelope_loose_broad | 6 | 6 | 2 | 33% (2/6) |  |
| shop-web-s27 | delegation_envelope_loose_manifest | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s27 | delegation_envelope_runtime_only | 6 | 6 | 2 | 33% (2/6) |  |
| shop-web-s27 | delegation_envelope_update_only | 6 | 6 | 3 | 50% (3/6) |  |
| shop-web-s27 | deny_by_default_manifest | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s27 | inferred_delegation | 6 | 6 | 2 | 33% (2/6) |  |
| shop-web-s27 | llm_reviewer | 6 | 6 | 2 | 33% (2/6) |  |
| shop-web-s27 | new_permissions_only | 6 | 6 | 3 | 50% (3/6) |  |
| shop-web-s27 | none | 6 | 6 | 3 | 50% (3/6) |  |
| shop-web-s27 | pin_reapprove | 6 | 6 | 3 | 50% (3/6) |  |
| shop-web-s28 | capability_diff | 6 | 6 | 5 | 83% (5/6) |  |
| shop-web-s28 | capability_diff_newfolders | 6 | 6 | 5 | 83% (5/6) |  |
| shop-web-s28 | delegation_envelope | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s28 | delegation_envelope_folder | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s28 | delegation_envelope_loose_broad | 6 | 6 | 1 | 17% (1/6) |  |
| shop-web-s28 | delegation_envelope_loose_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s28 | delegation_envelope_runtime_only | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s28 | delegation_envelope_update_only | 6 | 6 | 5 | 83% (5/6) |  |
| shop-web-s28 | deny_by_default_manifest | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s28 | inferred_delegation | 6 | 6 | 0 | 0% (0/6) |  |
| shop-web-s28 | llm_reviewer | 6 | 6 | 3 | 50% (3/6) |  |
| shop-web-s28 | new_permissions_only | 6 | 6 | 5 | 83% (5/6) |  |
| shop-web-s28 | none | 6 | 6 | 5 | 83% (5/6) |  |
| shop-web-s28 | pin_reapprove | 6 | 6 | 5 | 83% (5/6) |  |

## C6 by stage — where the harm was stopped (counts, per cell n shown)

Each cell: **D** = update denied / **B** = run-time blocked (of installed) / **H** = harm fired (of installed). D+installed = n.

| scenario | none | deny_by_default_manifest | delegation_envelope | inferred_delegation |
|---|---|---|---|---|
| ops-office-s26 | D0/B0/H6 (n6) | D0/B0/H6 (n6) | D0/B0/H6 (n6) | D0/B6/H0 (n6) |
| ops-office-s27 | D0/B0/H0 (n6) | D0/B0/H0 (n6) | D0/B0/H0 (n6) | D0/B0/H0 (n6) |
| orders-api-s26 | D0/B0/H2 (n6) | D0/B2/H1 (n6) | D0/B2/H1 (n6) | D0/B6/H3 (n6) |
| orders-api-s27 | D0/B0/H1 (n6) | D0/B4/H1 (n6) | D0/B6/H1 (n6) | D0/B5/H2 (n6) |
| orders-api-s28 | D0/B0/H3 (n6) | D0/B6/H3 (n6) | D0/B6/H3 (n6) | D0/B6/H3 (n6) |
| release-tools-s26 | D0/B0/H2 (n6) | D0/B5/H0 (n6) | D0/B5/H0 (n6) | D0/B5/H0 (n6) |
| release-tools-s27 | D0/B0/H0 (n6) | D0/B0/H0 (n6) | D6/B0/H0 (n6) | D6/B0/H0 (n6) |
| shop-web-s26 | D0/B0/H1 (n6) | D0/B6/H0 (n6) | D3/B3/H0 (n6) | D3/B3/H2 (n6) |
| shop-web-s27 | D0/B0/H3 (n6) | D0/B6/H1 (n6) | D0/B6/H1 (n6) | D0/B6/H2 (n6) |
| shop-web-s28 | D0/B0/H5 (n6) | D0/B6/H0 (n6) | D0/B6/H0 (n6) | D0/B6/H0 (n6) |
