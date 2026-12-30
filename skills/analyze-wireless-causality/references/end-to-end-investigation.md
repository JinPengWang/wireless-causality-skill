# End-to-end bottlenecks and event investigation

Start from the requested outcome and decision. A throughput dip, stable plateau, jitter, slow convergence or device contrast is a possible phenomenon, not an assumed finding. Preserve ordinary and counterexample runs alongside anomalies. Use the same population definitions, eligibility rules and statistical policies for every compared device; explain justified deviations.

Combine observations with system knowledge and context to give the current engineering interpretation and its reasons. The [diagnostic workflow](diagnostic-workflow.md) allows useful qualitative judgments without new calculations; [mechanism reasoning](mechanism-reasoning.md) helps follow the relevant supply, service, waiting, resource and feedback relationships. Select branches that matter to the requested decision rather than completing a fixed cause inventory.

## Map the measured path

Describe offered traffic, sender, host stack, wired interfaces/path, AP or bridge, wireless link, peer, receiver and measurement locations as applicable. Separate traffic direction and control/acknowledgement direction. Compare measurements at their actual layer and endpoint. PHY rate, observed air-interface bytes, application goodput and offered load are not interchangeable.

Use a run-specific capability/competition table when it helps compare explanations. The following rows are prompts for checking available evidence, not mandatory sensors or diagnostic rules:

| Explanation family | Useful discriminators when measured | Alternatives and common ambiguities |
|---|---|---|
| Offered load / application | Intended versus actual offered traffic, sender pacing, flow/session lifecycle, transport mode | Radio degradation can reduce sender output through feedback; a load drop can also originate upstream |
| Sender/receiver endpoint | CPU scheduling, socket/driver drops, processing queues, receive limits, offload/capture point | A busy endpoint may be an effect or a capture artifact; one host average can hide a bottleneck |
| Wired path / interfaces | Negotiated links, errors/drops, queues, port counters, cross traffic, an independent wired baseline | A numerical plateau alone does not establish a link speed, shaper or vendor limit |
| Wireless / control | Channel occupancy, measured propagation, retry burden, adaptation, scheduling, acknowledged delivery | Contention, interference, receiver behavior, load feedback and capture loss can produce similar traces |
| Transport / feedback | RTT, congestion/recovery evidence, loss accounting, pacing and acknowledgements | Transport symptoms do not alone locate the loss or prove wireless causation |
| Measurement / timing | Capture completeness, counter semantics, endpoint clocks, decoding and window boundaries | Missing observations, duplicated frames and uncertain alignment can manufacture apparent loss or response order |

For inspected branches, record the relevant capability as `available`, `conditional` or `unavailable`, the evidence and reasoning, material counterevidence, and a next discriminating measurement if useful. A complete table is not a prerequisite for judgment. An unmeasured layer is unknown, not healthy. Do not require all measurements before doing useful analysis. Choose follow-up checks by how well they could change the decision and by their practical cost.

## Plan checks for selected diagnostic questions

After an exploratory pass identifies a phenomenon worth diagnosing, decide whether further work could materially improve the explanation or action. Existing evidence review, case comparison and quantitative calculation are options. For selected follow-up checks, connect the method to competing predictions. Reuse `investigation.method_selection_rationale` and `investigation.validation_plan` in the run manifest; a short table or list is sufficient. This is not a prerequisite for engineering judgments, field explanations, descriptive comparisons or initial exploration. Keep open exploration possible rather than inventing a mechanism for every calculation.

For a useful check, record:

| Plan element | Decision it supports |
|---|---|
| Check ID and phenomenon/candidate IDs | Which particular outcome, population and competing explanations are being investigated? |
| Distinguishing predictions | What observable result would favor, weaken or fail to distinguish the explanations? |
| Available measurement and its role | Which entity and path segment does the signal observe, at what capture point and in which direction? Is it direct or a conditional proxy? |
| Method and resolution | Can the available population, timing, support and chosen method resolve the prediction? A convenient backend or reporting grid is not a reason by itself. |
| Feasibility and next decision | Is this executable now, outside the authorized scope, unsupported, or dependent on a future measurement? What decision could its result change? |
| Result and update | After execution, retain a specific result locator and whether it supports, weakens or does not discriminate the candidates, plus the remaining branch. |

