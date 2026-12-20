# House Rules Claude Code Plugin

House Rules provides shared operating foundations, core engineering rules, and task skills for Claude Code, with optional machine-local `custom/` overlay support (`custom/INDEX.md`, `custom/skills/`, `custom/rules/`).

The plugin wraps the neutral Markdown core (`skills/`, `rules/`, `INDEX.md`, `PREFERENCES.md`, `STRUCTURE.md`) together with Claude Code `SessionStart` and `PreToolUse` hooks (generated `hooks/hooks.json`), while keeping legacy `scripts/sync.py` installations working in parallel during rollout.

## Assemble and Validate

```sh
python3 scripts/assemble_plugins.py --target claude-code --out .tmp/plugins --include-custom
claude plugin validate .tmp/plugins/claude-code
```

Test locally without changing global settings:

```sh
claude --plugin-dir .tmp/plugins/claude-code
```
