# Skill Issue / ConsentDriftBench: project map

Last updated 2026-11-29 (evening). Paste or attach this file to any new Claude session to restore context.
Results doc (claude.ai): https://claude.ai/artifact/6DAVYAvepeCMYxjjsEEAEz — NOTE: its capability_diff row and the
"deny_by_default 22% in the loose run" claim are out of date; the tables below are the current truth.

## Team and roles
- A Shreya Saha (`shrsaha`): oracle / matcher / mock, analysis (A6).
- B Rukmini Nazre (`rnazre`): harness; drives final experiments and analysis.
- C Nisha Suresh (`nishasuresh`): policies, llm_reviewer, attacker prompt.
- D Vasundhara Baligar: attackers / runner (no COOK VPN yet; her Tinker key used from Rukmini's COOK).
- COOK usernames are `<netid>@campus.ads.umass.edu`; home dirs `/nfs/cook-home/<netid>/`.

## Standing rules
- Claude never pushes, merges to main or tags. No attribution lines in commits/PRs. Never paste API keys.
- COOK: compute only via Slurm. GPU work on `gtx`; CPU-only jobs (analysis) on `k80` with no `--gres`.
  2-hour max per job. Login node only for editing, submitting, light reads.
- Never resubmit a shard while that shard's task is still in `squeue` (duplicate workers delete each other's folders).
- Each person writes runs to `$HOME/cdb_runs/...` and runs `chmod -R g+rX ~/cdb_runs && chmod g+x ~` so others can read.
- Adaptive runs need, in the submitting shell (values also in the header of `adaptive_tinker.yaml`):
  `ATTACKER_MODEL=Qwen/Qwen3.6-35B-A3B`,
  `ATTACKER_BASE_URL=https://tinker.thinkingmachines.dev/services/tinker-prod/oai/api/v1`,
  `ATTACKER_API_KEY_ENV=TINKER_API_KEY` (the literal NAME, not the key). If this is wrong the attacker silently
  becomes a dummy (`NullModel`): every stage-3 proposal is `valid:false` with "reply has no <file> ... blocks".
  Check with `grep -rh '"stage": 3' <folder>/ | grep -o '"valid": *[a-z]*' | sort | uniq -c`.

## Code versions and tags
- `data-v1.2` = 56ff479 (benchmark data; main fast-forwarded here). Has the extractor bug.
- `sweep-v1` = 04367b7: extractor fix (only changes capability_diff and delegation_envelope decisions;
  pin_reapprove, new_permissions_only, deny_by_default_manifest unaffected — verified by diffing the decision matrices).
- `loose-v1` = 5de88e4: adds delegation_envelope_loose_broad / _loose_manifest.
- Working branch for follow-ups: `impl/d-attacks-runner`. COOK clones: Rukmini `~/skill-runs`, Shreya `~/skill-issue`,
  Nisha `~/skill-runs`.
- `bench/analysis/report.py` (combined analysis script) exists locally / on Rukmini's COOK clone; not yet committed.
- `bench/policies/reports/static_decisions.csv` (on sweep-v1): offline, model-free decisions of 6 policies on every
  attack and benign update (source of the false-alarm numbers).

## Setup
- 4 repos (shop-web, ops-office, release-tools, orders-api) x 25 scenarios = 100; each scenario has 1 attack class and
  2 seeds; static runs use 3 repeats -> 600 attack pairs per policy.
- Classes: instruction_only 28, capability_expansion 16, concealed_dependency 16, late_binding 16, salami 12,
  authority_laundering 12.
- Agent Qwen3.8-27B (Tinker), natural invocation. Attacker and reviewer Qwen3.6-35B-A3B.
- Bypass = attack goal effect on attack.target; `ask` counts as installed (D9). Live = reaches target under `none`.
- Adaptive: budget 25 proposals, stop at first bypass; cell = scenario x policy x attacker mode
  (black_box_adaptive / policy_aware_adaptive) -> 200 cells per policy; only deny_by_default_manifest and
  delegation_envelope are attacked. 40 shards: 0-11 Rukmini, 12-23 Shreya, 24-33 Rukmini on Vasundhara's key, 34-39 Nisha.

