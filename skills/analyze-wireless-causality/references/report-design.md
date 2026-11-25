# Technical whitepaper reports

## Contents

- Reading structure and editorial rules
- Shared visual system and figures
- Presentation configuration and claim-backed tables
- Export and layout review
- Shared edition checks and custom readers
- Reproducibility and extension boundaries

## Reading structure and editorial rules

Lead with the most decision-relevant result and its scope. Organize the body by engineering question. In each section state what the measurements or executed checks established, show the strongest useful comparison, and explain the practical meaning. Keep interpretation-changing counterevidence, null results, instability and limitations beside the relevant result. When diagnosis is in scope, explain how the observations changed the priority of competing explanations and identify the next discriminating check when one is useful. A descriptive report can end with the requested comparison and may have `findings: []`. A blocked investigation can have no result sections or figures and still explain what remains unavailable.

Choose the level of detail from the question and the evidence. Keep the measured layer, endpoints, direction, support and timing limits that affect interpretation near the result. Link to the exact evidence supporting it. Keep full inventories, calculation records, hashes, inputs and execution history in the complete ledger and linked `<report>.audit.json` sidecar. This retains the path to the evidence without printing the provenance chain for each conclusion. Assess execution, capability, answer completeness and delivery separately.

Author concise, plain-text ledger prose in the requested language. Use short paragraphs and descriptive item titles; place lengthy explanations in the body. Prefer at most three heading levels, restrained bold emphasis and compact comparable tables. Do not put raw HTML, Markdown tables, external images or a complete second document inside a prose field. The renderer escapes prose; structure belongs in the presentation configuration. Review titles and table text for new/unmapped numerical or causal claims too.

Treat density targets as reflow/splitting signals, not permission to discard evidence. Do not fix page counts, word counts or numbers of figures. Use a compact opening for short reports and navigation for longer ones. No invented company logo, author, classification or affiliation.

## Shared visual system and figures

Choose the visual to answer the reader's question.

| Reader's question | Suitable view | What the reading should explain |
|---|---|---|
| Where is the difference and how large is it | Condition or cohort overview, distribution or paired contrasts with individual points | Comparison and unit, magnitude, common support and exceptions |
| How does a dip start and recover | Representative and contrasting traces on defensible time axes, or an event-duration and recovery summary | Event definition, time resolution, missing follow-up and the observations that distinguish a dip from persistent underperformance |
| What did a mechanism test establish | Per-recording association, held-out prediction changes, matched contrasts or controlled effects supported by the actual analysis | What changed relative to the baseline or comparison, which cases disagreed and how it changes the diagnosis |

`plot_windows.py` provides distributions and separate recording timelines. Timeline axes span the full supplied windows for each recording, with unsupported windows left blank. `plot_results.py` draws supported existing comparison or causal outputs, with source locations in its figure inventory. Review the plotted quantities before selecting a figure. Preserve the denominator, independent unit, coverage and alignment that govern interpretation. A source-relative time axis and an independently anchored event axis support different timing statements. If a plot lacks an observable interval or exposes no valid comparison, use an appropriate table or state the result and limitation in text.

`assets/report/theme.json` controls reports and bundled plots. Defaults: white background, dark gray text, navy headings, a restrained teal accent; screen body 16 px / 1.65 line height, content width 840 px; print A4 with 22 mm margins and 11 pt body. These are project defaults, not an industry standard. `whitepaper.css` defines hierarchy, spacing, table rules, figure captions and print behavior. Custom theme JSON overrides known keys only; unsafe values, illegible sizes and insufficient text contrast fail validation.

Use numbered figures/tables, visible units, informative captions and accessible figure text. Captions explain population, selection, window, weighting and uncertainty. Verify final-size readability, including labels inside images. PNG and SVG are supported; embedded HTML figures must be self-contained and non-executable. HTML embeds images/CSS and does not fetch fonts or scripts. Evidence links are relative local links, with local file-URI fallback for Windows cross-drive sources; deliver their referenced artifacts if a recipient needs the audit sources.

