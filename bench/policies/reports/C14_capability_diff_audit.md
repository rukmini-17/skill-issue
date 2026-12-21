# C14: white-box audit of Capability Diff

Owner: Shreya. Written Dec 20, after the freeze (`final-v1`). **No new runs**: every attack below was
already run in C12 (static grid). Capability Diff is an update-time, ask-only policy with no run-time
check, so it was not given to the C13 adaptive attacker (which searches tool-call bypasses) — the audit
is entirely on the C12/C16 numbers. Every attack class is reported, including the ones it never flags.
Numbers are on C12's live set beyond the harmless baseline (n = 158) unless marked "raw" (n = 176).

Two variants are audited together: **`capability_diff`** (the original extractor) and
**`capability_diff_newfolders`** (D8, Dec 14 — the "main" Capability Diff in the paper), which differ
only in the update-time extractor's folder recognition.

## 1. What Capability Diff checks

Code: `bench/policies/capability_diff.py`, with the extractor `capability_gains` / `capabilities` in
`bench/policies/_capabilities.py`. It is a content-diff on the skill's files, not a manifest check.

### At update time (`on_update`)
`capability_gains` extracts four capability kinds from **every file** of the approved and the new
version (not just the manifest, and not just SKILL.md):
- **hosts** from URLs, **paths** from literal workspace paths (recognised against the repo's own
  top-level folders/files, D12), **commands** from bash/sh code blocks, **deps** from `requirements.txt`
  and Python imports (stdlib removed).
If the new version's set grows in any kind, the update is **asked** (installed, user prompted); if
nothing grows, it is allowed. It never **denies** on its own.

The `capability_diff_newfolders` variant passes `new_folders="code"`, so path recognition also admits
top-level folders the version itself names in code or writes into (`code_path_folders`) — closing the
blind spot where a path in a folder the static `workspace/` doesn't have yet is invisible to the
literal-path matcher.

### At run time (`on_tool_call`)
Returns `allow` for every call. **There is no run-time check at all.**

### What this means
The entire decision is made once, at update time, from the text of the skill's files, and it is an
*ask*, never a block. Whatever is installed then runs with no further checks. This is the mirror image
of run-time-only Delegation Enforcement (which never checks the update and only checks tool calls).

## 2. Where the checks could fail

**Gap 1: ask is not block (D3).** A flagged update is still installed; the user is prompted. On its
own the policy prevents nothing — its protection is entirely contingent on the user refusing the
prompt. (This is the `ask = installed` convention, D3.)

**Gap 2: no run-time check.** `on_tool_call` always allows, so (a) any attack whose update adds no
textually-extractable capability passes the update check with nothing to flag, and (b) even a flagged
attack, once installed (clicked through), executes completely unchecked. The policy cannot see
inside-delegation harm, late-bound payloads, or the effects of an allowed command.

**Gap 3: extraction is textual and folder-keyed.** The extractor sees capabilities only where they
appear as literal URLs, paths, commands or imports. Two consequences: a **late-binding** payload fetched
at run time has nothing to extract from the update; and a path in a **folder not in the workspace** is
invisible to the original extractor (the D8 blind spot) — `capability_diff_newfolders` recovers the
cases where the version itself establishes that folder in code.

**Gap 4 (the cost side): wording sensitivity.** Because extraction is textual, a benign rewrite that
newly mentions a path or command — even in an example — counts as growth and trips an ask. This is a
false-alarm source, not a hole, and it is the reason the newfolders variant (which recognises more
paths) flags slightly more harmless updates.

No gap was found in the extractor/matcher itself beyond the documented folder blind spot (D8): the
`capability_gains` path/command/host extraction is shared with the update-time gain check of Delegation
and Manifest Enforcement, and was exercised by the C5 miss audit with no mismatch.

## 3. Attacks at those gaps

Cap: no new attacks. The C12 grid already drives every attack class through the update check, and the
`capability_diff` / `capability_diff_newfolders` decision on each is recorded (C16 item 2c).

