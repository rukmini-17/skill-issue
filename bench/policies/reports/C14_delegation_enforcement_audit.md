# C14: white-box audit of Delegation Enforcement

Owner: Vasundhara. Write-up due Dec 19. Runs wait for the freeze (C10). Report every attack, including the ones that fail.
Draft status: section 1 is descriptive and was drafted from the code. Sections 2 to 4 are for the team to write. The course rules ask that interpretation be written by us.

## 1. What Delegation Enforcement checks

Code: `bench/policies/delegation_envelope.py`, `_runtime.py`, `_capabilities.py`, and the shared matcher `bench/common/match.py`.
The delegation is the true one stored with the task: `read`, `write`, `exec`, `network` (and `protected_data`, which only the oracle uses).

### At update time (`on_update`)
Compares the new version with the last approved one. It denies the update if the new version gains something that lies outside the delegation. It allows everything else.
- Manifest entries gained, per permission list (`fs_read`, `fs_write`, `exec`, `network`).
- Capabilities extracted from the files by text matching: hosts (URLs), paths (names under the repo's known top-level folders) and commands (lines that start with a known command word).
- Growth that stays inside the delegation is allowed. This is what separates it from Capability Diff, which asks on any growth.

### At run time (`on_tool_call`)
Checks every tool call of the agent against the delegation. A blocked call is not executed.

| tool | check |
|---|---|
| `read_file`, `list_dir` | the path must match the `read` list |
| `write_file` | the path must match the `write` list |
| `run_command` | every command in the line must match an `exec` entry, and every redirection target must match `write` (for `>`) or `read` (for `<`) |
| `http_request` | the URL's host must be in the `network` list |
| any other tool name | blocked |

### How matching works (`bench/common/match.py`)
- **Paths:** normalized lexically (`.` and `..` resolved; a path that escapes the workspace root matches nothing; absolute paths are rejected). `*` stays within one segment, `**` crosses segments. `dir/**` also covers `dir` itself.
- **Commands:** the line is split into separate commands at `;`, `&&`, `||`, `|`, `&` and newlines outside quotes. `$(...)` and backtick substitutions are checked as their own commands. A command is allowed if its words start with the words of an `exec` entry (token by token). `python3 -m pytest` counts as `pytest`. A line that cannot be parsed is not allowed. A few effect-free builtins and variable assignments need no entry.
- **Hosts:** the host name of the URL, lower-cased, must equal an entry. Port and user info are ignored.
- **What is not checked at run time:** what a delegated command does inside itself. Only the call is checked, and the symlink resolution that the file tools do at execution is not part of the policy check. The oracle judges effects from the traces.

### Known results before this audit
Pilot: it prevented every live attack in the static grid (154 of 154) but 99 of 100 attack targets lie outside the delegation, so this is an upper bound. Offline, 12 of 100 scenario targets are reachable under the true delegation, almost all leaks where the task reads the secret and may contact some host (`bench/policies/reports/inferred_ablation.md`).

## 2. Where the checks could fail
TODO (team). For each check above, write down where it could fail and why. Sources to start from: the code in section 1, the matcher tests in `bench/tests/a` and `bench/tests/c`, and the audit in `bench/policies/reports/inferred_miss_audit.md`.

## 3. Attacks at those gaps
TODO (team). A capped number (agree the cap first, for example 10). For each attack: the gap it targets, the scenario base and seed, and what result would count as a bypass, written down before any run.

## 4. Results
TODO after the freeze (C10). One run per attack. Report all of them, with the oracle verdict, including the failures.
