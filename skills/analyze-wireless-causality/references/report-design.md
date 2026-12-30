# Technical whitepaper reports

## Contents

- Reading structure and editorial rules
- Shared visual system and figures
- Presentation configuration and claim-backed tables
- Export and layout review
- Shared edition checks and custom readers
- Reproducibility and extension boundaries

## Reading structure and editorial rules

Lead a diagnosis with the current engineering explanation, why it fits the observations and what action deserves priority. Use plain language to distinguish directly observed facts, mechanism-based judgments, working hypotheses and identified effects. A qualitative judgment can answer the question without a new numerical analysis. When no explanation is preferred, state which alternatives remain and what prevents a preference.

For an [adaptive control question](adaptive-control-diagnosis.md), explain what started the disturbance and what affected recovery. State the evidence for each material action, the applicable policy and the service consequence. A compact timeline can show the eligibility, decision, application and recovery intervals beside the service deadline. Mark gaps and reporting times explicitly. If only part of the chain is observed, give the most informative supported contrast and name the observation that could reverse the judgment. Keep the proposed policy experiment separate from any measured improvement.

Organize sections by engineering question. Show measured magnitude when available, along with the strongest relevant evidence and material counterexamples or limits. Explain what existing observations, system knowledge or executed checks contributed to the judgment; checks are useful support, not a compulsory report shape. Give the next useful action when one remains. A descriptive report may end with the requested comparison and `findings: []`. A blocked investigation can explain what remains unavailable without result sections or figures.

Use a compact reasoning arc: observation, mechanism linking the observations, current preference and its assumptions, strongest relevant alternative, and the observation that would change the preference. Adapt this arc to the question rather than repeating labels in every paragraph. Place comprehensive indicator inventories in supporting sections when they do not advance the explanation. Put limitations where they could change the decision; repeated general causal disclaimers do not replace reasoning. Do not invent certainty to fill an executive summary.

Write the ledger's visible `question` as a short engineering question and keep execution and delivery instructions in the run manifest. Keep the endpoint, denominator, support and timing limits near the conclusions they qualify. Give overview and group reports separate questions and cross-reference shared results. Retain full inventories, calculations, locators, hashes and execution history in the ledger and linked `<report>.audit.json` companion.

Author concise, plain-text ledger prose in the requested language. Use short paragraphs and descriptive item titles; place lengthy explanations in the body. Prefer at most three heading levels, restrained bold emphasis and compact comparable tables. Do not put raw HTML, Markdown tables, external images or a complete second document inside a prose field. The renderer escapes prose; structure belongs in the presentation configuration. Review titles and table text for new/unmapped numerical or causal claims too.

Existing v3 fields already accommodate engineering judgment. Use a mechanism candidate for a reasoned inference and describe its observational and domain-knowledge basis in `support` and `priority_reason`. The legacy `calculation` field may describe evidence review and selection when no new arithmetic was needed; never invent a computation. `next_test` may state a useful next action or why no further check is needed for the requested decision. `figures` and `claim_ids` can be empty for qualitative content. Retain actual evidence artifacts and the existing validation requirements for identified effects; no additional diagnosis schema is required.

Treat density targets as reflow/splitting signals, not permission to discard evidence. Do not fix page counts, word counts or numbers of figures. Use a compact opening for short reports and navigation for longer ones. No invented company logo, author, classification or affiliation.

## Shared visual system and figures

Choose the visual to answer the reader's question.

| Reader's question | Suitable view | What the reading should explain |
|---|---|---|
| Where is the difference and how large is it | Condition or cohort overview, distribution or paired contrasts with individual points | Comparison and unit, magnitude, common support and exceptions |
| How does a dip start and recover | Representative and contrasting traces on defensible time axes, or an event-duration and recovery summary | Event definition, time resolution, missing follow-up and the observations that distinguish a dip from persistent underperformance |
| What did a mechanism test establish | Per-recording association, held-out prediction changes, matched contrasts or controlled effects supported by the actual analysis | What changed relative to the baseline or comparison, which cases disagreed and how it changes the diagnosis |

`plot_windows.py` provides distributions and separate recording timelines. Timeline axes span the full supplied windows for each recording, with unsupported windows left blank. `plot_results.py` draws supported existing comparison or causal outputs, with source locations in its figure inventory. In matched comparisons, counts of matched recordings and counts of cells with incomplete observation time describe different kinds of support. The pair overview flags estimates using incomplete cells, and the condition view shows the valid time fraction for each side. Review the plotted quantities before selecting a figure. Preserve the denominator, independent unit, coverage and alignment that govern interpretation. A source-relative time axis and an independently anchored event axis support different timing statements. If a plot lacks an observable interval or exposes no valid comparison, use an appropriate table or state the result and limitation in text.

