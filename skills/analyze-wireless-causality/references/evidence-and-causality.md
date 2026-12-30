# Evidence and causal reasoning

Start with a synthesis of domain knowledge, observations and context. Give a reasoned current preference when the evidence permits one, including its mechanism, key assumptions and what would change it. Useful engineering judgment does not require a new calculation or formal effect identification. Follow the [diagnostic workflow](diagnostic-workflow.md) and use [mechanism reasoning](mechanism-reasoning.md) to connect observations through the system's operation.

In ordinary language, distinguish observed facts, engineering judgments, hypotheses awaiting discrimination and effects identified under a valid design. These distinctions do not require new statuses or forms. Keep the existing operational labels when recording findings; they are compatible evidence records, not a mandatory sequence of tests or a substitute for explaining the judgment:

- `observed`: a reproducible measurement or phenomenon.
- `candidate`: a plausible mechanism with incomplete supporting tests.
- `supported_candidate`: consistent temporal/mechanistic evidence with explicit alternatives still possible.
- `validated_mechanism`: a documented identification/experimental design, independent replication and reviewer assessment support a scoped mechanism.
- `unresolved` / `refuted`: state the missing discriminator or the contradicting evidence.

Ranking is a decision aid, not validation by itself. Explain a qualitative preference or ordinal priority using relevant considerations such as mechanism fit, context, evidence quality, impact consistent with the outcome, replication, temporal ordering, competing explanations and actionable follow-up. These are considerations, not a fixed checklist or score. Do not convert them into an arbitrary confidence percentage. Avoid double-counting multiple indicators of the same latent process.

For material explanations, make the phenomenon, inferred mechanism, source-linked observations, strongest relevant alternative and validity limits understandable. State what would weaken the current preference. Reuse existing evidence or mechanism knowledge; no new numerical check is required for each explanation. When informative and available, compare cases where the suspected factor changes without the symptom or the symptom occurs without that factor. Consider whether apparent parameter changes are consequences of an already deteriorating system. Select further checks by their likely decision value and feasibility.

Statistical association, Granger-style predictability, feature importance, a discovered edge and an anomalous parameter are not interchangeable with causal identification. A short-window association cannot distinguish all feedback and unmeasured common causes. Selecting only extreme outcomes or only 'clean' references can introduce selection bias.

For intervention effects, define a manipulable treatment, outcome, time horizon, population and estimand. Select a valid design: randomized repeated interventions, justified observational adjustment, interrupted series, or another defensible approach. Verify exchangeability/randomization, common support, consistency, temporal alignment, carryover and dependent units as applicable. Do not adjust away mediators when estimating total effects. In closed-loop systems, past treatment can influence future confounders; simple static adjustment may be inadequate.

Use counterfactual or individual-event attribution only under an independently supported structural model and explicit assumptions. Otherwise give the engineering explanation or prioritized diagnostic candidate supported by the observations and mechanism, stating the unresolved attribution. Inability to identify an effect does not by itself justify abandoning that explanation. Do not assign an unobserved treatment from a throughput threshold or periodicity alone.

Preserve failed hypotheses and sensitivity results. Select/tune on discovery runs and assess on held-out independent runs when available. For small samples, report descriptive contrasts and uncertainty limitations rather than creating false precision. A failed falsification attempt is not proof that identifying assumptions hold.

When reporting a mechanism, explain the strongest basis for the judgment, whether it comes from existing observations, mechanism reasoning, case comparison or a newly executed check. For executed work, say what it established and whether it shifted the decision. Put a material counterexample or null result beside the conclusion. Give confirmed effects the population, endpoint, time horizon and uncertainty supported by their design. See [how to report executed causal results](causal-investigation.md#report-executed-results).

When using numerical tools, follow the executable contracts in [causal-investigation.md](causal-investigation.md) and the atomic numerical claims/ledger rules in [evidence-claims.md](evidence-claims.md). Use the path-wide reasoning prompts in [end-to-end-investigation.md](end-to-end-investigation.md) where relevant. The v3 evidence model separates execution, data capability, question answering and delivery quality; it supports text, tables, structured artifacts and optional figures. V2 remains readable without automatically receiving v3 verification.

Numerical agreement establishes only the stated computation under the declared unit contract. File hashes establish integrity; locators establish where evidence is found. None certify semantic support, completeness of claim mapping, causal assumptions or truth. Preserve a separate manual review of those questions.
