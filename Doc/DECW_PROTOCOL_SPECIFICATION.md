# DECW Protocol Specification (v2)

**Duration-Encoded CW over IP - wire format, timing rules and receiver behaviour**

Applies to the active v2 implementation: `protocol/`, `buffer/`, `audio/`,
`keyer/`, `utils/`, `apps/`, `tests/`.

The v1 implementation under `versions/v1-legacy/` is a different, wire-
incompatible protocol and is out of scope here; its documents are in
`versions/v1-legacy/DOC/`.

**Normative source:** this document describes the behaviour of the v2 code. Where
this text and the code disagree, the code in `protocol/`, `buffer/` and `apps/`
is correct and this document has a bug.

---

## 1. Scope

DECW carries Morse key state and timing from a sender to a receiver so a remote
radio can be keyed with the operator's own rhythm. It carries no audio, no rig
control, and no PTT (see §3.2). Keying is one-way: the receiver never reports
keying back to the sender.

Three variants are specified, each with its own port:

| Variant | Module | Port | Transport | Timing source |
| --- | --- | --- | --- | --- |
| UDP | `protocol/udp.py` | 7355 | UDP datagram | duration code only |
| UDP+TS | `protocol/udp_ts.py` | 7357 | UDP datagram | sender timestamp, duration as floor |
| TCP+TS | `protocol/tcp_ts.py` | 7356 | TCP stream | sender timestamp, duration as floor |

A variant name identifies a wire format, not a network. Using UDP+TS on a LAN is
valid; using UDP on the open internet works but drops events.

---

## 2. Common concepts

### 2.1 What a duration means

Every event carries one duration: **the length of the state that just ended**,
not the length of the state being announced. A key-down event therefore carries
the spacing that preceded the element, and the key-up event carries the element
itself:

```
key up  (60 ms)  ->  [DOWN|60]   i.e. "the key was UP for 60 ms"
key down (48 ms) ->  [UP|48]     i.e. "the key was DOWN for 48 ms"
```

This is the single most load-bearing rule in the format. A receiver that treats
the duration as the new state's length holds every state for the previous one's
length, which inverts the rhythm.

### 2.2 States and alternation

Valid key states are DOWN (tone) and UP (spacing) and they must alternate. A
receiver may report a repeated state as an error and continue; it must not
assume the stream is consistent.

### 2.3 End of Transmission

EOT tells the receiver that the transmission is complete and that whatever is
still queued should be played out before the line is considered finished. The
encoding differs per variant (§4.4, §5.4, §6.4), but two rules hold everywhere:

- EOT **must not consume a sequence number**. The receivers' loss accounting
  depends on the next data packet following the last one by exactly one.
- In the timestamp variants EOT clears the sender's epoch, so the next
  transmission starts again at timestamp 0.

### 2.4 Pacing

The sender must pace in real time: send the event, then sleep for that event's
duration. Timestamps describe when events happened, not when packets left the
socket. A sender that emits a burst without sleeping produces a transmission
that the receiver will faithfully play back at the wrong tempo.

### 2.5 One event per packet

The v2 senders put exactly one event byte or event record in each packet. The
base-UDP parser accepts several event bytes per datagram (§4.2), but no sender
uses that; batching is only a proposal in `Doc/EVENT_BATCHING_PROPOSAL.md`
(written for the WebSocket platform, not for DECW packets).

---

## 3. Timing model

### 3.1 Morse timing

At speed *W* words per minute, dit length in milliseconds is `1200 / W`. The
apps derive all intervals from that:

| Interval | Length |
| --- | --- |
| dit (element) | `1200 / W` |
| dah | 3 dits |
| element space | 1 dit |
| character space | 3 dits |
| word space | 7 dits |

The apps accept 5-60 WPM. The upper limit is a sender setting, not a wire
limit; the lower limit is bounded by the base-UDP duration range (§4.3).

### 3.2 PTT

PTT is not a DECW signal. Bit 2 of the base-UDP flags byte is reserved and
always sent as 0. The radio follows the key line (break-in), or PTT is switched
from the same interface.

### 3.3 Clocks

Only the timestamp variants carry a clock, and it is the sender's, expressed as
milliseconds since the first packet of the transmission. There is no
synchronised time base and no requirement on absolute clock accuracy; the
receiver derives an offset from the packets it sees (see §5.3). Both ends
measure intervals with a monotonic clock (`time.monotonic()`), so a wall-clock
adjustment such as an NTP step in the middle of a transmission cannot disturb
timestamps or scheduling.

---

## 4. Variant 1: UDP (duration-based)

### 4.1 Header

