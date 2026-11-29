#!/usr/bin/env python3
"""
Test TCP Timestamp Receiver - Using modular protocol structure
"""

import sys
import os
import argparse

# Add parent directory to path for module imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.tcp_ts import CWProtocolTCPTimestamp, TCP_TS_PORT
from buffer.jitter import JitterBuffer
from utils.receiver_output import ReceiverOutput, make_sidetone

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
    
    # Sidetone, decoding and statistics
    output = ReceiverOutput(None if args.no_audio else make_sidetone(),
                            decode=args.decode, wpm=args.wpm)
    
    # Create jitter buffer
    jitter_buffer = JitterBuffer(args.jitter_buffer)
    jitter_buffer.debug = args.debug
    print(f"[BUFFER] Jitter buffer: {args.jitter_buffer}ms (timestamp-based scheduling)")
    
    # Start jitter buffer
    jitter_buffer.start(output.handle_event)
    
    print(f"\n[TEST] TCP Timestamp Receiver listening on port {args.port}")
    print("[TEST] Using MODULAR protocol structure")
    print("[TEST] Protocol: TCP with timestamps (burst-resistant)")
    print("-" * 60)
    print("Waiting for connection...\n")
    
    connections = 0
    
    try:
        while True:
            # Accept connection
            addr = protocol.accept()
            if not addr:
                print("[ERROR] Accept failed")
                break
            
            print(f"[CONNECTED] Client: {addr[0]}:{addr[1]}")
            connections += 1
            jitter_buffer.reset_connection("new connection")
            
            packet_count = 0
            
            # Receive packets from this connection
            while protocol.is_connected():
                result = protocol.recv_packet()
                
                if result is None or result[0] == 'EOT':
                    # EOT is the normal end; None means the connection died
                    # without one, possibly with the key still down. Either
                    # way the buffer drains and releases the key.
                    if result is None:
                        message = "[DISCONNECTED] Client disconnected"
                    else:
                        message = "[EOT] End of transmission"
                    output.end_transmission(jitter_buffer, message,
                                            show_buffer_stats=packet_count > 0)
                    jitter_buffer.reset_connection("EOT")
                    break
                
                key_down, duration_ms, timestamp_ms = result
                packet_count += 1
                
                # Schedule on the sender's clock, mapped onto ours
                jitter_buffer.add_event_sender_ts(key_down, duration_ms, timestamp_ms)
    
    except KeyboardInterrupt:
        print("\n\n[TEST] Stopping receiver...")
    
    finally:
        # Cleanup
        jitter_buffer.stop()
        if output.sidetone:
            output.sidetone.close()
        protocol.close()
        
        # Print statistics
        print("\n" + "=" * 60)
        print("RECEPTION STATISTICS")
        print("=" * 60)
        print(f"Total connections: {connections}")
        
        output.print_timing_stats()
        print("=" * 60)
        print("[TEST] Receiver stopped")
    
    return 0

if __name__ == '__main__':
    exit(main())
