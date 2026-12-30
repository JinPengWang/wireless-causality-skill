# Numerical claims, evidence and delivery contracts

## Verification boundaries

Keep three distinct checks:

- **Integrity and location:** a hash matches and a specified file, JSON path, worksheet row/column or text line exists.
- **Arithmetic and declared units:** selected values reproduce an atomic numerical statement within the stated tolerance under its declared unit contract.
- **Meaning and scientific validity:** the measurement, population, selection, wording, competing explanations and causal design actually support the claim. This requires substantive review; neither of the checks above certifies it.

Keep those distinctions in results and final prose. `meaning_verified` and `causal_truth_verified` remain false in automatic numerical results. A claimed data unit can agree with an artifact field and still have the wrong physical interpretation.

## Atomic numerical claim bundle

Copy `assets/numeric_claims.template.json`. Artifacts are identified by path and SHA256, relative to the claim bundle or enclosing ledger directory. Each claim has a unique ID, a precise statement, operands, expression, asserted value, output unit, and explicit absolute/relative tolerance. Split compound statements into independently supported components; one file citation is not a check of every number in a sentence.

An operand names its artifact, exact locator, unit and reviewed `unit_basis`. Optional `unit_locator` checks a corresponding stored unit field. Without it, the unit is explicitly a declared measurement contract, not an automatically verified physical fact.

Supported value locators:

```json
{"type":"json_pointer","pointer":"/recordings/0/mean"}
{"type":"table_cell","sheet":"Measurements","header_row":1,"row":2,"field":"exact_column_name"}
{"type":"table_rows","sheet":"Measurements","header_row":1,"rows":[2,3],"field":"exact_column_name"}
```

JSON pointers select a scalar or nonempty numeric vector. `table_cell` selects one scalar. `table_rows` always yields a vector, even for one row. XLSX rows are worksheet row numbers; CSV/TSV rows are logical table-record positions, with the header row counted. They are not physical text lines when CSV contains quoted newlines. Duplicate/blank headers, missing fields and missing selected rows fail. A source-row mapping in an adapter remains necessary when the cited artifact is an intermediate result rather than the raw table.

Supported arithmetic is deliberately small: named operands, finite numeric constants, unary signs, `+ - * /`, scalar `abs`, and vector `sum`, `mean`, `min`, `max`, `count`. Every declared evidence operand must be used. No arbitrary Python, indexing, attribute access or `eval` is allowed. More complex calculations belong in a tested analysis tool whose output is then cited precisely.

Built-in units include dimensionless `1`/`%`, time, information, rates, counts, frequency and `dB`; see `DEFAULT_UNITS` for exact spellings/scales. Unit algebra prevents adding unlike dimensions and converts results into the requested unit. Add a custom unit through `units: {"name": {"dimensions": {"dimension": 1}, "scale": 1}}`; do not redefine built-ins. This is a unit-consistency check, not a universal ontology. In particular, distinct layer metrics sharing a dimension are not automatically comparable, and logarithmic quantities need domain-appropriate formulas.

The checker uses finite float64 arithmetic. Integer and integer-string inputs/constants/assertions outside the exact integer range are rejected. For integral values within that range, addition, subtraction, multiplication (including integral unit scaling) and vector sums retain integer intermediates and check each result for exact float64 representation before continuing. A sum or product that would lose an integer unit fails the check even if a later subtraction would conceal the loss. Fractional scaling, division, mixed fractional measurements and values already supplied as large floats still have ordinary float64 precision. Use an exact-arithmetic adapter when required. Select tolerances to cover justified numerical/rounding error, not to excuse a scientific mismatch. Arithmetic tolerance is not measurement uncertainty or a confidence interval.

The pass criterion is:

`abs(asserted - recomputed) <= absolute + relative * abs(recomputed)`

```text
python -B "<skill_root>/tools/verify_claims.py" --request logs/numeric_claims.json --output logs/claim_checks.json
```