Three bytes, followed by one event byte per event.

| Byte | Field | Contents |
| --- | --- | --- |
| 0 | flags | bits 7-6 version = `01`; bit 5 training = 0; bit 4 echo request = 0; bit 3 break request (EOT); bit 2 PTT = 0 (reserved); bits 1-0 keyer mode = `00` (straight) |
| 1 | sequence | 0-255, wraps; incremented once per data packet |
| 2 | client_id | sender identity, default `0x42` |

The normal flags byte is `0x40`; with the break bit set it is `0x48`.

### 4.2 Event byte

| Bits | Meaning |
| --- | --- |
| 7 | key state: 1 = DOWN, 0 = UP |
| 6-0 | timing code for the state that just ended |

A four-byte data packet is one event. The parser also accepts longer packets
(several event bytes, same header), which no v2 sender produces.

### 4.3 Timing code (7 bits)

| Code range | Duration | Resolution |
| --- | --- | --- |
| `0x00`-`0x3F` | 0-63 ms | 1 ms |
| `0x40`-`0x5F` | 64-126 ms | 2 ms, `64 + 2*(code-0x40)` |
| `0x60`-`0x7F` | 128-376 ms | 8 ms, `128 + 8*(code-0x60)` |

Encoder: `<= 63` direct; `<= 126` the 2 ms band; `<= 384` the 8 ms band with the
index clamped to 31; anything larger saturates at `0x7F`.

Consequences an implementer must design for:

- **The largest value the wire can carry is 376 ms**, not 384. A 7-dit word gap
  exceeds that below roughly 22 WPM, so slow keying arrives clamped and the
  audible gap is short. The timestamp variants carry raw milliseconds and are
  unaffected.
- **The 8 ms band quantises down.** 150 ms is sent as 144, 300 ms as 296.
- A 127 ms duration encodes as 126 ms; the bands meet at 126/128.

### 4.4 EOT

A header-only packet: 3 bytes, flags `0x48`, the current sequence number
unchanged, no payload. It signals "drain the buffer", nothing more.

### 4.5 Transport

Plain datagrams on port 7355, best-effort send and receive buffers of 1 MB.
Delivery, ordering and duplication are not guaranteed.

### 4.6 Loss accounting

The receiver compares each arriving sequence number against the previous one
plus one and accumulates the difference modulo 256. In this variant the
receiver's expected sequence is **not** reset at EOT, which is why §2.3 forbids
EOT from consuming a number.

A lost packet costs the element it carried and corrupts the following
transition: the scheduler anchors each event to the surviving event's start
(§4.7), so the gap during a loss is shortened rather than skipped cleanly.

### 4.7 Receiver scheduling

With `--jitter-buffer 0` (the default) events play immediately and network
jitter is passed straight to the key line. With a buffer, `buffer/jitter.py`
applies these rules:

- The first event of a transmission, and the first event after a word-space
  reset, is scheduled at `now + buffer`.
- Every later event is scheduled at `previous event start + this event's
  duration` (§2.1 makes that the true switch instant).
- A word space is detected adaptively: during warm-up (fewer than 10 samples) a
  gap of 300 ms or more; afterwards `max(225 ms, 4 x median gap)`. A detected
  word space re-anchors the timeline at `now + buffer`, which is what stops
  drift accumulating across a long transmission.
- An event whose playout time is already past is played as soon as possible
  (`now + 1 ms`) and counted as a timeline shift. Lateness is turned into a
  shifted rhythm, never into a lost element.
- A gap of more than 2 s between arrivals clears the queue and the anchor, so
  the next transmission starts clean.

---

## 5. Variant 2: UDP+TS (timestamps)

### 5.1 Packet

7 or 8 bytes, no header block:

| Field | Size | Contents |
| --- | --- | --- |
| sequence | 1 | 0-255, wraps; incremented once per data packet |
| state | 1 | `0x00` UP, `0x01` DOWN, `0xFF` EOT |
| duration | 1-2 | raw milliseconds: 1 byte if `<= 255`, else 2 bytes big-endian |
| timestamp | 4 | milliseconds since the first packet of this transmission, big-endian |

The receiver distinguishes the two duration widths by packet length (7 bytes =
1-byte duration, 8 bytes = 2-byte). No timing quantisation is applied in this
variant: what the sender writes is what the receiver reads.

### 5.2 Sender

The first packet of a transmission sets the epoch and carries timestamp 0; every
later packet carries `(now - epoch)` in whole milliseconds. The sender's socket
is bound to an ephemeral local port and sends to the receiver's port 7357.

### 5.3 Receiver

