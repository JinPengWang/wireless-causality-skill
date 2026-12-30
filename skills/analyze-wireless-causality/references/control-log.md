# Control event tables

Use this optional adapter when each selected row records one identifiable stage of a decision opportunity. Review the event dictionary, action pairing and clock basis first. For [state samples](state-contrasts.md), use descriptive contrasts. For free text, inferred triggers, counter wraps or uncertain action IDs, use a reviewed run-specific adapter or leave the relevant marks open. See [adaptive control diagnosis](adaptive-control-diagnosis.md) for interpreting delays and alternatives.

## Run

Copy the [request template](../assets/control_log_request.template.json) into the run directory. Replace placeholders, remove unsupported codes and omit budgets without a specified basis. Supply the original tables read-only. Run once for timing, review cues and the supporting marks in one JSON file.

```text
python -B "<skill_root>/tools/control_log.py" --request logs/control_log_request.json --diagnose --output logs/control_results.json
```

To inspect a normalized episode table first, omit `--diagnose` and choose a separate data file. That file can be hashed into the [control request](../assets/control_request.template.json) and passed to [control_response.py](../tools/control_response.py). The Python function `control_log.build(request, base=None)` returns the same data schema in memory. The CLI also records the request file and tool hashes.

## Map one or more sources

- Each `sources` entry names a CSV, TSV or XLSX `path`. An optional lowercase `sha256` pins its bytes. Use `sheet` for a multi-sheet workbook and `header_row` for a header below row 1. Table and [field_profile](field-semantics.md) paths resolve from the request directory, or from `base` in Python (default working directory). Profile references resolve from the profile directory.
- Optional `where` maps exact headers to allowed values. CSV and TSV values are strings. Excel numbers, text and booleans retain their types. A profile uses `{"path":"fields.json","sha256":"…"}` and masks declared missing values before selection. Verify any unmapped columns and the actual applicability of the field definitions.
- Map distinct exact headers under `columns`. The tuple `unit_id`, `episode_id`, `control` must already identify the same opportunity across sources. Split repeated attempts. Use the same unit and episode for simultaneous controls. No nearest-time pairing, sorting assumption or deduplication is applied.
- `event` identifies a recorded code. Map each reviewed code directly in `stage_map` and cite the dictionary version, locator, timing and pairing basis in `mapping_basis`. The template lists the supported stages. Standard stage names are reserved for their own meaning. Save a first state report as `reported`. Use `effective` only for a record that bounds application at the target. A decision, report, acknowledgement of receipt or subsequent recovery alone cannot establish application.
- Identity and code cells accept exact text or whole Excel numbers below 2⁵³ in magnitude. The latter use integer text as the lookup key. Keep identifiers with leading zeroes as text. Mixed text and numeric encodings of a matching identifier or clock, or of the same mapped event within one table selection, are ambiguous.
- Supply either `clock_id` on the source or `columns.clock_id`. Use a common identifier only for a verified shared origin and rate. Keep independent clocks separate. The analyzer can still use same-clock subintervals.
- Set `time_unit` to `s`, `ms`, `us` or `ns`. For a point time use `columns.time` and a nonnegative numeric `uncertainty` in the same unit. The interval is [time − uncertainty, time + uncertainty]. For explicit bounds replace `time` by `time_lo` and `time_hi`. Optional uncertainty widens both endpoints. Include observation, synchronization and rounding errors once. Use a local numeric origin when possible. The adapter converts endpoints to seconds and rounds outward if needed for JSON precision.
- Optional `budgets` uses the exact control value as key. The supported limits in seconds cover eligibility to decision (`decision`), decision to application (`actuation`) and eligibility to application (`response`). Supply a `basis` for each. Use a separate request if the governing policy changes for that control. A service `deadline` has its own observed time coordinate.

## Check the result

The first entries of `sources` follow request order. Each `kind=control_log` records the table hash, selection, mapping, parsed request hash and row accounting. Check `scanned_rows`, `selected_rows`, `mapped_rows`, `invalid_rows` and `unmapped_rows`. The last two arrays explain selected records excluded from the marks. Their lengths plus `mapped_rows` equal `selected_rows`. Each retained mark cites the zero-based source index and one-based XLSX row or CSV/TSV record, counting the header. Keep the request and hashed profiles and references available for replay.

Only observed marks enter `episodes` or `control_responses`. Review `missing_mark`, `different_clocks`, `sequence_conflicts` and the case-specific cues before interpreting a limit. A missing stage leaves execution unknown. This adapter never creates `unseen_through`. Verified uninterrupted follow-up can be documented separately with the [reviewed episode format](adaptive-control-diagnosis.md#optional-timing-calculation).

Overlapping selections of the same record and repeated stages within one opportunity stop the build, including a duplicate with an invalid timestamp. Reconcile those records before retrying. An empty usable selection also stops the build. Hash checks document file integrity. The investigator remains responsible for the event meanings, clock alignment, coverage, policy applicability and causal interpretation.
