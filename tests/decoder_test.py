#!/usr/bin/env python3
"""
Unit tests for the Morse decoder in utils/decoder.py.

No network or audio hardware is needed: event streams are generated from the
sender timing rules and decoded again. Each generated event is
``(key_down, encoded_duration, true_gap_ms)`` where the encoded duration is
what the protocol puts in the packet (the length of the previous state) and
the true gap is how long that state really lasted, used to drive the clock.

Usage:
    python3 tests/decoder_test.py

Exit code 0 if all checks pass, 1 otherwise.
"""

import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from utils.decoder import SimpleMorseDecoder
from utils.morse import MORSE_CODE


def events(text, wpm, char_start_zero=False):
    """Build a DECW event stream for text at a given speed.

    Args:
        text: Message to encode
        wpm: Keying speed
        char_start_zero: Encode 0 for the first element of every character,
            which is what the pre-rework senders did (no letter space on the
            wire, the receiver has to measure the gap instead)
    """
    dit = 1200 // wpm
    stream = []
    pending = None      # (encoded, true) spacing for the next element
    first = True

    for char in text.upper():
        if char == ' ':
            pending = (dit * 7, dit * 7)
            continue

        pattern = MORSE_CODE.get(char)
        if not pattern:
            continue

        for index, symbol in enumerate(pattern):
            duration = dit if symbol == '.' else dit * 3
            if index == 0:
                if pending is not None:
                    encoded, true = pending
                elif first:
                    encoded, true = 0, 0
                elif char_start_zero:
                    encoded, true = 0, dit * 3
                else:
                    encoded, true = dit * 3, dit * 3
                pending = None
            else:
                encoded, true = dit, dit
            stream.append((True, encoded, true))
            stream.append((False, duration, duration))  # UP carries the element

        first = False

    return stream


def decode(stream, wpm=None):
    """Decode an event stream, driving the decoder clock from true gaps."""
    decoder = SimpleMorseDecoder(wpm=wpm)
    clock = 1000.0
    for key_down, encoded, true_gap in stream:
        clock += true_gap / 1000.0
        decoder.add_event(key_down, encoded, timestamp=clock)
    decoder.flush()
    return decoder.get_decoded_text().strip()


def run_checks(report):
    """Run every decoder check. report(name, ok, detail) records the result."""
    speeds = (10, 12, 15, 20, 25, 30, 35, 40, 50, 60)

    for wpm in speeds:
        report(f'decode HELLO WORLD @ {wpm} wpm',
               decode(events('HELLO WORLD', wpm)) == 'HELLO WORLD')

    for wpm in (10, 12, 15, 25, 35, 45):
        report(f'decode with zero letter spacing @ {wpm} wpm',
               decode(events('HELLO WORLD', wpm, char_start_zero=True)) == 'HELLO WORLD')

    message = 'CQ CQ DE SM5ABC'
    report('decode unseeded', decode(events(message, 25)) == message)
    report('decode seeded correctly', decode(events(message, 20), wpm=20) == message)
    report('decode with a wrong seed (15 for 30 wpm)',
           decode(events(message, 30), wpm=15) == message)
    report('decode with a wrong seed (40 for 18 wpm)',
           decode(events(message, 18), wpm=40) == message)

    report('decode digits and punctuation',
           decode(events('TEST 123/456?', 25)) == 'TEST 123/456?')
    report('decode single dah', decode(events('T', 25)) == 'T')
    report('decode single dit', decode(events('E', 25)) == 'E')
    report('decode all-dah message', decode(events('TTT MMM', 25)) == 'TTT MMM')
    report('decode all-dit message', decode(events('EEE III', 25)) == 'EEE III')

    # Hand keyed sloppiness: +/-20% elements, uneven spacing
    report('decode sloppy hand keyed AB', decode([
        (True, 0, 0), (False, 55, 55), (True, 62, 62), (False, 150, 150),
        (True, 130, 130),
        (False, 150, 150), (True, 50, 50), (False, 40, 40), (True, 58, 58),
        (False, 45, 45), (True, 52, 52), (False, 48, 48),
    ]) == 'AB')

    for wpm in (15, 25, 40):
        decoder = SimpleMorseDecoder()
        clock = 0.0
        for key_down, encoded, true_gap in events('PARIS PARIS PARIS', wpm):
            clock += true_gap / 1000.0
            decoder.add_event(key_down, encoded, timestamp=clock)
        report(f'speed estimate within 3 wpm of {wpm}',
               abs(decoder.get_wpm() - wpm) <= 3, f'{decoder.get_wpm():.0f} wpm')

    # A lost event must damage one character, not the rest of the message
    stream = events('HELLO WORLD', 25)
    del stream[10]
    text = decode(stream)
    report('lost event leaves the rest intact',
           text.endswith('WORLD') and len(text) >= 9, text)

    # Repeated transmissions must not accumulate text
    decoder = SimpleMorseDecoder()
    clock = 0.0
    for message_part in ('CQ', 'DE'):
        for key_down, encoded, true_gap in events(message_part, 25):
            clock += true_gap / 1000.0
            decoder.add_event(key_down, encoded, timestamp=clock)
        decoder.flush()
        if message_part == 'CQ':
            decoder.reset()
    report('reset clears the decoded text', decoder.flush().strip() == 'DE')


def main():
    passed = []
    failed = []

    def report(name, ok, detail=""):
        if ok:
            passed.append(name)
        else:
            failed.append(name)
        line = ('  PASS  ' if ok else '  FAIL  ') + name
        if detail and not ok:
            line += f'  ({detail})'
        print(line)

    print('=== Unit tests: utils/decoder.py ===')
    run_checks(report)
    print(f'\nDECODER: {len(passed)} passed, {len(failed)} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
