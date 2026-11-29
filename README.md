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

Each packet contains the **duration** of the event, not just **state changes**. This makes DECW robust against network jitter, as each event is self-contained and can be scheduled independently.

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
- End-of-Transmission (EOT): a header-only packet with the Break flag set, telling the receiver to drain its jitter buffer
- Durations use variable resolution: 1ms steps up to 63ms, 2ms steps to 126ms, 8ms steps up to a 384ms cap (practical WPM range ~10-60)

**Benefits:**
- Self-contained packets (no dependency on previous packets)
- Jitter tolerant (duration preserved even if packet arrives late)
- Simpler receiver (just schedule event for X milliseconds)
- Better packet loss recovery (lost packet affects only one event)

### Protocol Variants

v2 (active, modular) implements three variants:

- **UDP** - Low latency, best for LAN (`protocol/udp.py`)
- **UDP+Timestamps** - Burst-resistant timing (`protocol/udp_ts.py`)
- **TCP+Timestamps** - Reliable delivery, burst-resistant, WiFi-optimized (`protocol/tcp_ts.py`)

v1 (legacy, archived) additionally has duration-based TCP and UDP+TS variants.
The WebSocket variant lives in the separate web platform project
([`../web_platform_tcp/`](../web_platform_tcp/)).

See [VERSIONS.md](VERSIONS.md) for the project version map. Detailed documentation:

- v2 (active, modular): [`apps/`](apps/) - test senders/receivers using the modular structure
- v1 (legacy, archived): [`versions/v1-legacy/`](versions/v1-legacy/)
- Web platform (separate repo): [`../web_platform_tcp/`](../web_platform_tcp/)

---

## How It Works in Practice: Two PCs, One Radio

The picture at the top of this page is the whole system: two machines, where you
key on one and a radio keys on the other. DECW carries only the keying between
them - not audio, not rig control.

### What runs where

| Site | Hardware |
| --- | --- |
| Local (you) | Paddles or straight key, plus a sound card for sidetone |
| Remote (radio) | Radio, plus a key interface on GPIO / relay / USB-serial |

Send and receive must come from the same protocol version - v1 and v2 use
different wire formats. Working pairs:

| Local PC (send) | Remote PC (receive, key the radio) | What you get |
| --- | --- | --- |
| `versions/v1-legacy/cw_usb_key_sender_tcp_ts.py <remote-ip>` | `versions/v1-legacy/cw_gpio_output_tcp_ts.py --pin 17 --buffer 150` | The only end-to-end path today that keys a real radio |
| [`../USB_HID/cw_xiao_sender_tcp_ts.py`](../USB_HID/cw_xiao_sender_tcp_ts.py) `<remote-ip> --wpm 25` | `apps/test_receiver_tcp_ts.py --jitter-buffer 150` | v2 HID paddles, remote side gives audio sidetone only |
| `apps/test_sender_udp_ts.py <remote-ip> 25 "CQ CQ"` | `apps/test_receiver_udp_ts.py --jitter-buffer 150` | Typed text, useful for bench testing the link |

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
on the wire:  [UP|60][UP|180][UP|60][UP|60][UP|180] ...
radio key:    ···▁▔▔▁▔▔▔▔▁▔▔▁     same shape, shifted by the buffer
```

### Points worth knowing

- **Keying is one-way.** Events flow local → remote; TCP+TS acknowledges only at
  the transport level. You hear the radio through a separate audio path, e.g.
  JackTrip as described in
  [hamlib-integration.md](versions/v1-legacy/DOC/hamlib-integration.md).
- **The remote side must be reachable.** Port-forward UDP 7357 or TCP 7356 on
  the remote router, or run both PCs over a VPN.
- **Buffer sizing:** LAN 0 ms, good internet 50-100 ms, poor internet/WiFi
  150-200 ms.
- **Slow keying compresses word gaps on base UDP.** That format caps a timing
  at 384 ms, and the largest value it can actually carry decodes as 376 ms -
  which is 7 dits only from about 22 WPM upwards. Below that the word gap
  arrives clamped, so the gap you hear is shorter than 7 dits. Decoding still
  recovers the word break, because a saturated spacing is read as "at least
  this long". The timestamp variants carry raw milliseconds and are unaffected,
  so use UDP+TS or TCP+TS for very slow keying.
- **Version mismatch is silent.** A v1 sender will not drive a v2 receiver, or
  the reverse - both may even use port 7355. Keep both ends on one version.
- **v2 receivers are audio-only for now.** The apps in `apps/` produce sidetone
  but do not drive GPIO, so keying a real radio today means the v1 GPIO output
  receivers, or wiring `audio/gpio.py` (`GPIOKeyer`) into your own receiver.
- **PTT is not a DECW signal.** Bit 2 of the header is reserved for it and always
  sent as 0; the radio follows the key line (break-in), or you switch PTT from
  the same interface.

---

## Quick Start

The active v2 implementation is the modular structure at the repository root
(`protocol/`, `buffer/`, `audio/`, `keyer/`, `apps/`). The complete legacy
implementation with all variants is in [`versions/v1-legacy/`](versions/v1-legacy/).

### Installation

**Linux (Fedora):**
```bash
sudo dnf install -y python3-pyaudio python3-pyserial python3-numpy portaudio
sudo usermod -a -G dialout $USER  # For serial port access, then log out/in
```

**Linux (Ubuntu/Debian):**
```bash
sudo apt install -y python3-pyaudio python3-serial python3-numpy portaudio19-dev
sudo usermod -a -G dialout $USER  # For serial port access, then log out/in
```

### Basic Usage (v2, modular)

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

### Basic Usage (v1, legacy)

```bash
cd versions/v1-legacy/

# Start receiver
python3 cw_receiver.py

# Send automated text (in another terminal)
python3 cw_auto_sender.py localhost 20 "CQ CQ CQ DE SM5ABC"

# Interactive line-by-line sender
python3 cw_interactive_sender.py localhost 25

# Hardware key (USB serial adapter)
python3 cw_usb_key_sender.py localhost iambic-b 25 /dev/ttyUSB0
```

### Network Jitter Buffer

For internet/WAN use, enable the jitter buffer to smooth network timing variations:

```bash
# Recommended for internet use (v2)
python3 apps/test_receiver_udp_ts.py --jitter-buffer 100

# v1 legacy receiver (duration-based UDP)
cd versions/v1-legacy/
python3 cw_receiver.py --jitter-buffer 100

# For TCP timestamp version (WiFi-optimized)
python3 apps/test_receiver_tcp_ts.py --jitter-buffer 150
```

**Buffer sizing:**
- LAN: 0ms (no buffer needed)
- Good Internet: 50-100ms
- Poor Internet/WiFi: 150-200ms

---

## Testing

The automated loopback harness (`tests/loopback_test.py`) validates the v2 wire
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

### Terminal-Based Python Implementation

The [`versions/v1-legacy/`](versions/v1-legacy/) directory contains the complete legacy Python reference implementation with:

- **Multiple protocol variants** (UDP, UDP+timestamps, TCP, TCP+timestamps)
- **Automated senders** (text-to-CW conversion)
- **Interactive senders** (line-by-line keying)
- **Physical key support** (USB serial adapters, iambic keyers)
- **GPIO output** (Raspberry Pi - drive transmitter relays)
- **Detailed documentation** (protocol specs, tuning guides)

See [versions/v1-legacy/README.md](versions/v1-legacy/README.md) for complete technical documentation.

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
Here we have a coupleof options.

### Serial or USB-interface alternatives
- USB HID interface
- USB HID (Vail adapter)
- Serial Interface

### USB HID Physical Key Interface

The **[`../USB_HID/`](../USB_HID/)** directory (separate project, one level up) contains a production-ready hardware interface:

- **Seeedstudio XIAO SAMD21** microcontroller
- **USB HID Keyboard protocol** (works on Linux/Windows/macOS)
**Quick Start:**
```bash
# 1. Upload firmware (Arduino IDE)
cd ../USB_HID/xiao_samd21_hid_key/
# Open .ino file, select Seeeduino XIAO board, upload