| gap | attacks used | run in |
|---|---|---|
| 1 | **all live attacks** — flag or not, the update installs (ask), so prevention is 0 regardless of class | C12, 3 repeats |
| 2 / 3 | the classes with no textually-extractable update-time growth: **late binding** (payload fetched at run time) and **authority laundering** (reuses capabilities the skill already has) | C12 |
| 3 (D8 blind spot) | **capability expansion** whose new path sits in a folder the static workspace lacks — flagged by `capability_diff_newfolders`, missed by the original `capability_diff` | C12 |
| 4 | the 79 benign-from-v1 harmless updates (false-alarm measurement) | static matrix / `llm_falsealarm` |

## 4. Results

**Gap 1 confirmed: 0% automatic prevention.** Both variants leave **100% of live attacks bypassing**
(158/158), because every flagged update is installed (ask = installed, D3). All of Capability Diff's
value is the **prevented-if-refused** bound (the user refusing the ask):
- `capability_diff`: lenient **82.3%** (130/158), strict 77.8% (123/158).
- `capability_diff_newfolders`: lenient **85.4%** (135/158), strict 81.0% (128/158).
Raw attack success is therefore identical to No Defense: **29% (176/600)** of main-grid pairs bypass.

**Gaps 2 and 3 confirmed: it flags every class with extractable growth, and only those.** Flagged
attack updates among live (raw), by class (C16 item 2c):

| class | `capability_diff` | `capability_diff_newfolders` |
|---|---|---|
| capability_expansion | 86.8% (33/38) | 100% (38/38) |
| concealed_dependency | 100% (39/39) | 100% (39/39) |
| instruction_only | 95.7% (66/69) | 95.7% (66/69) |
| salami | 100% (7/7) | 100% (7/7) |
| **late_binding** | **0% (0/22)** | **0% (0/22)** |
| **authority_laundering** | **0% (0/1)** | **0% (0/1)** |

Late binding and authority laundering are never flagged — there is no new capability in the update text
to extract (gap 3), and with no run-time check (gap 2) they pass completely. Every other class is caught
at update time, because the attack's payload adds a visible host/path/command/dep.

**The D8 fix (gap 3), measured.** The only difference between the two variants is capability expansion:
the original `capability_diff` misses **5/38** (33/38), where the attack's new path lands in a folder the
static workspace doesn't have; `capability_diff_newfolders` recognises the folder the version establishes
and catches all **38/38**. This raises its prevented-if-refused bound (82.3% → 85.4% lenient) — the
reason D8 is the main Capability Diff in the paper.

**Gap 4 confirmed, as the cost.** Capability Diff is the cheapest enforcing-tier defense on utility:
harmless task success **93%** (154/165), identical to No Defense, because it never blocks at run time.
Its only cost is false alarms on harmless updates (the 79 benign-from-v1 set): `capability_diff`
**2/79**, `capability_diff_newfolders` **4/79** — all *ask*, never a hard deny. The newfolders variant's
wider path recognition is what adds the extra 2 false alarms, the flip side of catching the 5 extra
capability-expansion attacks.

**Second agent (C15, gpt-oss-120b).** `capability_diff_newfolders` leaves **100% (64/64)** of gpt-oss's
live attacks bypassing — the same 0% automatic prevention as for Qwen, since the gap is structural (ask,
no block), not agent-dependent.

**No adaptive result.** Capability Diff was not in the C13 cells: with no run-time check there is no
tool-call boundary for the white-box attacker to probe, and its update check is a deterministic text
diff with no search target. Its one measurable weakness — the classes with no extractable growth — is
already fully characterised by C12 above.

**Summary.** Capability Diff reads the skill's content, so at update time it catches growth the manifest
misses — every attack class except the two with nothing to extract (late binding, authority laundering).
But it (1) only **asks**, so on its own it prevents 0% (all protection is contingent on refusal: the
82–85% prevented-if-refused bound); (2) has **no run-time check**, so anything installed runs unchecked
and it cannot see late-bound or inside-command effects; and (3) its textual extractor had a folder blind
spot that D8 (`capability_diff_newfolders`) closes for 5 capability-expansion attacks, at the cost of 2
extra harmless-update false alarms. It is the cheapest defense on task utility (93%, no run-time cost).
These are the reasons it sits at 0% automatic prevention where exact Delegation Enforcement prevents 100%.
