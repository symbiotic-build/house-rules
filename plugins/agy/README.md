# House Rules Antigravity (`agy`) Plugin

This wrapper packages the neutral House Rules core (`rules/`, `skills/`, `INDEX.md`, `PREFERENCES.md`, `STRUCTURE.md`) and optional `custom/` overlay (`custom/INDEX.md`, `custom/skills/`, `custom/rules/`) as a zero-code declarative Antigravity plugin (`plugin.json`, `rules/AGENTS.md`, `hooks.json`, `skills/`).

## Assemble and Validate

```sh
python3 scripts/assemble_plugins.py --target agy --out .tmp/plugins --include-custom
agy plugin validate .tmp/plugins/agy --strict --json
```