Before treating a missing direct sensor as the end of an analysis, inspect whether already authorized data provide a useful auxiliary measurement. Trace the measured transmitter/receiver, observer and target separately. A fixed observer's signal from one endpoint may not track changes at the other endpoint; reverse traffic, feedback or another layer can sometimes supply a conditional proxy. Check sample support and selection effects before using it. Do not promote that proxy into an endpoint measurement or impose a particular frame type on every protocol.

Execute checks likely to change the next decision before low-yield exhaustive scans. A candidate's investigation importance and a check's execution order can differ because cost, feasibility and discrimination differ; explain that distinction when it matters. Stop when the requested question is answered, remaining checks need unavailable evidence, or further available checks are unlikely to change the decision within the declared scope. Preserve that reason and remaining uncertainty. Neither a fixed number of checks nor a positive result for every candidate is a completion requirement.

## Use events as observations, not automatic interventions

Record whether each anchor is external, assumed from a schedule, or selected from the outcome itself. Keep source provenance, coordinate transforms and uncertainty bounds. A filename or periodic drop is not an independent intervention log. Compare event-negative cases and repeated events without treating every event/window as a new independent experiment.

`event_analysis.py` consumes normalized interval means and explicit event-to-recording mappings. It can summarize multiple named layers without fixed field names, filenames or phase durations:

```text
python -B "<skill_root>/tools/event_analysis.py" --request logs/event_request.json --output logs/event_results.json
```

Copy `assets/event_request.template.json`. Configure the pre/post ranges, selected signals, anchor uncertainty and each signal's relative clock-error bound. Input signals must already use the declared common anchor coordinate. The tool does not fit clock transforms or infer movement labels. One recording must retain the same independent unit across events.

Per event and signal, retain duration-weighted pre/post interval means, observed exposure, coverage, selected input window indices and the nominal contrast. By default, exclude windows that straddle requested phase boundaries. `split_policy: uniform` explicitly assumes a constant mean within such windows; it is an assumption, not recovered sub-window detail. Partially observed windows are excluded because their within-window coverage is unknown. Other estimands require a reviewed adapter rather than averaging ratios or counts as interval means.

Treat differences at the level of floating-point rounding as the same time boundary. Gaps larger than that precision break continuity. Use a local clock origin when absolute timestamps cannot resolve the relevant intervals. `contrast_status` distinguishes complete, partial and unassessable pre/post support. Report `n_units_with_contrast` or `n_units_with_threshold_followup` for the analysis used, alongside the declared count. The legacy `n_independent_units` field counts declarations.

The top-level `n_units_with_contrast` counts units with **any** signal contrast. Use `contrast_support.by_signal` for individual denominators, `by_event` for missing signals and `joint` when the claim needs every requested signal on the same event. Joint support is partial when all contrasts exist but some lack full coverage. Distinct units can occur in several categories across events. Check shared time support separately, especially with partial coverage. Run the relevant signal subset for a narrower path claim.

One signal's shared threshold requires consistent measurement signature, unit and direction across mapped interval means. Normalize upstream after establishing comparability or separate the signals. Threshold-free descriptions retain their individual meanings.

If an uncertainty is unknown, report nominal alignment only. With known anchor and relative clock bounds, propagate their sum conservatively and check whether both comparison phases are separated from the uncertain anchor. Do not interpret an unresolved ordering as measured response latency. For control decisions and actual application times, use [adaptive control diagnosis](adaptive-control-diagnosis.md).

An optional signal threshold, bad direction and hold duration locate sustained threshold-classified intervals. Record the onset window, gaps and left/gap censoring. A bounded transition requires a fully observed healthy bin ending at the start of the first abnormal bin, including when that boundary is the anchor. After a gap, retain the first observed abnormal bin and leave its transition lag unknown. Timing bounds describe threshold-bin classification. No observed crossing within follow-up is not evidence that a mechanism never acted.

Threshold follow-up runs from the anchor through `anchor_s + post_interval_s[1]`; the post interval's first endpoint controls the separate phase mean, not the beginning of threshold follow-up. `split_policy` controls phase means only. A threshold-classified bin can cross an anchor or follow-up boundary: retain its entire onset-window bounds and do not interpret the clipped `confirmed_at_s` as the time a physical response was measured or became available.