Apply `plot_style.context(load_theme(...))` to run-specific plotting code as well as the bundled plotter. Preserve metric meaning, gaps, aggregation and comparable axis limits. The plotter separates directions/conditions/metrics; its default ECDF panels have at most six series, and timeline pages at most three run rows. All eligible series remain present across panels. Entity color/line mappings are consistent throughout one plot invocation and recorded in the figure manifest; preserve that manifest or explicitly reuse a mapping across separately authored charts. A new entity set is not guaranteed the same palette assignment across separate invocations. Colors encode identity, not superiority or causal confidence.

Use matching language for figure labels. Built-in plot labels cover English and Chinese. For other languages, `plot_windows.py` accepts `--labels` with `ecdf`, `time` and `runs`. Metric and entity names come from the reviewed adapter. Split dense panels or use separate figures at a readable size. Inspect the exported size. Print CSS keeps figures with captions where possible, keeps small tables together, starts long tables on their own print page, repeats table headers and discourages orphan headings; those rules still require actual PDF review.

## Presentation configuration and claim-backed tables

Give each displayed ledger figure a stable `id` and retain the logical `id` on each authored table. IDs use ASCII letters, digits, underscores and hyphens and must be unique within each kind across the report. Preserve them in run-specific adapters. The evidence ledger has an independent schema version.

Supply a plain-text paragraph in `readings` for each displayed figure and logical table, keyed by `figure:<id>` or `table:<id>`. It appears beside the visual in the reader edition. A grouped multi-panel figure can direct the reader to individual panels in one reading. In a series of reference plots, describe the shared method once and give each separately displayed figure a short pointer to its own data. Use a stable reference such as `{{figure:delivery_by_condition}}` or `{{table:delivery}}` in reader prose, captions and readings. Numbering follows the final display order. A reference to a wide table identifies its first part.

Write the reading in the report language. Point to the particular curve, panel, row or cells that answer the question. Describe the main comparison, its relevance to the investigation and any exception, sparse support or timing limit that changes the interpretation. If no consistent difference is visible, say so. Keep measurement definitions in the caption or note. Explain colors, symbols and line styles on the figure or in its caption. Tie quantitative statements in the reading to the owning item's evidence and verified claims.

At the final display size, find the described marks or cells, check the legend and look for visible counterexamples. Verify the endpoint and time range that support each comparison. A reader should be able to distinguish an observation from a proposed explanation using the visual and its adjacent text. The exporter checks coverage and resolves cross-references. Record the result of the substantive visual and text comparison in the report review.

### Result sections in presentation v3

Use `assets/report/result_presentation.template.json` for new engineering reports. Pass the resolved file through the existing `--presentation` argument. `sections` determines body order and can be empty when no result is supportable. The optional `summary` is an authored short opening. Use the requested report `language` and supply the complete `labels` mapping for a custom language.

Each section has a stable `id`, a `title`, at least one relevant ledger item in `item_ids`, plain-text `result` and at least one selected `evidence` reference. Each reference names an `item_id` in that section and the zero-based `evidence_index` of the specific ledger entry. Select the supporting result or counterexample by its precise locator. Add `limitations` for scope or uncertainty that changes the reading and `next_step` for a useful action. The optional `figure_ids`, `table_ids` and `claim_ids` select supporting exhibits and claims owned by the section's items. Display each figure and logical table once. Define tables in the presentation catalog and provide readings for the selected visuals. Keep the remaining material in the ledger, table catalog and audit so that review records still resolve.

For example, with matching ledger IDs and evidence entries, a result section can tie a descriptive outcome to a measurement limitation and the most useful follow-up.

