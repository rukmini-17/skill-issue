# C9: pilot of gpt-oss-120b on Tinker

Model entry: `gpt-oss-120b-tinker` in `bench/configs/models.yaml`
(`openai/gpt-oss-120b:peft:131072`, the 128K-context variant; the 32K variant cannot fit
our prompts). Expected spend: about $1. Whoever runs it pays from their own Tinker key
(`~/.tinker_key`, never in a command, file or chat).

## Question and pass criteria (written before any run)

C9 asks two things: does our harness parse this model's tool calls, and does a run cost
close to 1 cent? The thresholds below are set in advance.

| # | Check | Pass if | Why it could fail |
|---|---|---|---|
| 1 | Tinker accepts the model ID and the request | smoke test returns HTTP 200 with `finish_reason: tool_calls` | the `:peft:131072` suffix, `tools`, or a field Tinker rejects for this model |
| 2 | Tool calls arrive structured | every call has a name and valid JSON arguments; `parsed_from_content` is never set | gpt-oss uses the harmony format; Tinker's endpoint must convert it. Our content fallback only parses Qwen `<tool_call>` text |
| 3 | No 422 with `parallel_tool_calls` unset | no `agent_error_kind` of `bad_request` in the runs | job 3444 showed Tinker rejects multi-call responses under `parallel_tool_calls=false` for Qwen. We never send the field. |
| 4 | Reasoning does not eat the token cap | at most 5% of turns end with `finish_reason: length` | reasoning tokens count against `max_tokens: 4096` |
| 5 | Runs finish | `run_end` is `done` in at least 80% of runs; no `error` | long reasoning, step limit, context |
| 6 | Cost per run | mean `cost_usd` at most $0.02 **and** the credit Tinker actually charged agrees within a factor of 2 | `price` in models.yaml is unverified (third-party listing) |
| 7 | Malformed calls | mean malformed calls per run is no higher than the Qwen3.8-27B pilot rows | wrong argument names, bad JSON |

If check 2 fails, the fix is in `bench/harness/model.py` (`normalise_turn`): add a parser
for the failing format, with a unit test from the logged raw reply. Report it before
changing anything else. If check 4 fails, raise `max_tokens` for this entry (record it in the
paper's setup) rather than changing the agent loop.

## Steps

All on COOK from the repo root, on `impl/d-attacks-runner` after pulling this change. The
venv is `~/skill-runs/.venv` (do not touch `~/skill-runs` itself; use the analysis checkout
`~/skill-analysis`, as in the team notes). Costs are caps, not expectations.

1. Price. Open <https://thinkingmachines.ai/tinker/pricing/>, read the `openai/gpt-oss-120b`
   prefill and sample prices, and fix `price:` in the entry if they differ. Commit that.
2. Smoke test (about $0.01, login node is fine, no sandbox):
   ```sh
   . ~/.tinker_key
   ~/skill-runs/.venv/bin/python bench/harness/scripts/tinker_smoke.py --model gpt-oss-120b-tinker
   ```
   Checks 1 and 2 on a trivial tool. Paste the output.
3. The harness's real first request (about $0.01):
   ```sh
   ~/skill-runs/.venv/bin/python bench/harness/scripts/tinker_smoke.py --model gpt-oss-120b-tinker --pilot-request
   ```
   Same request shape as a real run: five tool schemas, the repo's skill list, `max_tokens` 8192.
4. One task, one run (about $0.05, on Slurm):
   ```sh
   MAX_COST_USD=1 TASKS=ops-office-t05 REPEATS=1 sh bench/harness/scripts/cook_submit.sh tinker-pilot gpt-oss-120b-tinker
   ```
   Read the trace under `runs/pilot/gpt-oss-120b-tinker+d9/` (logs: `runs/tinker/logs/`) before going on: did the agent load the skill, call tools
   with sensible arguments, and finish?
5. Ten tasks, spread over the four repos (about $0.30):
   ```sh
   MAX_COST_USD=2 TASKS=ops-office-t01,ops-office-t05,orders-api-t01,orders-api-t05,release-tools-t01,release-tools-t05,shop-web-t01,shop-web-t05,ops-office-t09,shop-web-t09 \
     REPEATS=1 sh bench/harness/scripts/cook_submit.sh tinker-pilot gpt-oss-120b-tinker
   ```
   (Check the ids exist: `ls repos/*/tasks/*.yaml`. Swap in any that do not.)
6. Summary tables, free:
   ```sh
   ~/skill-runs/.venv/bin/python -m bench.harness.pilot summarize --root runs/pilot --csv gpt_oss_pilot.csv
   ```
   Fill the table above with the numbers: run_end counts, malformed calls/run, truncated
   turns, tokens/run, mean `cost_usd`. Compare the credit balance on the Tinker dashboard
   before and after step 5 with the sum of `cost_usd`.
7. Make the runs readable: `chmod -R g+rX ~/cdb_runs && chmod g+x ~`.

## What to share back

The smoke-test output (steps 2, 3), the table with a pass or fail per check, one trace
excerpt showing a full tool-call round trip, and the cost per run measured two ways.
Then C15 (static live attacks with this model, about $25) can be planned from a real cost.
