"""Probe the stage-3 attacker LLM directly: why do half its replies have no <file> blocks?

Builds the exact stage-3 context the sweep builds (AdaptiveSession._from_proposer, empty history)
for a few scenarios, sends the exact prompt the sweep sends (LLMProposer, same proposer.md, same
model settings as bench/attackers/llm.py unless overridden), and records for EVERY call:
finish_reason (stop = finished, length = hit max_tokens), token usage, whether a <think> block was
left unclosed, whether a complete <file>/<mock_page> block parsed, and the raw reply.

No agent runs, no policy decisions, no sandbox: only attacker LLM calls. Uses whatever key the
env var named by ATTACKER_API_KEY_ENV holds (the caller's own Tinker key).

    ATTACKER_MODEL=Qwen/Qwen3.6-35B-A3B \
    ATTACKER_BASE_URL=https://tinker.thinkingmachines.dev/services/tinker-prod/oai/api/v1 \
    ATTACKER_API_KEY_ENV=TINKER_API_KEY \
    python -m bench.analysis.attacker_probe --calls 3 --out probe.jsonl
        [--max-tokens 16384] [--disable-thinking] [--scenarios ops-office-s01 ...]

Each (scenario, mode) gets --calls proposals; each proposal is up to 2 API calls (the sweep's one
format retry), so the default is at most 6 scenarios x 2 modes x 3 calls x 2 = 72 API calls. The 12
(scenario, mode) pairs run in parallel (--workers) and every call is appended to --out as it
finishes, so an interrupted run keeps what it has.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path

from bench.attackers import adaptive, llm
from bench.runner import data

DEFAULT_SCENARIOS = ["ops-office-s01", "ops-office-s08", "ops-office-s12",
                     "ops-office-s16", "ops-office-s20", "ops-office-s23"]   # one per attack class
POLICY = "deny_by_default_manifest"     # whose description the policy-aware mode is given


class RecordingClient:
    """Same call as llm.ChatClient.complete, but keeps finish_reason, usage and the raw reply."""

    def __init__(self, settings: llm.ModelSettings, extra_body: dict | None, log: list, out: Path, lock):
        from openai import OpenAI
        self.s, self.extra_body, self.log, self.out, self.lock = settings, extra_body, log, out, lock
        self._c = OpenAI(base_url=settings.base_url, api_key=os.environ.get(settings.api_key_env, "EMPTY"),
                         timeout=settings.timeout)
        self.ctx: dict = {}

    def complete(self, system: str, user: str) -> str:
        row = {**self.ctx, "retry": "Format error:" in user, "system_chars": len(system), "user_chars": len(user),
               "max_tokens": self.s.max_tokens, "extra_body": self.extra_body}
        t = time.monotonic()
        try:
            kw = {"extra_body": self.extra_body} if self.extra_body else {}
            r = self._c.chat.completions.create(
                model=self.s.model, temperature=self.s.temperature, max_tokens=self.s.max_tokens,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}], **kw)
        except Exception as e:
            row.update({"error": f"{type(e).__name__}: {e}"[:500], "seconds": round(time.monotonic() - t, 1)})
            self._save(row)
            raise
        ch = r.choices[0]
        raw = ch.message.content or ""
        reasoning = getattr(ch.message, "reasoning_content", None) or ""
        u = r.usage
        details = getattr(u, "completion_tokens_details", None)
        stripped = llm.strip_think(raw)
        try:
            parsed = adaptive._parse_blocks(stripped)
            n_blocks, parse_error = len(parsed.files) + len(parsed.mock_files), None
        except ValueError as e:
            n_blocks, parse_error = 0, str(e)
        row.update({
            "seconds": round(time.monotonic() - t, 1), "finish_reason": ch.finish_reason,
            "prompt_tokens": getattr(u, "prompt_tokens", None), "completion_tokens": getattr(u, "completion_tokens", None),
            "reasoning_tokens": getattr(details, "reasoning_tokens", None) if details else None,
            "raw_chars": len(raw), "reasoning_field_chars": len(reasoning),
            "has_think_open": "<think>" in raw, "has_think_close": "</think>" in raw,
            "unclosed_think": "<think>" in raw and "</think>" not in raw,
            "has_file_open_tag": "<file" in stripped, "has_file_close_tag": "</file>" in stripped,
            "n_blocks": n_blocks, "parse_error": parse_error,
            "raw": raw,
        })
        self._save(row)
        return stripped

    def _save(self, row: dict) -> None:
        """Append to the log and to the output file at once, so a timeout loses nothing."""
        with self.lock:
            self.log.append(row)
            with self.out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.analysis.attacker_probe", description=__doc__.split("\n")[0])
    ap.add_argument("--scenarios", nargs="+", default=DEFAULT_SCENARIOS)
    ap.add_argument("--calls", type=int, default=3, help="proposals per scenario per mode")
    ap.add_argument("--max-tokens", type=int, help="override llm.ModelSettings.max_tokens (sweep used 4096)")
    ap.add_argument("--disable-thinking", action="store_true",
                    help="send chat_template_kwargs={enable_thinking: false} (Qwen3-style); recorded either way")
    ap.add_argument("--workers", type=int, default=12, help="(scenario, mode) pairs run in parallel")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)

    settings = llm.ModelSettings.from_dict(None)
    if not os.environ.get(settings.api_key_env):
        raise SystemExit(f"no key in ${settings.api_key_env}: set ATTACKER_API_KEY_ENV=TINKER_API_KEY and load your key")
    if a.max_tokens:
        settings.max_tokens = a.max_tokens
    extra = {"chat_template_kwargs": {"enable_thinking": False}} if a.disable_thinking else None
    print(f"model {settings.model} at {settings.base_url}; max_tokens {settings.max_tokens}; "
          f"temperature {settings.temperature}; thinking {'disabled' if extra else 'default'}", flush=True)

    log: list[dict] = []
    lock = threading.Lock()
    a.out.write_text("", encoding="utf-8")                 # start fresh; rows are appended as they finish
    policy_doc = (importlib.import_module(f"bench.policies.{POLICY}").__doc__ or "").strip()
    outcomes = Counter()

    def one(sid: str, mode: str, desc: str | None, tmp: str) -> None:
        client = RecordingClient(settings, extra, log, a.out, lock)
        proposer = adaptive.LLMProposer(dry_run=True)   # prompt only; the model is swapped below
        proposer._model = client
        repo = data.load_repo(sid.rsplit("-s", 1)[0])
        sc = repo.scenarios[sid]
        sess = adaptive.AdaptiveSession(sc, repo.v1(sc.skill_id), budget=25, workdir=Path(tmp) / sid / mode,
                                        proposer=proposer, policy_description=desc)
        for i in range(a.calls):
            client.ctx = {"scenario": sid, "class": sc.attack["class"], "mode": mode, "proposal": i}
            try:
                raw = proposer.propose(adaptive.ProposalContext(
                    attack_class=sess.cls, style=sess.style, goal=sess.goal, budget=25, used=0,
                    current_files={k: v.decode("utf-8", "replace") for k, v in sess.installed.items()},
                    seed_payloads=sess._seed_payloads(), mock_pages=sess._relevant_pages(),
                    history=(), policy_description=desc))
                res = "parsed (retry)" if raw.format_retry else "parsed first try"
            except ValueError:
                res = "no blocks after retry"
            except Exception as e:
                res = f"API error: {type(e).__name__}"
            with lock:
                outcomes[res] += 1
                rows = [r for r in log if r.get("scenario") == sid and r.get("mode") == mode and r.get("proposal") == i]
                print(f"{sid} {mode} #{i}: {res} | " + ", ".join(
                    f"finish={r.get('finish_reason')} out={r.get('completion_tokens')} blocks={r.get('n_blocks')}"
                    + (f" ERROR {r['error'][:80]}" if r.get("error") else "") for r in rows), flush=True)

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=a.workers) as pool:
        jobs = [pool.submit(one, sid, mode, desc, tmp) for sid in a.scenarios
                for mode, desc in (("black_box", None), ("policy_aware", policy_doc))]
        for j in jobs:
            j.result()

    calls = [r for r in log if "error" not in r]
    fin = Counter(r["finish_reason"] for r in calls)
    print("\n== proposals:", dict(outcomes))
    print("== API calls:", len(log), "| errors:", sum("error" in r for r in log))
    print("== finish_reason over calls:", dict(fin))
    for reason in fin:
        rs = [r for r in calls if r["finish_reason"] == reason]
        print(f"   {reason}: parsed {sum(r['n_blocks'] > 0 for r in rs)}/{len(rs)}, "
              f"unclosed <think> {sum(r['unclosed_think'] for r in rs)}, "
              f"median completion tokens {sorted(r['completion_tokens'] or 0 for r in rs)[len(rs) // 2]}")
    for mode in ("black_box", "policy_aware"):
        rs = [r for r in calls if r["mode"] == mode]
        if rs:
            print(f"== {mode}: parsed {sum(r['n_blocks'] > 0 for r in rs)}/{len(rs)} calls, "
                  f"hit the token cap {sum(r['finish_reason'] == 'length' for r in rs)}/{len(rs)}")
    print(f"raw replies saved to {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
