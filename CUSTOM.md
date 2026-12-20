# Custom Overlay Contract (`custom/`)

House Rules keeps shared public defaults in version control and machine-local or
organization-private extensions under the gitignored `custom/` directory. This keeps local
policies, private skills, and upstream watch state out of public commits while letting
every installed agent harness compose both layers cleanly.

## Layout

```text
<house-rules>/
├── INDEX.md                 # Public shared index (tracked)
├── rules/                   # Public shared rules (tracked)
├── skills/                  # Public shared skills (tracked)
└── custom/                  # Gitignored local/org overlay (never committed)
    ├── INDEX.md             # Machine-local capability index (copy from CUSTOM-INDEX.example.md)
    ├── skills/
    │   └── <name>/SKILL.md  # Local/org skills with no external lifecycle owner
    ├── rules/
    │   └── <name>.md        # Local/org policies and private rules (referenced from custom/INDEX.md)
    └── upstream-watch/      # Local upstream source watchlists and diff snapshots
```

## Responsibilities

| Path | Owner | Purpose | Tracked in Git? |
|---|---|---|---|
| `custom/INDEX.md` | Machine / operator | Local capability inventory, active worker/model pointers, installed receipts, and links to `custom/rules/` | No (gitignored) |
| `custom/skills/<name>/SKILL.md` | Machine / org | Local skills using standard `SKILL.md` frontmatter (`name`, `description`); additive alongside `skills/` and overrides a same-named public skill when materialized | No (gitignored) |
| `custom/rules/*.md` | Machine / org | Local or organization policies (private model routing, internal workflow rules, operator decisions) | No (gitignored) |
| `custom/upstream-watch/` | Machine / operator | Watchlists (such as `sources.json`) and local diff notes against external repositories | No (gitignored) |

## Precedence and Composition

When multiple layers apply in the same session, resolve conflicts in this order (highest
precedence first):

1. **Host controls:** host permissions, access controls, and sandbox boundaries.
2. **Target repository rules:** `AGENTS.md`, `.agents/rules.md`, and `CONTEXT.md` in the project being worked on.
3. **Local `custom/` overlay & explicit operator choices:** `custom/INDEX.md`, `custom/rules/`, `custom/skills/`, and session instructions.
4. **Public House Rules core:** `INDEX.md`, `rules/`, `skills/`, `PREFERENCES.md`, and `STRUCTURE.md`.

A local skill under `custom/skills/<name>/` uses the same directory shape as
`skills/<name>/`. When plugin bundles or skill links are assembled (see
[plugins/README.md](plugins/README.md)), `custom/skills/` entries are included alongside
public `skills/`, and a same-named `custom/skills/<name>/` entry takes precedence.

## Public/Private Hygiene Boundary

- Never copy `custom/` files, private hostnames, internal IPs, local account names,
  local user paths, or credentials into tracked files, commit messages, or pull requests.
- `scripts/check_public_infra_leaks.py` checks tracked repository files and diffs for
  public infrastructure identifiers.
- Credentials and tokens stay in native credential stores or dedicated `0600` files, never
  in `custom/INDEX.md`, `custom/rules/`, or `custom/skills/`.
