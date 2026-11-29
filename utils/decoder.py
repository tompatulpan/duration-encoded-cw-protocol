#!/usr/bin/env python3
"""
Morse Code Decoder - Convert CW key events back to text

This module provides functionality to decode received CW key events
back into text characters.
"""

import time

from .morse import MORSE_CODE


# Reverse Morse code dictionary (for decoding)
# Note: Some characters share the same Morse code (e.g. different punctuation)
# We'll use the most common mapping
REVERSE_MORSE_CODE = {v: k for k, v in MORSE_CODE.items()}


class SimpleMorseDecoder:
    """Morse decoder for the DECW protocol.

    Event semantics: the duration carried by an event is the length of the
    *previous* key state, so an UP event carries the element length and a DOWN
    event carries the spacing that preceded it.

    Decoding is a pure recomputation over the events received so far, which
    keeps the calibration global instead of committing to a decision after two
    events: the text is rebuilt each time and can only improve as evidence
    arrives. The dit length is the shortest meaningful duration seen, since a
    dit and an element space share it while dahs, letter spaces and word
    spaces sit at multiples above. Keying speed therefore needs no
    configuration, and a sloppy hand key still decodes.

    Keys on the event tuples are ``(key_down, duration_ms, timestamp)`` where
    the timestamp is in seconds and may be None.
    """

    ELEMENT_SPACE_MAX = 2.0  # spacings below 2 dits stay inside a character
    CHAR_SPACE_MAX = 3.5     # spacings above 3.5 dits are word breaks
    MIN_ELEMENT = 0.3        # elements shorter than this are noise
    MIN_PLAUSIBLE = 12.0     # nothing shorter than this is real keying (~100 WPM)
    SATURATED_SPACING = 376.0  # top code point of the base format (0x7F)
    SATURATED_CEILING = 384.0  # the base format's stated cap, just above it
    MAX_EVENTS = 20000       # safety cap for a single transmission

    def __init__(self, wpm=None):
        """
        Initialize the decoder.

        Args:
            wpm: Optional keying speed used only as a fallback when too little
                 data has arrived to calibrate. None assumes 25 WPM.
        """
        self.seed_dit = (1200.0 / wpm) if wpm else 48.0
        self.events = []
        self.reset()

    def reset(self):
        """Reset decoder state for a new transmission."""
        self.events = []
        self.decoded_text = ''
        self.dit_ms = self.seed_dit

    def add_event(self, key_down, duration_ms, timestamp=None):
        """
        Add a key event.

        Args:
            key_down: True for DOWN, False for UP
            duration_ms: Duration of the PREVIOUS state (DECW protocol)
            timestamp: Optional event time in seconds (defaults to now)
        """
        if timestamp is None:
            timestamp = time.monotonic()

        self.events.append((bool(key_down), float(duration_ms), timestamp))
        if len(self.events) > self.MAX_EVENTS:
            del self.events[0]

        self.decoded_text, self.dit_ms = self._decode(self.events)

    def _decode(self, events):
        """Decode an event list. Returns (text, dit_ms)."""
        spacings, elements = self._measure(events)
        dit = self._estimate_dit(spacings, elements)

        text = []
        raw = []
        for key_down, spacing, element in self._walk(events):
            if key_down:
                if raw and spacing >= self.ELEMENT_SPACE_MAX * dit:
                    text.append(self._pattern_to_char(raw, dit))
                    raw = []
                    if self._is_word_gap(spacing, dit):
                        if not text or text[-1] != ' ':
                            text.append(' ')
            else:
                raw.append(element)

        if raw:
            text.append(self._pattern_to_char(raw, dit))
        return ''.join(text), dit

    def _is_word_gap(self, spacing, dit):
        """Word break by ratio, or because the base format saturated.

        The base UDP format cannot express a spacing above 376 ms, so a word
        space at slow speed arrives clamped: at 10 WPM it is 840 ms on the air
        but 376 on the wire. A clamped spacing means "at least this long",
        which at those speeds is a word break even though the ratio to the dit
        is too small for the normal test to see it.

        The clamped window is bounded above as well as below, because only the
        base format produces exactly that value. Without the upper bound, a
        letter space of a slow timestamp-variant sender (raw milliseconds, 400
        ms at 9 WPM) would be mistaken for a word gap.
        """
        return (spacing >= self.CHAR_SPACE_MAX * dit
                or self.SATURATED_SPACING <= spacing <= self.SATURATED_CEILING)

    def _measure(self, events):
        """Collect spacings and element durations from the events."""
        spacings = []
        elements = []
        prev_ts = None
        last_state = None

        for key_down, duration, timestamp in events:
            # An event's duration is the length of the state that ended when
            # this event started, so the interval between two consecutive
            # events is the spacing before this one. Needed when a sender
            # reports no spacing: older senders encode 0 for the first
            # element of a character.
            gap = 0.0
            if prev_ts is not None:
                gap = (timestamp - prev_ts) * 1000.0
            prev_ts = timestamp

            if key_down:
                if last_state is True:
                    continue
                last_state = True
                spacing = duration if duration > 0 else max(gap, 0.0)
                if spacing > 0:
                    spacings.append(spacing)
            else:
                if last_state is not True:
                    spacing = duration if duration > 0 else max(gap, 0.0)
                    if spacing > 0:
                        spacings.append(spacing)
                    continue
                last_state = False
                if duration > 0:
                    elements.append(duration)

        return spacings, elements

    def _walk(self, events):
        """Yield (is_down_event, spacing_ms, element_ms) with state repairs.

        A repeated state means an event was lost in transit. The orphaned
        duration is reported as spacing so the remaining elements keep their
        alignment instead of shifting into the wrong character.
        """
        last_state = None
        prev_ts = None

        for key_down, duration, timestamp in events:
            gap = 0.0
            if prev_ts is not None:
                gap = (timestamp - prev_ts) * 1000.0
            prev_ts = timestamp

            if key_down:
                if last_state is True:
                    continue
                last_state = True
                spacing = duration if duration > 0 else max(gap, 0.0)
                yield (True, spacing, 0.0)
            else:
                spacing = duration if duration > 0 else max(gap, 0.0)
                if last_state is not True:
                    yield (True, spacing, 0.0)
                    continue
                last_state = False
                yield (False, spacing, duration)

    def _estimate_dit(self, spacings, elements):
        """Dit length in ms from the shortest meaningful duration.

        A dit is the shortest state in CW, and element spaces share its
        length, so the minimum of all durations is the dit. Values below
        MIN_PLAUSIBLE are ignored: they come from watchdog resets or from
        events dropped in transit, never from real keying.
        """
        pool = [d for d in (spacings + elements) if d >= self.MIN_PLAUSIBLE]
        if not pool:
            return self.seed_dit

        dit = min(pool)
        if len(pool) < 3:
            # Too little evidence: fall back to the shorter of data and seed
            dit = min(dit, self.seed_dit)
        return min(max(dit, 8.0), 250.0)

    def _pattern_to_char(self, elements, dit):
        """Map a list of element durations to its character."""
        floor = max(5.0, self.MIN_ELEMENT * dit)
        pattern = ''.join('.' if d < self.ELEMENT_SPACE_MAX * dit else '-'
                          for d in elements if d >= floor)
        if not pattern:
            return ''
        return REVERSE_MORSE_CODE.get(pattern, '?')

    def get_decoded_text(self):
        """Get the decoded text so far."""
        return self.decoded_text

    def get_wpm(self):
        """Get the current speed estimate."""
        return 1200.0 / self.dit_ms

    def flush(self):
        """Finish the current character and return the decoded text."""
        if self.events:
            self.decoded_text, self.dit_ms = self._decode(self.events)
        return self.decoded_text
