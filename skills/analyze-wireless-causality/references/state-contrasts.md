# When the log contains readings instead of decisions

> **TL;DR:** Run `python -B "<skill_root>/tools/state_contrasts.py" --request logs/state_request.json --output logs/contrasts.json` to compare held vs changed control states around threshold crossings; add `"followup_steps": k` (and optional `"recovery_hold_steps"`) when actuation or recovery spans multiple periodic reports.

Use `state_contrasts.py` when a continuous periodic export has a measured outcome and one or more reported states on the same rows. It finds exceptions to simple explanations such as “recovery always requires a change” or “every change restores service”. Each result concerns the selected reports. Hidden transitions, mismatched clocks, selection bias and different underlying disturbances can all change the explanation.

## Prepare one source

Copy the [mapping](../assets/state_contrasts.template.json) to the run. Table and optional `source.field_profile` paths are relative to the request. Profile reference paths use the profile directory. Use a CSV, TSV, XLSX, JSONL or Parquet source with optional `sheet`, `header_row` and `encoding` (e.g. `"gb18030"`). Preserve all relevant rows in time order. Do not remove missing measurements or omit rows between reports to make a continuous sequence.

- `series_columns` identify each continuous stream, including direction, target, connection and reset segment as needed. Interleaved series are allowed. Unknown series, resets within a series and duplicate times need explicit reconciliation. `condition_columns` are optional pre-existing operating conditions. A condition change ends local continuity. Do not stratify by a consequence of the action.
- `time.scale` converts the source timestamp to seconds. Declare a positive `max_gap_s` justified by acquisition timing and the question. A gap equal to the limit is accepted. Use a local origin if precision matters. `decimal_time_s` retains extra precision where needed.
- Use reviewed state columns in `controls`. These are exact reported categories. A level code need not be ordinal. Declare any sentinel or rounding convention in the profile or verified upstream transform. Unbound placeholder labels such as `unknown` and `N/A` remain visible and unresolved. State missingness only limits paths that use the missing state.
- Define one `outcome` with unit, population, threshold, bad direction and threshold basis. Use `above` or `below` for strict comparisons. For an opportunity-based rate, map `exposure_column` to its eligible denominator when available. Nonpositive or unknown exposure breaks the sequence. If zero exposure is possible but unobservable, qualify the rate interpretation. Do not infer a policy trigger from this outcome threshold.
- When no useful threshold exists, use direct trace and same-setting comparisons. A new cut point is optional and must be labeled exploratory if selected from the data.
- Optional multi-step horizon: set `"followup_steps"` (positive integer, default `1`) and optional `"recovery_hold_steps"` (`1 <= recovery_hold_steps <= followup_steps`, default `1`) to track multi-cycle delayed actuation and sustained recovery after each onset. When `followup_steps > 1`, each onset retains its legacy 1-step `followup` plus `followup_window` (step trajectory, `first_recovery_step`, `sustained_recovery`, `first_control_change`, truncation reason and censoring) and top-level `horizon_summary`.

```text
python -B "<skill_root>/tools/state_contrasts.py" --request logs/state_request.json --output logs/contrasts.json
```

## Use contrasting observations to narrow the explanation

`onsets` retains a prior in-range record, the first adverse reading and the next reading if continuous. A new segment already adverse is left censored. Invalid times, outcomes, exposure or conditions break continuity. Check `breaks` and `n_left_censored_adverse`. Missing follow-up stays visible with its reason. The next reading can be back in range without sustained recovery. Check actual elapsed times and longer follow-up where material.

Inspect `state_contrasts` by condition and control. `held` means the three reports agree. `changed_by_onset` and `changed_by_followup` locate the interval containing a reported change. `reverted` and `changed_twice` need more observation to assess instability. Missing, unresolved and censored sequences remain separate. These counts may pool multiple series and overlapping observations. Inspect the original rows by zero-based `event_indices` into `onsets`.

`same_state_comparisons` retains only series and conditions that include both a hold and a single changed control starting from the same observed state vector. Reports must agree through onset, with complete state evidence in all three reports. Changes are split by control and target. `held` and `changes[].outcomes` contain lists of onset indices. Count shared holds only once. These are possible comparisons. Inspect baseline severity, elapsed times, workload, source composition and independent units before interpreting them.

| Observed exception | What to investigate |
|---|---|
| Back in range under a held state | Natural recovery, hidden actions, upstream load or another path. A visible change was unnecessary for this observed rebound. |
| Still adverse after a reported change | Application status, time available for effect, headroom, action direction or a different bottleneck. |
| Report changes by onset | A preceding action, a reaction to earlier unobserved trouble or a common disturbance. Seek an independent order or application mark. |
| Multiple controls change together | Look for an episode with only one change. Keep the combined explanation when evidence cannot separate them. |

Include the strongest available counterexample alongside the preferred explanation. Use [control event analysis](control-log.md) only when corresponding stages are identifiable. These two routes can coexist for distinct evidence about the same episode.