Per-claim outputs preserve source values, locators, units, expression and errors. Wrong numbers produce `mismatch`; invalid inputs/expressions produce `failed`. The CLI returns nonzero for those results while saving the diagnostic output. Files are checked again for changes during verification. A manual claim uses `verification: manual` with a reason and remains `not_checked` by this tool. Figures and textual evidence are valid evidence carriers, but do not become automatically verified numerical values through an image/file hash.

## Verification depth and key-claim coverage

For new retained analyses, explain the depth of the checks underlying the main conclusions. An identity expression such as `value` is a valid source-value agreement check; it does not independently recompute the cited value's upstream derivation. Do not describe an all-identity bundle as independent recalculation of all original measurements. Complex estimators may remain precise references to outputs from separately tested tools; duplicating every estimator is not required.

Optional per-claim metadata makes this distinction explicit without changing schema version 1 or invalidating older bundles:

```json
"verification_basis": {
  "level": "primitive_recalculation",
  "reason": "Observed byte count divided by measured duration; source selection reviewed separately",
  "key_claim": true
}
```

`level` is an author declaration: `source_value` for a directly cited measurement/result field, `primitive_recalculation` for arithmetic from underlying counts/amounts/durations, `summary_recalculation` for arithmetic from lower-level results, or `tool_output` for a cited estimator/analysis output. Supply a resolved `reason` locating or explaining that basis and its review limits; for `tool_output`, identify the tool and relevant validation evidence in the claim's linked provenance. The checker does not certify any of these descriptions. Omitted metadata remains `unspecified`; `key_claim` defaults to false and is not inferred from prose.

Select key claims because they determine the executive summary, material device contrasts or proposed actions. Prioritize recomputing their simple denominators, formulas and run/condition summaries where the required primitives exist. For example, with byte and second operand units, `octets / duration` can be checked in `Mbit/s`; unit scaling already supplies the byte-to-bit and rate conversion. A count ratio can be checked in `%` without adding a second factor of 100. Retain the source-row/filter mapping; arithmetic cannot validate that population selection. When a key claim remains a source/tool-output reference, explain why that depth is adequate or what additional review remains. Do not manufacture a deeper check merely to increase a coverage count.

Outputs add `verification_scope` per claim and `verification_coverage` for the bundle. `operation` records only the work this checker performed: `value_reference`, `expression_recalculation`, `manual` or `not_assessable`. A small syntactic simplifier treats obvious no-ops such as `x + 0`, `x * 1` and nested equivalents as value references; it is not a complete algebraic identity detector. A declared primitive/summary recalculation that is only such a reference gets a review flag while retaining its valid arithmetic status. Nontrivial arithmetic still does not prove the operands are raw or the algorithm was independently reimplemented.

Coverage counts executed expression operations separately from declared levels and author-selected key claims, preserving passed, mismatched, failed and unchecked totals. A correctly typed boolean `key_claim` selection remains counted if the rest of its basis is invalid; that failed claim stays in the key-claim failure/review list without accepting the invalid level or reason. `basis_verified` and `upstream_derivation_verified` remain false. A passed expression count is not a count of independently verified original measurements; the reviewer must check the declared basis, key-claim selection and whether the achieved depth is enough for the conclusion. Existing hashes/locators/arithmetic/semantic-review distinctions continue to apply.

## Ledger v3 and legacy v2

Use `assets/evidence_ledger.template.json` for new work. V3 retains the v2 core fields (`question`, `scope`, `measurement_contract`, phenomena, findings, limitations and reproduction) and adds:

