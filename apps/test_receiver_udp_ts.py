#!/usr/bin/env python3
"""
Test UDP Timestamp Receiver - Using modular protocol structure
"""

import sys
import os
import argparse

# Add parent directory to path for module imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.udp_ts import CWProtocolUDPTimestamp, UDP_TS_PORT
from buffer.jitter import JitterBuffer
from utils.receiver_output import ReceiverOutput, make_sidetone

def main():
    parser = argparse.ArgumentParser(description='Test UDP+TS CW Receiver (modular)')
    parser.add_argument('--port', type=int, default=UDP_TS_PORT, help=f'UDP port (default: {UDP_TS_PORT})')
    parser.add_argument('--jitter-buffer', type=int, default=150, help='Jitter buffer in ms (default: 150ms for WiFi)')
    parser.add_argument('--no-audio', action='store_true', help='Disable audio sidetone')
    parser.add_argument('--decode', action='store_true', help='Enable Morse decoding')
    parser.add_argument('--wpm', type=int, default=None, help='Expected WPM for decoding (default: auto-detect)')
    parser.add_argument('--debug', action='store_true', help='Enable debug output')
    args = parser.parse_args()
    
    # Create protocol handler
    protocol = CWProtocolUDPTimestamp()
    protocol.create_socket(args.port)
    protocol.sock.settimeout(0.1)  # 100ms timeout for clean shutdown
    
    # Sidetone, decoding and statistics
    output = ReceiverOutput(None if args.no_audio else make_sidetone(),
                            decode=args.decode, wpm=args.wpm)
    
    # Create jitter buffer
    jitter_buffer = JitterBuffer(args.jitter_buffer)
    jitter_buffer.debug = args.debug
    print(f"[BUFFER] Jitter buffer: {args.jitter_buffer}ms (timestamp-based scheduling)")
    
    # Start jitter buffer
    jitter_buffer.start(output.handle_event)
    
    last_sender_addr = None
    
    print(f"\n[TEST] UDP Timestamp Receiver listening on port {args.port}")
    print("[TEST] Using MODULAR protocol structure")
    print("[TEST] Protocol: UDP with timestamps (burst-resistant)")
    print("-" * 60)
    print("Waiting for packets...\n")
    
    try:
        while True:
            result = protocol.recv_packet()
            
            if result is None:
                continue
            
            key_down, duration_ms, timestamp_ms, sender_addr = result
            
            # Track new sender
            if last_sender_addr != sender_addr:
                if last_sender_addr is not None:
                    print(f"\n[NEW SENDER] {sender_addr[0]}:{sender_addr[1]}")
                    # The old sender's timeline and key state are not ours to keep
                    jitter_buffer.reset_connection("new sender")
                else:
                    print(f"[CONNECTED] First packet from {sender_addr[0]}:{sender_addr[1]}")
                last_sender_addr = sender_addr
            
            # Check for EOT
            if key_down == 'EOT':
                output.end_transmission(jitter_buffer)
                jitter_buffer.reset_connection("EOT")
                continue
            
            if args.debug:
                print(f"[DEBUG] {'DOWN' if key_down else 'UP'} {duration_ms}ms ts={timestamp_ms}ms")
            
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
        print(f"Packets received: {protocol.packets_received}")
        print(f"Packets lost: {protocol.packets_lost}")
        if protocol.packets_received > 0:
            loss_rate = (protocol.packets_lost / (protocol.packets_received + protocol.packets_lost)) * 100
            print(f"Loss rate: {loss_rate:.1f}%")
        
        output.print_timing_stats()
        print("=" * 60)
        print("[TEST] Receiver stopped")
    
    return 0

if __name__ == '__main__':
    exit(main())