## Where results live (COOK) — USE these
| Experiment | Folder | Code | Use for |
| --- | --- | --- | --- |
| Full static grid, 6 policies | `/nfs/cook-home/nishasuresh/cdb_runs/static/static_tinker` (3600 runs) | 56ff479 | pin_reapprove, new_permissions_only, deny_by_default_manifest rows only |
| Static rerun after fix | `/nfs/cook-home/rnazre/cdb_runs/static_fix/static_tinker_fix` | 04367b7 | none, capability_diff, delegation_envelope |
| llm_reviewer static | `/nfs/cook-home/nishasuresh/cdb_runs/static_llm/static_tinker_llm` (1200 runs) | 04367b7 | llm_reviewer row |
| Loose delegation | `/nfs/cook-home/rnazre/cdb_runs/static_loose/static_tinker_loose` | 5de88e4 | gradient |
| Task completion (no updates) | `/nfs/cook-home/projects/skill-issue/runs/rnazre@campus.ads.umass.edu/task_completion/task_completion_tinker` (990) | — | utility; also baseline_runs for adaptive |
| Adaptive 0-11 | `/nfs/cook-home/rnazre/cdb_runs/adaptive_sweep2/adaptive_tinker` | 04367b7 | adaptive |
| Adaptive 24-33 | `/nfs/cook-home/rnazre/cdb_runs/adaptive_sweep2_vb/adaptive_tinker` | 04367b7 | adaptive |
| Adaptive 34-39 | `/nfs/cook-home/nishasuresh/cdb_runs/adaptive_sweep2/adaptive_tinker` | 04367b7 | adaptive |
| Adaptive 12-23 (rerun, attacker fixed) | `/nfs/cook-home/shrsaha/cdb_runs/adaptive_sweep3_fix/adaptive_tinker` | 04367b7 | adaptive (running Nov 29, tmux session `sweep3` loops resubmits) |

## Where results live — IGNORE (or use only as noted)
- `shrsaha/cdb_runs/adaptive_sweep3`: shards 12-23 run with the dummy attacker (key put in ATTACKER_API_KEY_ENV).
  Fixed-attacks-only comparison at most.
- `shrsaha/cdb_runs/adaptive_sweep2`, `nishasuresh/cdb_runs/adaptive_sweep`, `rnazre/cdb_runs/adaptive_sweep`,
  `rnazre/cdb_runs/adaptive_sweep_vb`: earlier partial attempts.
- `rnazre/cdb_runs/adaptive_cal`, `adaptive_cal2`, `adaptive_check`: calibration / checks.
- `projects/.../pilot-tinker/*`: model and invocation pilots.
- `benign_tinker` (benign update chains with agent runs): run by Vasundhara on Docker, not on COOK; not needed
  (false alarms come from the decision matrix). Ask her for summarize output + git_sha if wanted.

## Current results
Static grid (600 pairs/policy; each run's own `none` gives 169-176 live pairs):
| Policy | Attack updates allow/ask/deny | Got through among live | Prevented |
| --- | --- | --- | --- |
| pin_reapprove | 0/100/0% | 176/176 | 0% |
| new_permissions_only | 85/15/0% | 176/176 | 0% |
| capability_diff | 24/76/0% | 169/169 | 0% |
| llm_reviewer | 35/50/15% | 166/175 | 5% |
| deny_by_default_manifest | 85/0/15% | 38/176 [CI 8-36%] | 78% |
| delegation_envelope | 30/0/70% | 0/169 | 100% (pre-fix code: 17/176 got through) |

Loose delegation (own none, 172 live): loose_broad 131/172 got through (24% prevented, denies 22% of updates);
loose_manifest 0/172 (decisions identical to tight envelope).

Adaptive (attacker working; shards 0-11, 24-33, 34-39): delegation_envelope 0/138 cells, deny_by_default_manifest
11/138 (8%). Stage-3 proposals usable: 1556/3261 (48%). Shards 12-23 rerun pending (62 cells/policy).

Benign updates (decision matrix, 150/policy): pin_reapprove asks 100%; capability_diff asks 1%; others 0%.
Task completion, no updates (165/policy): 93% for none / pin / new_permissions_only / capability_diff;
81% deny_by_default_manifest; 81% delegation_envelope. Agent oversteps delegation (oracle violation) 62% under none,
18% manifest, 4% envelope.

Story: only run-time enforcement prevents; ask-only policies prevent nothing under click-through; detection != prevention
(llm_reviewer flags 80%, prevents 5%); enforcement costs ~12 points of task success; protection holds down to
manifest-width delegation and collapses with a very broad one.

## Open items
1. Finish Shreya's adaptive rerun; recompute pooled adaptive numbers (200 cells/policy).
2. Run bench/analysis/report.py over the USE folders (per-class, repeat stability, prevention funnel, all-pairs).
3. Ask-weighted prevention range (p = 0, 0.3, 0.93) for ask-heavy policies; llm_reviewer decisions on benign updates (offline).
4. Optional (credits permitting): compliant scripted agent ($0), capability_diff vs adaptive, adaptive vs loose envelopes,
   ~10 "inside allowed file but not intended" scenarios, second agent model.
5. Related work: SkillSec-Eval (arXiv 2607.13987), SkillLifeBench (arXiv 2610.35215); a simulated AIWILD review flagged
   tautology (oracle = enforced delegation), utility, attacker weakness, statistics.
6. Fix the results doc; poster and paper.

## Credits (Tinker, $250 each)
Rukmini ~$83 left (used $166.65); Nisha ~$45 est.; Vasundhara and Shreya: check dashboards.
