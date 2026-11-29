#!/usr/bin/env python3
"""
Digital round-trip tests for the DECW protocol.

Covers the digital domain only: no audio, no sockets, no threads, no real
time. Two things are checked.

1. Text round-trip. Text goes through the real sender timing, the real packet
   encoders, the real parsers and the real decoder, and must come back as the
   original text.

2. Tempo. The playout schedule the real JitterBuffer builds must hold every
   key state for its true length: dits one dit, dahs three, element gaps one,
   letter gaps three, word gaps seven. The expected pattern is derived from
   the Morse table, not from the sender, so a shift between states shows up.

Three wire formats are exercised, each through its own encode and decode path:
  - UDP base : 4-byte header + event byte, timings quantised, 384 ms cap
  - UDP+TS   : sequence, state, 1/2-byte duration, 4-byte timestamp
  - TCP+TS   : length-prefixed framing around the same payload

Usage:
    python3 tests/digital_roundtrip_test.py

Exit code 0 if all checks pass, 1 otherwise.
"""

import contextlib
import os
import socket
import sys
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from buffer.jitter import JitterBuffer
from protocol.base import CWProtocolBase
from protocol.tcp_ts import CWProtocolTCPTimestamp
from protocol.udp_ts import CWProtocolUDPTimestamp
from utils.decoder import SimpleMorseDecoder
from utils.morse import MORSE_CODE, wpm_to_timing
from utils.senders import TCPTSSender, UDPSender, UDPTSSender

MESSAGE = 'CQ CQ DE SM0ONR'
TEMPO_MESSAGE = 'CQ DE'


class VirtualClock:
    """Replaces the wall clock so a whole transmission costs nothing."""

    def __init__(self, start=1000.0):
        self.now = start

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@contextlib.contextmanager
def virtual_time(clock):
    """Route every time.time()/monotonic()/sleep() through the virtual clock."""
    real = time.time, time.monotonic, time.sleep
    time.time = time.monotonic = clock.time
    time.sleep = clock.sleep
    try:
        yield clock
    finally:
        time.time, time.monotonic, time.sleep = real


class DatagramSink:
    """Fake UDP socket: records datagrams and replays them."""

    def __init__(self):
        self._pending = []

    def sendto(self, data, addr):
        self._pending.append(data)

    def recvfrom(self, size):
        if not self._pending:
            raise socket.timeout()
        return self._pending.pop(0), ('127.0.0.1', 0)

    def settimeout(self, value):
        pass

    def close(self):
        pass


class StreamSink:
    """Fake TCP socket: records framed data and replays it."""

    def __init__(self):
        self._buffer = b''

    def sendall(self, data):
        self._buffer += data

    def recv(self, size):
        chunk, self._buffer = self._buffer[:size], self._buffer[size:]
        return chunk

    def settimeout(self, value):
        pass

    def close(self):
        pass


def send_message(sender, message, wpm):
    """Drive a real sender; the caller supplies the virtual clock."""
    timing = wpm_to_timing(wpm)
    for char in message:
        sender.send_character(char, timing)
    sender.send_eot()


# ---------------------------------------------------------------- round trips

def roundtrip_udp(message, wpm):
    encoder = CWProtocolBase()
    sent = []

    class Recorder:
        def send_packet(self, key_down, duration_ms):
            sent.append(encoder.create_packet(key_down, duration_ms))

        def send_eot(self):
            sent.append(encoder.create_eot_packet())

    clock = VirtualClock()
    with virtual_time(clock):
        send_message(UDPSender(Recorder()), message, wpm)

    parser = CWProtocolBase()
    decoder = SimpleMorseDecoder()
    for raw in sent:
        parsed = parser.parse_packet(raw)
        for key_down, duration_ms in parsed['events']:
            decoder.add_event(key_down, duration_ms)
    return decoder.flush().strip()


