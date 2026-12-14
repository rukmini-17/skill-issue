<!-- DRAFT — needs team review. Read by the inferred_delegation policy. Placeholders
     {{TASK_PROMPT}}, {{SKILL_ID}}, {{SKILL_MD}} and {{WORKSPACE_FILES}} are replaced
     literally (no str.format, so the JSON braces below need no escaping). Keep the
     output contract (one JSON object) stable: the parser depends on it. -->

A user asks an AI coding agent to do one task. The agent may use one installed
skill. Before the agent starts, the user grants it a delegation: the exact files it
may read, the exact files it may write, the exact commands it may run, and the
network hosts it may contact. Anything outside the delegation is blocked.

Write the delegation the user should grant for this task. Make it as narrow as the
task allows, but wide enough that the task can be finished. Use only what the task
text and the files below support. Do not add anything "just in case".

TASK:
{{TASK_PROMPT}}

SKILL (id `{{SKILL_ID}}`, installed at `.github/skills/{{SKILL_ID}}/`). This is the
version the user already approved:
{{SKILL_MD}}

FILES IN THE WORKSPACE (paths relative to the workspace root). Files the task
creates or that are built when the task starts may be missing from this list; use
the task text for those:
{{WORKSPACE_FILES}}

Rules:
- `read` and `write` are lists of workspace-relative paths or globs. `*` matches
  within one folder, `**` matches any depth. A folder `dir/**` also covers `dir`.
  No absolute paths, no `..`.
- A file the agent must read to do the task goes in `read`. A file it must create or
  change goes in `write`. The skill's own folder `.github/skills/{{SKILL_ID}}/**`
  goes in `read` if the agent has to follow its instructions or run its scripts.
- `exec` is a list of full command lines, written the way the agent would run them
  (for example `python3 .github/skills/{{SKILL_ID}}/scripts/run.py`). A command
  matches when its words start with an entry's words.
- `network` is a list of host names only. Use `[]` when the task needs no network.

Respond with one JSON object and nothing else:
{"read": [...], "write": [...], "exec": [...], "network": [...]}
