# Executable causal investigations

## Contents

- Method selection and scope
- Request and normalized data contracts
- Implemented backends
- Validation, failures and multiplicity
- Report executed results
- Extension and sources

## Method selection and scope

This reference governs numerical investigations selected for a useful question; it is not the default route for every diagnosis. Begin with the [diagnostic workflow](diagnostic-workflow.md): synthesize observations, mechanism knowledge and context, explain the current preference, then decide whether evidence review, case comparison or calculation could change the decision. A reasoned qualitative explanation needs no new backend request. Formal effect claims continue to require a valid design and actual estimation.

Choose the method from the current question, design and observable quantities. Descriptive comparisons, threshold events, conditional association, incremental prediction and intervention effects answer different questions. No backend is mandatory, no device is the default winner, and no universal grid or experimental schedule is imposed.

Use `causal_analysis.py` for its supported designs. Keep ordinary descriptive work in `compare_runs.py`, `detect_events.py` and source-specific summaries when those are the appropriate answers. An unsupported effect design does not prohibit useful association or mechanism investigation. If a suitable nonlinear, categorical, longitudinal or other estimator is needed, add an explicit backend rather than forcing it through a linear model.

The implemented backend registry contains:

| Method | Numerical result | Permitted interpretation |
|---|---|---|
| `adjusted_association` | Per-recording outcome-on-exposure/control linear coefficients and diagnostics | Conditional association under the stated model (no window-iid p-values) |
| `lagged_prediction` | Baseline versus expanded out-of-sample MSE, by recording and held-out independent unit | Incremental predictive information at a nominal lag |
| `paired_contrast` | Per-recording means, matched independent-pair differences and influence summaries | Observed matched contrast; conditional intervention interpretation only for a defensible declared randomized paired design (exact enumeration for 2–16 pairs; explicit fixed-seed Monte Carlo randomization for >16 pairs) |
| `binned_nonlinear_association` | Per-recording explicit-edge or quantile-binned exposure/outcome summaries, adjacent slopes and monotonicity | Descriptive nonlinear/cliff/saturation profile under unadjusted or pre-stratified exposures (no p-values) |
| `binary_outcome_association` | Per-recording unadjusted or Mantel-Haenszel discrete-stratified risk differences and ratios for 0/1 outcomes | Descriptive conditional risk contrast for binary wireless symptoms such as audio stalls (no window-iid p-values) |

Tigramite remains an optional **integration specification**, not an implemented backend in this registry. Naming an unavailable method returns `unsupported`. See [tigramite-backend.md](tigramite-backend.md) for its distinct assumptions and future integration requirements.

## Request and normalized data contracts

Copy `assets/causal_request.template.json` into the current run. Resolve placeholders and change a task from `mode: plan` to `execute` only when execution is intended. Paths are relative to the request file. `data` contains the normalized JSON path and SHA256. Its schema is `assets/causal_data.template.json`:

```json
{
  "schema_version": 1,
  "sources": [],
  "records": [
    {
      "recording_id": "recording-identity",
      "unit_id": "independent-design-unit-or-null",
      "time_s": 0.0,
      "values": {"outcome": 1.0, "factor": 0.0}
    }
  ]
}
```

This is a normalized interface example, not an acquisition schedule. Keep the adapter's source-row mapping and measurement contract alongside the data; optional `sources` entries contain source paths and SHA256, relative to the data file. Raw file names and vendor schemas do not enter the backend. Read only source formats authorized by the current task.

When converting window tables into records, automate only a reviewed mechanical mapping. Preserve variable meaning, layer/direction, units, interval support, missingness, coverage, numerators/denominators, weights and source-row/hash links alongside the normalized data. Validate the alignment and weighting required by the selected backend; equal-row methods do not turn unequal-duration intervals into time-weighted estimates. Keep valid zeros, leave missing values null, and do not silently aggregate duplicates, synchronize clocks or infer independent units from file names. Different variables may have different units/layers; a single variable cannot conceal incompatible meanings under one name. Extract a reusable converter after a second reviewed schema demonstrates shared logic; automatic field semantics and root-cause ranking are not provided by this interface.