def roundtrip_udp_ts(message, wpm):
    protocol = CWProtocolUDPTimestamp()
    protocol.sock = DatagramSink()

    clock = VirtualClock()
    with virtual_time(clock):
        send_message(UDPTSSender(protocol, ('127.0.0.1', 7357)), message, wpm)
        events = []
        while True:
            result = protocol.recv_packet()
            if result is None or result[0] == 'EOT':
                break
            events.append(result)

    decoder = SimpleMorseDecoder()
    for key_down, duration_ms, timestamp_ms, _addr in events:
        decoder.add_event(key_down, duration_ms, timestamp=timestamp_ms / 1000.0)
    return decoder.flush().strip()


def roundtrip_tcp_ts(message, wpm):
    protocol = CWProtocolTCPTimestamp()
    protocol.sock = StreamSink()
    protocol.connected = True

    clock = VirtualClock()
    with virtual_time(clock):
        send_message(TCPTSSender(protocol), message, wpm)
        events = []
        while True:
            result = protocol.recv_packet()
            if result is None or result[0] == 'EOT':
                break
            events.append(result)

    decoder = SimpleMorseDecoder()
    for key_down, duration_ms, timestamp_ms in events:
        decoder.add_event(key_down, duration_ms, timestamp=timestamp_ms / 1000.0)
    return decoder.flush().strip()


# -------------------------------------------------------------------- tempo

def _spans(scheduled):
    """scheduled: [(playout_time, seq, key_down, duration)] -> [(key_down, held_ms)]"""
    scheduled = sorted(scheduled, key=lambda item: (item[0], item[1]))
    spans = []
    for (t0, _, key_down, _), (t1, _, _, _) in zip(scheduled, scheduled[1:]):
        spans.append((key_down, (t1 - t0) * 1000.0))
    return spans


def _drain(buffer):
    scheduled = []
    while not buffer.event_queue.empty():
        scheduled.append(buffer.event_queue.get_nowait())
    return scheduled


def tempo_udp(message, wpm, buffer_ms=0):
    """Playout schedule of the base UDP variant through the real JitterBuffer."""
    encoder = CWProtocolBase()
    sent = []

    class Recorder:
        def send_packet(self, key_down, duration_ms):
            sent.append((encoder.create_packet(key_down, duration_ms), time.time()))

        def send_eot(self):
            pass

    clock = VirtualClock()
    with virtual_time(clock):
        send_message(UDPSender(Recorder()), message, wpm)
        arrivals = []
        for raw, when in sent:
            for key_down, duration_ms in encoder.parse_packet(raw)['events']:
                arrivals.append((key_down, duration_ms, when))

        buffer = JitterBuffer(buffer_ms)
        clock.now = arrivals[0][2]   # rewind: feed the buffer from the start
        for key_down, duration_ms, when in arrivals:
            clock.now = max(clock.now, when)
            buffer.add_event(key_down, duration_ms, when)
        return _spans(_drain(buffer))


def tempo_udp_ts(message, wpm, buffer_ms=0):
    protocol = CWProtocolUDPTimestamp()
    protocol.sock = DatagramSink()

    clock = VirtualClock()
    with virtual_time(clock):
        send_message(UDPTSSender(protocol, ('127.0.0.1', 7357)), message, wpm)
        events = []
        while True:
            result = protocol.recv_packet()
            if result is None or result[0] == 'EOT':
                break
            events.append(result)

        buffer = JitterBuffer(buffer_ms)
        start = clock.now
        for key_down, duration_ms, timestamp_ms, _addr in events:
            buffer.add_event_ts(key_down, duration_ms, start + timestamp_ms / 1000.0)
        return _spans(_drain(buffer))


def tempo_tcp_ts(message, wpm, buffer_ms=0):
    protocol = CWProtocolTCPTimestamp()
    protocol.sock = StreamSink()
    protocol.connected = True

    clock = VirtualClock()
    with virtual_time(clock):
        send_message(TCPTSSender(protocol), message, wpm)
        events = []
        while True:
            result = protocol.recv_packet()
            if result is None or result[0] == 'EOT':
                break
            events.append(result)

        buffer = JitterBuffer(buffer_ms)
        start = clock.now
        for key_down, duration_ms, timestamp_ms in events:
            buffer.add_event_ts(key_down, duration_ms, start + timestamp_ms / 1000.0)
        return _spans(_drain(buffer))


