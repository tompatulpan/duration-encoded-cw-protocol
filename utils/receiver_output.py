"""
Receiver output - what the test receivers do with a played-out key event.

The three receiver apps differ in how they get events (UDP datagrams, UDP+TS
datagrams, a TCP connection) but handle a played event, the end of a
transmission and the final statistics identically. That shared part lives here.
"""

import sys
import time

from audio.sidetone import SidetoneGenerator
from protocol.stats import CWTimingStats
from utils.decoder import SimpleMorseDecoder


def make_sidetone(frequency=700):
    """Create the RX sidetone, or None (with a message) if audio is unavailable."""
    try:
        sidetone = SidetoneGenerator(frequency=frequency)
        print(f"[AUDIO] Sidetone enabled at {frequency} Hz")
        return sidetone
    except Exception as e:
        print(f"[AUDIO] Warning: Could not initialize audio: {e}")
        print("[AUDIO] Continuing without audio (visual only)")
        return None


def print_buffer_stats(jitter_buffer):
    print("\n[BUFFER] Statistics:")
    for key, value in jitter_buffer.get_stats().items():
        if isinstance(value, float):
            print(f"  {key}: {value:.1f}")
        else:
            print(f"  {key}: {value}")


class ReceiverOutput:
    """Sidetone, live decode, visual feedback and timing statistics."""

    def __init__(self, sidetone=None, decode=False, wpm=None):
        self.sidetone = sidetone
        self.decoder = SimpleMorseDecoder(wpm=wpm) if decode else None
        self.stats = CWTimingStats()
        self._last_decoded = ""
        self._show_decoded = True  # paused while the buffer drains
        self._key_down_since = None

    def handle_event(self, key_down, duration_ms):
        """Playout callback: sidetone + visual/decode + statistics."""
        self._key_down_since = time.monotonic() if key_down else None

        if self.sidetone:
            self.sidetone.set_key(key_down)

        if self.decoder:
            self.decoder.add_event(key_down, duration_ms)
            text = self.decoder.get_decoded_text().strip()
            # Only print when the decoded text changes
            if self._show_decoded and text and text != self._last_decoded:
                self._last_decoded = text
                sys.stdout.write(f"\r[DECODED] {text}  ")
                sys.stdout.flush()
        else:
            sys.stdout.write("■" if key_down else "·")
            sys.stdout.flush()

        self.stats.add_event(key_down, duration_ms)

    def release_key(self, min_hold=0.0):
        """Play an UP if the key has been down for at least min_hold seconds.

        For receivers without a jitter buffer, which have no watchdog of their
        own: call it at EOT (min_hold 0) and on idle timeouts.
        """
        if self._key_down_since is not None:
            held = time.monotonic() - self._key_down_since
            if held >= min_hold:
                self.handle_event(False, int(held * 1000))

    def end_transmission(self, jitter_buffer=None, message="[EOT] End of transmission",
                         show_buffer_stats=True):
        """Finish a transmission: play out the rest, report, reset the decoder.

        Draining happens before the decoded text is final, because the
        remaining events still have to be played out (and decoded).
        """
        self._show_decoded = False   # the live line is finalised below
        print()                      # close the live decode line

        if jitter_buffer:
            jitter_buffer.drain_buffer()   # also releases a key left down
        else:
            self.release_key()

        print(message)

        if self.decoder:
            print(f"[DECODED] {self.decoder.flush().strip()}")
            self.decoder.reset()
            self._last_decoded = ""
        self._show_decoded = True

        if jitter_buffer and show_buffer_stats:
            print_buffer_stats(jitter_buffer)
        print()

    def print_timing_stats(self):
        timing = self.stats.get_stats()
        if timing.get('total_events', 0) <= 0:
            return
        print(f"\nTotal events: {timing['total_events']}")
        print("\nTIMING ANALYSIS")
        print("-" * 60)
        if 'avg_dit_ms' in timing:
            print(f"Average dit: {timing['avg_dit_ms']:.1f}ms")
            print(f"Estimated WPM: {timing.get('wpm', 0):.1f}")
        if 'avg_dah_ms' in timing:
            print(f"Average dah: {timing['avg_dah_ms']:.1f}ms")