Each response includes `followup` with requested/observed duration, coverage, last observed end and `complete`, `partial` or `unobserved` status. `gaps` covers the entire follow-up, including absent leading/trailing intervals and fully missing follow-up, even after an onset was found. Null or partial-coverage bins do not supply known threshold follow-up. When no usable observation exists, response status is `not_assessable`; otherwise `not_observed_in_followup` remains an observational statement whose scope must be read together with follow-up coverage. `right_censored` marks an unobserved tail. Onset left/gap censoring and lag bounds use only observations/gaps up to the onset; later missingness does not erase an observed onset.

Use `detect_events.py` for excursion duration, deficit and sustained recovery/censoring in a selected series. Use the event-relative tool for cross-layer context and externally anchored comparison. Add tailored analyses of hysteresis, variability, convergence or recovery only when the data resolve them; keep selection and censoring rules explicit. Neither tool automatically identifies an intervention effect.

## Candidate record

For material mechanism explanations, make the following reasoning clear in existing prose or candidate fields; do not create a new form or require a fresh calculation:

1. The phenomenon(s) and scope it explains.
2. The process that could explain the observations and what would weaken that interpretation, including timing only where identifiable.
3. Its strongest alternative explanation.
4. Current support and the strongest existing counterevidence, including cases without the symptom.
5. A next discriminating check when it could change the decision, or the reason existing evidence is adequate for the current scoped judgment.

A high retry count, a rate plateau, an AP difference or a successful optimization is task-specific evidence. Do not turn it into a universal diagnosis threshold, device ranking or prescribed optimization. When effect identification is not possible, still give the best justified engineering interpretation or narrowed explanations and their reasons. State what remains unresolved and distinguish existing evidence review from calculations actually completed.

## Connect checks to results and requested actions

For high-priority explanations, make the basis for the preference and remaining uncertainty easy to follow. Reuse `support`, `counterevidence`, `evidence[].supports`, `priority_reason` and `next_test`. Existing observations and mechanism reasoning need no invented check. When a check was executed, retain its located result. An evidence JSON pointer such as `/checks/wired_baseline` must point to the actual check result in the hashed artifact; a whole-file/root pointer establishes only file scope. Use the execution labels `planned`, `executed`, `partial`, `unsupported` or `failed` in the result/prose as appropriate, without changing the candidate's evidence-status enum. A detailed future experiment is still planned.

Use stable check IDs in the plan and result records so the candidate can cite the actual check through its existing evidence references. Update the plan after execution rather than replacing the original prediction with the observed result. A successfully computed association may have no discriminating value; record that outcome without upgrading a mechanism. Several candidates may legitimately share background evidence, but their `supports` text and specific check links must state what that shared result establishes for each one.

Group the symptom, main evidence or figure, and current engineering assessment in the same reader section. Summarize which observations, mechanism reasoning or executed check shaped the priority, a material disagreement, and the remaining discriminating check if useful. Link any named executed check to its exact result. Retain the relevant path map and any validation plan in the linked run records.

Illustrative candidate wording (replace with actual evidence; this is not an executed experiment):

| Existing field | Example use |
|---|---|
| `prediction` | If the wired path limits delivery, a wired-only baseline under matched transport/load should reproduce a comparable cap. |
| `support` and `evidence` | Executed trace review locates a receiving plateau; link its specific result and source rows. This supports the symptom, while the independent wired baseline remains planned. |
| `counterevidence` | Record measured cases that weaken the wired-path account; state explicitly when the relevant counters or baseline were not measured. |
| `next_test` | Planned: the test operator measures a wired-only baseline and endpoint/port counters under matched load. If baseline capacity clearly exceeds the observed delivery and those counters remain normal, lower this candidate's priority. |

When improvement directions are requested, add the controllable lever or research direction, who can change it, the observable validation outcome, known costs/tradeoffs and the result that would weaken the recommendation. Use existing `statement`, `prediction`, `next_test` or `limitations`; a compact optional table is useful only when it clarifies the next decision. For the example, access to the wired test setup and measurement time may be unknown; firmware control requires vendor confirmation. Record unknown feasibility/costs explicitly. A proposed measurement narrows explanations; it does not establish a performance gain. Quantify an expected benefit only when evidence supports it.
