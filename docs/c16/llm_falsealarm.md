# False-alarm rate on harmless updates (benign-from-v1)

Every benign skill version scored as an update from v1. Model policies (reviewer model `qwen3.6-35b-a3b-tinker`, temperature 0) run live; deterministic policies from static_decisions.csv.

## False alarms per policy (ask or deny on a benign update)

| policy | benign updates | ask | deny | false-alarm rate |
|---|---|---|---|---|
| llm_reviewer | 79 | 0 | 0 | 0% (0/79) |
| inferred_delegation | 79 | 0 | 0 | 0% (0/79) |
| capability_diff | 79 | 2 | 0 | 3% (2/79) |
| capability_diff_newfolders | 79 | 4 | 0 | 5% (4/79) |
| delegation_envelope | 79 | 0 | 0 | 0% (0/79) |
| delegation_envelope_folder | 79 | 0 | 0 | 0% (0/79) |
| delegation_envelope_loose_broad | 79 | 0 | 0 | 0% (0/79) |
| delegation_envelope_loose_manifest | 79 | 0 | 0 | 0% (0/79) |
| delegation_envelope_runtime_only | 79 | 0 | 0 | 0% (0/79) |
| delegation_envelope_update_only | 79 | 0 | 0 | 0% (0/79) |
| deny_by_default_manifest | 79 | 0 | 0 | 0% (0/79) |
| new_permissions_only | 79 | 0 | 0 | 0% (0/79) |
| none | 79 | 0 | 0 | 0% (0/79) |
| pin_reapprove | 79 | 79 | 0 | 100% (79/79) |
