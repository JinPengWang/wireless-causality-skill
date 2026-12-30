# Adaptive control diagnosis

Use this when a setting, scheduling decision, mode selection or delayed recovery could change the explanation. Select the questions that can change the decision. A trace review can be sufficient. Use the [optional timing calculation](#optional-timing-calculation) for repeated or uncertain timestamps.

## Reconstruct the decision the system faced

Choose evidence according to the export. With [identifiable event records](control-log.md), `control_log.py --diagnose` builds and checks many episodes in one pass. With [periodic telemetry](state-contrasts.md), look for divergent outcomes from the same observed starting state. With sparse notes or partial timing, reason directly or use the reviewed marks below. A missing event stream need not prevent a useful comparison.

Start with the user's outcome and identify the affected path, direction and time scale. Distinguish the disturbance that started the problem, the response that amplified or contained it, and the condition that kept service from recovering. A late response to an existing dip could explain its duration. It cannot explain why the dip started unless an earlier control action or omission is supported.

Reconstruct what the controller could know **then**. Use its observation point, observation age, filtering, sampling, persistence, hysteresis, cooldown and policy version when known. An analyst's first abnormal window can precede or follow the controller's information. Never use future samples to reconstruct a past decision. If replaying a documented rule, preserve unknown initial state and missing observations, and distinguish a replayed eligibility time from a logged decision.

Ask what the controller was allowed to do. Check available alternatives, headroom, state, mode, resource limits, cost of changing and competing objectives. Compare the current and feasible alternative at the decision time on equivalent measurements. A choice that looks better after the event may have been inaccessible, stale or unsafe to switch to. Preserve fixed modes and justified holds as alternatives to a failed response.

## Locate the weak link

| Live explanation | Evidence that can separate it from its nearest alternative |
|---|---|
| Observation or trigger lag | Compare the disturbance with observation freshness and when eligibility could first be established. A deliberate hold or unobservable input can explain a long wait. Check whether the rule itself misses the service deadline even when followed. |
| Missed or late decision | Establish eligibility, permission, feedback opportunity and capture of decisions. Compare eligibility to a matching order under the applicable policy. A log gap leaves this stage open. |
| Slow or failed execution | Match target, action ID or sequence and applied state. Separate command, acknowledgement, deferral, cancellation and physical application. Do not pair the next unrelated state change to a pending order. |
| Insufficient, excessive or wrong action | With application confirmed, inspect direction, magnitude, available margin and whether the expected intermediate signal moved. If that signal recovers while service stays poor, follow backlog, deadline losses or a different stage. |
| Instability or switching cost | Check reversals, dwell and time spent changing against stable periods at comparable demand. Look for loss during the transition and a benefit afterwards. Rapid changes can also track a rapidly varying input. |
| Protective response or common driver | Compare similar disturbances with different responses and unchanged settings with different outcomes. A stronger action during worse conditions may have limited damage. Recovery that predates application weakens a recovery-by-action account. |

Follow the feedback across controllers. For example, in a multi-AP stream, access selection, backhaul scheduling and encoder adaptation may each see different signals. Test whether delivery deteriorated before offered load fell, whether an accessible alternative had service capacity along the whole path and whether a switch itself interrupted delivery. Do not attribute an improvement to one of several concurrent changes without separating them.

Use the most discriminating available contrast. Compare similar initial severity, demand, policy, available alternatives and prior state. Include successful holds, prompt actions with poor outcomes and recovery without action when available. Keep eligibility and the time origin comparable for acted and unacted episodes. Selecting only completed actions excludes failures. Avoid matching on later consequences of the action. Repeated episodes from one recording need separate accounting from independent replications. For aligned measurements see [event support](end-to-end-investigation.md#use-events-as-observations-not-automatic-interventions).

## Answer the engineering question

Use `review.by_control` in control results to find contrary and supporting cases. `cue_support` links to zero-based `control_responses` indices. Read `review.cases` at the same index for the phase budgets, slack at each stage, other controls recorded in the episode and relevant `review.guide` entries. The latter are suggested checks. Simultaneous or independent action requires additional evidence. A sequence conflict removes that record from `deadline_pairs` and blocks timing recommendations for it.

The business deadline is inclusive. If the latest possible order meets it and the earliest application misses it, the deadline fell during execution. A short budget remaining at the order can explain that result even with a compliant executor. Conversely, timely application with late recovery suggests checking action magnitude, residual backlog and downstream constraints. A confirmed period without a matching action can cover the full deadline without establishing when or whether application eventually occurred. Recovery before the action weakens attribution of that recovery to the action. Evaluate the contrary facts before suggesting a policy change.

Say where the evidence places the delay or mismatch, which part of the symptom it can explain and what could overturn the judgment. Report policy compliance and usefulness to the user separately. Without a specified time limit, use a comparable reference with its selection limits or say why the timing looks concerning in relation to service headroom. Leave spec compliance open. Avoid ranking causes by correlation size or counting related outputs as independent votes.

**Illustrative reasoning.** A scheduler applied extra capacity before the service deadline. Its queue started draining immediately, yet older work had already expired. I would first investigate earlier eligibility or more service headroom. Slow execution is less convincing if orders were applied promptly. If expiration instead started after the switch with an empty queue, I would inspect transition cost first.

For an optimization proposal identify a controllable change, an expected intermediate response and user outcome, the main tradeoff, and a result that would lower its priority. Where feasible, vary one policy at a time under matched or randomized repeatable disturbances, hold other policies fixed or record their responses, and measure adverse effects and normal-operation false triggers. State which parts are proposed. Use existing report fields per [diagnostic workflow](diagnostic-workflow.md).

## Optional timing calculation

Use `control_response.py` for interval arithmetic on reviewed episodes. A run adapter maps authorized logs to [data](../assets/control_data.template.json) and hashes the data in a [request](../assets/control_request.template.json). Drop unsupported optional entries. Source paths are relative to the data file, data paths to the request. Retain source hashes and exact evidence locations. No controller model, trigger threshold, transition detector or clock fit is implicit.

```text
python -B "<skill_root>/tools/control_response.py" --request logs/control_request.json --output logs/control_results.json
```

- Use schema version 1. The tuple `unit_id`, `episode_id`, `control` identifies one decision opportunity for one control. Split repeated opportunities, keep the independent unit and use the same episode ID across co-actions. Counts do not prove independence.
- For each available mark supply `clock_id`, `bounds_s` as [earliest, latest] in seconds and `evidence` with source location and basis. Use a local origin and include sampling, aggregation, clock and alignment uncertainty. Only proven common coordinates may share a clock ID. Omit an unbounded mark and explain the gap. A state first seen in a report belongs under `reported`. Use `effective` only with evidence bounding actual application.
- `degradation` marks onset of the chosen symptom, `input_available` the first relevant observation available to the controller, `eligible` the first satisfied actionable conditions, `decision` the matching order, `effective` its application, `recovery` the defined outcome recovery and `deadline` the latest acceptable time on that clock. Keep distinct deadlines in separate analyses. Record how eligibility, recovery and deadline were established.
- `phases` reports `decision` (eligibility to order), `actuation` (order to application) and `response` (eligibility to application). Optional `budgets` are inclusive maxima in seconds per phase with a cited `basis`. Only compare like policy stages. Conflicting order in the same chain blocks policy judgments. Inspect `sequence_conflicts` before interpreting signed differences.
- `context` gives signed end minus start bounds [end low − start high, end high − start low]. Positive `action_slack` or `recovery_slack` means time remained until the business deadline. Bounds crossing zero leave ordering unresolved. Negative `effective_to_recovery` indicates recovery before application. These are timing comparisons, with no automatic attribution.
- A missing stage alone gives no evidence of inaction. Only with confirmed continuous detection from the relevant start through an **inclusive** endpoint may `unseen_through` contain a `decision` or `effective` end mark using the same fields. Cover the earliest requested start through that endpoint and cite the coverage evidence. Stop at the first gap. This gives a conservative lower bound on observed waiting, never an invented action time. A short follow-up cannot establish compliance.
- Results retain marks and assumptions. Cite individual `/control_responses/...` locations with their sources. The tool checks arithmetic and input integrity. Eligibility, pairing, actual observability, budget applicability and the engineering interpretation still need review.
- Budget comparisons use decimal differences of parsed timestamps before floating-point output rounding. Where a conversion loses precision, `decimal_bounds_s` or `decimal_observed_for_at_least_s` retains the calculated text. This cannot restore precision lost in the recording or in parsing the input. Include measurement uncertainty in the bounds.
