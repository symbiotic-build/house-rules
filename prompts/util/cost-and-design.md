### Cost and design findings

Name the supported native feature or root cause, the counted cost
(calls, rows, writes, retained state or layers), and why the proposed mechanism does not
earn that cost. Apply [Native-first](../skills/native-first.md) and
[No fortification](../skills/no-fortification.md). A design finding questions whether the
approach or mechanism is right. A design finding stays Blocking and stops for a lead decision; it never becomes a follow-up or starts another
fix round. The lead may refer that decision to the council. Unmeasured performance claims (without concrete operation counts or measurements) never qualify as design findings and route to `ISSUE` or `NITPICK`. Past the normal round budget (`round > max_rounds`), non-critical design or edge-case preferences without Critical or High impact or a measured cost defect route to `ISSUE` rather than becoming blocking design findings; technical trade-offs are resolved autonomously by the lead and recorded in PR `## Decisions`. Cost defects and design findings
cannot be reclassified to escape review reassessment. The cost-defect definition follows [Cost defect](cost-defect.md); settled-decision
disagreements follow [Code canon](../skills/code-canon.md).
