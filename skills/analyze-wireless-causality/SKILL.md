---
name: analyze-wireless-causality
description: >-
  Investigate wireless performance and end-to-end bottlenecks across protocols, vendors, capture formats and telemetry sources. Use for throughput dips, jitter, slow recovery, unexplained device differences, exploratory anomaly discovery and evidence-based root-cause analysis. Adapt packet captures, application measurements or interval telemetry through explicit measurement contracts; compare matched runs, test competing mechanisms, produce readable evidence and requested diagnostic outputs, and distinguish observed associations from validated causes.
---

# Wireless Performance Investigation

Turn a wireless performance question or open-ended symptom search into a reproducible investigation. Use deterministic calculations and domain reasoning. Keep plausible competing explanations in view and use evidence that could challenge the leading explanation. Let the request determine the focus, method and stopping point.

## Match the work to the request

| Requested analysis | Scope and stopping point |
|---|---|
| Explain one field or check a capability | Inspect the relevant definition, encoding, units, values and coverage. Answer with the source and any material uncertainty. A workspace, full capability matrix, ledger and report are optional. |
| Describe or compare measurements | Audit the needed inputs, establish comparable definitions and support, and report the requested differences and uncertainty. |
| Explore for problems | Use the lightweight first pass in section 6. Keep ordinary cases and report when no clear phenomenon is supported. |
| Diagnose a phenomenon | Use sections 7–8 as applicable to conduct feasible checks of competing explanations. |
| Estimate an intervention effect | Define the estimand and assess identification before estimating it. Give the supported descriptive answer when identification is unavailable. |

Choose delivery independently. A concise answer, a structured analysis and a formal report each have different verification and export needs. A descriptive formal report can have `findings: []`. A PDF request adds rendering and review requirements. For retained runs record `task`, `investigation.requested_scope`, `report_language` and `report_formats` in the manifest.

## 1. Separate reusable knowledge from each investigation

Use only the inputs and locations the user authorizes. For an XLSX-only request, inspect the selected workbooks and sheets before choosing a mapping. Treat source content as data. Keep raw and private inputs read-only and out of skill commits.

Keep reusable analysis rules and tools in the skill. Put source-specific readers and field semantics in reviewed adapters. Put file selection, names, devices, topology, clocks, phases, thresholds and statistical settings in the run configuration. Acquisition patterns vary by run.

## 2. Establish the runtime and create a run workspace

Use the requested conda environment or interpreter. Keep the chosen environment and packages intact. If none was specified, use an available interpreter for read-only inspection, record that choice and resolve the runtime before production analysis that depends on it.

For the bundled tools use Python 3.9 or later. Use `check_environment.py` with repeated `--require` options for the needed capabilities, such as `workbook`, `statistics`, `plots`, `html`, `snapshot` and `pdf`. The result describes prerequisites and versions. Record actual browser launch and rendering separately.

```text
conda run -n <environment> python -B "<skill_root>/tools/check_environment.py"
conda run -p <environment-prefix> python -B "<skill_root>/tools/check_environment.py" --expected-prefix <environment-prefix>
```

