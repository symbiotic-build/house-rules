# Custom Overlay Contract (`custom/`)

House Rules keeps shared public defaults in version control and machine-local or
organization-private extensions under the gitignored `custom/` directory. This keeps local
policies, private skills, and upstream watch state out of public commits while letting
every installed agent harness compose both layers cleanly.

## Layout

The tracked core has [INDEX.md](INDEX.md), [rules/](rules/), and [skills/](skills/).
The gitignored `custom/` directory holds `INDEX.md` (start from
[CUSTOM-INDEX.example.md](CUSTOM-INDEX.example.md)), `skills/<name>/SKILL.md`,
`rules/<name>.md`, and optional `upstream-watch/` notes.

## Responsibilities

`custom/INDEX.md` lists local capabilities, worker and model pointers, receipts,
and policy links. `custom/skills/<name>/SKILL.md` uses the public `name` and
`description` frontmatter. An enabled custom skill replaces a same-named public
skill during assembly. `custom/rules/<name>.md` holds local policy.
`custom/upstream-watch/` holds optional local watchlists and diff notes.

## Public names

Custom skill and rule names use lower kebab case, subject first. Skill entry files
use `SKILL.md`; policy files use `.md`. The machine index is exactly `INDEX.md`.

## Precedence and Composition

When multiple layers apply in the same session, resolve conflicts in this order (highest
precedence first):

1. **Host controls:** host permissions, access controls, and sandbox boundaries.
2. **Target repository rules:** `AGENTS.md`, `.agents/rules.md`, and `CONTEXT.md` in the project being worked on.
3. **Local `custom/` overlay & explicit operator choices:** `custom/INDEX.md`, `custom/rules/`, `custom/skills/`, and session instructions.
4. **Public House Rules core:** `INDEX.md`, `rules/`, `skills/`, `PREFERENCES.md`, and `STRUCTURE.md`.

[Plugin assembly](plugins/README.md) includes custom skills only with
`--include-custom`. Claude Code and Codex hooks load the policy index from
`house_rules.config_home()/custom/INDEX.md` when present, otherwise from
`<house-rules-root>/custom/INDEX.md`. An external `--custom-root` may supply
skills, but policy files there are refused because hooks cannot deliver them.
Antigravity uses one overlay root for its skills and rendered policy paths.

## Public/Private Hygiene Boundary

- Never copy `custom/` files, private hostnames, internal IPs, local account names,
  local user paths, or credentials into tracked files, commit messages, or pull requests.
- `scripts/check_public_infra_leaks.py` checks tracked repository files and diffs for
  public infrastructure identifiers.
- Credentials and tokens stay in native credential stores or dedicated `0600` files, never
  in `custom/INDEX.md`, `custom/rules/`, or `custom/skills/`.