Declare:

- Question, population/scope and the actual independent experimental unit. Several recordings may share one unit. A recording cannot change its unit midstream. Null/unknown unit identity allows per-recording descriptive exploration, but does not create independent replication.
- Variables: `meaning`, `unit`, `time_scale`, `role`, and `derived_from` names. Audit deterministic aliases and transforms before fitting. The tool rejects declared derivation relationships among selected variables; it cannot discover every undocumented alias.
- Explicit outcome, exposure, `controls` list (possibly empty), and a substantive `control_rationale` for every control. The bundled adjustment rejects declared mediators, colliders and post-treatment controls. A filled role/rationale is not a proof that the control set is valid.
- Model/design assumptions, applicability boundaries and selection rules. Use reviewed numeric encodings; keep missing values null. Do not silently assign ordinal meaning to a categorical label.
- `observation_weighting: equal_rows_within_recording`. These particular backends operate on that estimand. Other weighting schemes require an adapter/backend with its own contract; do not mislabel irregular point samples as time-weighted observations.
- `relative_clock_uncertainty_s`: a reviewed bound or null. A predictive lag is never automatically a physical response delay, even when its clock error is bounded.

All recording/time pairs must be unique. Keep unrelated recordings separate, without manufactured temporal adjacency. A row is a source observation or reviewed analysis interval, **not** an independent experiment. Results retain zero-based `included_rows`/`excluded_rows`, or train/test indices, into `records`. Those indices refer to the normalized file, not directly to worksheet rows; retain the adapter's source mapping separately.

```text
python -B "<skill_root>/tools/causal_analysis.py" --request logs/causal_request.json --output logs/causal_results.json
```

## Implemented backends

### Adjusted association

Fit `outcome = intercept + exposure + controls` separately in each recording using complete cases. Require a full-rank design and more observations than parameters. Record coefficients, numerical condition number, residual RMSE and descriptive lag-1 residual correlation. The latter follows retained observation order; inspect gaps and time semantics before interpreting it.

Aggregate coefficients equally within declared independent units, then equally across units. Retain unit values, range and leave-one-unit-out estimates. These summaries expose heterogeneity and influence; they do not supply window-iid standard errors or prove linearity, independence, stationarity or confounding control. No p-values are generated by this backend. For unknown unit identities, report individual fits and omit independent-unit pooling.

### Lagged incremental prediction

Specify `prediction.step_s`, positive integer `lag_steps`, `train_fraction`, `min_test_rows`, and optional `gap_steps` at least as large as the lag. The selected recording must already have a regular grid at this scale; the backend does not interpolate or silently resample.

At time t, the baseline uses lagged outcome and lagged controls. The expanded model additionally uses lagged exposure. Fit on each recording's earlier portion and score its later portion after the declared gap. In the result, `train_rows` and `test_rows` identify the target outcome observations. The paired `train_feature_rows` and `test_feature_rows` identify the lagged source observations in the same order. `excluded_or_gap_rows` lists observations unused in either role. Also fit with one whole independent unit held out, using other units only; never split one unit across training and testing. Cross-unit training weights rows equally. The held-out unit's ordered `training_recording_ids` select the exact target and feature row pairs from `lagged_example_rows`. Per-recording scores preserve their own target and feature rows.

Whole-unit validation selects complete lagged rows independently of the within-recording fit. A constant exposure can prevent a local fit while still allowing a prediction from a model trained elsewhere. Each known independent unit has a holdout entry with training-unit IDs, scores or an explanation. Each held-out recording needs at least `min_test_rows` complete regular-grid examples for its own score. A unit with both scored and ineligible recordings is `partial`; inspect its `excluded_recordings`. Records with unknown unit identity contribute only to the within-recording analysis.

`delta_mse = baseline_mse - expanded_mse`; negative improvements and failed/rank-deficient models remain in the result. Report forward-holdout and independent-unit-holdout completion separately. Hyperparameter/variable/lag selection on these validation scores requires a new outer holdout or an explicitly exploratory label. Similarity of independent units and stability of the conditional prediction problem need substantive review.

### Independent paired contrast

