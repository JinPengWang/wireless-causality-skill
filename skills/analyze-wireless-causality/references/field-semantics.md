# Field semantics before interpretation

Resolve the fields that matter to the question before aggregating or connecting them into a mechanism. For a single-field question, inspect the relevant source and answer directly; a profile file or new run is optional. For repeated or multi-field work, reuse an explicitly selected, reviewed definition profile. Keep private definitions, device/log versions and actual column mappings outside the reusable skill.

## What to resolve

Separate the field's recorded meaning from the inference made with it. Check its observer/entity, direction, layer, unit or encoding, kind, population and denominator, statistical interval, missing/reset behavior and transformation history where relevant. Distinguish report spacing, the interval summarized by a statistic, counter tick size and the later analysis grid. A requested print frequency does not establish the actual statistical interval. An ordinal level is not automatically physical power or throughput.

Use the applicable manual, initialization/configuration records or reviewed adapter as the definition source. Preserve the exact cell, source row, document section or configuration entry and its version limits. Inspect embedded figures when they contain definitions unavailable in cells. Explicitly distinguish an implemented definition, a requested logging change and an uncertain note. A source hash protects a particular document version; it does not prove applicability to the recording.

Aliases require an explicit equivalence decision. Similar spelling, suffixes or equal sample values do not establish equivalence. Preserve unknown direction, units, encodings and derivations. Explain what each uncertainty prevents: an unknown tick can prevent conversion to milliseconds while still allowing a scoped comparison of reported counter values. Continue useful qualitative reasoning within the known meaning; do not reject the entire investigation because one field is unresolved.

## Optional profile and binding check

The generic [profile template](../assets/field_semantics.template.json) is for definitions, not diagnosis rules. Replace the example and retain only relevant fields. Each definition includes:

- A stable `id`, explicit alternative `columns`, and source-backed `meaning`.
- `unit`, `kind`, `direction` and `time_support`: resolved text or JSON `null` for unknown. Use explicit not-applicable text for metadata fields.
- `limitations` and exact `references` into the hashed profile reference artifacts.
- Optional `role`, declared `missing_values` and a prose `derivation`. Derivations are not executed.

Keep distinct aggregation products in distinct profiles when their meanings change. Preserve their parent source and transformation: summing counts, averaging reported ratios and taking a last configuration value are different operations. A derived table is not an independent measurement source. Separate an upstream count definition from the scope of its grouped output.

Use `tools/field_semantics.py` when checking a provided profile against CSV, TSV or XLSX will save repeated work:

```json
{
  "schema_version": 1,
  "source": {"path": "../input/measurements.csv", "header_row": 1},
  "profile": {"path": "../profiles/selected.json", "sha256": "<profile-sha256>"}
}
```

Both paths resolve relative to this request. Reference artifact paths inside the profile resolve relative to the profile. For XLSX choose `sheet` explicitly when needed. Run from the investigation workspace:

```text
python -B "<skill_root>/tools/field_semantics.py" --request logs/semantics_request.json --output logs/field_semantics.json
```

The helper checks profile/reference hashes, binds exact declared names and scans the table with the existing validated reader. It reports per-field `observed`, `empty`, `missing` or `ambiguous` availability, observation/blank/declared-sentinel counts, a few source-row locators, unknown semantic aspects and unmapped columns. Multiple present aliases remain ambiguous even when their values happen to agree. Whitespace-only cells and nulls are blank; other sentinels require explicit, type-sensitive declarations. CSV/TSV cells are strings, so a missing code such as `-1` must be declared as `"-1"` for those sources; a typed XLSX numeric sentinel is different. Zero remains an observation unless that exact value/type is explicitly declared missing.

The output carries the provided meaning and limitations beside actual availability so the agent can use them together. `observed` means present nonblank/non-sentinel data, not valid units, a supported mechanism or verified capture completeness. Definition locators and scientific meaning still need review. The helper performs no conversion, formula evaluation, resampling, filling or cause classification, and does not automatically feed a profile into `build_windows.py`.

`source_rows` follows the shared table reader: XLSX worksheet row numbers and CSV/TSV logical record positions. A multiline delimited record can span several physical lines; do not relabel these positions as physical line ranges.

## Apply reviewed missing values to quality checks and windows

To use the same missing-value decisions for a calculation, add this optional member to the quality request's `source` or to each relevant window request's `sources[i]`.

```json
{
  "field_profile": {"path": "profiles/selected.json", "sha256": "<profile-sha256>"}
}
```

Select the original reviewed definition profile. The inspection result is a separate record. In these two calculation tools the profile and table paths resolve from the working directory, normally the run root. Reference paths still resolve from the profile directory. Both tools check the supplied hashes and protect the profile and reference files from output overwrite. Omitting `field_profile` leaves the source without declared missing codes. No profile is discovered automatically.

Each present alias must bind unambiguously, and at least one field must bind to the table. Check `absent_field_ids` for expected definitions with no matching header and `unmapped_columns` for headers outside the profile. Unmapped columns retain their ordinary treatment. You still specify the actual headers, event population, scale, time model and aggregation in the request. A profile supplies no automatic conversions or eligibility rules.

- Both tools classify a bound cell as `blank`, `declared_missing` or `observed` before applying `where`, value maps or numeric conversions. A code must match the parsed value and its exact type. A text `"0"`, an integer `0`, a floating-point `0.0` and a Boolean `false` are distinct for missing-code declarations. Check the parsed cell type when reviewing XLSX exports.
- Use nonempty lists of exact eligible values in `where`. CSV and TSV require strings. For XLSX eligibility, whole and fractional numbers share a numeric type, distinct from Boolean and text cells. A filter requesting a blank or matching a declared missing code on a bound column fails. A numeric filter for `1.0` can select `1`, so a missing code of either numeric type makes that filter ambiguous. A populated source with no compatible observed type for a non-null filter also fails. An absent category of a compatible type can still yield a valid empty event population. Review missing eligibility fields before interpreting zero events. Use `sheet` only for XLSX.
- Quality checks count missing identities separately and missing keys within groups. Missing times make a complete ordered-gap assessment unavailable for the affected group. In windows, a selected missing start or end stops the calculation at its source row. Missing metric values reduce valid support. A missing numerator or denominator excludes both ratio components for that record. Inspect `invalid_source_rows` before interpreting an event total.

Review the returned `source.field_profile` or `sources[i].field_profile` for the profile ID, digest, applicability, reference artifacts and exact column bindings. Each `bindings[header]` records the field ID, missing codes and coverage counts under `scanned` and `selected`. The latter covers rows passing `where` before identity, time and metric checks. Presence alone does not establish numerical validity.

Compare `scanned_rows` and `selected_rows` with quality's `valid_time_rows` or each window source's `valid_metric_rows` and `invalid_metric_rows`. Quality counts valid times only for records with complete declared identities. Windows count each selected source row once per metric before splitting and minimum-support checks. An omitted invalid count means zero. A valid input row can still leave a window without an estimate, for example when the pooled denominator is zero.

## Use the result for analysis

Choose feasible checks using both available observations and semantic prerequisites. An existing but empty column supplies no measurement. An unmapped column has no adopted meaning. Before computing a rate, delay or ratio, resolve the relevant units, interval and denominator, then declare the actual transformation in the existing window/adapter configuration. Keep unknown fields available for later review without assigning meanings from their names or the symptom.

Explain how the selected observations bear on supply, service, waiting, control or consequences using the [mechanism reference](mechanism-reasoning.md). Definition knowledge can justify interpretation; a dataset-specific association or preferred root cause does not belong in a field definition profile.
