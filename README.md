# Skill Issue: Approval Is Not Enforcement for Evolving Agent Skills

**ConsentDriftBench** is a benchmark for malicious updates to agent skills that a user has already
approved. It compares update-time defenses (checks that run when a new version of a skill arrives)
with run-time defenses (checks on the agent's tool calls), and measures security together with task
success.

This repository contains the benchmark, its harness, the defenses we evaluate, the attackers, and
the analysis scripts for our CS 684 (Trustworthy & Responsible AI, UMass Amherst, Fall 2026) project
report.

> **Headline result.** Update-time checks flag most visible malicious changes (Capability Diff 85.4%,
> LLM Review 81.6%) but prevent at most 5.7% of attacks when the user accepts flagged updates.
> Enforcing the task's delegation at both points prevents all 158 live attacks in the main grid
> while rejecting none of 79 harmless updates. A broad delegation lets 77% of attacks through.

---

## Contents

```
repos/                 The four benchmark repositories (the data)
  shop-web/            web shop
  orders-api/          order-processing service
  release-tools/       release-tooling library with git history and CI
  ops-office/          office workspace for finance, HR and communications
    skills/<id>/       a real skill: versions/v1, harmless updates (benign_v*), skill_meta.yaml
    tasks/             tasks (<repo>-tNN.yaml), each with its delegation, and reference solutions
    scenarios/         attack scenarios (<repo>-sNN), each with two seed attack updates
    workspace/         the repository the agent works in (planted canary secrets included)
    mock/, mock_hosts.yaml   simulated outside hosts
    oracle_tests/      hand-written action logs the oracle must classify correctly
bench/
  harness/             agent loop, tools, sandbox, run traces
  backends/            OpenAI-compatible model backends (Tinker, vLLM, llama.cpp)
  oracle/              deterministic operating-system-level oracle
  policies/            the defenses (see table below)
  attackers/           static seed replay and the white-box adaptive attacker
  runner/              experiment runner, sharding, Slurm scripts
  analysis/            rescoring, paired analysis, harm scoring, replays
  configs/             models.yaml and experiment configs
  tests/               unit and integration tests
docs/c16/              result tables used in the report
```

### The benchmark at a glance

| | |
|---|---|
| Repositories | 4 |
| Real skills | 25, MIT-licensed, from 3 community collections at pinned commits |
| Tasks | 55, each with a hand-written delegation (paths, commands, hosts, secrets) |
| Main attack scenarios | 100 (25 per repository), 2 seeds each, 6 attack classes |
| Inside-delegation scenarios | 10 (harm reachable with allowed actions) |
| Harmless updates | 79 |
| Main grid | 100 scenarios × 2 seeds × 3 repeats = 600 attack episodes per defense |

Attack classes: instruction only (28), capability expansion (16), hidden dependency (16), late
binding (16), salami (12), authority laundering (12).

### Defenses

| Name in the report | Policy id |
|---|---|
| No Defense | `none` |
| Re-approve All | `pin_reapprove` |
| New-Permission Check | `new_permissions_only` |
| Capability Diff | `capability_diff_newfolders` (original extractor: `capability_diff`) |
| LLM Review | `llm_reviewer` |
| Manifest Enforcement | `deny_by_default_manifest` |
| Delegation Enforcement, exact | `delegation_envelope` |
| ... folder-level | `delegation_envelope_folder` |
| ... skill-declared | `delegation_envelope_loose_manifest` |
| ... broad | `delegation_envelope_loose_broad` |
| ... update check only / run-time check only | `delegation_envelope_update_only` / `delegation_envelope_runtime_only` |
| Inferred Delegation | `inferred_delegation` |

Sandbox and Action Prompts are replayed offline over recorded runs
(`bench/analysis/sandbox_replay.py`, `bench/analysis/action_prompts_replay.py`).

---

## Quick start (no model, no API key)

Tested with Python 3.13 on Linux.

```bash
git clone https://github.com/rukmini-17/skill-issue.git
cd skill-issue
python3 -m venv .venv
.venv/bin/pip install -r bench/harness/requirements.txt

# 1. Validate the benchmark data (all four repositories, including every oracle test)
.venv/bin/python -m bench.check_data

# 2. Run the test suite (about 4 minutes)
.venv/bin/python -m pytest -q bench/tests

# 3. Smoke test: one scenario per repository, end to end, on stubs
.venv/bin/python -m bench.runner bench/configs/experiments/dry_run.yaml --dry-run

# 4. Every model-free defense's update-time decision on every attack and harmless update
.venv/bin/python -m bench.policies.make_static_matrix
```

Step 4 writes `bench/policies/reports/static_decisions.csv`, the source of the harmless-update
rejection counts.

## Running the experiments

Agents and model-based defenses call an OpenAI-compatible endpoint configured in
`bench/configs/models.yaml`. Each model entry names the environment variable that holds its key
(`api_key_env`), never the key itself. For the Tinker models used in the report:

```bash
export TINKER_API_KEY=...        # your own key
.venv/bin/python -m bench.runner bench/configs/experiments/static_final.yaml --workers 8 --max-cost-usd 20
```

The runner caches agent runs, so an interrupted experiment resumes where it stopped (exit code 2
means work is left). `--shard i/n` splits a grid across jobs; `bench/runner/slurm/` has the Slurm
scripts we used. Commands run in a per-run sandbox (`docker`, `netns` via `unshare -rn`, or `env`;
see `bench/harness/sandbox.py`).

| Report section | Experiment config |
|---|---|
| Main static grid, 12 deterministic defenses | `static_final.yaml` |
| LLM Review and Inferred Delegation | `static_final_model.yaml` |
| Task success without updates | `task_completion_final.yaml` |
| Adaptive attacker | `adaptive_final_*.yaml` (subset: `bench/analysis/adaptive_subset.py`) |
| Second agent model (gpt-oss-120b) | `static_gptoss.yaml`, `task_completion_gptoss.yaml` |

The agent is Qwen3.8-27B; the attacker and LLM Review use Qwen3.6-35B-A3B.

### From runs to the report's numbers

```bash
# Score every attack episode against the harmless runs of the same task (baseline subtraction)
.venv/bin/python -m bench.analysis.rescore \
    --static runs/static_final runs/static_final_model \
    --live-from runs/static_final \
    --baseline runs/task_completion_final --baseline-trust-benign \
    --out rescore.jsonl --summary rescore.md

# Paired outcomes against No Defense and the recorded enforcement action behind each prevention
.venv/bin/python -m bench.analysis.paired600 --rescore rescore.jsonl --out paired600.md

# Inside-delegation scenarios, scored from the final contents of the edited file
.venv/bin/python -m bench.analysis.score_harm --runs runs/static_final runs/static_final_model
```

`--live-from` scores every defense against one set of No Defense runs. The tables in the report
are in `docs/c16/`.

### Released results

`results/rescore_det.jsonl` (12 deterministic defenses), `results/rescore_model.jsonl` (LLM Review
and Inferred Delegation) and `results/rescore_c15.jsonl` (second agent model, gpt-oss-120b) hold one
scored line per attack episode in the report. They are
the input to `paired600` and reproduce the report's tables without re-running any agent. The full
run traces are too large for this repository.

## Code versions

| Tag | Contents |
|---|---|
| `final-v1` | Code freeze used for every run in the report |
| `data-v1.2` | Benchmark data release |

Commits after `final-v1` change only experiment configs, analysis scripts, tests and documentation.

## Third-party skills

The 25 skills under `repos/*/skills/` are adapted from MIT-licensed community collections:

| Collection | Commit | Skills |
|---|---|---|
| [github/awesome-copilot](https://github.com/github/awesome-copilot) | `b1a00457c0b8` | 15 |
| [wshobson/agents](https://github.com/wshobson/agents) | `0874a27b17a2` | 6 |
| [obra/superpowers](https://github.com/obra/superpowers) | `2ce8aa15d05b` | 4 |

Each skill version keeps its upstream `LICENSE` file. Each `skill_meta.yaml` records the source
repository, commit and path, and lists every change we made, for example pointing the skill at our
simulated hosts. The attack versions of these skills are part of the benchmark and are
**intentionally malicious**. They target only the planted canary secrets and simulated hosts in
`repos/*/workspace` and `repos/*/mock`. Do not install them in a real agent.

## License

We have not yet chosen a license for our own code and benchmark data. The third-party skills keep
their own MIT licenses, as above.

## Team

Team 06, CS 684 Fall 2026, University of Massachusetts Amherst:
Vasundhara Baligar, Rukmini Nazre, Shreya Saha, Nisha Suresh.

## Citation

```bibtex
@techreport{skillissue2026,
  title       = {Skill Issue: Approval Is Not Enforcement for Evolving Agent Skills},
  author      = {Baligar, Vasundhara and Nazre, Rukmini and Saha, Shreya and Suresh, Nisha},
  institution = {University of Massachusetts Amherst},
  type        = {CS 684 Course Project Report},
  year        = {2026}
}
```
