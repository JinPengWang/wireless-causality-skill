# StarFlash / NearLink SLE Protocol Plugin

This plugin provides reusable StarFlash / NearLink SLE diagnostic templates and structural guidance built on [SLE control guidance](../../references/sle-controls.md) and [adaptive control diagnosis](../../references/adaptive-control-diagnosis.md).

## Separate Orthogonal SLE Mechanisms

Before aggregating telemetry or attributing degradation to a single knob, keep these five aspects distinct:

| Axis | What to verify from authorized sources | Common conflation hazard |
|---|---|---|
| **Transmit power (`tx_power`)** | Transmitter identity, controlled link direction, policy inputs, trigger/hold timers, allowed power steps, requested vs applied state | Treating a power-index code as physical dBm, or assuming the highest observed sample equals the configured cap |
| **Cross-band RF selection (`rf_selection`)** | Active band, eligible candidate bands, device capability/switch flags, comparable scan freshness, switch interruption cost, decision vs effective time | Blaming late switching when no superior eligible candidate existed at the time of degradation |
| **In-band channel & hopping (`channel_hopping`)** | Per-channel quality, usable channel mask, hopping-map update vs effective activation, actual channel exposure | Using a band-wide scan average to infer that the actively used channel set was impaired |
| **PHY rate / MCS (`phy_rate`)** | Air-interface modulation/coding rate, retransmission burden, and link-layer effective delivery | Treating raw PHY rate as application goodput or ignoring retransmission overhead |
| **Media / audio bitrate (`media_bitrate`)** | Codec target/actual bitrate, interval delivered bytes, receiver buffer/playout continuity | Confusing protective media bitrate adaptation or traffic load variation with RF link collapse |

## Measurement & Unit Cautions

- Separate **link handles** from **physical device identities**; handles can be reassigned across reconnects or dual-earbud links.
- Separate **interval delivered bytes** from **audio/media bitrate** and verify the exact statistical interval rather than assuming the print interval.
- Never subtract unverified RSSI and interference/noise columns across different observers, directions, units, or bandwidths to infer SINR.
- Leave unconfirmed `unit`, `kind`, `direction`, and `time_support` attributes as `null` in the field semantics profile until verified against authorized documentation.

## Templates

Copy these templates into your investigation `<run_root>/logs/` directory and replace every `REPLACE_*` placeholder with authorized, reviewed values:

- [field_semantics.template.json](field_semantics.template.json): generic SLE semantic roles for [field_semantics.py](../../tools/field_semantics.py) (see [field-semantics.md](../../references/field-semantics.md)).
- [control_log_request.template.json](control_log_request.template.json): separate `tx_power` and `rf_selection` control-timing template for [control_log.py](../../tools/control_log.py) (see [control-log.md](../../references/control-log.md)).
