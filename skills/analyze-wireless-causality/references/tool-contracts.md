# Tool contracts

> **TL;DR:** Keep runs in a fresh external `run_root`, prefer `awc.py` for scaffolding/hashing/verification, and set `"path_base": "request_dir"` in new requests for uniform relative path resolution. Run `python -B "<skill_root>/tools/run_tests.py" --suite fast|slow|all` for regressions.

For new runs, use a fresh `run_root` outside `skill_root` and skill-discovery directories. Keep reusable source tools in `<skill_root>/tools/`; store run-specific adapters/reproduction scripts in `<run_root>/tools/`, settings/intermediates in `<run_root>/logs/`, and selected outputs in `<run_root>/results/`. Keep private/runtime files out of source-control commits unless intentionally published or generalized. Preserve the existing live installation connection and historical paths; this convention does not migrate old runs.

Use the task-selected Python interpreter (3.9 or newer). Core runtime dependencies are in `tools/requirements.txt` (`numpy`, `openpyxl`, `matplotlib`, `Pillow`). Before processing large inputs, run `awc.py doctor` or `check_environment.py` with repeatable `--require` choices (`workbook`, `images`, `parquet`, `statistics`, `plots`, `html`, `snapshot`, `browser`, `pdf`). A missing required prerequisite returns exit 1. The PDF capability checks `websocket-client` discovery and an existing Chromium executable (respecting `CHROME_BIN` / `CHROMIUM_BIN` / `BROWSER_BIN`). Launch and rendered output have their own checks.

## Working directory and path bases

Set cwd to `run_root`; invoke reusable scripts by absolute path with `python -B "<skill_root>/tools/<tool>.py"`. Templates and reusable tool names in these references are relative to `skill_root`; command arguments `logs/...` and `results/...` are relative to cwd. Resolve task-provided paths once, record both roots and actual commands with the run, and keep raw-input paths absolute. All path helpers normalize via `common.canonical_path` to eliminate Windows 8.3 short-path (`USER~1`) vs long-path drift.

**Recommended uniform convention:** In new `build_windows.py` and `quality_profile.py` requests, explicitly set `"path_base": "request_dir"` (default remains `"cwd"` for v1 backward compatibility). All newer tools (`diff_counters.py`, `align_clocks.py`, `extract_log_table.py`, `control_log.py`, `state_contrasts.py`, `field_semantics.py`, `event_analysis.py`, `causal_analysis.py`) already resolve internal paths relative to the request file's parent directory:

| Reference | Path base |
|---|---|
| CLI `--request`, `--ledger`, `--output`, `--presentation`, `--theme` | cwd, unless absolute |
| `build_windows` / `quality_profile` `sources[].path` & `field_profile.path` | `request_dir` when `"path_base": "request_dir"` is set (recommended); otherwise legacy `cwd`, unless absolute |
| Preprocessing primitives (`diff_counters`, `align_clocks`, `extract_log_table`) | Request file's parent (`"path_base": "request_dir"` default; supports `"cwd"`) |
| Control log and state contrast table or profile paths | Request file's parent, references inside the profile use its parent |
| Event/causal/control request `data.path` | Request file's parent |
| Event/causal/control normalized-data `sources[].path` | Normalized data file's parent |
| Numeric claim bundle `artifacts.*.path` | Request file's parent; the ledger's parent for an embedded bundle |
| Reader-edition request hashed artifact descriptors | Request file's parent; source-manifest links stay relative to their HTML |
| Field semantics request `source.path`, `profile.path` | Request file's parent; definition-reference paths are relative to the profile |
| Ledger evidence, figures and provenance `path` | Ledger's parent |

