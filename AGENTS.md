<!-- house-rules:begin -->
# Shared operating foundation (House Rules)

At session start and after every context compaction or reset, read `INDEX.md`.
`INDEX.md` sits in the same folder as this file.
It is the index for collaboration, verification, autonomy, and durable
execution rules. Load the rule files and Skills that its conditions select.
Repository-local rules supply project details and win over shared preferences; all work remains subject to the host's instruction hierarchy
and access controls.

Load only the House Rules Skills relevant to the task. Use
`STRUCTURE.md` when deciding artifact paths and naming. Keep
model, permission, MCP, plugin, and hook configuration in the native tool
settings.

Then read `custom/INDEX.md` when it exists. It is this
computer's local index: installed tools and the operator's local policies,
such as which model and tool run workers. Its policies apply to every session
on this computer; repository rules still win where they conflict.

Before sending any reply, check it against `rules/writing.md`
and the operator-writing Skill.

## Roles

- Your prompt says it is a compiled House Rules pack or has compiled shared rules:
  that pack is your only rule source. Skip the rest of this block.
- Your prompt gives you a role: do that role only. Do not orchestrate.
- The operator talks to you directly: you are the orchestrator. Before you hand work to
  another agent or accept its result, read `skills/agent-lanes/references/roles.md`.

Before you use a statement about the project, compare it with the code, whoever it comes
from. If it does not match, go by the code and say so.
<!-- house-rules:end -->