`assets/report/theme.json` controls reports and bundled plots. Defaults: white background, dark gray text, navy headings, a restrained teal accent; screen body 16 px / 1.65 line height, content width 840 px; print A4 with 22 mm margins and 11 pt body. These are project defaults, not an industry standard. `whitepaper.css` defines hierarchy, spacing, table rules, figure captions and print behavior. Custom theme JSON overrides known keys only; unsafe values, illegible sizes and insufficient text contrast fail validation.

Use numbered figures/tables, visible units, informative captions and accessible figure text. Captions explain population, selection, window, weighting and uncertainty. Verify final-size readability, including labels inside images. PNG and SVG are supported; embedded HTML figures must be self-contained and non-executable. HTML embeds images/CSS and does not fetch fonts or scripts. Evidence links are relative local links, with local file-URI fallback for Windows cross-drive sources; deliver their referenced artifacts if a recipient needs the audit sources.

Apply `plot_style.context(load_theme(...))` to run-specific plotting code as well as the bundled plotter. Preserve metric meaning, gaps, aggregation and comparable axis limits. The plotter separates directions/conditions/metrics; its default ECDF panels have at most six series, and timeline pages at most three run rows. All eligible series remain present across panels. Entity color/line mappings are consistent throughout one plot invocation and recorded in the figure manifest; preserve that manifest or explicitly reuse a mapping across separately authored charts. A new entity set is not guaranteed the same palette assignment across separate invocations. Colors encode identity, not superiority or causal confidence.

Use matching language for figure labels. Built-in plot labels cover English and Chinese. For other languages, `plot_windows.py` accepts `--labels` with `ecdf`, `time` and `runs`. Metric and entity names come from the reviewed adapter. Split dense panels or use separate figures at a readable size. Inspect the exported size. Print CSS keeps figures with captions and small tables together where possible. Long tables flow across pages with repeated headers. Check pagination in the actual PDF.

## Presentation configuration and claim-backed tables

Give each displayed ledger figure a stable `id` and retain the logical `id` on each authored table. IDs use ASCII letters, digits, underscores and hyphens and must be unique within each kind across the report. Preserve them in run-specific adapters. The evidence ledger has an independent schema version.

Supply a plain-text paragraph in `readings` for each displayed figure and logical table, keyed by `figure:<id>` or `table:<id>`. It appears beside the visual in the reader edition. A grouped multi-panel figure can direct the reader to individual panels in one reading. In a series of reference plots, describe the shared method once and give each separately displayed figure a short pointer to its own data. Use a stable reference such as `{{figure:delivery_by_condition}}` or `{{table:delivery}}` in reader prose, captions and readings. Numbering follows the final display order. A reference to a wide table identifies its first part.

Write the reading in the report language. Point to the curve, panel, row or cells that answer the question. Quantify the meaningful comparison or describe the pattern and its practical consequence. Call out an exception, sparse support, gap or timing limit that changes the interpretation. Use the caption for population, units, selection, weighting and visual encodings needed to read the plot. Avoid repeating its method text in the reading. Make overlapping marks distinguishable when they matter to the comparison. For a dense view, use panels or separate figures at a readable size and preserve the full inventory in the audit. Tie quantitative statements to the owning item's evidence and verified claims.

At the final display size, find the described marks or cells, check the legend and look for visible counterexamples. Verify the endpoint and time range that support each comparison. A reader should be able to distinguish an observation from a proposed explanation using the visual and its adjacent text. The exporter checks coverage and resolves cross-references. Record the result of the substantive visual and text comparison in the report review.

### Result sections in presentation v3

Use `assets/report/result_presentation.template.json` for new engineering reports. Pass the resolved file through `--presentation`. `sections` determines body order and can be empty when no result is supportable. The optional `summary` is a short result-led opening. Use the requested report `language` and supply the complete `labels` mapping for a custom language.

The standard renderer includes English and Chinese labels. For a custom language, set `language` to the ledger language and supply all labels required by the selected schema. In `tools/report_labels.py`, `EN` defines the common keys, `RESULT_EN` adds the v3 keys, and v3 `sidecar` also requires `evidence_id`. Author the ledger and presentation text in the requested language.

