# Performance excursions

Use this optional workflow for a dip, spike or slow recovery. A single field question or simple descriptive request can stop after the needed measurement. Use reviewed adapters for any protocol or capture format.

## Profile the observed excursions

1. Declare one outcome and its layer, unit, direction of deterioration and independent recording or pair. Prefer the measured endpoint that answers the question. If using an air-side proxy, name it in the report and in the measurement definition. Choose the grid using the [time and support contract](metrics-and-time.md). Choose a supplied requirement or a justified exploratory threshold, minimum duration and recovery hold. If a threshold cannot be justified, use the distribution and observed time directly. For recording-specific reference levels, use a reviewed normalized outcome on a common scale or run separate requests. Preserve the absolute outcome and identify how the reference was computed.
2. Build reviewed windows using [the window mapping](tool-contracts.md#window-mapping-v1). Save the request below as `logs/excursion_request.json` beside its normalized window artifact and fill in the fields. Choose the same metric, direction and recordings for follow-up plots. Omit `run_ids` to use all recordings for that metric and direction.

```json
{
  "schema_version": 1,
  "data": {"path": "windows.json", "sha256": "<normalized-window-sha256>"},
  "metric": "<normalized-metric>",
  "direction": "<normalized-direction>",
  "run_ids": ["<recording-id>"],
  "threshold": null,
  "threshold_basis": "<requirement or exploratory reference and scope>",
  "bad_direction": "below",
  "min_duration_s": null,
  "recovery_hold_s": null
}
```

```text
python -B "<skill_root>/tools/profile_excursions.py" --request logs/excursion_request.json --output logs/excursions.json
```

The result gives duration-weighted P10, median and P90, assessed and unassessable time, and time beyond threshold within each supplied span. A crossing can be shorter than the minimum for a qualified excursion. Equality is on the acceptable side. Each qualified event has an observed duration and an integrated gap from the threshold. If `onset_observed` or `end_observed` is false, the recorded duration covers the observed fragment and gives a lower bound at the window resolution. Observing a return bin and confirming sustained recovery are separate. Only `recovery_status: observed` supplies a confirmed recovery time. Use the follow-up endpoint and stop reason for censored or interrupted cases. Turning the integrated gap into a quantity lost needs a justified rate and reference. When registering an integrated value as a numeric claim, declare composite units absent from the verifier's built-in registry under `numeric_claims.units` using the [evidence contract](evidence-claims.md).

The profile requires a value and 100% normalized window time support. Unknown intervals break continuity. For event metrics check capture completeness and observation counts separately from time support. The tool verifies the normalized file and its registered source hashes. A row-level source path locates evidence and does not itself verify a hash.

## Add only the comparisons the data support

- If verified counterparts and conditions are available, compare on the declared common cells with [comparisons and events](comparison-and-events.md). Encode the fixed peer, relevant topology and scenario in reviewed condition definitions, and preserve the pair ID for the independent unit. Use the same support across groups or state the differences. A useful decision table can show absolute performance and change against a valid comparable baseline side by side, with units, independent pair count and any reversal. Use relative changes for meaningful ratio scales and a positive, supported baseline. The bundled `compare_runs.py` contrasts run means. A contrast of P10, duration or deficit needs its own summary and pairing calculation on the declared support.
- If a verified external marker and clock mapping are available, use [event-relative analysis](end-to-end-investigation.md#use-events-as-observations-not-automatic-interventions) on eligible signals. Declare anchor provenance, timing uncertainty and actual pre/post support. With unknown timing or no anchor, use source-relative results. Claim a lag relative to an external event only when the marker, clocks and threshold transition support it.
- For mechanisms, run a check that can distinguish a named explanation using available independent signals. Seek an eligible case where the prediction fails, such as high retry burden with stable independently measured delivery under comparable conditions. Include the eligibility, candidate count, selection rule and exact source locations in the log. If the data cannot distinguish explanations, name the unresolved alternatives and the next check that could separate them. Use the [Wi-Fi reference](wifi-analysis.md#retries-and-sequence-spaces) only when frame data and the question warrant it.

## Select visuals and deliver

Use a distribution or compact coverage-and-effect table to show how widespread the difference is. Then choose a trace that explains onset, severity or recovery. Within the requested cohort the profile picks an event nearest the median integrated gap among events with observed onset and confirmed recovery. Select a narrower cohort when differences across conditions affect what is representative. If all qualified events are incomplete, the tool selects an observed excerpt and records that scope. It can also select a recording with full window time support and no crossing in the same declared pair and condition and with equal span duration. That comparator illustrates the threshold pattern. Use a separate candidate-specific check to identify a mechanism counterexample. A gap-limited trace can illustrate a measurement limit.

For selected recording IDs use the entire supplied time axis so the lead-in, gaps and last observation remain visible. The dashed line represents the declared threshold. It can be omitted when showing the absolute outcome on a separate scale. Use a fresh output directory for each plot invocation.

```text
python -B "<skill_root>/tools/plot_windows.py" --windows logs/windows.json --mode timeline --metric "<metric>" --direction "<direction>" --run-id "<recording-id>" --min-coverage 1 --threshold <threshold> --output-dir results/excursion-traces
```

Use `--mode distribution` on the eligible cohort for an overview, omit `--threshold`, and repeat `--run-id` when restricting the cohort. Check each selected figure against its recording IDs, source-window hash and actual marks. Record executed steps and available, partial or unavailable results in the run manifest. Retain the profile, selected figures and any paired or event-relative output actually used.

Lead the reader edition with the measured difference and its scope. Put the decisive figure or table next to a short reading of its values, time support and relevant exception. State what the comparison changes about the diagnosis and, when asked, the next check. Keep full candidate lists, source rows and verification in the companion using the existing [report design](report-design.md) and `claim_index: sidecar`. A short answer can stop at the observed result and the applicable limit.