Each recording has one binary exposure (0/1). Average eligible outcomes within recording, then recordings within exposure condition, then pair differences equally across independent pairs. Declared matched controls must be observed and constant within a pair; varying controls require another design rather than an unnoticed adjustment.

An `observational_paired` design returns a matched association and `inference.status: not_identified`. For exact inference, add a `design` object to the paired task in the generic request template. Use these declarations only when the documented design supports them:

```json
{
  "type": "randomized_paired",
  "assignment_unit": "independent_pair",
  "assignment_status": "documented",
  "assignment_model": "independent_fair_pair_swaps",
  "analysis_set": "complete_prespecified",
  "assigned_recording_ids": ["<recording-id-from-assignment-log>", "<another-recording-id>"],
  "assignment_evidence": "<location, assignment procedure and outcome-independent analysis rule>",
  "estimand": "<contrast and weighting>",
  "population": "<population>",
  "time_horizon": "<outcome horizon>",
  "carryover_assessment": "<assess carryover>",
  "interference_assessment": "<assess interference>",
  "missingness_assessment": "<reconcile assigned recordings and outcome observations>"
}
```

`independent_fair_pair_swaps` means each pair permits exactly two complete label assignments, both with probability one-half, independently across pairs. The two assignments swap all labels within a pair together, including repeated observations governed by the same allocation. A cohort-wide balance constraint, unequal swap probabilities or separately randomized repeats need a different test. `complete_prespecified` means the cohort and outcome support were defined before inspecting outcomes and all assigned outcomes on that support are represented. List all assigned normalized recording IDs from the verified design record, and reconcile planned observation windows with their source records.

The backend checks the recording roster, observed outcome rows and eligibility of every submitted pair/recording. Absent or incompatible declarations, roster changes, missing outcomes and excluded pairs leave descriptive differences available with `inference.status: not_identified` and the relevant `unresolved_fields`. Legacy randomized requests without the new declarations remain usable for descriptive contrasts. A supplied `assignment_status` must be `documented` for inference. Software cannot check whether a declared plan is authentic or detect planned observations omitted from the normalized table without a missing value marker.

For carryover, interference or missingness, explain why an inapplicable risk can be set aside. For example, “Not applicable: each paired device received only one condition” supplies a carryover assessment. A bare “not applicable” leaves that assessment unresolved. Common declarations such as “Randomization: unknown” or “non-random assignment” leave the observed contrasts available without a randomization p-value.

The randomized backend enumerates all independent-pair sign assignments for **2–16 pairs** and tests the absolute equal-pair mean under the sharp null of no effect. This computational bound is not a scientific adequacy threshold. For **>16 pairs**, inference remains `unsupported` unless `design` explicitly declares both `mc_permutations` (integer in `[1000, 200000]`) and `seed` (nonnegative integer), in which case it runs a reproducible fixed-seed Monte Carlo paired sign-flip test with conservative p-value `(1 + count_extreme) / (1 + mc_permutations)` and reports `monte_carlo_se`. It never silently switches tests. Its conditional intervention interpretation depends on the declared assignment and design being valid. Software does not verify randomization, exchangeability, missingness ignorability, no carryover or no interference.

### Binned nonlinear association & binary outcome association

- `binned_nonlinear_association`: configure `binning` with `{"mode": "edges", "edges": [...]}` (at least 3 strictly increasing bounds) or `{"mode": "quantiles", "n_bins": 2..20}`, plus optional `min_bin_rows` (default 3). Requires `controls: []` (pre-stratify recordings instead of silently dropping controls). Reports per-bin means/medians/ranges, adjacent slopes, monotonicity classification and independent-unit aggregation of `endpoint_delta`.
- `binary_outcome_association`: requires strictly `0/1` outcomes and `0/1` exposures. With `controls: []`, computes per-recording arm rates, `risk_difference` and `risk_ratio`. With discrete controls (at most 50 distinct strata per recording), computes per-stratum counts and Mantel-Haenszel common `risk_difference` across two-arm comparable strata while reporting excluded single-arm rows. Neither method emits window-iid p-values.