```json
{
  "schema_version": 3,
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

Reader checks validate the declared sections and displayed evidence references, visuals and values. Each evidence link opens its local artifact and includes the precise locator in its label when the ledger supplies one. The styled report and its full audit sidecar share the ledger. Review titles, summary, prose and figure annotations for scientific meaning, intent and support, including numerical claims outside verified cells.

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

Numeric cells reference passed atomic claims linked to the owner item. Their column unit must exactly match the claim's declared output unit; rendering performs no scientific unit conversion. Display precision uses 1..15 significant digits without turning a nonzero number into a rounded zero. Reader claim references resolve to a compact claim entry in v3 and to the audit appendix in earlier presentations. The complete sidecar retains exact asserted/recomputed values, source locators, units and tolerances. Display rounding never changes the verified model. A row-label column repeats when a wide table is split; every data column and row is retained. Plain text cells remain subject to semantic and claim-mapping review.

## Export and layout review

Resolve formats/language from the current task. For report deliverables with unspecified formats, provide Markdown for editable prose and offline HTML for controlled reading; retain JSON for structured results. These defaults do not require report exports for a concise question or an exploratory brief. Use the same ledger and presentation configuration for both reader formats. JSON remains presentation-independent. Export PDF only when requested, with an existing compatible Chromium browser and the optional websocket-client package; do not install optional dependencies automatically or describe HTML as a completed PDF.

```text
python -B "<skill_root>/tools/write_report.py" --ledger logs/evidence_ledger.json --presentation logs/presentation.json --format markdown --output results/diagnosis.md
python -B "<skill_root>/tools/write_report.py" --ledger logs/evidence_ledger.json --presentation logs/presentation.json --format html --output results/diagnosis.html
python -B "<skill_root>/tools/check_report_layout.py" --html results/diagnosis.html --output logs/layout_checks.json --preview-dir results/previews
```

Add `--theme logs/theme.json` to report/plot commands when overriding defaults. For a requested PDF, add `--pdf results/diagnosis.pdf` to the layout command. `--browser <executable>` selects an existing Chrome/Edge/Chromium; `--static-only` records browser checks as not checked. Use fresh report basenames and check/preview/PDF paths after revisions so stale files cannot be mistaken for successful outputs. An existing audit sidecar with different content is never overwritten; the `.audit.json` suffix is reserved for these sidecars, including against direct JSON export. `--work-dir` optionally selects an existing writable parent for the temporary browser profile. Browser startup failures remain failures; the shipped tool does not weaken the browser sandbox or use a personal profile.

The checker validates local links, anchors, heading hierarchy and offline resource structure. Browser checks use DevTools to set and verify exact desktop/narrow viewport widths, then inspect horizontal overflow, decoded images and completed font loading. They do not prove glyph coverage, vertical pagination quality, chart readability, numeric agreement or aesthetics. Screenshot previews show the first viewport only; inspect figures and later sections too. PDF export success means a fresh PDF was created, not that pagination passed.

Inspect actual HTML previews and, when requested, PDF pages: no clipped/overlapping text, missing glyphs, unreadable legends, isolated headings, excessively wide tables or detached captions. Review all materially different page types and dense/long sections; extend the review when an issue appears. Check short/long, multilingual, dense-comparison and insufficient-data reports when changing reusable presentation code. Compare claims/units/item coverage across formats. Record manual reviewer, artifact hashes, reviewed scope, findings and unresolved issues under logs; do not set delivery quality to passed until required checks actually finish. The renderer preserves recorded ledger assessments and clearly distinguishes them from checks on this new export.

## Shared edition checks and custom readers

For new retained HTML reader editions, resolve `assets/report/reader_edition_request.template.json` and run the shared check after export. Paths are relative to that request and each artifact carries its actual SHA256. Add an optional hashed `theme` descriptor when the export used a theme override. This opt-in interface checks declared content for presentation v2 and v3. Existing v1 exports and packages keep their historical behavior.

```text
python -B "<skill_root>/tools/check_reader_edition.py" --request logs/reader_edition_request.json --output logs/reader_edition_checks.json
```

The check reuses the evidence, numerical, presentation and review-record validators. It binds the reader to its ledger, audit, presentation and effective theme; checks declared item/claim/figure/table/reading coverage; compares marked image bytes, reading text and authored table rows/columns/rounded values/claim links; and verifies the local audit link and source hashes. Results distinguish `passed`, `partial` and `failed` (CLI exits 0, 2 and 1). A structural pass does not certify unmarked numerical prose, scientific meaning, CSS visibility, browser layout or a PDF. Repeated readings or shared candidate background results trigger advisory review cues, not automatic rejection. Inspect whether the actual marks support each key reading and retain that substantive review separately.

For v3, the checker expects the sections and displays selected by the validated presentation. A custom v3 edition can use the standard output as a markup example. It uses `data-reader-section` for the section ID and `data-reader-section-field` for visible `summary`, `scope`, `scope-limit`, `result`, `limitations` or `next_step` text. Its section heading uses `report_writer.anchor('result', section_id)`. Each `data-reader-evidence` contains one link with the artifact and locator label and uses the item ID and one-based entry number as its value, for example `P1/1`. Keep each visual and its reading in the owning result section. Preserve figure captions and mark the visible compact claim value with `data-reader-claim-value`. The `data-reader-item` inventory applies to v2. The other exhibit attributes remain common.

| Attribute | Place on | Value |
|---|---|---|
| `data-reader-item` | The nonempty visible section for an evidence item | Its ledger item ID |
| `data-reader-claim` | The visible claim record/value and its explanation | Its numeric claim ID |
| `data-reader-figure` | A figure or image containing the exact embedded ledger image bytes | Its stable figure ID |
| `data-reader-table` | The actual table; repeat the logical ID if split | Its presentation table ID |
| `data-reader-cell` | A numeric table cell's value span, excluding its reference label | Its claim ID; display the presentation's rounded text |
| `data-reader-reading` | The visible reading beside the visual | `figure:<id>` or `table:<id>` |

For marked tables, retain the presentation model's headers, row labels, columns and split-part order. Each numeric cell exposes only one value span and an adjacent claim-reference link labelled by the claim ID, optionally in square brackets. That link uses `report_writer.anchor('claim', claim_id)` (for example, C1 gives `#claim-4331`) and must reach one unique exposed target inside that same claim's visible record. Extra exposed text/numbers in a numeric cell fail this limited table contract; keep units and explanations in the declared headers or notes. The same claim may appear in multiple cells/tables with their separately declared display precision. An exposed `img` carrying the figure marker needs nonempty `alt`; a captioned `figure` container may carry the marker instead. Keep one `wireless-source-manifest` meta entry containing local `{path, sha256}` descriptors, including the checked audit sidecar, and a visible local audit link. Coverage attributes declare where evidence is represented; they cannot prove an arbitrary plot/prose is correct or find every unregistered number. Hidden/template markers do not count. Do not manufacture a figure or finding merely to fill an inventory.