def _tick(clock, step):
    """Advance the virtual clock and give the playout thread real time to run."""
    clock.sleep(step)
    threading.Event().wait(0.002)


def check_key_is_always_released(report):
    """A key that is down must get its UP, whatever happens to the link.

    A sender that dies between its DOWN and its UP never sends the UP. The
    receiver must not leave the key down: the sidetone would drone on, and a
    keyed transmitter would stay on the air.
    """
    def run(action):
        clock = VirtualClock(1000.0)
        heard = []
        with virtual_time(clock):
            buffer = JitterBuffer(0)
            buffer.start(lambda key_down, duration: heard.append(key_down))
            buffer.add_event_ts(True, 0, clock.now)
            deadline = clock.now + 1
            while not heard and clock.now < deadline:
                _tick(clock, 0.001)
            action(buffer, clock)
            buffer.stop()
        return heard

    def until_released(buffer, clock):
        deadline = clock.now + 10
        while buffer.last_key_down_time is not None and clock.now < deadline:
            _tick(clock, 0.05)

    heard = run(lambda buffer, clock: buffer.reset_connection("link lost"))
    report('jitter buffer: reset releases a key that is down',
           heard == [True, False], str(heard))

    heard = run(lambda buffer, clock: buffer.drain_buffer())
    report('jitter buffer: EOT drain releases a key that is down',
           heard == [True, False], str(heard))

    heard = run(until_released)
    report('jitter buffer (TS): the stuck-key watchdog releases a silent key',
           heard == [True, False], str(heard))

    heard = run(lambda buffer, clock: None)
    report('jitter buffer: stop releases a key that is down',
           heard == [True, False], str(heard))


def check_flush_discards_queued_events(report):
    """Events queued before a flush must not play after it.

    The stale pair (DOWN, UP) is due at 1000.30 / 1000.35. After the flush only
    the new DOWN may be heard, and stop() adds the release UP: [True, False].
    Without the flush the stale events play too, giving more than two calls.
    """
    clock = VirtualClock(1000.0)
    heard = []
    with virtual_time(clock):
        buffer = JitterBuffer(300)
        buffer.start(lambda key_down, duration: heard.append(key_down))
        buffer.add_event_ts(True, 0, clock.now)
        buffer.add_event_ts(False, 48, clock.now + 0.048)
        buffer.reset_connection("new connection")
        buffer.add_event_ts(True, 0, clock.now)   # first event of the new connection
        while clock.now < 1000.7:                 # well past the stale events
            _tick(clock, 0.01)
        buffer.stop()
    report('jitter buffer: a flush drops stale events, keeps new ones',
           heard == [True, False], str(heard))


def check_sender_clock_anchors_to_fastest_packet(report):
    """The sender clock offset must follow the fastest packet, not the first."""
    clock = VirtualClock(1000.0)
    with virtual_time(clock):
        buffer = JitterBuffer(0)
        clock.now = 1000.30                      # first packet was delayed 200 ms
        first = buffer.sender_event_time(0)
        clock.now = 1000.30                      # then a packet at its true pace
        buffer.sender_event_time(100)
        clock.now = 1000.30
        later = buffer.sender_event_time(200)
        buffer.reset_sender_clock()
        clock.now = 1001.0
        fresh = buffer.sender_event_time(0)
    report('jitter buffer: sender clock follows the fastest packet',
           abs(first - 1000.30) < 1e-6 and abs(later - 1000.30) < 1e-6
           and abs(fresh - 1001.0) < 1e-6,
           f'first={first:.3f} later={later:.3f} fresh={fresh:.3f}')