- Every packet gives `offset = now - timestamp/1000`, and the receiver keeps the
  **smallest** offset seen since the transmission (or sender address) began.
  Every event's absolute time is `offset + timestamp/1000`. A packet delayed on
  the way produces a larger offset and is ignored, so the grid is anchored to
  the fastest packet rather than to whichever arrived first: a delayed first
  packet would otherwise put the grid late for the whole transmission. A new
  sender address resets the offset (and the jitter buffer); so does EOT.
  Clock drift between the machines is not tracked; it is negligible over a
  single transmission (50 ppm is 3 ms per minute) and the chaining floor below
  absorbs it. When a faster packet lowers the offset mid-transmission, only
  events added afterwards use the new grid: they are scheduled slightly earlier
  and, if that lands before an already scheduled state ends, the chaining floor
  holds them back. The cost is at most a few counted timeline shifts.
- Playout is `absolute + buffer`, but floored by the chained value described in
  §4.7: `playout = max(absolute + buffer, previous start + duration)`. The floor
  is not a fallback branch, it applies to every event. Its purpose is to
  guarantee that a state is never played shorter than the wire says it is: when
  a burst delivers several events whose absolute times have already passed,
  clamping each to "now" would compress a character into a click, whereas the
  floor produces one long element followed by correct ones.
- Events whose absolute time is in the past are counted as timeline shifts.
- Loss accounting is by sequence number, as in §4.6; EOT packets bypass that
  tracking.

### 5.4 EOT

`[seq][0xFF][0x00][timestamp]`, 7 bytes. The sequence number is not incremented
and the sender's epoch is cleared.

---

## 6. Variant 3: TCP+TS

### 6.1 Framing

One TCP connection carries one transmission. Each packet is a 2-byte big-endian
length prefix followed by the payload; the prefix counts the payload only.

Payload is identical to UDP+TS: sequence, state, duration (1-2 bytes), timestamp
(4 bytes) = 7 or 8 bytes, so a framed packet is 9 or 10 bytes.

### 6.2 Connection

The receiver listens on port 7356 with a backlog of 1 and `SO_REUSEADDR`. The
sender connects with a 5 s timeout, then enables `TCP_NODELAY` (small,
latency-sensitive packets) and keepalive where the platform offers it (idle 60 s,
interval 10 s, 3 probes).

Reaching EOT ends the connection: the receiver drains its buffer and closes the
client socket, then waits for a new connection. **A sender that transmits again
must reconnect.** Reusing the socket after EOT is not part of the protocol.

### 6.3 Receiver

Per connection, the receiver clears its timeline offset and resets the jitter
buffer (including gap statistics) before playing. Scheduling, the offset rule
and the chaining floor follow §5.3. The word-space re-anchoring of §4.7 does not apply here: the
absolute grid already re-anchors on the sender's own clock. Because TCP
guarantees delivery and order, the sequence byte is carried but not used for
loss accounting.

### 6.4 EOT

Same record as UDP+TS (`[seq][0xFF][0x00][timestamp]`) inside a length-prefixed
frame; the epoch is cleared and the connection is finished. A receiver sees it
as `('EOT', 0, timestamp)`, distinct from a closed connection.

### 6.5 Connection loss without EOT

If the connection closes or breaks without an EOT, the receiver's
`recv_packet()` returns `None` (an EOT is returned as `'EOT'`, never as `None`).
The receiver app then does what it does at EOT - drains, reports, resets the
buffer, waits for a new connection - but prints `[DISCONNECTED]` instead of
`[EOT]`. Frames that are not a valid 7- or 8-byte record are skipped.

A sender that dies while the key is down never sends the UP, so the receiver
releases the key itself (§7). Without that, the sidetone would drone on and a
transmitter wired to `audio/gpio.py` would stay keyed.

---

## 7. Shared receiver rules

`buffer/jitter.py` is common to all three variants:

| Rule | Value |
| --- | --- |
| Buffer range | 0-1000 ms; above 1000 ms a warning is printed |
| Skip instead of play | only when an event is more than 2 s late (guards a stalled thread or a suspended machine; normal network delay never reaches it) |
| Key release | a key that is down always gets its UP, played with the time it was down. It is forced on EOT (after the drain), on a connection reset or lost TCP connection, when an event is skipped, when the buffer is stopped, and by the watchdog below |
| Stuck-key watchdog | forces an UP if the key stays DOWN with no incoming event for `max(2 s, 2 x buffer)`; active in all three variants |
| Direction | every event is played late rather than dropped, so lateness is heard as a shift in rhythm |
| EOT | drains until the queue is empty and the last scheduled event has ended |

