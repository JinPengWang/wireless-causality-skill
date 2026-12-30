# Mechanism reasoning across a measured system

Use these relationships to reason about a system's operation, conditioned on the actual topology, workload and observations. They are prompts, not an automatic cause classifier or a complete list to fill in. Select the relationships that help explain the current phenomenon; keep field mappings, thresholds and acquisition-specific meanings in the run configuration.

## Explain a metric change

Pick the observation that changes the engineering decision. Trace its producer, eligible population, time support and original inputs. The external field profile can describe roles and relationships in `derivation`, `time_support`, `references` and `limitations`. Label a documented definition, an implementation check and a sample-only numerical match separately. Keep an inferred formula local to the run.

- For a ratio, compare numerator and denominator on the same eligible observations. Distinguish no opportunities, no successes with opportunities and a missing counter. Compare pooled counts with the intended weighting. A mean of reported percentages can change with reporting frequency or population mix alone.
- For output per time, where definitions permit, separate opportunities per time, successful share and useful work per success. Verify units, retries, unique deliveries, duration and nonzero divisors before using the identity. Inspect the primitives when a factor is undefined. A component can fall because the source supplied less work, because fewer opportunities were served or because attempts were less productive.
- Label shared inputs and transformations. A count, its ratio and a smoothed copy of that ratio may expose one change. Seek a distinct observer or a contrary case before treating them as corroboration. Do not average unordered state codes or infer state duration from irregular report counts.

Compare intervals with the same verified setting but different outcomes, and any comparable instances with a different setting but similar outcomes. A reversal across conditions can be more informative than a pooled trend. A constant reported state can still conceal transitions or changes in effective load.

## Supply and service

Separate work offered to a stage from work it accepts, processes and successfully delivers. Output can fall because input falls, service becomes slower, work is discarded, or the measurement misses delivery. A stage can be capacity constrained only when enough work reaches it under the relevant conditions. A stable output level alone does not locate a limit. Feedback can reduce upstream supply after downstream trouble, so reduced sending need not establish an upstream origin.

## Waiting and deadlines

When arriving work exceeds effective service, unfinished work can accumulate, wait elsewhere or be rejected, depending on buffering and admission rules. Delay can persist while accumulated work drains after service recovers. Deadlines and expiration can turn waiting into missing useful output even if later transmission succeeds. A queue observation describes its own location and sampling interval; an absent or brief queue does not rule out waiting at another stage or between samples.

## Shared resources

Workloads can compete for processing time, memory, channel access, scheduling opportunities or other limited service resources. Competition is plausible when the contenders share the resource during the relevant interval. Its impact depends on allocation policy, demand and available capacity; a busy resource does not alone show which workload was constrained. Retry or recovery work can also consume resources after another disturbance, creating amplification rather than identifying the initiating cause.

## Feedback and adaptation

Use [adaptive control diagnosis](adaptive-control-diagnosis.md) when a policy could mediate the symptom or recovery. Assess eligibility, feasibility, actual application and the service deadline separately.

Controllers act on observations, often with delay, smoothing or incomplete information. An adaptation can be protective, harmful under the current conditions, or both over different intervals. A parameter change can therefore precede a symptom, respond to it, or share an upstream cause. Ask what the controller observes, what it changes and which path carries the response. Do not infer physical response time from an apparent lag without adequate clock alignment and temporal resolution.

## Observation and combined explanations

Trace observer, measured entity and target outcome separately. Capture loss, sampling, aggregation and derived metrics can create apparent changes or dependence. Several metrics derived from one quantity are not independent confirmation. Use the [measurement contract](measurement-contract.md) before joining their meanings.

Follow the most plausible process across stages while allowing interacting causes and feedback. A useful explanation states which observations it joins, the conditions it needs, and what available observation would weaken it. Contradictions can narrow its scope or favor an alternative; missing evidence can leave a justified preference without a confirmed upstream cause or quantified effect.
