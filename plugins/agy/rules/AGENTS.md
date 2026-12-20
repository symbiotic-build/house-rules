# House Rules — Antigravity Plugin Adapter

At session start and after every reset or compaction, load the shared House Rules core from `<HOUSE_RULES_ROOT>`:

1. Read `<HOUSE_RULES_ROOT>/INDEX.md` and the always-load rules it names:
   - `<HOUSE_RULES_ROOT>/rules/core.md`
   - `<HOUSE_RULES_ROOT>/rules/outcome.md`
   - `<HOUSE_RULES_ROOT>/rules/delivery.md`
   - `<HOUSE_RULES_ROOT>/rules/writing.md`
   - `<HOUSE_RULES_ROOT>/rules/git.md`
   - `<HOUSE_RULES_ROOT>/rules/priority-labels.md`
   - `<HOUSE_RULES_ROOT>/rules/session-writing.md`
2. Use `<HOUSE_RULES_ROOT>/PREFERENCES.md` for default stack choices and `<HOUSE_RULES_ROOT>/STRUCTURE.md` for artifact paths and naming.
3. Read `<CUSTOM_INDEX>` (and any policies it references under `<CUSTOM_RULES_DIR>`) when present. Local `custom/` policies and skills extend or override shared defaults; target repository rules (`.agents/rules.md`, `AGENTS.md`) and host controls take precedence where they conflict.
4. Load task skills from the plugin `skills/` directory only when the task matches their trigger.
