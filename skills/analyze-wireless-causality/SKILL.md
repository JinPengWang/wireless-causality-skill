---
name: analyze-wireless-causality
description: >-
  Use when investigating wireless performance, adaptive control decisions, delayed or ineffective changes, audio interruptions, throughput dips, jitter, slow recovery, device differences or end-to-end bottlenecks across protocols and vendors. Also use for field interpretation, measurement comparisons, engineering diagnosis and supported intervention-effect questions.
---

# Wireless Performance Investigation

Turn a wireless performance question into a useful engineering explanation or the requested measurement answer. Combine observations, system mechanisms and context into a reasoned working judgment; run calculations only when they resolve a material question. Let the request determine scope, method and stopping point.

## 1. Match work to the request

| Requested analysis | Scope and stopping point |
|---|---|
| Explain a field or check a capability | Inspect source definition, encoding, units, values and coverage. Answer directly with source and uncertainty; workspace/ledger/report are optional. |
| Describe or compare measurements | Audit required inputs, establish comparable definitions and support, and report differences with uncertainty. |
| Explore for problems | Run the lightweight first pass (Stage 6). Retain ordinary runs and counterexamples; report honestly if no clear phenomenon is supported. |
| Diagnose a phenomenon | Give the most plausible process, priorities, strongest alternative and what would change the judgment (Stage 7; add Stage 8 calculations only if decisive). |
| Estimate an intervention effect | Define the estimand and assess identification first. If unidentifiable (`not_identified`), still deliver the supported engineering judgment or descriptive result. |

Choose delivery independently (concise answer, structured analysis, or formal report with Markdown/HTML/JSON/PDF). A descriptive formal report may have `findings: []`. Record `task`, `investigation.requested_scope`, `report_language` and `report_formats` in the manifest for retained runs.

### Engineering judgment rules

- Lead diagnoses with your current preferred explanation, why it fits better than the strongest alternative, and the priority next check.
- Distinguish **observed facts**, **engineering judgments** (“my current engineering judgment is…”), **working hypotheses** and **identified effects** in plain prose.
- A useful qualitative judgment does not require new arithmetic, statistical significance or an identified causal effect. Never invent certainty, force a ranking, or hide behind generic causal disclaimers.
- Reference [diagnostic reasoning](references/diagnostic-workflow.md) and [system mechanisms](references/mechanism-reasoning.md) as needed; neither mandates a fixed candidate count or backend.

## 2. Quick-start CLI (`awc`)

All reusable tools live in `<skill_root>/tools/` and require Python 3.9+ (`tools/requirements.txt`). Keep every run isolated in a fresh external `<run_root>` (`tools/`, `logs/`, `results/`). Use `awc.py` to eliminate repetitive boilerplate:

```text
# 1. Check runtime, dependencies (workbook/images/plots/parquet/pdf) & source-tree hygiene
python -B "<skill_root>/tools/awc.py" doctor --require workbook --require statistics --require plots --require images

# 2. Initialize a clean external run workspace and manifest
python -B "<skill_root>/tools/awc.py" init-run --run-dir "<run_root>" --question "..." --task diagnose --protocol sle --language zh-CN

# 3. Auto-fill / verify SHA256 hashes in any request or ledger (refuses drift unless --update)
python -B "<skill_root>/tools/awc.py" lock-hashes --file logs/window_request.json --in-place

# 4. Draft a v3 evidence ledger skeleton with provenance & artifact hashes (no invented claims)
python -B "<skill_root>/tools/awc.py" draft-ledger --run-dir "<run_root>" --output logs/evidence_ledger.draft.json

# 5. End-to-end verification (numeric claims + ledger + HTML layout + reader edition)
python -B "<skill_root>/tools/awc.py" verify-all --ledger logs/evidence_ledger.json --presentation logs/presentation.json --html results/diagnosis.html --audit results/diagnosis.audit.json --static-only
```