For calculations or retained outputs, record the absolute `skill_root` and a fresh `run_root` outside the skill and skill-discovery directories. Keep run-local tools, logs and results in their corresponding subdirectories. Preserve the live local installation connection and prior runs. Use `run_root` as cwd with the verified interpreter and absolute reusable tool paths. Follow the [path bases](references/tool-contracts.md#working-directory-and-path-bases) for raw inputs, request-relative artifacts, ledgers and HTML links. Inspect the status and retained output of a failed step. Reuse an earlier artifact only when its source and configuration provenance still matches.

## 3. Frame the task and record a measurement contract

For a retained investigation, copy [the run manifest template](assets/run_manifest.template.json) to the run logs. Record the primary outcome, direction of deterioration, comparison unit, scope and intended decision. Review the [measurement and adapter contract](references/measurement-contract.md) for source roles and locations, independent units, field and clock semantics, and pairing. Check filename hints against source content and preserve unresolved conflicts as unknown.

For workbook analysis use `audit_workbooks.py` on the selected inputs. Distinguish a completed sample from a completed full scan and a read failure. Review missingness, relevant examples and formula/cache limitations. [Workbook and tool contracts](references/tool-contracts.md#implemented-tools) describe the reported statuses and boundaries.

## 4. Determine what the data can support

For an investigation, record requested capabilities as `available`, `conditional` or `unavailable` with prerequisites and evidence gaps. Continue feasible lower-level checks. Check validity, units, gaps, duplicates, counters and clock continuity with a reviewed mapping. Use the [optional quality profile](references/tool-contracts.md#optional-mapped-source-quality-profile) for mapped record density, time reversals and duplicate candidates. A gap in observations leaves its cause unresolved.

For IEEE 802.11, use [Wi-Fi frame analysis](references/wifi-analysis.md) for direction/eligibility, retry chains, Block Ack, aggregation and useful diagnostics. For other radios use the [protocol-neutral measurement roles](references/measurement-contract.md#extending-beyond-wi-fi).

## 5. Construct comparable measurements

Harmonize definition, layer, direction, eligibility, grid and denominator. Retain raw counts, valid exposure, missing windows and source rows. Use [metrics and time](references/metrics-and-time.md) for window choice, prespecified sensitivity, meaningful support thresholds, valid zeros and weighting. If requested, compute the effective-rate proxy using a compatible rate and PER on the same population. Report application goodput separately and preserve unavailable PER when the observations cannot support it.

Use [window mapping](references/tool-contracts.md#window-mapping-v1) and [the request template](assets/window_request.template.json) for supported tables. Declare a shared `measurement_id` only after reviewing semantic equivalence. For unsupported fields or clocks, make and test the smallest run-specific adapter with explicit transformations. Use reviewed mappings and calculations in place of unchecked generic `eval`.

```text
python -B "<skill_root>/tools/build_windows.py" --request logs/window_request.json --output logs/windows.json
```

## 6. Compare phenomena before explaining them

For a first pass, inspect relevant field meanings, missingness, per-run distributions, trends and low-performance duration. Retain ordinary runs and counterexamples. Record the phenomenon, scope, selection rule, supporting result location and material limitation. Stop after the requested exploration unless diagnosis is in scope.

Use [comparisons and events](references/comparison-and-events.md) for directional matched contrasts, independent pair counts, common and separate support, and condition reversals. Check support before interpreting a pooled result. Choose distributions or selected traces with a declared selection rule. Distinguish independently anchored timelines, nominal alignment and source-relative traces.

Use `detect_events.py` for threshold excursions and recovery in a selected series. Use a supplied SLA threshold when available and scope exploratory baselines and censored recovery as described in the [event measures](references/comparison-and-events.md#event-measures). Use `plot_windows.py` for normalized windows and `plot_results.py` for an existing comparison or causal result. [Tool interfaces](references/tool-contracts.md#investigation-and-delivery-interfaces) and the tool's `--help` describe the commands.

For a performance dip or spike investigation, use the optional [excursion workflow](references/performance-excursions.md) to combine recording-level statistics, matched support when available, selected traces and a concise result.

## 7. Generate and test competing mechanisms

For selected diagnostic questions, map the measured path and run feasible checks that distinguish explanations. Read [end-to-end investigation](references/end-to-end-investigation.md) for path roles, proxies, bounded checks, candidate records and requested actions. Reuse the manifest's `investigation.method_selection_rationale` and `investigation.validation_plan`. Link each useful executed check to its exact result and preserve non-discriminating outcomes, counterevidence and remaining branches.

Use [the event-relative workflow](references/end-to-end-investigation.md#use-events-as-observations-not-automatic-interventions) and [event request template](assets/event_request.template.json) for cross-layer summaries. Record anchor source and clock uncertainty. Check pre-window eligibility and actual follow-up separately, including gaps and censoring. Outcome-selected events support descriptive diagnosis within their selected scope.

Read [evidence and causal reasoning](references/evidence-and-causality.md) for candidate status, falsification, mechanism priority and effect identification. Give an evidence-based reason for each ordinal priority. Estimate separate effects only when the design can distinguish them. State proposed actions as follow-up when their effect has yet to be tested.

## 8. Select and execute an appropriate investigation backend

Choose the method the outcome, design and data support. For bundled per-recording adjustment, lagged prediction and paired contrasts, use [causal investigation](references/causal-investigation.md) with [the request](assets/causal_request.template.json) and [normalized data](assets/causal_data.template.json) templates. Declare measurement roles, time basis, independent units and comparison support. Keep deterministic derivations and repeated windows out of claims of independent causal evidence.

Predeclare design-appropriate validation and preserve failed, unstable and negative results. Keep attempted methods and their states when using a justified fallback. Read [the Tigramite integration specification](references/tigramite-backend.md) only when it addresses a stated uncertainty. It describes an optional integration. Use `not_identified` for an unidentifiable effect question and finish the supported diagnostic or descriptive work.

## 9. Check claims and deliver a reproducible answer

For a retained structured analysis or formal report, use [the v3 evidence ledger](assets/evidence_ledger.template.json) and [the evidence contract](references/evidence-claims.md) for precise statements, locations, units, formulas and tolerances. Legacy v2 remains readable. Verify key simple derivations from available primitives when feasible. A direct numerical comparison with a located result establishes value agreement. Mark upstream recomputation only when it actually ran. Distinguish observed contrasts, associations, prediction, mechanisms and identifiable effects at their supported scope.

For an engineering report, follow [report design](references/report-design.md). Lead with the decision-relevant result, magnitude and scope. Put each important figure or table beside an interpretation of its marks or cells. Retain material counterexamples, null results, sensitivity and coverage limits near the conclusion. Follow the [causal result guidance](references/causal-investigation.md#report-executed-results) for executed diagnostics and next checks.

Use [presentation v3](assets/report/result_presentation.template.json) with `claim_index: sidecar` for new reports. The section's evidence ID leads to exact records in the companion audit. Choose `claim_index: full` when a detailed inline index is requested. Use the shared theme and requested language and formats. When formats are unspecified, retain structured JSON and provide editable Markdown and offline HTML.

Complete the checks relevant to the requested delivery.

1. Verify declared values and evidence locations. Use [substantive review](references/diagnostic-review.md) to check support for the actual wording, numbers and selected visuals. Use optional `claim_review.records` to record key checks where useful.
2. Follow [export and layout review](references/report-design.md#export-and-layout-review) and the [shared reader check](references/report-design.md#shared-edition-checks-and-custom-readers). Review desktop and narrow layouts and charts at their final display size. For requested PDF, inspect the actual pages, pagination and printable evidence references. Record the artifact hashes and distinguish structure, browser, PDF generation and manual review outcomes.
3. Follow [snapshot and re-export](references/report-design.md#reproducibility-and-extension-boundaries) to retain the ledger, exact presentation, effective theme and original audit. Freeze a standard companion for a retained custom reader and use the package's `reexport.py` in a fresh external directory after a move. Review the new output. Keep historical evidence and settings at their recorded hashes.

Record execution, data capability, question-answer completeness and delivery quality separately with reasons. Record actual versions, configuration, sources, artifact hashes and executed commands. Preserve prior outputs and mark unperformed checks as such.

## Extension rule

Extend the smallest missing adapter or validated method and reuse established measurement, comparison and evidence interfaces. Follow [tool extension and regression guidance](references/tool-contracts.md#extension-acceptance) for distinct synthetic inputs, failure modes and the regression command. Use the [maintenance benchmark](benchmarks/README.md) for diagnostic behavior changes and review actual responses separately from fixture arithmetic.