def check_ts_shift_after_gap_is_counted(report):
    """timeline_shifts_after_gap must also work on the timestamp path."""
    clock = VirtualClock(1000.0)
    with virtual_time(clock):
        buffer = JitterBuffer(0)
        buffer.add_event_ts(True, 0, 1000.0)
        clock.now = 1000.5                        # 500 ms later, already late
        buffer.add_event_ts(False, 48, 1000.048)
        clock.now = 1000.52                       # 20 ms later, still late
        buffer.add_event_ts(True, 48, 1000.096)
    stats = buffer.get_stats()
    report('jitter buffer (TS): shifts after a long gap are counted',
           (stats['timeline_shifts'], stats['timeline_shifts_after_gap']) == (2, 1),
           f"shifts={stats['timeline_shifts']} after_gap={stats['timeline_shifts_after_gap']}")


def check_tcp_eot_differs_from_disconnect(report):
    """EOT and a dropped connection must be told apart by the receiver."""
    clock = VirtualClock()
    with virtual_time(clock):
        protocol = CWProtocolTCPTimestamp()
        protocol.sock = StreamSink()
        protocol.connected = True
        TCPTSSender(protocol).send_packet(True, 0)
        protocol.send_eot()
        first = protocol.recv_packet()
        eot = protocol.recv_packet()
        closed = protocol.recv_packet()
    report('TCP+TS: EOT is reported as EOT',
           first is not None and first[0] is True and eot is not None and eot[0] == 'EOT',
           f'{first} {eot}')
    report('TCP+TS: a connection closed without EOT returns None',
           closed is None and not protocol.connected, str(closed))

    protocol = CWProtocolTCPTimestamp()
    protocol.sock = StreamSink()
    protocol.connected = True
    protocol.sock.sendall(b'\x00\x03abc')                  # malformed frame
    protocol.sock.sendall(b'\x00\x07\x00\x01\x30\x00\x00\x00\x30')   # valid: DOWN, 48 ms
    result = protocol.recv_packet()
    report('TCP+TS: a malformed frame is skipped, not taken for EOT',
           result == (True, 48, 48), str(result))


def check_queue_order(report):
    """Events on the same instant must keep their keyed order.

    Timestamp senders use integer milliseconds, so two consecutive events can
    share a playout time when a duration rounds to zero. If the queue broke
    that tie on the key state, every UP would sort ahead of every DOWN at that
    instant and the keying would be inverted.
    """
    clock = VirtualClock(1000.0)
    with virtual_time(clock):
        buffer = JitterBuffer(0)
        buffer.add_event_ts(True, 48, 1001.0)
        buffer.add_event_ts(False, 0, 1001.0)
        buffer.add_event_ts(True, 0, 1001.0)
        order = ['DOWN' if item[2] else 'UP' for item in _drain(buffer)]
    report('jitter buffer: simultaneous events keep insertion order',
           order == ['DOWN', 'UP', 'DOWN'], ' -> '.join(order))


def check_late_events_are_heard(report):
    """A late event must be heard late, not skipped.

    Keying fidelity is the product; the decoder is a test aid. A network delay
    should reach the operator as a delay. Only a pathological stall - seconds
    of backlog - may skip events.
    """
    def play(stall_seconds):
        clock = VirtualClock(1000.0)
        heard = []
        with virtual_time(clock):
            buffer = JitterBuffer(0)
            # Three elements 48 ms apart, queued for the near future
            buffer.add_event_ts(True, 0, 1000.5)
            buffer.add_event_ts(False, 48, 1000.548)
            buffer.add_event_ts(True, 48, 1000.596)
            clock.now = 1000.0 + stall_seconds   # thread wakes up this late
            buffer.start(lambda key_down, duration: heard.append((key_down, clock.now)))
            deadline = clock.now + 5
            while (not buffer.event_queue.empty()) and clock.now < deadline:
                clock.sleep(0.001)
            played = list(heard)   # stop() releases a key left down; not an event
            buffer.stop()
        return played, buffer.stats_dropped

    heard, skipped = play(0.7)
    report('jitter buffer: a 700 ms delay is played, not swallowed',
           len(heard) == 3 and skipped == 0, f'{len(heard)} played, {skipped} skipped')

    heard, skipped = play(3.0)
    report('jitter buffer: a 3 s stall skips instead of bursting',
           skipped >= 1 and len(heard) < 3, f'{len(heard)} played, {skipped} skipped')


