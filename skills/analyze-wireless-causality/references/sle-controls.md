# StarFlash / NearLink SLE Link and Headset Control Diagnosis

> **TL;DR:** For SLE link or audio-interruption problems, audit **transmit power** and **RF selection** (cross-band vs in-band hopping) separately before attributing symptoms to slow control. Keep link counts, audio playback buffers, PHY rate and media bitrate distinct.
> **Chinese version:** [sle-controls.zh-CN.md](sle-controls.zh-CN.md) · **Reusable templates:** [protocols/sle/README.md](../protocols/sle/README.md)

Apply only to relevant SLE questions. Prioritize transmit power and RF selection, letting current evidence determine the conclusion. For single-field inquiries, answer directly from authorized documentation and [field semantics](field-semantics.md). Verify log origin, entity role, direction and clock from authorized manuals or configuration records; never fill in active settings from filenames, historical runs or rules from another firmware version.

## Separate "why it degraded" from "why it did not recover"

First establish direction, endpoint and stage of the symptom. Combine offered workload, effective delivery, waiting/expiration (e.g. flush/timeout counters) and receiver playback state to locate the earliest supported anomaly. Keep downlink data quality, reverse feedback and local RX measurements separate. With link counters alone, give a link-layer judgment and note missing playback evidence; audible stutter requires receiver buffer, playback timing or aligned audio records.

Use [adaptive control diagnosis](adaptive-control-diagnosis.md) to trace both control paths separately: which explains onset, which amplified loss or delayed recovery, and which lacks decisive telemetry. Even if one path is unobserved, provide a supported judgment along the observed path and service pipeline.

| Priority control | Facts to distinguish | Contrasts that can change the judgment |
|---|---|---|
| Transmit power | Verify transmitter, controlled direction, policy inputs, trigger/hold conditions, allowed levels, requested order and applied state. Separate level index, physical power (dBm) and special modes. An observed sample maximum does not prove the hardware ceiling was reached. | Under comparable demand with fixed applied power, does link quality still degrade? After a step, which recovers first: peer RX, feedback, retry burden or effective delivery? If already capped, inspect margin/conditions; if ordered promptly but readback lags, inspect actuation. |
| Cross-band selection | Verify active band, eligible candidates, device capabilities/switches, like-for-like scan quality and freshness, switch cost, decision and actual application. | Assess whether a better permitted candidate was actually available at decision time. If all candidates degraded together or switching yielded no gain, deprioritize late-switch accounts. |
| In-band channel selection & hopping | Separate per-channel quality, usable channel set, hopping-map updates, actual channel usage and corresponding TX/RX outcomes. | Check whether impaired channels remained in use, whether updates reduced exposure, or whether losses clustered during transitions. Scan averages alone cannot prove the active channel was impaired. |

When "frequency" is ambiguous, separate RF band, channel/hopping map, update cadence, PHY rate and media bitrate. In-band adaptation can occur while the band stays constant. Media bitrate drops may be protective actions or load changes. A power-control decision field is not an RF selection command. Never subtract unverified readings across different directions, units or statistical scopes to fabricate SINR.

## How to judge whether adaptation was "too late"

When identifiable action IDs and event codes exist, map power and RF controls separately with [control_log.py](control-log.md) (`--diagnose`). With periodic state reports only, segment by connection, direction, device, continuous interval and operating condition, then run [state_contrasts.py](state-contrasts.md) (optionally with `followup_steps > 1` for multi-cycle settling) to compare divergent outcomes from identical initial power and RF states. If only one control is observed, analyze it and record the gap for the other. Check pre-onset load, severity, sampling interval and co-occurring actions before pooling records sharing a state code.

For each control, locate onset, first controller decision eligibility, order issuance, link application, service recovery and service deadline. When action logs are absent, state what states are visible, which stages remain open and the highest-value capture addition. Avoid mistaking print timestamps, bin boundaries or first periodic readback for actual physical actuation time.

A policy compliant with its own budget can still miss a tight playback buffer deadline; conversely, a slow decision may have had no better feasible alternative. Use stage timing and constraints to prioritize whether to tune sensing/triggering, decision logic, actuation path, step size/target, or application buffering—and state the strongest counterexample that would shift that priority.

When proposing policy changes, specify a reproducible experiment: vary power policy or RF switching timing independently while holding or logging the other feedback loop, replicate across independent runs under comparable load and propagation, and measure intermediate link metrics, playback outcome, power consumption, switch interruption and false triggers.
