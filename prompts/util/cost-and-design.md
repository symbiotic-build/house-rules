### Cost and design findings

Name the supported native feature or root cause, the counted cost
(calls, rows, writes, retained state or layers), and why the proposed mechanism does not
earn that cost. Apply [Native-first](../skills/native-first.md) and
[No fortification](../skills/no-fortification.md). A design finding questions whether the
approach or mechanism is right. A design finding stays Blocking and stops for a lead decision; it never becomes a follow-up or starts another
fix round. The lead may refer that decision to the council. Unmeasured performance claims (without concrete operation counts or measurements per [Cost defect](cost-defect.md)) never qualify as design findings and route to `ISSUE` or `NITPICK`. Past the normal round budget (`round > max_rounds`), do not classify non-critical design or edge-case preferences (without Critical or High impact or a concrete cost defect under [Cost defect](cost-defect.md)) as design findings; route them to `ISSUE` instead, and record lead-resolved technical trade-offs in PR `## Decisions`. Cost defects and design findings
cannot be reclassified to escape review reassessment. The cost-defect definition follows [Cost defect](cost-defect.md); settled-decision
disagreements follow [Code canon](../skills/code-canon.md).
