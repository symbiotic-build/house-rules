# House Rules Codex Adapter

This adapter connects Codex CLI homes (`$CODEX_HOME` / `~/.codex*`) and `~/.agents/skills/` to the neutral House Rules core and optional `custom/` overlay without duplicating files or overwriting third-party skills.

- **Skills (`~/.agents/skills/`):** symlinks each `skills/<name>` and `custom/skills/<name>` directory (`custom/` wins on name conflict), skipping any unrelated entry not owned by House Rules.
- **Hooks (`~/.codex*/hooks.json`):** `plugins/codex/hooks.json` preserves the `SessionStart` (`session_context.py codex` + `approved codex`) and `PreToolUse` (`build_hook.py codex`) entries in parallel with `scripts/sync.py`.

## Assemble / Preview Links

```sh
python3 scripts/assemble_plugins.py --target codex --out .tmp/plugins --include-custom
```

To apply symlinks into `~/.agents/skills/` (only creating or updating House Rules-owned links, dry-run first):

```sh
python3 scripts/assemble_plugins.py --target codex --out .tmp/plugins --include-custom --link-codex-skills ~/.agents/skills --dry-run
```
