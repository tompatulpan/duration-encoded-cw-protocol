# Project Versions

This project has gone through two major implementation generations. This file
is the authoritative map of what lives where and what is still used.

## Version overview

| Version | Location | Status | Description |
|---------|----------|--------|-------------|
| **v1 - Legacy monolithic** | `versions/v1-legacy/` | Archived, reference only | Flat single-file scripts, one file per sender/receiver variant |
| **v2 - Modular refactor** | `protocol/`, `buffer/`, `audio/`, `keyer/`, `utils/`, `apps/`, `tests/` | Active development (on `main`) | Layered package structure, shared components |

## v1 - Legacy monolithic (`versions/v1-legacy/`)

The original implementation (as it exists on the `main` branch). Every protocol
variant is a standalone script that duplicates its own copy of the keyer,
jitter buffer and sidetone logic.

- UDP packet format: 3 bytes `[sequence][key state][duration]`
- TCP packet format: length-prefix framing
- Includes FEC experiment (`FEC/`) and extensive docs (`DOC/`)
- `DOC/` also holds the original TCP-TS specification and the timestamp trace
  (`TCP_TS_PROTOCOL_SPECIFICATION.md`, `TIMESTAMP_PROTOCOL_EXAMPLE.md`). Both
  describe v1 and its own-state duration model; they are not the v2 spec
- Nothing in v2 imports from v1; it is kept as reference only

**Do not develop here.** Bug fixes belong in v2 modules.

## v2 - Modular refactor (repository root)

Layered structure extracted from v1 (started January 2026 on branch
`refactor/modular-structure`, merged into `main` and completed October 2026;
the branch is kept as an archive and is behind `main`):

```
protocol/   base.py (packet encode/decode, 3-byte header + event bytes)
            udp.py, udp_ts.py, tcp_ts.py, stats.py
buffer/     jitter.py (JitterBuffer - relative and timestamp-based scheduling)
audio/      sidetone.py (SidetoneGenerator), gpio.py (GPIOKeyer)
keyer/      wrapper around ../vail-adapter-lib (IambicKeyer, IambicKeyerSync)
utils/      morse.py (MORSE_CODE, timing), senders.py (BaseSender and the
            per-variant senders), decoder.py (SimpleMorseDecoder),
            receiver_output.py (sidetone/decode/stats shared by the receivers)
apps/       test senders/receivers for UDP, UDP+TS and TCP+TS
tests/      loopback_test.py          wire format, all pairs over sockets, decode
            decoder_test.py           key events -> text, 10-60 WPM
            digital_roundtrip_test.py text -> packets -> playout -> text, tempo
```

The migration is complete. The original January 2026 planning documents
(`MIGRATION_STATUS.md`, `RESTRUCTURE_MIGRATION.md`, `TESTING_RESULTS.md`)
are parked in `temp/` and superseded by this file. Deliberate deviations
from the original plan: no duration-based TCP module (only `tcp_ts.py`),
no `transport/` layer, and no pip packaging - `keyer/` wraps
`../vail-adapter-lib` via a path shim instead.

Important notes:

- v2 uses a **new packet format** (3-byte header: flags/sequence/client_id,
  then 1 event byte per key event, so a data packet is 4 bytes). It is
  wire-incompatible with v1 even though UDP duration-based traffic uses the
  same port 7355.
- The duration-based TCP module (`protocol/tcp.py`) was never extracted;
  only `tcp_ts.py` exists. v1 has `cw_protocol_tcp.py` if you need it.
- The base-UDP timing scheme cannot encode a spacing beyond **376 ms** (the
  8 ms band saturates there, not at the nominal 384 ms), which limits 7-dit
  word gaps to about 22 WPM and above. The timestamp variants carry raw
  milliseconds and have no such limit.

## Related projects (outside this repository)

- `../USB_HID/` - XIAO SAMD21 / ESP32 hardware keyer firmware and senders
- `../web_platform_tcp/` - browser-based web platform (Cloudflare Workers)
- `../vail-adapter-lib/` - shared keyer library used by `keyer/`

## Parked material (`temp/`, gitignored)

Unused material moved out of the way during the October 2026 cleanup.
Nothing in the active code references it. All of it is safe to delete once
you are sure you do not want it:

| Path | Size | What it is |
|------|------|------------|
| `temp/v1-legacy-venv/` | ~66 MB | Python virtualenv that lived inside v1 (regenerable with pip) |
| `temp/web_platform_legacy/` | ~299 MB | Old web platform copy, mostly `node_modules` (regenerable with npm) |
| `temp/web_platform_tcp_legacy/` | ~1 MB | Older copy of the web platform TCP experiments |
| `temp/usb_hid_legacy/` | ~350 KB | Superseded USB_HID copy (active version is `../USB_HID/`) |
| `temp/experimental_fec_RX/` | 4 KB | Empty leftover directory from removed FEC experiments |
| `temp/v1-legacy-log.txt` | 36 KB | Debug log found in v1 |
| `temp/MIGRATION_STATUS.md` | 8 KB | January 2026 migration tracker - closed, see notes above |
| `temp/RESTRUCTURE_MIGRATION.md` | 16 KB | January 2026 restructuring plan the migration superseded |
| `temp/TESTING_RESULTS.md` | 8 KB | January 2026 manual test notes - superseded by `tests/loopback_test.py` |