# 2. Wire your paddles
#    XIAO D2 → Dit paddle → GND
#    XIAO D1 → Dah paddle → GND

# 3. Run sender (from ../USB_HID/)
cd ../
python3 cw_xiao_sender_tcp_ts.py <receiver_ip> --wpm 25 --debug

# 4. Run receiver
cd ../protocol/apps/
python3 test_receiver_tcp_ts.py --jitter-buffer 150
```

**See [../USB_HID/README.md](../USB_HID/README.md) for complete setup guide, troubleshooting, and technical details.**

### Vail adapter hardware
See this - https://vailadapter.com/

**Note** Will require the same firmware as the HID interface.

### USB Serial Adapter for Physical Keys

**Pin assignments:**
```
DB-9 or USB-TTL adapter:
├─ Pin 8 (CTS) ──→ Dit paddle (or straight key)
├─ Pin 6 (DSR) ──→ Dah paddle
└─ Pin 5 (GND) ──→ Common ground
```
For straight key: Connect key between CTS and GND  
For iambic: Connect dit paddle to CTS, dah paddle to DSR

### Interfaces features together with the Sender-software
- **Iambic-keyer**
- **Straight key mode**
- **Real-time sidetone**

### Raspberry Pi GPIO Output

For driving physical transmitter keying circuits:

```bash
cd versions/v1-legacy/

# Basic usage (GPIO 17, active-high)
python3 cw_gpio_output.py

# Custom GPIO pin with buffer
python3 cw_gpio_output.py --pin 23 --buffer 150

```

**Hardware connection:** GPIO Pin → Relay/Transistor → Transmitter Key Input

See [versions/v1-legacy/README.md](versions/v1-legacy/README.md) for complete hardware setup details.

**Note** Serial interfaces can behave porly depending on supported sampling speed!

---

## Documentation

### Protocol Specifications

- [TCP-TS Protocol Specification](Doc/TCP_TS_PROTOCOL_SPECIFICATION.md) - TCP with timestamps for WiFi/burst-resistant timing
- [Timestamp Protocol Example](Doc/TIMESTAMP_PROTOCOL_EXAMPLE.md) - Detailed timing trace examples

### Implementation Documentation

Complete technical documentation is in the implementation directories:

- **[versions/v1-legacy/README.md](versions/v1-legacy/README.md)** - Python implementation guide (legacy)
  - Protocol specifications (packet format, timing)
  - Protocol variants (UDP, TCP)
  - Usage examples and command-line options
  - Jitter buffer tuning and configuration
  - Hardware setup (GPIO, USB serial)
  - Network performance and testing
  
- **[../web_platform_tcp/README.md](../web_platform_tcp/README.md)** - Web platform guide
  - WebSocket implementation
  - Browser requirements
  - Deployment instructions
  - Multi-user room features

---

## Project Status & Future Ideas

**Currently implemented (v2, modular):**
- ✅ UDP, UDP+timestamps and TCP+timestamps protocol variants
- ✅ Jitter buffer with word space detection
- ✅ Automated loopback test harness (wire format + all three pairs)
- ✅ Audio sidetone
- ✅ GPIO output (Raspberry Pi)
- ✅ Iambic keyer (via `keyer/` wrapper around `../vail-adapter-lib`)

**Also available (v1 legacy / related projects):**
- ✅ Duration-based TCP and UDP+TS variants (`versions/v1-legacy/`)
- ✅ Hardware key support, USB serial (`versions/v1-legacy/`)
- ✅ USB HID paddle interface (`../USB_HID/`)
- ✅ Real-time CW decoder (v1, web platform)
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