A receiver without a jitter buffer (`test_receiver_udp.py` at 0 ms) has no
watchdog of its own; the app releases the key at EOT and after 2 s with no
packets at all.

Counters reported at EOT: `timeline_shifts`, `timeline_shifts_after_gap`,
`max_queue_depth`, `skipped_events`, and delay min/average/max with
`buffer_used`.

Buffer sizing guidance: LAN 0 ms, good internet 50-100 ms, poor internet or
WiFi 150-200 ms. The app defaults follow that - `test_receiver_udp.py` 0 ms,
`test_receiver_udp_ts.py` and `test_receiver_tcp_ts.py` 150 ms.

---

## 8. Choosing a variant

| Network | Use | Why |
| --- | --- | --- |
| LAN | UDP | Lowest latency, no loss on a healthy segment |
| Internet, moderate jitter | UDP+TS | Absolute grid absorbs bursts; loss only costs elements |
| WiFi, cellular, congested links | TCP+TS | No loss, no reordering; bursts arrive late but arrive |
| Very slow keying (below ~22 WPM) | UDP+TS or TCP+TS | Base UDP clamps a word space at 376 ms |

Burst resistance does not remove latency: the receiver's buffer dominates the
end-to-end delay, and the radio always transmits later than the operator keyed.

---

## 9. Worked example

Sending `"E"` (a single dit) at 25 WPM: dit = 48 ms. The transmission is one
DOWN, one UP, then EOT, 96 ms in total.

Base UDP, three packets of 4, 4 and 3 bytes:

```
40 00 42 80     flags 0x40, seq 0, id 0x42, event 0x80  = DOWN, previous spacing 0 ms
40 01 42 30     flags 0x40, seq 1, id 0x42, event 0x30  = UP, element 48 ms
48 02 42        flags 0x48, seq 2, id 0x42, no payload  = EOT, sequence untouched
```

Note the event byte's top bit: `0x80` for DOWN with a zero-length prior state,
`0x30` for UP carrying the 48 ms element.

UDP+TS records, 7 bytes each, no framing:

```
00 01 00 00 00 00 00    seq 0, DOWN, duration 0 ms,  timestamp 0 ms
01 00 30 00 00 00 30    seq 1, UP,   duration 48 ms, timestamp 48 ms
02 FF 00 00 00 00 60    seq 2, EOT,  duration 0,      timestamp 96 ms
```

TCP+TS sends the same payloads, each behind a 2-byte big-endian length, so 9
bytes on the wire per frame:

```
00 07 | 00 01 00 00 00 00 00
00 07 | 01 00 30 00 00 00 30
00 07 | 02 FF 00 00 00 00 60
```

A receiver with a 150 ms buffer plays the DOWN 150 ms after timeline sync and
the UP at 198 ms, then drains on EOT.

---

## 10. Conformance

`tests/loopback_test.py` is the reference check for this document: packet
encode/decode units, then each sender/receiver pair over 127.0.0.1, verifying
event counts, EOT handling, packet loss rate and received dit timing, including
EOT resynchronisation across repeated transmissions, and a decode pass through
real sockets.

Two focused suites run without network or audio:
`tests/digital_roundtrip_test.py` (text to packets to playout to text, plus a
tempo check that every state is held for its true length) and
`tests/decoder_test.py` (key events to text, 10-60 WPM).

Decoding is a test aid, not a protocol function. A delay that garbles decoded
text is acceptable; a delay that garbles the keyed output is not.

---

## 11. Security considerations

DECW has no authentication, no encryption and no integrity check. The
`client_id` byte of the base-UDP header is an identifier, not a credential.

- **Anyone who can reach the port can key the radio.** The receivers bind all
  interfaces by default (`0.0.0.0`, or `''` for UDP+TS) and play whatever
  arrives. UDP sources can be spoofed, and the UDP receivers accept packets from
  any address: a packet from a new address restarts timeline sync (§5.3).
- **TCP+TS** is first come, first served: with a backlog of 1 and one connection
  served at a time, a client that connects and stays silent blocks the real
  sender until it disconnects.
- **Nothing is confidential.** Key timing is sent in the clear and can be read
  and replayed by anyone on the path.

Operating a transmitter from a remote key is the licensee's responsibility, so
do not expose the DECW ports directly to the internet. Run the link over a VPN
(WireGuard, SSH or similar tunnel for TCP+TS), or restrict the source address in
the firewall, and bind the receiver to the VPN interface where the app allows it.
Port forwarding, as mentioned in the README, is only appropriate with a source
restriction. Authentication is not part of the protocol today.