Set cwd to `run_root` and use absolute `<skill_root>` paths. Prefer `"path_base": "request_dir"` in new requests so all config-internal paths resolve consistently relative to the config file; see [path bases](references/tool-contracts.md#working-directory-and-path-bases).

## 3. Investigation workflow

### Stage 1 — Isolate reusable knowledge from each run
Use only user-authorized inputs; keep raw/private data read-only and outside skill commits. Put protocol/reusable rules in the skill and `protocols/`, reviewed field definitions in adapters/profiles, and run-specific files, clocks, thresholds and settings in `run_root`. Never consult benchmark answers, rubrics or prior report conclusions during production diagnosis.

### Stage 2 — Verify runtime and workspace
Use the task-selected conda environment or Python interpreter without modifying it. Run `awc.py doctor` or `check_environment.py --require ...` before heavy work. Inspect failed steps and reuse prior artifacts only when source and configuration provenance still match.

### Stage 3 — Frame the task and measurement contract
Resolve field meaning, observer, direction, units/encoding, statistical interval, missing sentinels and derivations before aggregating ([field semantics](references/field-semantics.md), [measurement contract](references/measurement-contract.md)).
- Audit XLSX workbooks with `audit_workbooks.py` (check `status`, sample vs full scan, and bounds).
- Bind reviewed field profiles with `field_semantics.py` (supports CSV/TSV/XLSX/JSONL/Parquet and explicit `source.encoding`, e.g. `gb18030`).

### Stage 4 — Assess data capability and preprocessing
Classify required capabilities as `available`, `conditional` or `unavailable` and proceed with feasible checks.
- Run `quality_profile.py` for density, time reversals, gaps and duplicate candidates (never silently drops or repairs data).
- Use declarative preprocessing primitives when raw exports need normalization before windowing:
  - Cumulative counters with 8/16/32/64-bit wrap or reset handling: `diff_counters.py` ([template](assets/counter_diff_request.template.json)).
  - Reviewed linear clock alignment with propagated uncertainty intervals: `align_clocks.py` ([template](assets/clock_align_request.template.json)).
  - Streaming regex extraction from firmware/serial/Hilog text logs: `extract_log_table.py` ([template](assets/log_extract_request.template.json)).
- Protocol plugins: [protocols/README.md](protocols/README.md) — IEEE 802.11 ([wifi-analysis.md](references/wifi-analysis.md), `wifi_frames.py`) and StarFlash / NearLink SLE ([sle-controls.md](references/sle-controls.md), [protocols/sle](protocols/sle/README.md)).

### Stage 5 — Construct comparable measurements
Carry reviewed missing codes via `field_profile` into `quality_profile.py` and `build_windows.py` ([request template](assets/window_request.template.json), [metrics and time](references/metrics-and-time.md)). Harmonize layer, direction, eligibility, grid and denominator; declare a shared `measurement_id` only after verifying semantic equivalence. For large runs, enable `"compact_source_rows": true` and `--compact-json`.

### Stage 6 — Compare phenomena before explaining them
Inspect distributions, missingness, trends and low-performance durations; retain ordinary runs and counterexamples ([comparison and events](references/comparison-and-events.md)).
- Matched contrasts: `compare_runs.py` (duration-weighted or pooled-count summaries, equal-pair contrasts, support checks).
- Threshold excursions: `detect_events.py` (strict full-coverage continuity by default; opt-in `--allow-partial-coverage` when justified) or the optional [excursion workflow](references/performance-excursions.md) (`profile_excursions.py`).
- Visuals: `plot_windows.py` (ECDF or separate-run timelines) and `plot_results.py` (existing comparison/causal outputs).

<a id="7-generate-and-test-competing-mechanisms"></a>

### Stage 7 — Develop and refine an engineering explanation
Interpret the symptom along the measured path (supply, service, waiting/deadlines, shared resources, feedback, observation bias; [end-to-end investigation](references/end-to-end-investigation.md), [event_analysis.py](references/tool-contracts.md#implemented-tools)).
- **Adaptive control diagnosis** ([adaptive-control-diagnosis.md](references/adaptive-control-diagnosis.md)): separate initial disturbance, controller response (eligibility → decision → actuation → effect vs service deadline) and residual harm.
  - Identifiable event logs: map and bound timing with `control_log.py --diagnose` ([control-log.md](references/control-log.md)) or `control_response.py`.
  - Periodic state telemetry: use `state_contrasts.py` ([state-contrasts.md](references/state-contrasts.md)), optionally with `followup_steps > 1` and `recovery_hold_steps`, to expose rebounds without action and failures after action.
- **StarFlash / NearLink SLE**: prioritize **transmit power**, **cross-band selection** and **in-band channel/hopping** separately from PHY rate and media bitrate ([sle-controls.md](references/sle-controls.md), [中文版](references/sle-controls.zh-CN.md)).
- Calibrate scope with [evidence and causal reasoning](references/evidence-and-causality.md). Stop when the decision is supported, evidence cannot further discriminate, or scope limits are reached.

<a id="8-select-and-execute-an-appropriate-investigation-backend"></a>

### Stage 8 — Use a quantitative backend only when decisive
Invoke `causal_analysis.py` ([causal-investigation.md](references/causal-investigation.md), [request template](assets/causal_request.template.json)) when a quantitative estimate clarifies the diagnosis:
- `adjusted_association`: per-recording linear adjustment + independent-unit aggregation (no window-iid p-values).
- `lagged_prediction`: forward temporal and whole-unit holdout MSE change on regular grids.
- `paired_contrast`: independent matched pairs; exact randomization p-value for 2–16 documented `randomized_paired` pairs, or explicit fixed-seed Monte Carlo randomization (`mc_permutations`, `seed`) for >16 pairs, with Holm multiplicity control.
- `binned_nonlinear_association`: explicit-edge or quantile-binned nonlinear profiles for wireless cliff/saturation curves.
- `binary_outcome_association`: unadjusted or stratified Mantel-Haenszel risk differences for 0/1 symptoms (e.g. audio stalls).

Preserve negative/failed/unstable attempts and never feed deterministic derivations, mediators or colliders as controls. Read [tigramite-backend.md](references/tigramite-backend.md) only when conditional time-series graph discovery addresses a specific gap.

### Stage 9 — Verify claims and deliver reproducible outputs
For formal reports, populate [ledger v3](assets/evidence_ledger.template.json) ([evidence-claims.md](references/evidence-claims.md)) and [presentation v3](assets/report/result_presentation.template.json) with `claim_index: sidecar` ([report-design.md](references/report-design.md)).
1. **Substantive & numeric verification**: run `verify_claims.py` (or `awc.py verify-all`) and review actual prose, units and visual support ([diagnostic-review.md](references/diagnostic-review.md)).
2. **Export & layout check**: export JSON/Markdown/HTML via `write_report.py`; inspect desktop/narrow layouts and requested PDFs via `check_report_layout.py` and `check_reader_edition.py`.
3. **Immutable snapshot & redaction**: freeze with `snapshot_report.py` (pass `--redact-paths` for external/cross-team delivery to strip host directories while preserving full offline hash-checked `reexport.py` portability).

Record execution, data capability, question answer and delivery quality separately.

## 4. Extension & maintenance boundaries

Extend only the smallest missing adapter or validated method and reuse existing contracts ([extension acceptance](references/tool-contracts.md#extension-acceptance)). Run tiered regressions via `python -B "<skill_root>/tools/run_tests.py" --suite fast|slow|all`. Maintain strict separation between general rules and benchmark answers ([benchmarks/README.md](benchmarks/README.md)); never tune runtime rules on held-out answers.