Do not rewrite historical requests to a different path base. Regression fixtures use unique system temporary directories (`tempfile`; configurable through the interpreter's temporary-directory environment) and retain their cleanup bounds, so tests need not write into the installed source. `-B` prevents source bytecode writes; this convention does not set OS permissions or make historical run scripts portable.

## Implemented tools

| Tool | Input | Output and scope |
|---|---|---|
| awc.py | unified CLI subcommands: `doctor`, `init-run`, `lock-hashes`, `draft-ledger`, `verify-all` | environment + tree hygiene check, isolated run scaffolding, safe SHA256 locking, v3 ledger provenance drafting (zero fabricated claims) and end-to-end verification |
| check_environment.py | optional expected interpreter prefix, repeatable required capability (`workbook`, `images`, `parquet`, `statistics`, `plots`, `html`, `snapshot`, `browser`, `pdf`), optional explicit browser | interpreter, prerequisite discovery and dependency versions; no mutation |
| audit_workbooks.py | explicit XLSX paths; optional sheet/header row/sample limit | streaming profiles, missingness, examples and hashes; no semantic inference |
| diff_counters.py | declarative counter-diff request (`assets/counter_diff_request.template.json`) | interval-delta CSV + audit JSON with explicit 8/16/32/64-bit wrap or reset-as-missing diagnostics, gap/reversal tracking and source-row bounds |
| align_clocks.py | declarative linear clock-transform request (`assets/clock_align_request.template.json`) | common-clock CSV with `Decimal`-computed outward-rounded `[aligned_time_lo_s, aligned_time_hi_s]` uncertainty bounds + audit JSON; never auto-fits offsets |
| extract_log_table.py | declarative regex log-extraction request (`assets/log_extract_request.template.json`) | line-numbered CSV from firmware/serial/Hilog text logs (supports `mm_ss_s`, `hh_mm_ss`, `hex_int`, custom encodings) + coverage/error audit JSON |
| field_semantics.py | explicit table (`.xlsx`, `.csv`, `.tsv`, `.jsonl`, `.ndjson`, optional `.parquet`, optional `encoding`) and hashed field-definition profile | source-backed declared meanings, exact alias binding, availability, unresolved aspects and unmapped columns; no semantic certification or conversion |
| quality_profile.py | explicit table/time mapping (optional `path_base`, `encoding`), optional identity/key columns and bounded diagnostic settings | source-row examples, time-order issues, duplicate candidates, occupied-bin density and conditional forward gaps; no repair or missing-cause inference |
| build_windows.py | versioned JSON mapping (optional `path_base`, `encoding`, `compact_source_rows`, `--compact-json`) | normalized windows with metadata, coverage and source rows (plain or compressed closed ranges) |
| compare_runs.py | normalized window JSON; optional reference | duration-weighted or pooled-count per-run summaries (exact $O(N)$ prefix-sum quantiles) and equal-pair contrasts |
| detect_events.py | one selected series, threshold policy, optional `--allow-partial-coverage` | excursions, integrated deficit and onset/recovery censoring (strict full-coverage continuity by default) |
| profile_excursions.py | [excursion request](performance-excursions.md#profile-the-observed-excursions) with hashed normalized windows and explicit threshold policy | recording-level quantiles, assessed time, excursions and example locators |
| plot_windows.py | normalized windows, mode, optional exact metric/direction/recording filters, timeline threshold, shared theme and labels | ECDF or separate-run traces, with shown recording IDs and image hashes |
| plot_results.py | an existing comparison or causal result, optional shared theme and English or Chinese labels | PNG plots of supported results and a `figures.json` inventory with status and source locations |
| wifi_frames.py | normalized JSON request | compressed BA decoding, observed retry chains or rate proxy |
| causal_analysis.py | explicit variables, units, controls, design and normalized records | `adjusted_association`, `lagged_prediction`, `paired_contrast` (exact 2–16 pairs or explicit Monte Carlo >16 pairs), `binned_nonlinear_association`, `binary_outcome_association`; attempts, diagnostics, influence and test-family results |
| event_analysis.py | normalized interval means plus mapped anchors/signals | cross-layer event summaries, timing bounds and censoring; no automatic clock fitting |
| control_log.py | [mapped event tables](control-log.md) (optional `encoding`) | audited normalized control marks, optional direct timing and review with `--diagnose` |
| control_diagnosis.py (library) | control responses | per-stage deadline and policy evidence, contradictory episodes and follow-up checks |
| state_contrasts.py | [periodic state and outcome table](state-contrasts.md) (optional `encoding`, `followup_steps`, `recovery_hold_steps`) | condition-specific transitions, single-step & multi-step censored follow-up, sustained recovery, exceptions and same-state comparisons |
| control_response.py | [reviewed control episodes](adaptive-control-diagnosis.md#optional-timing-calculation), optional stage budgets and verified follow-up | signed duration bounds, policy comparisons and business deadline margins. Descriptive evidence only. |
| verify_claims.py | hashed artifacts, exact value locators, unit contracts and expressions; optional verification basis | atomic numerical checks, observed expression-operation coverage and separately declared source depth; no upstream semantic certification |
| evidence_model.py | v2/v3 ledger and artifacts | presentation-independent integrity, claim and completion checks |
| review_records.py (library) | ledger, optional actual presentation | optional record-reference/state checks and advisory reuse cues; substantive support remains a reviewer judgment |
| snapshot_report.py | validated ledger, fresh package directory, optional exact historical renderer source root, optional `--redact-paths` | immutable ledger/artifact/source package and path/hash mapping (optionally stripping host absolute paths while keeping portable offline re-export); instructions saved as skill_instructions.md in new packages; no recalculation or refresh of historical claims |
| reexport_report.py / packaged reexport.py | trusted frozen package, current selected Python, fresh external output directory | hash-checked re-export from relative packaged resources; retains previous reports and audit sidecars |
| diagnostic_benchmark.py | fresh external output directory | fixed blinded case inputs, deterministic reference calculations, hashes and an unfilled independent-review template |
| write_report.py | validated ledger, optional presentation/table configuration and shared theme | JSON model or localized Markdown/offline HTML. Presentation v3 selects result sections with a linked full audit. |
| check_report_layout.py | generated HTML, fresh check output, optional existing browser/previews/PDF | static/DOM layout checks and optional PDF export; actual visual review remains separately recorded |
| check_reader_edition.py | hashed new-reader request, v2 or v3 presentation, HTML and audit, optional frozen standard companion | edition binding, declared content coverage checks, review cues and explicit portability scope. Review layout and scientific support separately. |
| run_tests.py | `--suite fast|slow|all [-v]` | isolated temporary-directory execution of all regression test files with per-file timing summary |

Supported tabular input formats in `common.table_rows`: `.xlsx`, `.csv`, `.tsv`, `.jsonl`/`.ndjson`, and optional `.parquet` (when `pyarrow` is installed). Text-based tables accept explicit `encoding` (default `utf-8-sig`; specify `"gb18030"` or `"gbk"` for Chinese instrument exports). Automatic heuristic clock fitting, silent rollover guessing, exact A-MPDU reconstruction, automatic BA matching, and Tigramite execution remain **explicitly out of scope**; use declarative adapters/primitives or record an unavailable capability.

Workbook audit `mode` records requested full/sample scope, not success. Inspect sheet, workbook and top-level execution `status` (`completed`, `partial`, `failed`) and scan boundaries. Read issues remain in JSON with scanned data; any such issue makes the CLI nonzero. Explicit row-limited sampling is a completed sample when no read error occurs, with full-scan completion reported separately.

XLSX tools stream the actual worksheet rows. The audit preserves the exporter’s `declared_rows` and `declared_columns` as metadata and lists axes where scanned data exceed those bounds in `scan.scanned_data_beyond_declared_bounds`. An empty list describes only the scanned portion. A header-only table is valid; a sheet with no usable header fails. Empty formatting beyond the table is ignored, trailing missing values remain null, and a populated cell beyond the named headers raises a read error at its physical row.

## Optional mapped-source quality profile

For both quality `source` and window `sources[i]`, optional `field_profile` takes a reviewed `path` and `sha256`. Use the same profile for the same export. See [field semantic adaptation](field-semantics.md) for exact binding and missing-code handling. Inspect `scanned_rows`, `selected_rows`, binding coverage and valid time or metric rows. Units, roles, conversions and applicability still require review.

Use text filter values for CSV/TSV, and reserve `sheet` for workbooks. XLSX Boolean and numeric filters are distinct. Incompatible types can fail even when a complete event exposure was declared. A valid zero-match filter still requires checking eligibility before interpreting zero events.

For a definition/profile-to-table check before choosing calculations, see [field semantic adaptation](field-semantics.md). It uses the same table reader and preserves blank, zero and explicitly declared sentinels. A profile is optional for direct field questions and does not automatically create a window mapping or establish units, clocks or cross-source equivalence.

Use only after reviewing field meanings. Example request (paths follow cwd as in `build_windows`; use absolute raw paths):

```json
{
  "schema_version": 1,
  "source": {"path": "<absolute-table-path>", "header_row": 1},
  "time": {"column": "clock_ms", "scale": 0.001, "origin": 0},
  "identity_columns": ["device"],
  "key_columns": ["record_id"],
  "density_window_s": 1,
  "gap_threshold_s": 2,
  "max_examples": 20
}
```

Run `python -B "<skill_root>/tools/quality_profile.py" --request logs/quality_request.json --output logs/quality_profile.json`. `source` optionally accepts `sheet` and exact `where` filters. Missing mapped headers fail before filtering. Time is `raw * scale - origin`; no units are inferred. Empty `identity_columns` gives a source-level profile. Blank identities are counted separately rather than pooled into a device. Key equality is type-sensitive within each identity; the adapter must define whether a repeated key represents a duplicate, retransmission or legitimate reuse.

Density lists occupied half-open bins of selected valid-time observations. Omitted bins have no such records; this is not measured zero throughput, loss or proof of capture failure. Gaps are consecutive observed timestamp differences strictly above the configured threshold, assessed only with valid nondecreasing timestamps in the group. There is no inference about leading/trailing exposure. Time reversals/invalid times make the group's complete gap assessment unavailable. Example lists are capped, but counts remain exact. Duplicate counts are unavailable without key columns. The tool never removes observations or changes window aggregation.

Density and measurement windows share the same decimal-boundary normalization. For example, with a width of 0.1 s, a timestamp of 0.3 s belongs to bin 3 in both tools.

`max_groups` (default 10000), `max_keys` (100000) and `max_bins` (100000) bound retained state globally; exceeding them fails explicitly. Narrow the source/filter, coarsen the density window or choose a justified budget. These limits and thresholds are runtime choices, not radio constants. No automatic distinction between traffic reduction, capture omission, export filtering and acquisition termination is claimed.

## Window mapping v1

Top-level keys: schema_version=1, window_s>0, sources (nonempty list), optional max_windows (positive integer; default 100000 output records). Decimal grid boundaries and exposure membership use the same floating-point normalization. Exposure is half-open [start,end); events normalized onto the end are rejected, never silently dropped. Header mappings are checked before filtering, including empty sources.

Each source has path, optional sheet/header_row, optional `where` mapping exact header names to eligible value lists, metadata, time and metrics. Metadata requires run_id, entity, direction, condition and pair_id. These are explicit strings; unknown/unpaired values permit descriptive work but do not establish matched comparisons. Condition IDs must refer to reviewed covariate definitions in the run manifest.

Time requires start-column name, positive scale to seconds, numeric origin in seconds, and split_policy (`reject` or `uniform`). Normalization is `raw_time * scale - origin`. Add an end-column for interval rows. Event rows instead require an observation_interval in normalized seconds and a capture_complete boolean. A declared interval describes observation exposure, not proof of loss-free capture.

Metrics require name, unit, kind, scale and a nonempty definition. Optional measurement_id declares reviewed semantic equivalence across sources; normalized unit and aggregation family must still agree. With an explicit ID, interval amounts and event sums/counts can share an exposure-rate contract, and ratios/event means/fractions can share a pooled-observation contract when their populations and denominators really agree. Duration means remain distinct. Without an ID, the raw kind must also match. Without it, the definition must match. Optional min_observations counts valid source records; min_denominator applies only to ratios or observation means. Defaults are zero; choose scientifically justified thresholds in the run configuration. Use a column for a value, or numerator/denominator columns for ratio. Optional value_map normalizes declared string categories to numeric values; unknown strings remain missing and are counted.

- interval_mean: duration-weighted average, multiplied by scale.
- interval_amount: interval amounts distributed across time and divided by observed seconds, then multiplied by scale. For received bytes to Mbps, scale=8e-6.
- ratio: sum of allocated numerator counts / sum of allocated denominator counts, multiplied by scale. Requires 0<=numerator<=denominator; zero denominator remains missing.
- event_mean / event_fraction: observation-weighted mean; fractions require explicit normalized 0/1 values. These are not time-weighted PHY rate estimates unless the population/weighting justifies that interpretation.
- event_count / event_sum: observations or summed values per declared exposure second, multiplied by scale. Empty windows become zero only when capture_complete is explicitly true; otherwise they remain unavailable. Header-only or filter-empty event populations are supported. If any selected event_sum amount is invalid, its window total stays unknown even for a complete capture. Event means/fractions describe only valid observations and expose excluded counts/rows; inspect potential selection bias.

Overlapping or unsorted interval rows are rejected. Split crossings are rejected unless uniform allocation is explicitly enabled. The tool preserves missing windows, aggregation numerators/denominators, scale, valid/invalid observation counts, invalid-source-row lists, a support status and exact valid source row lists. Normalized windows require definitions and finite times/values; downstream tools validate metadata, nonoverlap and agreement with stored aggregation primitives. Per-run means pool the counts for ratio and observation-mean metrics; time-weighted quantiles describe the distribution across valid time. A window value covers its valid exposure; coverage filtering must be explicit. Field absence is not zero. Multiple sources for the same run/metric require explicit reconciliation rather than silent summation.

## Wi-Fi primitive requests

`decode_compressed_ba`: operation, start_seq, wire_hex (octets in wire order), bitmap_bits (64 or 256), observed_sequences. Caller must establish compressed single-TID variant and correct transmission context. Returned zero-bit states mean not acknowledged in this bitmap, not proven final failures.

`observed_retry_chains`: operation, max_gap_s, frames. Each normalized frame requires capture_id, transmitter, receiver, tid, seq, fragment, time_s, retry (0/1) and source_row. Include interface/channel/link in capture_id when relevant. Unknown identity fields must stop reconstruction. Time must be ordered within each capture. Output preserves censoring and possible duplicate observations; no configured retry-limit estimate is returned.

`effective_rate_proxy`: operation, rate_mbps, failures, attempts. Inputs must already share the declared population/window and rate weighting. No PER is inferred from retry flags.

## Investigation and delivery interfaces

Use these numerical interfaces when they answer the current question. A reasoned qualitative engineering judgment can use existing observations and system knowledge without invoking a backend or creating an empty calculation request. The existing ledger and report interfaces already accept qualitative candidates; preserve their actual evidence and distinguish inference from observation. No schema or tool execution count certifies the usefulness of a diagnosis.

See [causal-investigation.md](causal-investigation.md) for the normalized record schema, controls/independent units, the implemented method registry, exact randomized-pair scope, validation, fallback and multiplicity contracts. See [end-to-end-investigation.md](end-to-end-investigation.md) for path-layer capabilities and the configured event interface. These backends do not impose a universal grid or infer interventions from filenames.

See [evidence-claims.md](evidence-claims.md) for atomic numeric claims, table/JSON locators, expression/unit rules, v3 assessment/provenance fields, legacy v2 support and separate report exporters. Evidence hashes, calculation checks and semantic/causal review have distinct meanings. Images are optional; if included they still require integrity and readability checks. New work uses ledger schema_version=3. Existing v2 reports remain readable with numerical verification explicitly not performed.

See [report-design.md](report-design.md) for presentation v3 result sections, grouped evidence references through `claim_index: sidecar`, visual IDs, per-visual readings, table formatting and layout review. The layout command accepts repeatable `--companion` paths for an artifact inventory. Browser rendering uses an existing Chromium executable and optional websocket-client.

Use a fresh `--output-dir` for each `plot_windows.py` or `plot_results.py` invocation. Both stage their images before publication, reject existing destinations and write `figures.json` after the images. Run one `plot_results.py` invocation per existing result file. Use `--comparison` for output from `compare_runs.py` or `--causal` for output from `causal_analysis.py`. The optional `--language` supports `en` and `zh-CN` and `--theme` accepts shared theme overrides. Inspect the `figures.json` status and source pointers before placing an output figure into the ledger. This tool visualizes recorded results and does not perform inference.

Run all regression cases cleanly via `python -B "<skill_root>/tools/run_tests.py" --suite all` (or `--suite fast` for sub-minute iteration), or from `run_root` with `python -B -m unittest discover -s "<skill_root>/tools" -p "test_*.py"`. A platform-denied hardlink integration test is reported as skipped, not passed. Keep runtime artifacts out of commits and do not claim a test ran merely because a planned check appears in a template.

## Extension acceptance

Justify reusable changes from task needs, system/measurement principles and the affected software contract before consulting evaluation answers. Keep run-specific mappings, thresholds and patterns outside the skill. Production tools consume explicit authorized inputs; evaluation preparers may read benchmark resources for maintenance, but diagnosis must not automatically consult those resources. Known regression fixtures and renamed variants are not independent held-out evidence. Use the [maintenance separation rules](../benchmarks/README.md#evaluation-separation) for evaluation work.

Add executable tests for changed semantics, not tests that merely mirror code. Include a different file/schema naming pattern and different units/durations. Check empty/missing data, unmatched identities, duplicate timestamps, overlapping intervals, counter resets when implemented, partial capture, wrong direction, no valid denominator and evidence-file changes. Separate implementation status from proposed methods.
