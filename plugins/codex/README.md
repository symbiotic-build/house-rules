# House Rules Codex Adapter

This adapter connects Codex CLI homes (`$CODEX_HOME` / `~/.codex*`) and `~/.agents/skills/` to the neutral House Rules core and optional `custom/` overlay without duplicating files or overwriting third-party skills.

- **Skills (`~/.agents/skills/`):** symlinks each `skills/<name>` and `custom/skills/<name>` directory (`custom/` wins on name conflict), skipping any unrelated entry not owned by House Rules.
- **Hooks (`~/.codex*/hooks.json`):** assembly generates `SessionStart` and optional `PreToolUse` through the shared hook generators. `BUILD_HOOK=off` omits `PreToolUse`; `BUILD_HOOK_LOG` sets its log path.

With `--include-custom`, skills come from the selected custom root. The policy index comes from `house_rules.config_home()/custom/INDEX.md` when present, otherwise `<house-rules-root>/custom/INDEX.md`. An external `--custom-root` with policy files is refused because the hooks cannot load them.

## Assemble / Preview Links

```sh
python3 scripts/assemble_plugins.py --target codex --out .tmp/plugins --include-custom
```

To apply symlinks into `~/.agents/skills/` (only creating or updating House Rules-owned links, dry-run first):

```sh
python3 scripts/assemble_plugins.py --target codex --out .tmp/plugins --include-custom --link-codex-skills ~/.agents/skills --dry-run
python3 scripts/assemble_plugins.py --target codex --out .tmp/plugins --include-custom --link-codex-skills ~/.agents/skills
```

`--dry-run` still assembles `--out`; it previews skill links and stale House Rules link removal without changing the skill destination.
