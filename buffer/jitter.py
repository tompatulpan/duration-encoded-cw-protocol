#!/usr/bin/env python3
"""
Jitter Buffer - Smooth out network jitter for CW events
"""

import time
import threading
import queue


class JitterBuffer:
    """Buffer CW events to smooth out network jitter"""
    
    # Maximum recommended buffer size
    MAX_BUFFER_MS = 1000

    # Lateness beyond which an event is skipped instead of played. Normal
    # network delay and jitter never reach this; it only guards against a
    # stalled thread or a suspended machine replaying a burst of backlog.
    MAX_LATENESS = 2.0
    
    def __init__(self, buffer_ms=100):
        """
        Initialize jitter buffer with RELATIVE timing
        
        Args:
            buffer_ms: Buffer depth in milliseconds (recommended: 50-200ms, max: 1000ms)
        """
        # Validate buffer size
        if buffer_ms > self.MAX_BUFFER_MS:
            print(f"[WARNING] Buffer size {buffer_ms}ms exceeds recommended maximum of {self.MAX_BUFFER_MS}ms")
            print(f"[WARNING] This will cause {buffer_ms}ms audio delay - consider using smaller buffer")
        
        self.buffer_ms = buffer_ms
        self.event_queue = queue.PriorityQueue()
        self.running = False
        self.callback = None
        self.last_event_end_time = None  # When previous event finishes
        self.last_event_start = None  # When the currently playing state began
        self.last_arrival = None
        
        # Statistics tracking
        self.stats_delays = []  # Delay between playout time and arrival
        self.stats_shifts = 0
        self.stats_shift_after_gap = 0  # Shifts after >100ms arrival gap (manual keying)
        self.stats_max_queue = 0
        self.stats_dropped = 0  # events skipped because the link stalled
        
        # Adaptive word space detection
        self.word_space_base_threshold = 0.250  # 250ms base threshold (increased from 200ms for WiFi)
        self.recent_gaps = []  # Track recent inter-packet gaps for adaptive detection
        self.max_recent_gaps = 20  # Sample size for gap statistics
        
        # State validation
        self.expected_key_state = None  # None = first event, True = DOWN, False = UP
        self.state_errors = 0
        
        # Watchdog for stuck key-down detection
        self.last_key_down_time = None  # When the key that is currently down went down (None = up)
        self.last_activity_time = None  # When last event was added (for stuck detection)
        # Stuck timeout adapts to buffer size (minimum 2s, or 2x buffer size)
        self.max_stuck_duration = max(2.0, (buffer_ms * 2) / 1000.0)

        # Insertion counter for the queue. Two events can land on the same
        # playout time (a duration that rounds to 0, or integer-millisecond
        # sender timestamps), and without this the key state itself would
        # break the tie - sorting every UP ahead of every DOWN at that
        # instant and inverting the keying.
        self._queue_seq = 0

        # Serialises playout against flushes. A flush raises _flush_seq, and
        # the playout thread discards any event queued before that point, even
        # one it had already taken off the queue.
        self._play_lock = threading.Lock()
        self._flush_seq = 0

        # Sender clock mapped onto this machine's clock (see sender_event_time)
        self._sender_offset = None
        
        # Debug mode
        self.debug = False
        
    def _update_gap_statistics(self, gap_ms):
        """Track recent gaps to distinguish network delays from intentional pauses"""
        self.recent_gaps.append(gap_ms)
        if len(self.recent_gaps) > self.max_recent_gaps:
            self.recent_gaps.pop(0)
    
    def _is_word_space(self, gap_ms):
        """
        Detect word spaces using adaptive threshold.
        
        Word space characteristics:
        - At 25 WPM: 336ms (7 × 48ms dit)
        - At 20 WPM: 420ms (7 × 60ms dit)
        - At 15 WPM: 560ms (7 × 80ms dit)
        
        Network delay characteristics:
        - LAN: <5ms
        - Good WiFi: 50-150ms
        - Poor WiFi: 150-250ms
        
        Strategy: Adapt based on observed gaps - word space is much larger than typical gaps
        """
        # Need enough samples to calculate median
        if len(self.recent_gaps) < 10:
            # Fallback: use simple threshold (only truly long gaps)
            # This avoids false positives during warmup period
            return gap_ms >= 300  # Conservative - only actual word spaces (336ms at 25 WPM)
        
        # Calculate median of ALL recent gaps (includes element, letter, and word spaces)
        sorted_gaps = sorted(self.recent_gaps)
        median_gap = sorted_gaps[len(sorted_gaps) // 2]
        
        # Word space should be significantly larger than typical gaps
        # At 25 WPM: word space (336ms) vs letter space (144ms) = 2.33x ratio
        # Use 4.0x median to account for letter space + network delay on WiFi
        # - LAN: median ~48ms → threshold ~192ms (above letter space 144ms, catches word spaces 336ms)
        # - WiFi: median ~100ms → threshold ~400ms (above letter+delay 250ms, catches word spaces 450ms)
        adaptive_threshold = median_gap * 4.0
        
        # Enforce absolute minimum of 225ms to prevent false positives on letter spaces
        # Letter space at slowest common speed (15 WPM): 3 × 80ms = 240ms
        # With high WiFi jitter: could be 240ms - 20ms (early) = 220ms
        # Letter space at 25 WPM: 144ms + worst WiFi delay 80ms = 224ms
        # Word space at fastest speed (30 WPM): 7 × 40ms = 280ms minimum
        # Safe threshold: 225ms catches word spaces (280ms+) but not letter spaces (220ms-)
        adaptive_threshold = max(225, adaptive_threshold)
        
        if self.debug and gap_ms >= adaptive_threshold:
            print(f"[DEBUG] Adaptive word space: gap={gap_ms:.1f}ms, threshold={adaptive_threshold:.1f}ms, median={median_gap:.1f}ms")
        
        return gap_ms >= adaptive_threshold
    
    def add_event(self, key_down, duration_ms, arrival_time):
        """Add event to buffer using RELATIVE timing to preserve tempo"""
        
        # Update activity time for watchdog
        self.last_activity_time = time.monotonic()
        
        # Validate state transition (DOWN/UP must alternate)
        if self.expected_key_state is not None and key_down == self.expected_key_state:
            self.state_errors += 1
            print(f"\n[ERROR] Invalid state: got {'DOWN' if key_down else 'UP'} twice in a row (error #{self.state_errors})")
            # Don't return - try to continue anyway
        self.expected_key_state = key_down  # Track last state seen
        
        # Reset if there's a long gap (>2 seconds) between transmissions
        if self.last_arrival and (arrival_time - self.last_arrival) > 2.0:
            self.last_event_end_time = None
            self.last_event_start = None
            self._flush_queue()
        
        # Calculate playout time using RELATIVE timing
        # Each event starts when the previous event ends (preserves tempo)
        now = time.monotonic()
        
        # Track arrival gap for debug and statistics
        arrival_gap = 0
        if self.last_arrival:
            arrival_gap = arrival_time - self.last_arrival
            # Update gap statistics for adaptive word space detection
            self._update_gap_statistics(arrival_gap * 1000)  # Convert to ms
        
        if self.debug and arrival_gap > 0:
            print(f"\n[DEBUG] Arrival gap: {arrival_gap*1000:.1f}ms, Duration: {duration_ms}ms, State: {'DOWN' if key_down else 'UP'}")
            # Show adaptive detection details
            is_ws = self._is_word_space(arrival_gap * 1000)
            print(f"[DEBUG] _is_word_space({arrival_gap*1000:.1f}ms) = {is_ws}, samples={len(self.recent_gaps)}")
        
        # Detect word space gaps using adaptive detection
        # Reset timeline to prevent "late event" shifts
        if self.last_event_end_time is not None and arrival_gap > 0 and self._is_word_space(arrival_gap * 1000):
            if self.debug:
                print(f"[DEBUG] Word space detected ({arrival_gap*1000:.0f}ms gap) - resetting timeline to maintain buffer")
            # Reset timeline: schedule this event with full buffer headroom
            self.last_event_end_time = None
            self.last_event_start = None
        
        if self.last_event_start is None:
            # First event OR post-word-space: schedule buffer_ms from now
            playout_time = now + self.buffer_ms / 1000.0
            if self.debug:
                print(f"[DEBUG] First event: playout in {self.buffer_ms}ms")
        else:
            # The duration in a DECW event is the length of the state it
            # replaces, so the switch to this event happens exactly that long
            # after that state began. Advancing by the event's own duration
            # instead would hold every state for the previous one's length.
            playout_time = self.last_event_start + duration_ms / 1000.0
            
            if self.debug:
                delay_to_playout = (playout_time - now) * 1000
                print(f"[DEBUG] Scheduled playout: {delay_to_playout:.1f}ms from now")
        
        # ADAPTIVE: If event would be late, shift it forward
        if playout_time < now:
            lateness = (now - playout_time) * 1000
            # Event is late - shift forward by the smallest margin that keeps
            # the queue ordered; 10ms was coarse enough to distort CW timing
            playout_time = now + 0.001
            self.stats_shifts += 1
            
            # Track if this shift was after a long arrival gap (manual keying pattern)
            if arrival_gap > 0.1:
                self.stats_shift_after_gap += 1
            
            if self.debug:
                print(f"[DEBUG] LATE EVENT! Shifted by {lateness:.1f}ms (gap: {arrival_gap*1000:.1f}ms)")
        
        # Track headroom AFTER adaptive shift (time from NOW until playout)
        time_until_playout = playout_time - now
        self.stats_delays.append(time_until_playout * 1000.0)
        
        # Add to priority queue (sorted by playout time, then insertion order)
        self.event_queue.put((playout_time, self._queue_seq, key_down, duration_ms))
        self._queue_seq += 1
        
        # Track max queue depth
        queue_size = self.event_queue.qsize()
        if queue_size > self.stats_max_queue:
            self.stats_max_queue = queue_size
        
        # Track when THIS event will start and end. The start anchors the next
        # event's switch time; the end is only a hint for draining, because the
        # true length of this state arrives with the following event.
        self.last_event_start = playout_time
        self.last_event_end_time = playout_time + duration_ms / 1000.0
        self.last_arrival = arrival_time
    
    def add_event_ts(self, key_down, duration_ms, sender_event_time):
        """
        Add event with absolute timestamp (for timestamp-based protocols)
        
        Args:
            key_down: Key state
            duration_ms: Duration in milliseconds
            sender_event_time: Absolute time when sender generated this event (in receiver's clock)
        """
        arrival_time = time.monotonic()
        now = arrival_time
        self.last_activity_time = now  # arms the stuck-key watchdog
        arrival_gap = (arrival_time - self.last_arrival) if self.last_arrival else 0
        # Schedule playout: the sender's own event time, shifted by the buffer.
        absolute_time = sender_event_time + self.buffer_ms / 1000.0
        playout_time = absolute_time

        # A state may never be shorter than the wire says it is. The absolute
        # grid is only reachable while the link delay stays inside the buffer;
        # when it is not - a stalled link, a WiFi burst, a TCP retransmit that
        # delivers several events at once - every event of the delayed window
        # has its absolute time in the past already, and clamping each one to
        # "now" would squeeze a whole character into a click. Chaining from the
        # previous state (its start plus this event's duration) is the boundary
        # the sender's own clock would have produced, so the rhythm survives
        # and only shifts.
        if self.last_event_start is not None:
            chained = self.last_event_start + duration_ms / 1000.0
            if chained > playout_time:
                playout_time = chained

        if absolute_time < now:
            # The absolute grid was out of reach for this event: the delay is
            # larger than the buffer, so the keying shifts by that much.
            self.stats_shifts += 1

            # Same meaning as on the relative path: a shift after a long
            # arrival gap is a manual-keying pattern, not a burst
            if arrival_gap > 0.1:
                self.stats_shift_after_gap += 1

            if self.debug:
                print(f"[DEBUG] Late absolute time by {(now - absolute_time) * 1000:.1f}ms, "
                      f"playout in {(playout_time - now) * 1000:.1f}ms")

        if playout_time < now:
            # Even the chained boundary is behind us: the receiver itself fell
            # behind the keying, and the shift here is unavoidable.
            playout_time = now + 0.001

            if self.debug:
                print("[DEBUG] Chained time also past - shifted to now")
        
        # Track headroom
        time_until_playout = playout_time - now
        self.stats_delays.append(time_until_playout * 1000.0)
        
        # Add to queue (sorted by playout time, then insertion order)
        self.event_queue.put((playout_time, self._queue_seq, key_down, duration_ms))
        self._queue_seq += 1
        
        # Track when THIS event will start and end
        self.last_event_start = playout_time
        self.last_event_end_time = playout_time + duration_ms / 1000.0
        
        # Track max queue depth
        queue_size = self.event_queue.qsize()
        if queue_size > self.stats_max_queue:
            self.stats_max_queue = queue_size
        
        self.last_arrival = arrival_time

    def sender_event_time(self, timestamp_ms):
        """Map a sender timestamp (ms since its first packet) to this clock.

        The sender's clock has no fixed relation to ours, so the offset comes
        from the packets themselves. Every packet gives offset = arrival -
        timestamp, and a packet that was delayed on the way gives a larger one.
        Keeping the smallest offset seen anchors the grid to the fastest packet
        instead of whichever happened to arrive first: if the first packet were
        delayed, the grid would sit late for the whole transmission, and if it
        were the fastest, every later packet would look late.
        """
        sender_time = timestamp_ms / 1000.0
        offset = time.monotonic() - sender_time
        if self._sender_offset is None or offset < self._sender_offset:
            self._sender_offset = offset
        return self._sender_offset + sender_time

    def add_event_sender_ts(self, key_down, duration_ms, timestamp_ms):
        """add_event_ts() for a raw sender timestamp in milliseconds."""
        self.add_event_ts(key_down, duration_ms, self.sender_event_time(timestamp_ms))

    def reset_sender_clock(self):
        """Forget the sender clock offset (new sender, new transmission)."""
        self._sender_offset = None
    
    def start(self, callback):
        """Start playout thread
        
        Args:
            callback: function(key_down, duration_ms) called at proper time
        """
        self.callback = callback
        self.running = True
        self.thread = threading.Thread(target=self._playout_loop, daemon=True)
        self.thread.start()

    def release_key(self):
        """Play an UP if the key is currently down; return True if it was.

        A key that is down must always get its UP. If the sender dies, the link
        drops or the queue is flushed while the key is down, the UP never
        arrives and the key would stay down - an endless tone, or a keyed
        transmitter. The duration reported is how long the key was down.
        """
        with self._play_lock:
            return self._release_key_locked()

    def _release_key_locked(self):
        if self.last_key_down_time is None:
            return False
        held_ms = int((time.monotonic() - self.last_key_down_time) * 1000)
        self.last_key_down_time = None
        self.expected_key_state = None
        if self.callback:
            self.callback(False, held_ms)
        return True

    def _flush_queue(self):
        """Drop everything queued and make sure the key ends up released."""
        with self._play_lock:
            self._flush_seq = self._queue_seq
            while True:
                try:
                    self.event_queue.get_nowait()
                except queue.Empty:
                    break
            self._release_key_locked()

    def _check_watchdog(self):
        """Release a key that has been down with no incoming events for too long."""
        if self.last_key_down_time is None or self.last_activity_time is None:
            return
        idle = time.monotonic() - self.last_activity_time
        if idle > self.max_stuck_duration:
            print(f"\n[WARNING] Key stuck DOWN (no activity for {idle:.1f}s) - forcing UP")
            self.release_key()
    
    def _playout_loop(self):
        """Play out events at the right time"""
        while self.running:
            self._check_watchdog()
            
            try:
                # Get next event (non-blocking with timeout)
                playout_time, seq, key_down, duration_ms = self.event_queue.get(timeout=0.01)
            except queue.Empty:
                continue

            # Wait until playout time
            delay = playout_time - time.monotonic()
            
            if delay > 0:
                time.sleep(delay)
            elif delay < -self.MAX_LATENESS:
                # A delay must be heard, not swallowed: playing the event
                # late keeps every element on the air, only shifted. Only a
                # pathological stall (a suspended machine, a frozen thread)
                # is skipped, because replaying seconds of backlog would
                # dump it as a burst.
                self.stats_dropped += 1
                print(f"\n[WARNING] Skipped event {(-delay * 1000):.0f}ms late "
                      f"(link stalled, {self.stats_dropped} skipped)")
                self.last_event_start = None  # re-anchor the next arrival
                # The skipped event may have been the UP of a key that is down
                self.release_key()
                continue
            
            with self._play_lock:
                if seq < self._flush_seq:
                    continue  # queued before a flush while we were waiting
                
                # Track key-down time for watchdog
                if key_down:
                    self.last_key_down_time = time.monotonic()
                else:
                    self.last_key_down_time = None
                
                # Play out event
                if self.callback:
                    self.callback(key_down, duration_ms)
    
    def drain_buffer(self, timeout=2.0):
        """Wait for buffer to empty (called on EOT)

        The queue can be empty while the last event is still playing out, so
        also wait for the scheduled end of the last known event. A key still
        down afterwards is released: a transmission that ends on a DOWN has
        lost its final UP.
        """
        start = time.monotonic()
        while (time.monotonic() - start) < timeout:
            now = time.monotonic()
            if self.event_queue.empty():
                if self.last_event_end_time is None or now >= self.last_event_end_time:
                    break
            time.sleep(0.01)

        # Anything still queued after the timeout is stale; this also
        # releases the key.
        self._flush_queue()
        
        # Note: We deliberately do NOT reset last_event_end_time here
        # This allows continuous operation without buffer delay resets
        # Note: We also do NOT reset recent_gaps - network characteristics persist!
        # Only reset state validation to allow starting fresh
        self.expected_key_state = None
    
    def reset_connection(self, reason="connection reset"):
        """Full reset for new connection - clears all state including gap statistics"""
        # Clear timing state
        self.last_event_end_time = None
        self.last_event_start = None
        self.last_arrival = None
        
        # Clear the queue and release a key that is still down, so a sender
        # that vanished mid-element cannot leave the key stuck
        self._flush_queue()
        
        # Reset state validation
        self.expected_key_state = None
        self.last_activity_time = None
        self._sender_offset = None
        
        # Reset gap statistics (new connection may have different network characteristics)
        self.recent_gaps = []
        
        if self.debug:
            print(f"\n[DEBUG] Full buffer reset ({reason})")
    
    def stop(self):
        """Stop playout thread, leaving the key up"""
        self.running = False
        if hasattr(self, 'thread'):
            self.thread.join(timeout=1.0)
        self.release_key()
    
    def get_stats(self):
        """Get buffer statistics"""
        stats = {
            'buffer_ms': self.buffer_ms,
            'queued_events': self.event_queue.qsize(),
            'timeline_shifts': self.stats_shifts,
            'timeline_shifts_after_gap': self.stats_shift_after_gap,
            'max_queue_depth': self.stats_max_queue,
            'skipped_events': self.stats_dropped
        }
        
        if self.stats_delays:
            # delays = time from packet arrival until scheduled playout
            # Positive = packet has headroom, negative = packet arrived late
            # Note: avg can exceed buffer_ms when events queue up (later arrivals wait longer)
            stats['delay_min'] = min(self.stats_delays)
            stats['delay_avg'] = sum(self.stats_delays) / len(self.stats_delays)
            stats['delay_max'] = max(self.stats_delays)
            stats['samples'] = len(self.stats_delays)
            # Buffer utilization based on minimum headroom (closest we came to underrun)
            stats['buffer_used'] = self.buffer_ms - stats['delay_min']
        
        return stats
    
    def reset_stats(self):
        """Reset statistics counters"""
        self.stats_delays = []
        self.stats_shifts = 0
        self.stats_shift_after_gap = 0
        self.stats_max_queue = 0
        self.stats_dropped = 0