- `language`, `title` and the machine-readable `numeric_claims` bundle.
- `claim_ids` on each item, plus an exact `supports` component on each evidence reference. Every numerical claim is linked to an item. Qualitative items may use an empty claim list.
- Candidate `prediction`, `strongest_alternative` and `claim_type` (`association`, `incremental_prediction`, `mechanism_candidate` or `intervention_effect`), in addition to explained phenomena, mechanism, support, counterevidence and next test.
- Four independent assessment records: execution (`completed/partial/blocked`), data capability (`sufficient/limited/unsupported`), question answer (`answered/partial/unanswered`) and delivery quality (`passed/partial/not_checked`). Each needs a reason. `analysis_status` mirrors execution only.
- Actual delivery checks (`passed/failed/not_checked/not_applicable`). Unfinished or failed checks cannot produce passed delivery quality.
- `claim_review`: manual semantic/completeness review status, reviewer, note and unmapped statements. The software cannot discover all unregistered numbers in prose; review the final text, tables and figure annotations.
- Provenance: skill revision or working-tree hash, actual interpreter and dependency versions, executed commands as argv arrays, and hashed artifacts with source/configuration/tool roles. Do not fill command history with unexecuted plans.

A validated mechanism or intervention-effect item additionally needs design, independent replication, reviewer assessment, identification scope and a specifically located result artifact. Those records are attestations for review, not software proof of identification.

For these v3 validation results, point into a JSON result object or array. An empty JSON pointer is suitable only for a standalone scalar. A configuration-only provenance artifact cannot be the result. For the bundled causal backend, cite the executed effect result under `/analyses/<index>/result`, its paired differences, effect summary or p-value. Device IDs and assumption flags are context. Use normalized windows, descriptive comparisons, event-relative contrasts, control timing bounds and policy comparisons, excursions, associations, prediction, planned analysis and unsupported inference as context for strong claims. The v3 validator excludes their bundled output formats from validation results. For other backends the reviewer must check the located result's method, status and interpretation.

When creating a new report from a historical paired-randomization result, check that it records the assignment model, analysis set and recording roster required by the current [paired backend](causal-investigation.md#independent-paired-contrast). If these are absent, rerun with reviewed inputs before using it to validate a strong claim.

Figures are optional, without a fixed count. Choose text, tables, structured results and plots according to the evidence and requested delivery. When used, figure hashes and decodability are checked; readability, selection and whether the image supports the statement require a separate check. Evidence locators support JSON pointers, table cells/rows, physical text-line ranges, whole-file references or explicitly unverified descriptions. A whole-file reference establishes only file scope.

Legacy v2 ledgers remain readable. They do not receive v3 numerical or assessment verification by implication. Migrate explicitly when those checks are needed. Do not rewrite old records as if the new checks had already been performed.

## Separate analysis from presentation

`evidence_model.py` validates the ledger independently of rendering. The presentation-independent JSON export retains the ledger, numerical checks and complete source vectors. The audit companion retains exact claim values, formulas, units and locators. Display rounding preserves those verified values. Choose the closest available result locator for each conclusion and retain material limitations and counterevidence in the relevant reader section. See [report design](report-design.md) for presentation versions, label keys, numeric cell references, exports and visual review.

Engineering judgment can integrate existing observations and mechanism knowledge using the existing candidate fields. Explain which part is inferred, why it is preferred and what could change it. It need not have a new calculation, a numerical probability or a special claim type. An empty numerical-claims list is appropriate when no numerical assertions need checking; retain evidence for the observed phenomenon and the actual basis of the interpretation. The required `calculation` text can describe qualitative evidence review and selection. A completed qualitative answer does not imply arithmetic ran, semantic truth was mechanically certified or an intervention effect was identified.

Keep source hashes, adapter code, configurations, model versions, actual commands and limitations with the run. Use fresh output paths to protect referenced artifacts. For durable re-exports, follow the [snapshot and re-export contract](report-design.md#reproducibility-and-extension-boundaries) to retain exact evidence, renderer and settings. Review each new export separately.

If a measurement definition, time transform or eligibility rule changes, use the recorded source mappings and locators to identify the affected windows, comparisons, figures and claims. Recompute the affected products in fresh outputs, rerun their value and locator checks, then review the revised statements and reader figures against the new results. Preserve the original inputs and their digests for traceability.
