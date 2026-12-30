# Diagnostic reasoning workflow

Begin with the phenomenon the user wants explained and the decision the explanation should support. Review the observations, measurement meanings and relevant context, then combine them with domain knowledge to develop a working account. Reasoned engineering judgment is a useful deliverable: say which explanation you currently favor, why it fits, and where the inference remains uncertain.

## Explain the current judgment

Use ordinary language to distinguish what the record shows, what you infer, what remains a hypothesis, and any effect identified under a valid design. For example, “the record shows…” introduces an observation; “I currently favor… because…” introduces a synthesis; “this could act through…” introduces a mechanism still being examined. Reserve “the estimated intervention effect…” for an actual estimate supported by the stated design. These are writing distinctions, not additional statuses or forms.

Connect the important observations through a plausible process rather than repeating each metric separately. Explain the key assumptions and the strongest relevant alternative. Qualitative priorities may reflect mechanism fit, context, expected impact and practical control. Do not invent cause probabilities or give every conceivable explanation equal weight. See [mechanism reasoning](mechanism-reasoning.md).

## Choose further work by its value

Ask what information could change the explanation or the next action. Existing evidence review, a comparison with a relevant case, a calculation or a proposed measurement may each be useful. Prefer an inexpensive available check when its result could change a material decision. Check its measurement role and resolution before executing it. There is no required number of candidates, checks, rounds or new calculations.

Update the account when new evidence changes its support; retaining the current account is also legitimate. If available evidence cannot distinguish explanations, state the unresolved branch while preserving any useful engineering judgment. Inability to identify an intervention effect does not by itself end diagnosis. Stop when the requested decision has adequate support or further available work is unlikely to change it within scope.

## Deliver a usable explanation

For [adaptive control](adaptive-control-diagnosis.md) distinguish the initial disturbance, response and residual harm. Name the stage you would investigate first and what evidence would move the priority elsewhere. For a mixed result, explain which outcome improved, which remained impaired and why. Use the [scenario guidance](sle-controls.md) only for SLE.

Lead with the current interpretation and priority action, followed by the observations and mechanism that justify them. State what would change the judgment. Reuse existing `statement`, `support`, `counterevidence`, `priority_reason`, `limitations` and `next_test` fields where needed. A qualitative explanation needs no empty calculation request or invented executed check. Actual calculations retain their existing provenance and numerical verification requirements.
