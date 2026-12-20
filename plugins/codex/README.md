# House Rules Codex Adapter

This adapter connects Codex CLI homes (`$CODEX_HOME` / `~/.codex*`) and `~/.agents/skills/` to the neutral House Rules core and optional `custom/` overlay without duplicating files or overwriting third-party skills.

- **Skills (`~/.agents/skills/`):** symlinks each `skills/<name>` and `custom/skills/<name>` directory (`custom/` wins on name conflict), skipping any unrelated entry not owned by House Rules.
- **Hooks (`~/.codex*/hooks.json`):** assembly generates `hooks.json` with `SessionStart` and optional `PreToolUse` through the shared hook generators. `BUILD_HOOK=off` omits `PreToolUse`; `BUILD_HOOK_LOG` sets its log path.

With `--include-custom`, skills come from the selected custom root. Hooks may fall back to `custom/INDEX.md` in the resolver-selected tree, but a policy-bearing overlay requires `house_rules.config_home()/custom/INDEX.md` and policies in that global directory. Make the complete overlay (index, rules, and skills) available at `~/.config/house-rules/custom`, or run `<checkout>/scripts/house_rules.py install` from the overlay checkout before assembly.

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
Applied runs record owned skill roots in `house_rules.config_home()/codex-plugin-links.json` so deselecting an external overlay removes stale links and restores same-name public skills. `--custom-root <prev>` without `--include-custom` also reconciles links from a previous external root.
