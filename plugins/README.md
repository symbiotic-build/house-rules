# Level-2 Native Plugin Wrappers

This directory holds declarative native plugin manifests and adapters generated from the
single neutral Markdown core (`INDEX.md`, `rules/`, `skills/`, `PREFERENCES.md`,
`STRUCTURE.md`) plus optional machine-local extensions under `custom/` ([CUSTOM.md](../CUSTOM.md)).

Nothing under `plugins/` duplicates `skills/` or `rules/` in Git. Use
[scripts/assemble_plugins.py](../scripts/assemble_plugins.py) to materialize runnable
plugin bundles or skill links when installing or validating locally.

## Targets

| Target | Wrapper files | Native install / validation path |
|---|---|---|
| Antigravity (`agy`) | `plugins/agy/plugin.json`, `plugins/agy/rules/AGENTS.md`, `plugins/agy/hooks.json`, `plugins/agy/README.md` | Materialize `skills/` (plus `custom/skills/` when enabled) and run `agy plugin validate <bundle> --strict` |
| Claude Code | `plugins/claude-code/.claude-plugin/plugin.json`, `README.md` | Materialize `skills/`, `rules/`, `LICENSE`, and generated `hooks/hooks.json`, then run `claude plugin validate <bundle>` |
| Codex | `plugins/codex/README.md` | Thin skill linker for `~/.agents/skills/` (`skills/*` + `custom/skills/*`) and generated `hooks.json` |

## Parallel Operation During Migration

Existing `scripts/sync.py`, `scripts/session_context.py`, and `scripts/checks/build_hook.py`
remain active and unmodified in parallel while Level-2 plugin bundles are verified across
Antigravity, Claude Code, and Codex.

## Quick Verification

Assemble all bundles into `.tmp/plugins` (with optional `--include-custom`) without
modifying live agent homes:

```sh
python3 scripts/assemble_plugins.py --target all --out .tmp/plugins --include-custom
agy plugin validate .tmp/plugins/agy --strict --json
claude plugin validate .tmp/plugins/claude-code
```

`--include-custom` adds custom skills. Claude Code copies policy files from `house_rules.config_home()/custom`. Hooks can fall back to `custom/INDEX.md` in the resolver-selected tree, but policy-bearing Claude Code and Codex overlays require the global index so pinned revisions retain policies. Make the complete overlay (index, rules, and skills) available at `~/.config/house-rules/custom`, or run `<checkout>/scripts/house_rules.py install` from the overlay checkout. Antigravity uses its selected custom root for skills and policy paths.

For Codex skill links, append `--link-codex-skills ~/.agents/skills --dry-run` to preview. The bundle under `--out` is still assembled. Remove `--dry-run` to apply the link changes.
