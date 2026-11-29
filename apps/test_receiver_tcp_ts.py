#!/usr/bin/env python3
"""
Test TCP Timestamp Receiver - Using modular protocol structure
"""

import sys
import os
import time
import argparse

# Add parent directory to path for module imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.tcp_ts import CWProtocolTCPTimestamp, TCP_TS_PORT
from protocol.stats import CWTimingStats
from buffer.jitter import JitterBuffer
from audio.sidetone import SidetoneGenerator
from utils.decoder import SimpleMorseDecoder

def main():
    parser = argparse.ArgumentParser(description='Test TCP+TS CW Receiver (modular)')
    parser.add_argument('--port', type=int, default=TCP_TS_PORT, help=f'TCP port (default: {TCP_TS_PORT})')
    parser.add_argument('--jitter-buffer', type=int, default=150, help='Jitter buffer in ms (default: 150ms for TCP)')
    parser.add_argument('--no-audio', action='store_true', help='Disable audio sidetone')
    parser.add_argument('--decode', action='store_true', help='Enable Morse decoding')
    parser.add_argument('--wpm', type=int, default=None, help='Expected WPM for decoding (default: auto-detect)')
    parser.add_argument('--debug', action='store_true', help='Enable debug output')
    args = parser.parse_args()
    
    # Create protocol handler
    protocol = CWProtocolTCPTimestamp(port=args.port)
    
    # Bind and listen
    if not protocol.bind():
        print("[ERROR] Failed to bind TCP socket")
        return 1
    
    # Create statistics tracker
    stats = CWTimingStats()
    
    # Create audio sidetone (if enabled)
    sidetone = None
    if not args.no_audio:
        try:
            sidetone = SidetoneGenerator(frequency=700)  # 700 Hz for RX
            print("[AUDIO] Sidetone enabled at 700 Hz")
        except Exception as e:
            print(f"[AUDIO] Warning: Could not initialize audio: {e}")
            print("[AUDIO] Continuing without audio (visual only)")
    
    # Create jitter buffer
    jitter_buffer = JitterBuffer(args.jitter_buffer)
    jitter_buffer.debug = args.debug
    print(f"[BUFFER] Jitter buffer: {args.jitter_buffer}ms (timestamp-based scheduling)")
    
    # Create Morse decoder (if enabled)
    decoder = SimpleMorseDecoder(wpm=args.wpm) if args.decode else None
    last_decoded = [""]
    show_decoded = [True]  # pause live updates while the buffer drains
    
    # Playout callback
    def handle_event(key_down, duration_ms):
        """Handle CW event (audio + visual + decoding)"""
        if sidetone:
            sidetone.set_key(key_down)
        
        # Decode Morse if enabled
        if decoder:
            decoder.add_event(key_down, duration_ms)
            decoded_text = decoder.get_decoded_text().strip()
            if show_decoded[0] and decoded_text and decoded_text != last_decoded[0]:
                last_decoded[0] = decoded_text
                sys.stdout.write(f"\r[DECODED] {decoded_text}  ")
                sys.stdout.flush()
        else:
            # Visual feedback
            state = "■" if key_down else "·"
            sys.stdout.write(state)
            sys.stdout.flush()
        
        # Track statistics
        stats.add_event(key_down, duration_ms)
    
    # Start jitter buffer
    jitter_buffer.start(handle_event)
    
    # Synchronization state
    sender_timeline_offset = None  # Time offset between sender and receiver clocks
    
    print(f"\n[TEST] TCP Timestamp Receiver listening on port {args.port}")
    print("[TEST] Using MODULAR protocol structure")
    print("[TEST] Protocol: TCP with timestamps (burst-resistant)")
    print("-" * 60)
    print("Waiting for connection...\n")
    
    try:
        while True:
            # Accept connection
            addr = protocol.accept()
            if not addr:
                print("[ERROR] Accept failed")
                break
            
            print(f"[CONNECTED] Client: {addr[0]}:{addr[1]}")
            sender_timeline_offset = None  # Reset for new connection
            
            last_sequence = -1
            packet_count = 0
            lost_packets = 0
            
            # Receive packets from this connection
            while protocol.is_connected():
                result = protocol.recv_packet()
                
                if result is None:
                    # EOT or connection closed
                    show_decoded[0] = False   # the live line is finalised below
                    print()                   # close the live decode line

                    # Drain first: the remaining events still have to be played
                    # out (and decoded) before the text is complete
                    jitter_buffer.drain_buffer()

                    if protocol.is_connected():
                        print("[EOT] End of transmission")
                    else:
                        print("[DISCONNECTED] Client disconnected")
                    
                    if decoder:
                        decoded_text = decoder.flush().strip()
                        print(f"[DECODED] {decoded_text}")
                        decoder.reset()
                        last_decoded[0] = ""
                    show_decoded[0] = True
                    
                    # Show statistics
                    if packet_count > 0:
                        print("\n[BUFFER] Statistics:")
                        buffer_stats = jitter_buffer.get_stats()
                        for key, value in buffer_stats.items():
                            if isinstance(value, float):
                                print(f"  {key}: {value:.1f}")
                            else:
                                print(f"  {key}: {value}")
                    
                    # Reset for next transmission
                    sender_timeline_offset = None
                    jitter_buffer.reset_connection("EOT")
                    print()
                    break
                
                key_down, duration_ms, timestamp_ms = result
                packet_count += 1
                
                # Synchronize timeline on first packet
                if sender_timeline_offset is None:
                    sender_timeline_offset = time.time() - (timestamp_ms / 1000.0)
                    if args.debug:
                        print(f"[DEBUG] Timeline synchronized: offset = {sender_timeline_offset:.3f}s")
                
                # Calculate sender's event time in our clock
                sender_event_time = sender_timeline_offset + (timestamp_ms / 1000.0)
                
                # Add to jitter buffer with timestamp-based scheduling
                jitter_buffer.add_event_ts(key_down, duration_ms, sender_event_time)
    
    except KeyboardInterrupt:
        print("\n\n[TEST] Stopping receiver...")
    
    finally:
        # Cleanup
        jitter_buffer.stop()
        if sidetone:
            sidetone.close()
        protocol.close()
        
        # Print statistics
        print("\n" + "=" * 60)
        print("RECEPTION STATISTICS")
        print("=" * 60)
        print(f"Total connections: (multiple)")
        
        timing_stats = stats.get_stats()
        if timing_stats.get('total_events', 0) > 0:
            print(f"Total events: {timing_stats['total_events']}")
            print("\nTIMING ANALYSIS")
            print("-" * 60)
            if 'avg_dit_ms' in timing_stats:
                print(f"Average dit: {timing_stats['avg_dit_ms']:.1f}ms")
                print(f"Estimated WPM: {timing_stats.get('wpm', 0):.1f}")
            if 'avg_dah_ms' in timing_stats:
                print(f"Average dah: {timing_stats['avg_dah_ms']:.1f}ms")
        print("=" * 60)
        print("[TEST] Receiver stopped")
    
    return 0

if __name__ == '__main__':
    exit(main())