For `renderer.kind: custom`, declare a hashed `entrypoint`, a `dependencies` list and a `configurations` list (the checked presentation and any theme override must be included). Entries use the same `{path, sha256}` shape. The checker reads these files but never executes declared code or fetches URLs. Hashes bind declared resources, not proof that the resources produced the HTML.

Keep a standard companion exported from the same ledger/presentation/theme. Freeze that companion using the existing workflow below, with its original audit supplied. Add `standard_companion: {reader, audit, snapshot_manifest}` to the custom request; each value is a hashed descriptor. The shared checker checks that companion, every declared package resource, the source edition binding, and that the archived ledger differs only by the declared artifact path rewrites. A custom request without this companion remains `partial` for this retained-reader contract. The verified portable package re-exports the **standard companion**; reproducing an arbitrary custom layout is `unsupported` by this interface, even when its structural check passes. Preserve the custom source/configuration separately if that additional edition is needed.

For a standard reader, an optional hashed `snapshot_manifest` descriptor checks its frozen package through the same path. An omitted snapshot is explicitly `not_checked`; the structural result is not a claim that freezing or re-export ran. Package verification is `package_verified_not_executed`: when actual relocation/re-export is required, run the packaged entry and review that new export separately. Checker outputs use fresh paths outside frozen packages and cannot replace evidence or declared resources.

## Reproducibility and extension boundaries

The renderer records theme, presentation settings and resource hashes in the audit sidecar linked from the appendix and checks protected inputs for mutation before saving. Keep run presentation/theme files, commands, layout results and review records with the analysis. Preserve v2/v3 ledger compatibility and JSON output; neither layout review nor file hashes certify scientific meaning or causal truth.