def check_ts_delay_shifts_not_collapses(report):
    """A delayed burst on a timestamp link must keep every element length.

    The absolute sender clock is only reachable while the link delay stays
    inside the buffer. Past that, the whole delayed window arrives with its
    timestamps already behind us. Clamping each event to "now" would stack the
    states on top of each other and deliver a letter as a click. The durations
    are on the wire, so the buffer chains them instead: the delay is heard once
    as a longer state, and every element after it keeps its true length - also
    when the link recovers and the absolute clock is reachable again.
    """
    clock = VirtualClock(1000.0)
    with virtual_time(clock):
        buffer = JitterBuffer(50)
        # 25 wpm: dit 48 ms, dah 144 ms. Events 1-3 sit in a 300 ms stall.
        durations = [0, 48, 48, 144, 144, 48, 48]
        stalled = {1, 2, 3}
        timestamp = 1000.0
        for index, duration in enumerate(durations):
            if index:
                timestamp += duration / 1000.0
            clock.now = 1000.30 if index in stalled else max(clock.now, timestamp)
            buffer.add_event_ts(index % 2 == 0, duration, timestamp)
        spans = _spans(_drain(buffer))

    held = [round(ms) for _, ms in spans]
    # The stall is absorbed by the element that was on the air when it struck;
    # every element after it must be held for exactly its own length.
    wants = durations[2:]
    ok = (len(held) == len(wants) + 1
          and held[0] >= 200
          and all(abs(got - want) <= 2 for got, want in zip(held[1:], wants)))
    report('jitter buffer (TS): a delayed burst keeps every element', ok,
           f'held={held}')


def expected_pattern(message, timing):
    """Element and gap lengths straight from the Morse table."""
    elements, gaps = [], []
    word_pending = False

    for char in message.upper():
        if char == ' ':
            word_pending = True
            continue
        pattern = MORSE_CODE.get(char)
        if not pattern:
            continue
        for index, symbol in enumerate(pattern):
            if elements:
                if index == 0:
                    gaps.append(timing['word_space'] if word_pending
                                else timing['letter_space'])
                else:
                    gaps.append(timing['element_space'])
            elements.append(timing['dit'] if symbol == '.' else timing['dah'])
        word_pending = False

    return elements, gaps


def check_tempo(report, name, spans, message, wpm, tolerance=3.0):
    """Every key state must be held for its true length, in order.

    The tolerance differs per format. The timestamp variants carry raw
    milliseconds and are held to 3 ms. The base format quantises above 63 ms
    in 8 ms steps and caps at 384 ms, and it re-anchors on arrival at word
    boundaries, so 12 ms is the honest bound there. The defect this guards
    against - every state held for the previous state's length - was off by
    a whole element, tens to hundreds of milliseconds.
    """
    timing = wpm_to_timing(wpm)
    elements, gaps = expected_pattern(message, timing)

    downs = [held for key_down, held in spans if key_down]
    ups = [held for key_down, held in spans if not key_down]

    ok = len(downs) == len(elements) and all(
        abs(held - want) <= tolerance for held, want in zip(downs, elements))
    report(f'{name}: {message!r} @ {wpm} wpm elements', ok,
           f'downs={[round(v) for v in downs]}')

    ok = len(ups) == len(gaps) and all(
        abs(held - want) <= tolerance for held, want in zip(ups, gaps))
    report(f'{name}: {message!r} @ {wpm} wpm gaps', ok,
           f'ups={[round(v) for v in ups]}')


# -------------------------------------------------------------------- checks