The template sets `claim_index` to `sidecar`. Each section shows one printable evidence ID using its stable section ID. The final note names the companion audit. Find the ID in `reader_index.sections` in that file, then follow its JSON pointers to the selected source locators, figures, tables, numerical claims and checks. A claim may be used by more than one section and remains one verified record. Ship the audit with the report and retain the referenced artifacts for reproducibility. HTML links to the audit and PDF prints its filename so readers can find the companion on another machine. For a detailed in-report claim index use `claim_index: full`, which is also the behavior of v3 configurations that omit the field.

Each section has a stable `id`, a `title`, at least one relevant ledger item in `item_ids`, plain-text `result` and at least one selected `evidence` reference. Each reference names an `item_id` in that section and the zero-based `evidence_index` of the specific ledger entry. Select the supporting result or counterexample by its precise locator. Add `limitations` for scope or uncertainty that changes the reading and `next_step` for a useful action. The optional `figure_ids`, `table_ids` and `claim_ids` select supporting exhibits and claims owned by the section's items. Display each figure and logical table once. Define tables in the presentation catalog and provide readings for the selected visuals. Keep the remaining material in the ledger, table catalog and audit so that review records still resolve.

For example, with matching ledger IDs and evidence entries, a result section can tie a descriptive outcome to a measurement limitation and the most useful follow-up.

```json
{
  "schema_version": 3,
  "claim_index": "sidecar",
  "sections": [
    {
      "id": "delivery",
      "title": "Low observed traffic needs endpoint verification",
      "item_ids": ["P1"],
      "result": "The monitor observed fewer bytes during motion.",
      "limitations": "The run has no matching receiver-side application counter.",
      "next_step": "Capture receiver-side delivery in a repeated motion run with the same load.",
      "evidence": [{"item_id": "P1", "evidence_index": 0}]
    }
  ]
}
```

Reader checks validate the declared sections, evidence references, visuals and values. For v3 they also compare the visible main title, engineering question, and each table part's caption and note against the authored content. They bind the audit's path base to the directory of the checked ledger. For `sidecar`, they also check the printed audit filename. Follow the section ID into the companion and then the pointers to the ledger evidence, authored claims and checks. For `full`, each displayed source link opens its artifact and labels the supplied locator. Both editions use the same validated ledger. Review titles, summary, prose and figure annotations for meaning and support, including numerical claims outside verified cells.

### Historical presentation v2 and v1

Keep using `assets/report/presentation.template.json` for v2. `summary_ids` selects a short summary from the ledger and the body retains all items. Version 1 presentations and calls without a presentation retain their existing export behavior. V2 settings include the following fields.

- `language`: must agree with the ledger; custom languages also provide all `labels` keys in `report_labels.EN`.
- `summary_ids`: distinct existing phenomenon/finding IDs, chosen for relevance.
- `item_titles`: optional short titles keyed by existing IDs.
- `tables`: optional tables owned by an existing evidence item.

Example (replace IDs and wording with actual supported items):

```json
{
  "schema_version": 2,
  "language": "en",
  "summary_ids": ["P1"],
  "item_titles": {"P1": "Delivery comparison"},
  "readings": {"table:delivery": "The delivery column records a result for recording A alone. Comparing devices requires a corresponding recording under the same condition."},
  "tables": [{
    "id": "delivery",
    "owner": "P1",
    "title": "Recording-level delivery",
    "note": "State population, weighting and uncertainty here.",
    "columns": [{"label": "Recording"}, {"label": "Mean delivery", "unit": "Mbit/s"}],
    "rows": [["Recording A", {"claim_id": "C1", "significant_digits": 4}]]
  }]
}
```

Numeric cells reference passed atomic claims linked to the owner item. Their column unit must exactly match the claim's declared output unit. Display precision uses 1..15 significant digits without turning a nonzero number into a rounded zero. In v3 `sidecar`, numeric cells show their formatted value and resolve through the section's audit entry. In v3 `full` and earlier indexed editions, numeric cells link to a displayed claim entry. The companion retains exact asserted and checked values, source locators, units and tolerances. Display rounding preserves the verified model. A row-label column repeats when a wide table is split, and every data column and row is retained. Review plain-text cells for meaning and claim mapping.

## Export and layout review