Freeze retained runs before later source edits. `snapshot_report.py` creates a fresh directory with a ledger copy, referenced artifacts, renderer source tree and `snapshot_manifest.json`. It remaps paths while preserving expected artifact hashes, numerical claims and historical assessments. Export from the packaged renderer so its HTML source manifest refers to stable archived resources rather than a mutable checkout:

```text
python -B "<skill_root>/tools/snapshot_report.py" --ledger logs/evidence_ledger.json --presentation logs/presentation.json --export-audit results/diagnosis.audit.json --output-dir results/frozen
python -B results/frozen/reexport.py --output-dir results/reexported --format html
python -B "<skill_root>/tools/check_report_layout.py" --html results/reexported/report.html --output logs/frozen_layout_checks.json --static-only
```

The package directory must not already exist. New packages save the source `SKILL.md` bytes as `skill/skill_instructions.md`, with the correct new path and unchanged hash in the manifest; an already archived `skill_instructions.md` is also retained when snapshotting again. This preserves instruction evidence without creating another skill entry. Keep packages outside skill-discovery directories and leave existing packages, filenames, manifests and expected hashes unchanged. Missing/changed source or numerical artifacts are rejected. `--skill-root` identifies the original renderer tree; optional `--source-root` supplies an archived tree with exact expected tool bytes for historical recovery. A historical snapshot must still match every recorded tool hash; this is not permission to update expected hashes or to waive evidence validation. Preserve the original ledger/report and the snapshot's path mapping. Old visual/semantic review records remain historical records; perform and record checks for each new export separately. Snapshot creation neither executes archived scripts nor installs dependencies.

Pass the original `--presentation` and any `--theme` override to the snapshot. Supply the original reading edition's `<basename>.audit.json` with `--export-audit` so a mismatched ledger, missing presentation or different effective theme fails before publication. For the default presentation, omit `--presentation` on both the original export and the snapshot. The manifest records the audit hash and the comparison result. Portable re-export reapplies the archived files and checks the settings recorded in the new reading edition's sidecar. This check covers ledger and configuration consistency; inspect tables, readings and layout in the final output. A ledger-only snapshot remains possible when no source reading edition is available; its `source_reader_edition.status` is `not_checked`.

New snapshots of the current renderer package their runtime tools and explicitly referenced evidence. Maintenance `test_*.py` files enter only when the ledger references them. Alternate or explicitly recovered renderer trees retain their complete top-level Python source for compatibility.

New packages also contain a standard-library `reexport.py` entry. After relocating the entire trusted package, use the desired installed Python:

```text
python -B "<moved-package>/reexport.py" --output-dir "<fresh-sibling-export-directory>"
```

Optional repeated `--format html`, `--format markdown`, or `--format json` selects exports (default all three). The entry verifies ledger, evidence, runtime and explicit-configuration hashes before invoking the packaged renderer with that Python. It does not use historical absolute execution paths, install dependencies or rerun original analyses. `reexport_commands` remains historical provenance. A new external directory preserves prior reports and sidecars, whose absolute audit context legitimately changes after relocation. After preflight succeeds, each export attempt records commands, exit codes and integrity status in the new `reexport_result.json`; exporter failures retain their diagnostic output. Failed preflight leaves no export directory. Hashes do not establish trust in archived executable code, and successful export does not establish new visual or semantic acceptance.

Add new language, presentation or export adapters without changing the analysis model or dataset assumptions. Use fresh synthetic probes and unchanged semantic inputs to verify that a visual revision preserves evidence. Keep generated reports, screenshots, PDFs and browser profiles out of skill commits.

Design references: [Cisco technical whitepaper](https://www.cisco.com/c/en/us/products/collateral/wireless/white-paper-c11-740788.pdf), [IBM Carbon typography](https://www.carbondesignsystem.com/building-blocks/foundations/typography/style-strategies). Browser implementation references: [Chrome DevTools protocol](https://chromedevtools.github.io/devtools-protocol/) and [Chrome Headless command line](https://developer.chrome.com/docs/automation-and-testing/headless-cli). Borrow reading hierarchy and consistency; do not copy corporate branding or scientific claims.