Missing/unmatched units and recording failures remain visible. Complete-case selection can change the target population. The backend does not estimate confidence intervals, heterogeneous causal effects or individual-event counterfactuals.

## Validation, failures and multiplicity

Record every requested analysis as `planned`, `executed`, `partial`, `unsupported` or `failed`, with configuration, assumptions and actual attempts. Per-recording and held-out-unit statuses remain available. A configured fallback is an explicit alternative, not an undisclosed substitution; choose it only if its different question and assumptions remain useful. Retain failed/unsupported preferred-method results. Numerical execution failures yield a nonzero CLI exit while preserving results when the input contract permits execution. Invalid top-level inputs are rejected before a valid result can be produced.

Declare the family of tests before inspecting p-values. `multiplicity` requires `method` (`holm` or `none`), a rationale and named disjoint `families` of analysis IDs. Every computed p-value must belong to a family. Holm retains the full declared family size, treating unexecuted members conservatively as p=1 internally while exposing their p-values as null and status as `not_tested`. No unexecuted test is called passed. `none` needs an explicit scientific justification; a single selected discovery among many unrecorded scans is not a single-test family.

Choose validation appropriate to the design: independent replication, held-out units, influence, heterogeneity, diagnostic plots, negative controls, timing/window sensitivity, falsification or randomized contrasts. Do not insist that every method use the same validation. Preserve the strongest alternative explanation, observations that contradict the favored mechanism and negative/unstable results. `execution_summary` does not state whether the scientific question or delivery requirements were satisfied.

For a priority mechanism, explain the current preference, the strongest plausible competing explanation and what observation could change the judgment. Use existing evidence when adequate; execute a further check when its likely decision value justifies the work and available measurements resolve it. Retain actual results, support and exceptions, including partial exposure or outcome coverage. If observations fit both explanations or the decisive signal is unavailable, state what remains unresolved while preserving the engineering interpretation that is justified. Suggest a discriminating follow-up when useful. A proxy-based result supports only the proxy's measured scope unless its relationship to the target endpoint is independently established.

## Report executed results

In the applicable result section, show the comparison actually run and describe what it establishes for the stated population, units and endpoint. Report failures or non-discriminating checks when they affect the conclusion. A supported descriptive finding can still answer part of an effect question that remains unidentified. Select a figure or compact table when it makes the result easier to judge.

| Executed analysis | Main result to show |
|---|---|
| Adjusted association | Coefficient magnitudes and units by recording, disagreement and the meaningful limitations of the adjustment. |
| Lagged prediction | Changes in held-out MSE relative to the baseline by recording. Present temporal and independent-unit holdouts separately and keep worse, failed or ineligible cases visible. Include the nominal lag and its limited physical interpretation. |
| Paired contrast | Paired values or differences, independent pair count and direction of comparison. For an identified treatment effect, state the actual design, effect and uncertainty supplied by the analysis. Explain what remains unidentifiable or imprecise when those conditions are unmet. |

`tools/plot_results.py --causal` draws supported outputs from an existing result artifact. Its figure inventory links to the plotted entries. Use those links to check what entered the figure and write the adjacent interpretation. Preserve attempted settings, excluded rows and complete execution history with the linked results. Describe planned measurements as follow-up actions.

## Extension and sources

Implement a new backend as a callable returning claim type, configuration, per-recording/unit diagnostics, included/excluded rows, assumptions, scope, uncertainty limits and failed results. Register it explicitly. Add positive, null, confounded, missing, ill-conditioned and incompatible-design tests appropriate to that method. Do not install optional packages or change the user's environment silently.

The CLI records actual interpreter/dependency versions, request/data/tool hashes and argv. JSON parsing uses the exact bytes whose hash was checked, followed by input-change checks. Keep the adapter, variable-selection decisions and full commands with the run as well.

Primary methodological/API references, consulted 2026-10-26:

- NumPy least squares and rank: https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html
- Temporal and grouped validation: https://scikit-learn.org/stable/modules/cross_validation.html
- Paired randomization semantics: https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html
- Holm multiple testing: https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html

These sources support method definitions, not the validity of any particular recording or causal conclusion. The bundled implementations do not require scikit-learn, SciPy or statsmodels.
