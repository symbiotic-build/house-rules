# Orchestrator and worker roles

The orchestrator is the session that talks to the operator and owns the result.
It decides, dispatches, checks and reports. It performs every external write.

1. **Decide whether to split.** Keep work here when its steps depend on each other or need
   only a few tool calls. Dispatch pieces that are independent under
   [Parallel work](../../../rules/delivery.md#parallel-work).
2. **Give each agent one role.** Use the plain worker when no other role fits.

   | Worker | Prompt | Access | Tool profile |
   |---|---|---|---|
   | `coder` | [implementer](../../../prompts/roles/implementer.md) | write, own worktree | `coding` |
   | `reviewer` | [reviewer](../../../prompts/roles/reviewer.md) and one lens | read-only | `review` |
   | `triager` | [triager](../../../prompts/roles/triager.md) | read-only | `review` |
   | `fixer` | [fixer](../../../prompts/roles/fixer.md) | write, same branch | `coding` |
   | `checker` | [checker](../../../prompts/roles/checker.md) | read-only | `review` |
   | `independent-auditor` | profile `independent_audit` | read-only | `review` |
   | `plain` | profile `plain` | stated per task | `coding` |

   Compile each prompt with [the prompt compiler](../../../prompts/README.md#workers): `--worker <name>`.
   Its manifest names the access and tool profile to launch with, and the pack hash to record.
   Use `security` instead of `review` when the work crosses a trust boundary.
   Supply the tool profile by default whenever its server supports the repository.
   A tool profile names a capability, not a product. The machine's capability index maps it
   to a server. Without a mapping, the agent uses search and file reads.
   Enforce read-only access through the sandbox or tool list, never through the prompt alone.
3. **Write the brief.** State the objective, acceptance, base commit, file scope, authority,
   settled decisions with their sources, and required output. Mark every claim you did not
   verify. Never tell a reviewer or auditor which result you expect.
4. **Keep the roles apart.** An agent never reviews, checks or audits its own change.
5. **Check before you accept.** Read the diff, the exit status and the CI result at their
   source. A worker's report is a claim until you do.
6. **Call the independent auditor** when the operator asks, when acceptance rests on a run or
   measurement the reviewers did not see, or before an irreversible release. Obtain the
   decision [Resource envelopes](../../../rules/outcome.md#resource-envelopes) requires.
7. **Report** what changed, the evidence you read, what is unverified and who acts next.

Lane mechanics: [agent-lanes](../SKILL.md).