Resolve formats/language from the current task. For report deliverables with unspecified formats, provide Markdown for editable prose and offline HTML for controlled reading; retain JSON for structured results. These defaults do not require report exports for a concise question or an exploratory brief. Use the same ledger and presentation configuration for both reader formats. JSON remains presentation-independent. Export PDF only when requested, with an existing compatible Chromium browser and the optional websocket-client package; do not install optional dependencies automatically or describe HTML as a completed PDF.

```text
python -B "<skill_root>/tools/write_report.py" --ledger logs/evidence_ledger.json --format json --output results/analysis.json
python -B "<skill_root>/tools/write_report.py" --ledger logs/evidence_ledger.json --presentation logs/presentation.json --format markdown --output results/diagnosis.md
python -B "<skill_root>/tools/write_report.py" --ledger logs/evidence_ledger.json --presentation logs/presentation.json --format html --output results/diagnosis.html
python -B "<skill_root>/tools/check_report_layout.py" --html results/diagnosis.html --output logs/layout_checks.json --preview-dir results/previews
```

Add `--theme logs/theme.json` when overriding the shared theme. For a requested PDF, add `--pdf results/diagnosis.pdf` to the layout command. Add repeatable `--companion` paths such as `results/diagnosis.audit.json` and `results/diagnosis.md` to record their digests alongside the final HTML and PDF. The layout record inventories these files. Validate reader and audit binding with the reader-edition check, and record which actual files were manually reviewed. `--browser <executable>` selects an existing Chrome/Edge/Chromium and `--static-only` records browser checks as not checked. Use fresh report basenames and output paths. The `.audit.json` suffix is reserved for companion files, and changed sidecars require a fresh basename. `--work-dir` selects a writable parent for the temporary browser profile when needed.

The checker validates local links, anchors, heading hierarchy and offline resource structure. It stages the PDF and rechecks the declared resources, local link targets and requested companions across export. Check `input_integrity.changed_paths` when those inputs change. Browser checks use DevTools to verify desktop and narrow viewport widths, horizontal overflow, decoded images and completed font loading. Screenshot previews cover the first viewport. Inspect later sections and each materially different page type in the final PDF.

Inspect actual HTML previews and, when requested, PDF pages: no clipped/overlapping text, missing glyphs, unreadable legends, isolated headings, excessively wide tables or detached captions. Review all materially different page types and dense/long sections; extend the review when an issue appears. Check short/long, multilingual, dense-comparison and insufficient-data reports when changing reusable presentation code. Compare claims/units/item coverage across formats. Record manual reviewer, artifact hashes, reviewed scope, findings and unresolved issues under logs; do not set delivery quality to passed until required checks actually finish. The renderer preserves recorded ledger assessments and clearly distinguishes them from checks on this new export.

## Shared edition checks and custom readers

For new retained HTML reader editions, resolve `assets/report/reader_edition_request.template.json` and run the shared check after export. Paths are relative to that request and each artifact carries its actual SHA256. Add an optional hashed `theme` descriptor when the export used a theme override. This opt-in interface checks declared content for presentation v2 and v3. Existing v1 exports and packages keep their historical behavior.

```text
python -B "<skill_root>/tools/check_reader_edition.py" --request logs/reader_edition_request.json --output logs/reader_edition_checks.json
```

The check reuses the evidence, numerical, presentation and review-record validators. It binds the reader to its ledger, audit, presentation and effective theme; checks declared item/claim/figure/table/reading coverage; compares marked image bytes, reading text and authored table rows/columns/rounded values/claim links; and verifies the local audit link and source hashes. Results distinguish `passed`, `partial` and `failed` (CLI exits 0, 2 and 1). A structural pass does not certify unmarked numerical prose, scientific meaning, CSS visibility, browser layout or a PDF. Repeated readings or shared candidate background results trigger advisory review cues, not automatic rejection. Inspect whether the actual marks support each key reading and retain that substantive review separately.

For v3, use the standard output as a markup example. Put the report title in one visible `h1` and mark the engineering question with `data-reader-section-field="question"`. Put the localized, numbered title in each marked table's `caption` and mark its note with `data-reader-table-note` set to the table part ID from the presentation model. Keep the note in the owning result section. Legacy standard markup with the question in the title container's `p.lead` and the note in `p.meta` immediately after the table wrapper also works.

Use `data-reader-section` for the section ID and `data-reader-section-field` for visible `summary`, `scope`, `scope-limit`, `result`, `limitations` or `next_step` text. The section heading uses `report_writer.anchor('result', section_id)`. In `sidecar` mark each printable section reference with `data-reader-section-field="evidence_id"` and preserve the matching audit entry. In `full` each `data-reader-evidence` contains a link with the artifact and locator label and uses the item ID and one-based evidence entry number, such as `P1/1`. Mark the displayed claim value with `data-reader-claim-value` in that edition. Keep each visual, its caption and reading in its owning section. The `data-reader-item` inventory applies to v2.