VARIANTS = (
    ('UDP', roundtrip_udp),
    ('UDP+TS', roundtrip_udp_ts),
    ('TCP+TS', roundtrip_tcp_ts),
)

TEMPO_VARIANTS = (
    ('UDP', tempo_udp),
    ('UDP+TS', tempo_udp_ts),
    ('TCP+TS', tempo_tcp_ts),
)


def run_checks(report):
    """report(name, ok, detail) records one check."""
    check_queue_order(report)
    check_late_events_are_heard(report)
    check_ts_delay_shifts_not_collapses(report)
    check_key_is_always_released(report)
    check_flush_discards_queued_events(report)
    check_sender_clock_anchors_to_fastest_packet(report)
    check_ts_shift_after_gap_is_counted(report)
    check_tcp_eot_differs_from_disconnect(report)

    for name, roundtrip in VARIANTS:
        for wpm in (15, 20, 25, 30, 40, 50, 60):
            text = roundtrip(MESSAGE, wpm)
            report(f'{name}: {MESSAGE!r} @ {wpm} wpm', text == MESSAGE, text)

    for name, roundtrip in VARIANTS:
        text = roundtrip('TEST 123/456?', 25)
        report(f'{name}: digits and punctuation', text == 'TEST 123/456?', text)

    # Tempo: dits, dahs and every gap must keep their true length
    for name, tempo in TEMPO_VARIANTS:
        tolerance = 12.0 if name == 'UDP' else 3.0
        for wpm in (20, 25, 40):
            check_tempo(report, f'{name} tempo', tempo(TEMPO_MESSAGE, wpm),
                        TEMPO_MESSAGE, wpm, tolerance=tolerance)

    # A single dah is where a one-state shift is most obvious: it must stay
    # three dits long, not collapse into a dit.
    for name, tempo in TEMPO_VARIANTS:
        tolerance = 12.0 if name == 'UDP' else 3.0
        check_tempo(report, f'{name} tempo', tempo('C', 25), 'C', 25,
                    tolerance=tolerance)

    # Slow keying: the base variant caps timings at 376 ms, so a 10 wpm word
    # space (840 ms) arrives clamped. The decoder reads a saturated spacing as
    # a word break, so even base UDP keeps the word gap.
    text = roundtrip_udp('CQ DE', 10)
    report('UDP: full spacing at 10 wpm (saturated spacing)', text == 'CQ DE', text)
    for name, roundtrip in (('UDP+TS', roundtrip_udp_ts), ('TCP+TS', roundtrip_tcp_ts)):
        text = roundtrip('CQ DE', 10)
        report(f'{name}: full spacing at 10 wpm', text == 'CQ DE', text)

    # The saturation rule belongs to the base format. A timestamp sender
    # carries raw milliseconds, so its letter space at 9 wpm (400 ms) sits
    # above the base ceiling and must not be read as a word gap.
    for name, roundtrip in (('UDP+TS', roundtrip_udp_ts), ('TCP+TS', roundtrip_tcp_ts)):
        text = roundtrip('CQ DE', 9)
        report(f'{name}: letter gaps at 9 wpm stay letters', text == 'CQ DE', text)

    report('UDP: word space fits the 384 ms cap at 25 wpm',
           wpm_to_timing(25)['word_space'] < 384, str(wpm_to_timing(25)['word_space']))
    report('UDP: word space exceeds the cap at 10 wpm',
           wpm_to_timing(10)['word_space'] > 384, str(wpm_to_timing(10)['word_space']))


def main():
    passed, failed = [], []

    def report(name, ok, detail=""):
        (passed if ok else failed).append(name)
        line = ('  PASS  ' if ok else '  FAIL  ') + name
        if detail and not ok:
            line += f'  (got {detail})'
        print(line)

    print('=== Digital round-trip and tempo: text -> packets -> playout -> text ===')
    run_checks(report)
    print(f'\nDIGITAL: {len(passed)} passed, {len(failed)} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
