# Duration-Encoded CW Protocol (DECW)

**Real-Time Morse Code Transmission over IP Networks**

![DECW block diagram: paddles and a keyer on the local PC feed a DECW sender, key events travel over UDP or TCP, and a DECW receiver, jitter buffer and GPIO or relay interface key the radio on the remote PC. Radio audio returns to the operator on a separate stream.](Doc/diagrams/two_pc_setup.svg)

*You key on a local PC, the radio keys at a remote site, and DECW carries the
keying in between. Audio takes its own path - see
[How It Works in Practice](#how-it-works-in-practice-two-pcs-one-radio) below.
Diagram source: [`Doc/diagrams/two_pc_setup.svg`](Doc/diagrams/two_pc_setup.svg).*

---

## What is DECW?

Duration-Encoded CW (DECW) is a protocol for transmitting Morse code timing information over IP networks (UDP/TCP) intended primarily for **remote control**. Unlike text-based approaches, DECW transmits **raw key events with precise timing**, preserving the operator's natural keying rhythm and "fist".

Each packet carries the **duration** of a key state, not just **state changes**. Every event is self-describing, so a late packet still says exactly how long the state it reports lasted - the receiver never has to infer timing from arrival times.

**Status:** 🚧 In development - Features and structure subject to change

**Design Goal:** Simple, cross-platform setup using Python - no complex dependencies or compilation required.

---

## Core Concepts

### Why "Duration-Encoded"?

Each packet is a 3-byte header (`[version/flags][sequence][client_id]`) followed
by one event byte per key event. The event byte packs the new key state plus the
duration of the previous state:

```
[01][seq=5][id=0x42][UP|180ms] = "Key was DOWN for 180 milliseconds"
```

**How it works:**
- Manual keying: When key changes state, send packet with new state + previous state's duration
- Example: Press key → starts timer → release key (180ms later) → send `[UP][180ms]`
- Receiver: Play each state for its specified duration
- End-of-Transmission (EOT): base UDP sends a header-only packet with the Break flag set, the timestamp variants send a `state=0xFF` record. Either way it means "drain the buffer, this transmission is done"
- Base UDP durations use variable resolution: 1ms steps up to 63ms, 2ms steps to 126ms, then 8ms steps - the largest value the wire can carry is **376ms**, and values in that band round down (150ms arrives as 144ms). The timestamp variants carry raw milliseconds

**Benefits:**
- Self-describing packets: a late event still carries its own length
- Jitter tolerant: timing survives a delayed or coalesced arrival
- Simple receiver: play a state, then play the next when the duration says so
- A lost packet costs the element it carried; the schedule re-anchors on the next event that does arrive

### Protocol Variants

Three variants, each with its own wire format and port:

| Variant | Port | Module | Use |
| --- | --- | --- | --- |
| **UDP** | 7355 | `protocol/udp.py` | Lowest latency; LAN |
| **UDP+Timestamps** | 7357 | `protocol/udp_ts.py` | Burst-resistant timing over internet paths |
| **TCP+Timestamps** | 7356 | `protocol/tcp_ts.py` | Reliable delivery; WiFi, cellular, congested links |

Full wire format, timing rules and receiver behaviour:
[Doc/DECW_PROTOCOL_SPECIFICATION.md](Doc/DECW_PROTOCOL_SPECIFICATION.md).
Test senders and receivers: [`apps/`](apps/). A WebSocket variant lives in the
separate web platform project ([`../web_platform_tcp/`](../web_platform_tcp/)).

---

## How It Works in Practice: Two PCs, One Radio

The picture at the top of this page is the whole system: two machines, where you
key on one and a radio keys on the other. DECW carries only the keying between
them - not audio, not rig control.

### What runs where

| Site | Hardware |
| --- | --- |
| Local (you) | Paddles or straight key, plus a sound card for sidetone |
| Remote (radio) | Radio, plus a key interface on GPIO / relay |

Sender and receiver must implement the same variant; the three wire formats are
not interchangeable. Working pairs:

| Local PC (send) | Remote PC (receive) | What you get |
| --- | --- | --- |
| [`../USB_HID/cw_xiao_sender_tcp_ts.py`](../USB_HID/cw_xiao_sender_tcp_ts.py) `<remote-ip> --wpm 25` | `apps/test_receiver_tcp_ts.py --jitter-buffer 150` | HID paddles locally, audio sidetone on the remote side |
| `apps/test_sender_udp_ts.py <remote-ip> 25 "CQ CQ"` | `apps/test_receiver_udp_ts.py --jitter-buffer 150` | Typed text, useful for bench testing the link |
| `apps/test_sender_udp.py <remote-ip> 20 "CQ"` | `apps/test_receiver_udp.py --jitter-buffer 50` | Base UDP pair, lowest latency |

### What happens on one key press

1. You close the key. The keyer shapes a clean element and the sidetone sounds
   locally, so your timing feels normal.
2. When the key returns to up, the sender puts the finished element into a
   packet: `[UP][duration of the down state]`.
3. That packet crosses the network as one UDP datagram or one TCP frame.
4. The receiver queues it in the jitter buffer and plays the state for exactly
   that duration on the radio key line.
5. Added latency is roughly network one-way delay plus the buffer. The radio
   transmits later than you keyed, but with your original rhythm.

The protocol preserves a shape, not a clock:

```
your hand:    ▁▔▔▁▔▔▔▔▁▔▔▁
on the wire:  [DOWN|60][UP|60][DOWN|180][UP|60] ...
radio key:    ···▁▔▔▁▔▔▔▔▁▔▔▁     same shape, shifted by the buffer
```

### Points worth knowing

- **Keying is one-way.** Events flow local → remote; TCP+TS acknowledges only at
  the transport level. You hear the radio through a separate audio path, for
  example JackTrip.
- **The remote side must be reachable, and protected.** Run both PCs over a VPN,
  or forward UDP 7355, UDP 7357 or TCP 7356 (matching the variant you use) with
  a firewall rule that only allows your sender's address. DECW has no
  authentication, so anyone who reaches the port can key the radio - see
  [security considerations](Doc/DECW_PROTOCOL_SPECIFICATION.md#11-security-considerations).
- **Buffer sizing:** LAN 0 ms, good internet 50-100 ms, poor internet/WiFi
  150-200 ms.
- **A delay is heard, not swallowed.** The buffer carries lateness into the
  keying instead of discarding elements: an event that arrives late is played
  late, so the rhythm shifts rather than losing a dit. Only a stall beyond 2 s
  skips events, and the statistics report `skipped_events` when that happens.
  On base UDP a detected word space re-anchors the timeline, which is what keeps
  drift from building up across a long transmission. The timestamp variants
  schedule on the sender's own clock and never play a state shorter than the
  duration on the wire, so a burst that delivers several events at once is heard
  as one long element followed by the correct ones - never as a click.
  Fidelity of the keyed output comes first; decoding is a test aid, so a delay
  that garbles the decoded text is acceptable.
- **Slow keying compresses word gaps on base UDP.** That format caps a timing
  at 384 ms, and the largest value it can actually carry decodes as 376 ms -
  which is 7 dits only from about 22 WPM upwards. Below that the word gap
  arrives clamped, so the gap you hear is shorter than 7 dits. Decoding still
  recovers the word break, because a saturated spacing is read as "at least
  this long". The timestamp variants carry raw milliseconds and are unaffected,
  so use UDP+TS or TCP+TS for very slow keying.
- **The apps are audio-only for now.** The receivers in `apps/` produce sidetone
  but do not drive GPIO, so keying a real radio means wiring `audio/gpio.py`
  (`GPIOKeyer`) into a receiver of your own.
- **PTT is not a DECW signal.** Bit 2 of the header is reserved for it and always
  sent as 0; the radio follows the key line (break-in), or you switch PTT from
  the same interface.

---

## Quick Start

The implementation is the modular structure at the repository root
(`protocol/`, `buffer/`, `audio/`, `keyer/`, `utils/`, `apps/`).

### Installation

**Linux (Fedora):**
```bash
sudo dnf install -y python3-pyaudio python3-numpy portaudio
```

**Linux (Ubuntu/Debian):**
```bash
sudo apt install -y python3-pyaudio python3-numpy portaudio19-dev
```

`pyaudio` and `numpy` are only needed for sidetone; the protocol and buffer
modules are stdlib-only, and a missing audio stack falls back to visual output.
GPIO output needs `RPi.GPIO` on the receiver, and the iambic keyer needs
`../vail-adapter-lib` installed as a package - both optional, see
[requirements.txt](requirements.txt).

### Basic Usage

```bash
# Start receiver (terminal 1)
python3 apps/test_receiver_udp.py --jitter-buffer 50

# Send automated text (terminal 2)
python3 apps/test_sender_udp.py localhost 20 "CQ CQ CQ DE SM5ABC"

# Decode what is received back to text (opt-in, off by default)
python3 apps/test_receiver_udp.py --jitter-buffer 50 --decode
python3 apps/test_receiver_udp.py --jitter-buffer 50 --decode --wpm 20

# UDP with timestamps (burst-resistant)
python3 apps/test_receiver_udp_ts.py --jitter-buffer 150
python3 apps/test_sender_udp_ts.py localhost 20 "CQ CQ"

# TCP with timestamps (WiFi-optimized)
python3 apps/test_receiver_tcp_ts.py --jitter-buffer 150
python3 apps/test_sender_tcp_ts.py localhost 20 "CQ CQ"
```

Receivers print a live `[DECODED]` line that rewrites its last, still
incomplete character, then the settled text after `[EOT]`. Decoding estimates
the keying speed from the received elements, so `--wpm` is only a seed and can
be left out when the speed is unknown.

### Network Jitter Buffer

For internet/WAN use, enable the jitter buffer to smooth network timing variations:

```bash
# Recommended for internet use
python3 apps/test_receiver_udp_ts.py --jitter-buffer 100

# For TCP timestamp version (WiFi-optimized)
python3 apps/test_receiver_tcp_ts.py --jitter-buffer 150
```

**Buffer sizing:**
- LAN: 0ms (no buffer needed)
- Good Internet: 50-100ms
- Poor Internet/WiFi: 150-200ms

---

## Testing

The automated loopback harness (`tests/loopback_test.py`) validates the wire
format and all three sender/receiver pairs over 127.0.0.1, with no network or
audio hardware required:

```bash
python3 tests/loopback_test.py                          # full run
python3 tests/loopback_test.py --wpm 30 --message "CQ"  # faster run
python3 tests/loopback_test.py --verbose                 # show all output
```

It runs unit tests of the packet encode/decode in `protocol/base.py`, the
decoder tests in `tests/decoder_test.py`, the digital round-trip and tempo
tests in `tests/digital_roundtrip_test.py`, then loopback tests of each pair
(UDP, UDP+TS, TCP-TS) checking event counts, EOT handling, packet loss rate and
received dit timing - including repeated transmissions that exercise EOT
resynchronization, and a final pass that decodes a message through real
sockets. Exit code 0 = all pass.

The two focused suites run on their own, without network or audio:

```bash
python3 tests/digital_roundtrip_test.py   # text -> packets -> playout -> text
python3 tests/decoder_test.py             # key events -> text, 10-60 WPM
```

`digital_roundtrip_test.py` also checks tempo: every key state must be held
for its true length, with the expected dits, dahs and gaps derived from the
Morse table rather than from the sender, so a shift between states cannot hide.

---

## Implementation Overview

### Modular structure

| Directory | Contents |
| --- | --- |
| `protocol/` | `base.py` (header, event byte, timing code), `udp.py`, `udp_ts.py`, `tcp_ts.py`, `stats.py` |
| `buffer/` | `jitter.py` - jitter buffer, relative and timestamp-based scheduling |
| `audio/` | `sidetone.py` (`SidetoneGenerator`), `gpio.py` (`GPIOKeyer`) |
| `keyer/` | Iambic keyer wrapper around `../vail-adapter-lib` |
| `utils/` | `morse.py` (Morse table, WPM timing), `senders.py` (`BaseSender` and the per-variant senders), `decoder.py`, `receiver_output.py` (sidetone, decode and statistics shared by the receiver apps) |
| `apps/` | Test senders and receivers for the three variants |
| `tests/` | Loopback harness and the two focused suites |
| `Doc/` | Protocol specification and supporting documents |

### Web Platform Implementation

The [`../web_platform_tcp/`](../web_platform_tcp/) directory (separate project, one level up) contains an experimental browser-based implementation:

- **WebSocket-based** (JSON event protocol)
- **Multi-user rooms** (practice with multiple operators)
- **Real-time CW decoder** (Morse to text)
- **Web Audio API** (sidetone generation)
- **No installation required** (works in any modern browser)

See [../web_platform_tcp/README.md](../web_platform_tcp/README.md) for web platform details.

---

## Hardware Setup

The local key is a paddle or straight key behind a USB HID interface.

### USB HID Physical Key Interface

The hardware interface is provided by the shared library
**[vail-adapter-lib](https://github.com/tompatulpan/vail-adapter-lib)**
(cloned one level up as `../vail-adapter-lib/`, also wrapped by this repo's
`keyer/` package):

- **Seeedstudio XIAO SAMD21** microcontroller
- **USB HID Keyboard protocol** (works on Linux/Windows/macOS)
- **Python side**: `HIDReader` (raw hidraw paddle input), `PaddleManager`
  (custom vs Vail firmware auto-detection), iambic keyers

**Quick Start:**
```bash
# 1. Upload firmware (Arduino IDE)
#    Firmware sources: ../USB_HID/xiao_samd21_hid_key/ (sibling project)
#    Open .ino file, select Seeeduino XIAO board, upload

# 2. Wire your paddles
#    XIAO D2 → Dit paddle → GND
#    XIAO D1 → Dah paddle → GND

# 3. Run receiver (this repo)
cd apps/
python3 test_receiver_tcp_ts.py --jitter-buffer 150

# 4. Run a sender
#    DECW test senders for this hardware live in the sibling
#    ../USB_HID/ project (not part of this repo):
cd ../USB_HID/
python3 cw_xiao_sender_tcp_ts.py <receiver_ip> --wpm 25 --debug
```

**See the [vail-adapter-lib README](https://github.com/tompatulpan/vail-adapter-lib/blob/main/README.md) for the Python API, firmware types, and udev setup.**

### Vail adapter hardware
See this - https://vailadapter.com/

**Note** Will require the same firmware as the HID interface.

### Keyer features

- **Iambic keyer**
- **Straight key mode**
- **Real-time sidetone**

### Raspberry Pi GPIO Output

To drive a physical transmitter keying circuit, wire `audio/gpio.py`
(`GPIOKeyer`) into your receiver. It is a class, not a CLI app:

```python
from audio.gpio import GPIOKeyer

keyer = GPIOKeyer(pin=17, active_high=True)   # BCM numbering
# in the jitter buffer playout callback:
#     keyer.set_key_state(key_down)
# on shutdown:
#     keyer.cleanup()
```

**Hardware connection:** GPIO pin → relay/transistor → transmitter key input

The GPIO line follows playout timing, so run the receiver with a jitter buffer
(50 ms on a LAN, 150-200 ms over WiFi) exactly as you would for sidetone.

---

## Documentation

### Protocol Specifications

- [DECW Protocol Specification](Doc/DECW_PROTOCOL_SPECIFICATION.md) - wire format, timing model and receiver rules for all three variants
- [Event Batching Proposal](Doc/EVENT_BATCHING_PROPOSAL.md) - WebSocket (web platform) idea, not implemented, background only

### Implementation Documentation

- **[VERSIONS.md](VERSIONS.md)** - project version map and directory layout
- **[versions/v1-legacy/DOC/](versions/v1-legacy/DOC/)** - v1 documents, including the Windows packaging plan and the original TCP-TS spec
- **[../web_platform_tcp/README.md](../web_platform_tcp/README.md)** - web platform guide (separate project)
  - WebSocket implementation
  - Browser requirements
  - Deployment instructions
  - Multi-user room features

---

## Project Status & Future Ideas

**Currently implemented:**
- ✅ UDP, UDP+timestamps and TCP+timestamps protocol variants
- ✅ Jitter buffer with word space detection
- ✅ Reference Morse decoder for testing (`utils/decoder.py`, `--decode` on the receivers)
- ✅ Automated loopback test harness (wire format + all three pairs)
- ✅ Audio sidetone
- ✅ GPIO output class for Raspberry Pi (`audio/gpio.py`; not yet wired into the receiver apps)
- ✅ Iambic keyer (via `keyer/` wrapper around `../vail-adapter-lib`)

**Related projects:**
- ✅ USB HID paddle interface ([vail-adapter-lib](https://github.com/tompatulpan/vail-adapter-lib))
- ✅ Web platform, experimental (`../web_platform_tcp/`)

**Future possibilities:**
- ESP32 HID variant (TinyUSB issues to resolve)
- Multi-operator relay server
- Additional error correction methods

---

## Acknowledgments

Inspired by:
- Protocol concept: Wolfgang Buescher (DL4YHF)
- Iambic keyer reference: Steve Haynal (n1gp/iambic-keyer)
- USB HID inspired by the Vail-CW adapter project - https://github.com/Vail-CW
- Ideas and testing: Stu (KZ4LN)
- Testing: Fabian Kurz (DJ5CW/SO5CW)

---

**Happy CW operating!**  
73 de SM0ONR
