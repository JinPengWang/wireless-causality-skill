# IEEE 802.11 Wi-Fi Protocol Plugin

This plugin links protocol-specific IEEE 802.11 diagnostic guidance and tested frame-analysis primitives into the protocol-neutral investigation workflow.

## Core References & Primitives

- [IEEE 802.11 frame analysis guide](../../references/wifi-analysis.md): direction and TA/RA eligibility, PHY configuration compatibility, 12-bit sequence-space retry chains, A-MPDU reference validation, and Block Ack reasoning.
- [Wi-Fi frame primitives (`tools/wifi_frames.py`)](../../tools/wifi_frames.py): tested helpers for censored retry-chain reconstruction and compressed single-TID Block Ack (64/256-bit) status checks.
- [Protocol-neutral measurement contract](../../references/measurement-contract.md): how air-side frame summaries map onto comparable windows, denominators, and independent experimental units.

## Key Interpretation Boundaries

- **Population & direction**: Keep QoS data, non-QoS data, management, and control frames separate; distinguish TA/RA from bridged source/destination addresses and monitor vantage points.
- **Retry chains & censoring**: Reconstruct attempt chains within `(capture/interface/channel/link, TA, RA, TID, fragment)` context, preserving left/right censoring rather than guessing unobserved attempts or configured retry limits.
- **A-MPDU aggregation**: Treat Radiotap A-MPDU reference numbers as capture-device metadata rather than globally unique transmitter truth; validate aggregate boundaries before inferring vendor aggregation policy.
- **Block Ack decoding**: Verify BA variant, byte/bit order, TID, and modulo-4096 sequence mapping; do not truncate unsupported multi-TID or multi-STA bitmaps.
