# Substantive evidence and visual review

Use this reference for selected high-priority diagnostic statements and important reader figures/tables. A concise descriptive answer does not require a new review artifact. The ledger already records `claim_review`; the optional records below make a review inspectable rather than treating a name and `passed` as proof of its scope.

## Inspect the claim and its actual support

For a selected statement, open the specific referenced result, check its population, entities, conditions, endpoint and time support, and compare those with the wording. Distinguish direct support, background, counterevidence and a future test. A matching hash and an existing location do not establish that the location supports the statement. Follow the executed check ID from the investigation plan when one exists.

For a selected figure or logical table, find the marks/cells described in its reading at the final display size. Check the main observation, its relevance, visible exceptions and the endpoint/time range. A shared method description can repeat across reference plots; each separately displayed plot still needs its own useful data pointer or a justified statement that it adds no new contrast. Do not create an observation merely to avoid repetition.

For a result section, verify that a reader can identify the comparison and practical consequence from the text and primary evidence. Trace the displayed evidence reference to the exact result entry. Check whether any counterexample, negative result or uncertainty that could change the decision remains visible near the conclusion. In a causal section, compare the wording with what the executed design can establish and distinguish it from any proposed follow-up.

Review a qualitative diagnosis for fidelity to observations, a coherent operating mechanism, visible assumptions, serious treatment of the strongest relevant alternative, actionable priorities and willingness to revise. Existing observations, field interpretation and domain reasoning can justify a preference without a new calculation. Different well-supported judgments can be reasonable; do not grade by a single preferred cause, confident tone or method count. A generic list of possibilities or a causal disclaimer alone does not explain the phenomenon. If the report says a computation or experiment ran, verify that claim and its actual result separately.

For a decision-changing comparison, inspect the support on each side, the weighting and any use of shared support. For an event claim, inspect the anchor basis and check pre-window eligibility separately from each side's follow-up. Interpret absence of a response over the observed interval with the recorded gaps and censoring. When a claim depends on a derived boundary or a mechanism check, verify the relevant source field and transform or the measurement that could distinguish the competing explanations.

Keep the supporting excerpt/result and proposed statement together during review. A separate review pass can reduce dependence on the drafting context, but a second pass by the same model is not independent expert or cross-model verification. Record the actual reviewer and scope. Scientific support still needs judgment.

For a control claim, check that the report names the right actor, target, input and feasible alternative. Verify the distinction between a measured state, order, application and first report. Check the origin of any limit, whether timing uncertainty changes the verdict, and whether the control can explain onset, duration or recovery. Challenge the account with the strongest contrary case. A descriptive timing result alone cannot validate the mechanism.

## Optional records in an existing v3 ledger

`claim_review.records` is an optional list. Its absence preserves existing v2/v3 behavior. Each record uses stable existing targets and evidence indices, so it introduces no extra source path that could be lost during freezing:

```json
{
  "id": "R1",
  "target": {"kind": "item", "id": "H1"},
  "evidence": [{"item_id": "H1", "evidence_index": 0}],
  "inspected_scope": "The stated population and conditions, and the executed result used as context for H1.",
  "verdict": "consistent",
  "support_assessment": "partial",
  "note": "The wording retains a candidate explanation and discloses the discriminator that was not measured."
}
```

Replace the example IDs and prose with the actual inspection. `target.kind` is `item`, `figure` or `table`; its `id` is the existing stable ID. A table target also supplies `owner`, the owning item ID. A figure can optionally name its owner for disambiguation. `evidence_index` is zero-based into the named item's existing `evidence` list, not a source-file row. Inspect the actual locator there. If evidence entries are reordered, update these references and re-review before publication.

`verdict` describes consistency of the reviewed wording/visual with its inspected evidence: `consistent`, `needs_revision` or `not_checked`. The separate optional `support_assessment` describes support extent: `supports`, `partial`, `not_supported` or `not_assessable`. A correctly refuted or unresolved candidate can have `verdict: consistent` with `support_assessment: not_supported`; positive support is not a passing-review requirement. A completed record names specific evidence and requires the existing `claim_review.reviewer`.

A `passed` claim review cannot contain records marked `needs_revision` or `not_checked`. Keep an incomplete review `partial`/`not_checked` and describe the remaining work. Do not imply that a small selected review covered every numerical statement or plot. Record omitted scope in the review note as appropriate.

`tools/review_records.py` validates IDs, declared record states and existing evidence entries. Table IDs require the actual presentation configuration: ledger-only validation explicitly defers that binding; a reader check must resolve it. These checks do not determine support extent or semantic truth.

## Review cues are not scientific verdicts

`review_cues(report, presentation)` suggests inspection of shared candidate evidence, identical priority reasons and repeated visual readings. It never rejects shared evidence or a shared method by itself. Check which part each reference supports and whether each visual has useful specific interpretation. A cue may be dismissed with a reason; its absence is not evidence of semantic quality.

For new retained diagnostic reports, use a bounded selection of these records for conclusions and visuals that determine the next engineering action. Reuse the existing `support`, `counterevidence`, `evidence[].supports`, plan/check IDs and presentation readings instead of duplicating an entire report in the review record. Keep machine reference checks, actual semantic review and actual browser/PDF review separate.
