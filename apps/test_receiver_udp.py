#!/usr/bin/env python3
"""
Test UDP Receiver - Using modular protocol structure
"""

import sys
import os
import time
import argparse

# Add parent directory to path for module imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.udp import CWProtocolUDP
from buffer.jitter import JitterBuffer
from utils.receiver_output import ReceiverOutput, make_sidetone

# Unbuffered mode has no watchdog: a key down this long with no packets at all
# has lost its UP (a dropped datagram or EOT) and is released
UNBUFFERED_STUCK_KEY_S = 2.0

def main():
    parser = argparse.ArgumentParser(description='Test UDP CW Receiver (modular)')
    parser.add_argument('--port', type=int, default=7355, help='UDP port (default: 7355)')
    parser.add_argument('--jitter-buffer', type=int, default=0, help='Jitter buffer in ms (0=disabled)')
    parser.add_argument('--no-audio', action='store_true', help='Disable audio sidetone')
    parser.add_argument('--decode', action='store_true', help='Enable Morse decoding')
    parser.add_argument('--wpm', type=int, default=None, help='Expected WPM for decoding (default: auto-detect)')
    parser.add_argument('--debug', action='store_true', help='Enable debug output')
    args = parser.parse_args()
    
    # Create protocol handler
    protocol = CWProtocolUDP(port=args.port)
    protocol.bind()
    
    # Sidetone, decoding and statistics
    output = ReceiverOutput(None if args.no_audio else make_sidetone(),
                            decode=args.decode, wpm=args.wpm)
    
    # Create jitter buffer (if enabled)
    jitter_buffer = None
    if args.jitter_buffer > 0:
        jitter_buffer = JitterBuffer(args.jitter_buffer)
        jitter_buffer.debug = args.debug
        print(f"[BUFFER] Jitter buffer enabled: {args.jitter_buffer}ms")
        jitter_buffer.start(output.handle_event)
    
    print(f"\n[TEST] UDP Receiver listening on port {args.port}")
    print("[TEST] Using MODULAR protocol structure")
    if jitter_buffer:
        print(f"[TEST] Mode: Buffered ({args.jitter_buffer}ms jitter buffer)")
    else:
        print("[TEST] Mode: Unbuffered (direct playout)")
    print("-" * 60)
    print("Receiving... (Ctrl+C to stop)\n")
    
    last_sequence = -1
    packet_count = 0
    lost_packets = 0
    last_arrival_time = None
    
    try:
        while True:
            # Receive packet
            packet = protocol.recv_packet(timeout=1.0)
            if packet is None:
                if not jitter_buffer:
                    output.release_key(min_hold=UNBUFFERED_STUCK_KEY_S)
                continue
            
            packet_count += 1
            arrival_time = time.monotonic()
            
            # Debug first packet arrival
            if packet_count == 1 and args.debug:
                print(f"[DEBUG] First packet received")
            
            # Calculate arrival gap
            arrival_gap_ms = 0
            if last_arrival_time:
                arrival_gap_ms = (arrival_time - last_arrival_time) * 1000
            last_arrival_time = arrival_time
            
            # Check for EOT
            if packet.get('eot'):
                output.end_transmission(jitter_buffer)
                last_arrival_time = None  # Reset for next transmission
                continue
            
            # Track packet loss
            seq = packet['sequence']
            if last_sequence >= 0:
                expected_seq = (last_sequence + 1) % 256
                if seq != expected_seq:
                    lost = (seq - expected_seq) % 256
                    lost_packets += lost
                    if args.debug or lost > 0:
                        print(f"\n[LOSS] {lost} packet(s) lost (seq {expected_seq} → {seq})")
            last_sequence = seq
            
            # Process events
            for key_down, duration_ms in packet['events']:
                if jitter_buffer:
                    # Add to jitter buffer for scheduled playout
                    jitter_buffer.add_event(key_down, duration_ms, arrival_time)
                    
                    # Debug: show scheduling info
                    if args.debug:
                        queue_depth = jitter_buffer.event_queue.qsize()
                        state_str = "DOWN" if key_down else "UP"
                        print(f"[DEBUG] {state_str} {duration_ms}ms, arrival_gap={arrival_gap_ms:.1f}ms, queue_depth={queue_depth}")
                else:
                    # Direct playout (no buffering)
                    if args.debug:
                        state_str = "DOWN" if key_down else "UP"
                        print(f"[DEBUG] {state_str} {duration_ms}ms (immediate playout)")
                    output.handle_event(key_down, duration_ms)
    
    except KeyboardInterrupt:
        print("\n\n[TEST] Stopping receiver...")
    
    finally:
        # Cleanup
        if jitter_buffer:
            jitter_buffer.stop()
        else:
            output.release_key()
        if output.sidetone:
            output.sidetone.close()
        protocol.close()
        
        # Print statistics
        print("\n" + "=" * 60)
        print("RECEPTION STATISTICS")
        print("=" * 60)
        print(f"Packets received: {packet_count}")
        print(f"Packets lost: {lost_packets}")
        if packet_count > 0:
            loss_rate = (lost_packets / (packet_count + lost_packets)) * 100
            print(f"Loss rate: {loss_rate:.1f}%")
        
        output.print_timing_stats()
        print("=" * 60)
        print("[TEST] Receiver stopped")

if __name__ == '__main__':
    main()
