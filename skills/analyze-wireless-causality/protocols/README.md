# Protocol Plugins

This directory holds **reusable protocol-level knowledge and schema templates** decoupled from the protocol-neutral core tools in `tools/`.

## Available Plugins

- [StarFlash / NearLink SLE (`protocols/sle/`)](sle/README.md): control-loop separation (TX power, cross-band RF selection, in-band channel/hopping, PHY rate, media bitrate) with SLE field semantics and control log templates.
- [IEEE 802.11 Wi-Fi (`protocols/wifi/`)](wifi/README.md): frame eligibility, directionality, censored retry-chain reconstruction, A-MPDU reference cautions, and Block Ack boundaries.

## Protocol Plugin Contract

To add a new protocol plugin (for example `bluetooth/`, `uwb/`, or `5g-nr/`) without modifying core statistical or reporting tools:

1. **Create `protocols/<protocol>/README.md`** covering:
   - Measurement roles mapped onto the protocol-neutral model in [measurement-contract.md](../references/measurement-contract.md).
   - Distinct control loops, observer endpoints, directionality, and known conflation hazards.
   - Links to protocol-specific reference guides under `references/` and any optional tested frame/log decoder under `tools/`.
2. **Add optional schema templates** using explicit `REPLACE_*` placeholders:
   - `field_semantics.template.json`: valid `schema_version: 1` profile matching [field-semantics.md](../references/field-semantics.md) and [field_semantics.py](../tools/field_semantics.py). Leave unverified `unit`, `kind`, `direction`, and `time_support` values as `null` until confirmed from authorized documentation.
   - `control_log_request.template.json`: valid `schema_version: 1` request matching [control-log.md](../references/control-log.md) and [control_log.py](../tools/control_log.py), keeping independent control loops separate. In the template, `limit_s: null` is an explicit unedited placeholder; at runtime, omit any budget phase that lacks an authorized numeric specification.
3. **Preserve strict hygiene boundaries**:
   - Store **zero** private paths, **zero** vendor-internal log filenames or proprietary column headers, **zero** dataset-derived thresholds, and **zero** test-case conclusions inside `protocols/`.
   - Copy templates into `<run_root>/logs/` during an investigation, resolve placeholders against authorized run inputs, and keep all run-specific mappings outside the reusable skill tree.
   - Follow [adaptive-control-diagnosis.md](../references/adaptive-control-diagnosis.md) when evaluating whether a control loop was eligible, delayed, constrained, or ineffective.