| Attribute | Place on | Value |
|---|---|---|
| `data-reader-item` | The nonempty visible section for an evidence item | Its ledger item ID |
| `data-reader-claim` | The visible claim record/value and its explanation | Its numeric claim ID |
| `data-reader-figure` | A figure or image containing the exact embedded ledger image bytes | Its stable figure ID |
| `data-reader-table` | The actual table; repeat the logical ID if split | Its presentation table ID |
| `data-reader-cell` | A numeric table cell's value span, excluding its reference label | Its claim ID; display the presentation's rounded text |
| `data-reader-reading` | The visible reading beside the visual | `figure:<id>` or `table:<id>` |

For marked tables, retain headers, row labels, columns and split-part order. Each numeric cell exposes one marked value span. In `sidecar` it displays only the value. In indexed editions it also has an adjacent claim-reference link to the unique visible record using `report_writer.anchor('claim', claim_id)`. The same claim may appear several times with its own declared display precision in each cell. Keep units and explanations in headers or notes. A marked `img` needs nonempty `alt`; a captioned `figure` may carry the marker instead. Keep one `wireless-source-manifest` meta entry with local `{path, sha256}` descriptors, including the checked audit, and a visible local audit link. Only exposed marks count. Coverage attributes bind declared content, so inspect scientific meaning and readability separately.

For `renderer.kind: custom`, declare a hashed `entrypoint`, a `dependencies` list and a `configurations` list (the checked presentation and any theme override must be included). Entries use the same `{path, sha256}` shape. The checker reads these files but never executes declared code or fetches URLs. Hashes bind declared resources, not proof that the resources produced the HTML.

Keep a standard companion exported from the same ledger/presentation/theme. Freeze that companion using the existing workflow below, with its original audit supplied. Add `standard_companion: {reader, audit, snapshot_manifest}` to the custom request; each value is a hashed descriptor. The shared checker checks that companion, every declared package resource, the source edition binding, and that the archived ledger differs only by the declared artifact path rewrites. A custom request without this companion remains `partial` for this retained-reader contract. The verified portable package re-exports the **standard companion**; reproducing an arbitrary custom layout is `unsupported` by this interface, even when its structural check passes. Preserve the custom source/configuration separately if that additional edition is needed.

For a standard reader, an optional hashed `snapshot_manifest` descriptor checks its frozen package through the same path. An omitted snapshot is explicitly `not_checked`; the structural result is not a claim that freezing or re-export ran. Package verification is `package_verified_not_executed`: when actual relocation/re-export is required, run the packaged entry and review that new export separately. Checker outputs use fresh paths outside frozen packages and cannot replace evidence or declared resources.

## Reproducibility and extension boundaries

The renderer records theme, presentation settings and resource hashes in the audit sidecar linked from the appendix and checks protected inputs for mutation before saving. Keep run presentation/theme files, commands, layout results and review records with the analysis. Preserve v2/v3 ledger compatibility and JSON output; neither layout review nor file hashes certify scientific meaning or causal truth.

Freeze retained runs before later source edits. `snapshot_report.py` creates a fresh directory with a ledger copy, referenced artifacts, renderer source tree and `snapshot_manifest.json`. It remaps paths while preserving expected artifact hashes, numerical claims and historical assessments. Export from the packaged renderer so its HTML source manifest refers to stable archived resources rather than a mutable checkout:

```text
python -B "<skill_root>/tools/snapshot_report.py" --ledger logs/evidence_ledger.json --presentation logs/presentation.json --export-audit results/diagnosis.audit.json --output-dir results/frozen
# For external / cross-team handoff without leaking host absolute paths or usernames:
python -B "<skill_root>/tools/snapshot_report.py" --ledger logs/evidence_ledger.json --presentation logs/presentation.json --export-audit results/diagnosis.audit.json --redact-paths --output-dir results/frozen_redacted
python -B results/frozen/reexport.py --output-dir results/reexported --format html
python -B "<skill_root>/tools/check_report_layout.py" --html results/reexported/report.html --output logs/frozen_layout_checks.json --static-only
```

Passing `--redact-paths` replaces host absolute paths, usernames and runtime executable strings in the archived `ledger.json` and `snapshot_manifest.json` with deterministic placeholders (`<REDACTED_DIR_k>/basename`) while keeping all packaged relative paths and SHA256 hashes intact for offline `reexport.py` verification. For end-to-end delivery validation in one command, run `awc.py verify-all --ledger ... --presentation ... --html ... --audit ...`. In headless Linux containers, set `CHROME_BIN` / `CHROMIUM_BIN` if the browser is in a non-standard location; `plot_style.py` automatically falls back across Windows, macOS and Linux CJK fonts (`Microsoft YaHei`, `PingFang SC`, `Noto Sans CJK SC`, `WenQuanYi Zen Hei`, `DejaVu Sans`).

The package directory must not already exist. New packages save the source `SKILL.md` bytes as `skill/skill_instructions.md`, with the correct new path and unchanged hash in the manifest; an already archived `skill_instructions.md` is also retained when snapshotting again. This preserves instruction evidence without creating another skill entry. Keep packages outside skill-discovery directories and leave existing packages, filenames, manifests and expected hashes unchanged. Missing/changed source or numerical artifacts are rejected. `--skill-root` identifies the original renderer tree; optional `--source-root` supplies an archived tree with exact expected tool bytes for historical recovery. A historical snapshot must still match every recorded tool hash; this is not permission to update expected hashes or to waive evidence validation. Preserve the original ledger/report and the snapshot's path mapping. Old visual/semantic review records remain historical records; perform and record checks for each new export separately. Snapshot creation neither executes archived scripts nor installs dependencies.

Pass the original `--presentation` and any `--theme` override to the snapshot. Supply the original reading edition's `<basename>.audit.json` with `--export-audit` so a mismatched ledger, missing presentation or different effective theme fails before publication. For the default presentation, omit `--presentation` on both the original export and the snapshot. The manifest records the audit hash and the comparison result. Portable re-export reapplies the archived files and checks the settings recorded in the new reading edition's sidecar. This check covers ledger and configuration consistency; inspect tables, readings and layout in the final output. A ledger-only snapshot remains possible when no source reading edition is available; its `source_reader_edition.status` is `not_checked`.

For a review handoff, include the PDF, its named audit and the frozen evidence package in the same delivery. After a move, find the printed ID in the original audit's `reader_index.sections`. Use the frozen `ledger.json` for relocated evidence paths, and check the indicated artifact and value against `snapshot_manifest.json`. The original audit and its absolute path base describe the original edition. To run the reader checker at the new location, create a new reading edition and sidecar using the frozen renderer.

New snapshots of the current renderer package their runtime tools and explicitly referenced evidence. Maintenance `test_*.py` files enter only when the ledger references them. Alternate or explicitly recovered renderer trees retain their complete top-level Python source for compatibility.

New packages also contain a standard-library `reexport.py` entry. After relocating the entire trusted package, use the desired installed Python:

```text
python -B "<moved-package>/reexport.py" --output-dir "<fresh-sibling-export-directory>"
```

Optional repeated `--format html`, `--format markdown`, or `--format json` selects exports (default all three). The entry verifies ledger, evidence, runtime and explicit-configuration hashes before invoking the packaged renderer with that Python. It does not use historical absolute execution paths, install dependencies or rerun original analyses. `reexport_commands` remains historical provenance. A new external directory preserves prior reports and sidecars, whose absolute audit context legitimately changes after relocation. After preflight succeeds, each export attempt records commands, exit codes and integrity status in the new `reexport_result.json`; exporter failures retain their diagnostic output. Failed preflight leaves no export directory. Hashes do not establish trust in archived executable code, and successful export does not establish new visual or semantic acceptance.

Add new language, presentation or export adapters without changing the analysis model or dataset assumptions. Use fresh synthetic probes and unchanged semantic inputs to verify that a visual revision preserves evidence. Keep generated reports, screenshots, PDFs and browser profiles out of skill commits.

Design references: [Cisco technical whitepaper](https://www.cisco.com/c/en/us/products/collateral/wireless/white-paper-c11-740788.pdf), [IBM Carbon typography](https://www.carbondesignsystem.com/building-blocks/foundations/typography/style-strategies). Browser implementation references: [Chrome DevTools protocol](https://chromedevtools.github.io/devtools-protocol/) and [Chrome Headless command line](https://developer.chrome.com/docs/automation-and-testing/headless-cli). Borrow reading hierarchy and consistency; do not copy corporate branding or scientific claims.
