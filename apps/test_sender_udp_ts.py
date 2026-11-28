#!/usr/bin/env python3
"""
Test UDP Timestamp Sender - Using modular protocol structure
"""

import sys
import os
import time
import argparse

# Add parent directory to path for module imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.udp_ts import CWProtocolUDPTimestamp, UDP_TS_PORT
from audio.sidetone import SidetoneGenerator
from utils.morse import wpm_to_timing
from utils.senders import UDPTSSender

def main():
    parser = argparse.ArgumentParser(description='Test UDP+TS CW Sender (modular)')
    parser.add_argument('host', help='Receiver hostname/IP')
    parser.add_argument('wpm', type=int, help='Words per minute (15-30)')
    parser.add_argument('message', nargs='?', default='CQ CQ TEST', help='Message to send')
    parser.add_argument('--port', type=int, default=UDP_TS_PORT, help=f'UDP port (default: {UDP_TS_PORT})')
    parser.add_argument('--no-sidetone', action='store_true', help='Disable sidetone')
    parser.add_argument('--repeat', type=int, default=1, help='Number of repetitions')
    parser.add_argument('--debug', action='store_true', help='Enable debug output')
    args = parser.parse_args()
    
    # Validate WPM
    if not 5 <= args.wpm <= 60:
        print("Error: WPM must be between 5 and 60")
        return 1
    
    # Calculate timing
    timing = wpm_to_timing(args.wpm)
    
    # Create protocol handler
    protocol = CWProtocolUDPTimestamp()
    protocol.create_socket(0)  # Use ephemeral port for sender
    dest_addr = (args.host, args.port)
    
    # Create sidetone (if enabled)
    sidetone = None
    if not args.no_sidetone:
        try:
            sidetone = SidetoneGenerator(frequency=600)  # TX frequency
            print("[AUDIO] Sidetone enabled at 600 Hz")
        except Exception as e:
            print(f"[AUDIO] Warning: Could not initialize audio: {e}")
            print("[AUDIO] Continuing without audio")
    
    # Create sender
    sender = UDPTSSender(protocol, dest_addr, sidetone, debug=args.debug)
    
    print(f"\n[TEST] UDP Timestamp Sender")
    print("[TEST] Using MODULAR protocol structure")
    print(f"[TEST] Target: {args.host}:{args.port}")
    print(f"[TEST] Speed: {args.wpm} WPM")
    print(f"[TEST] Timing: dit={timing['dit']}ms, dah={timing['dah']}ms")
    print(f"[TEST] Message: '{args.message}'")
    print(f"[TEST] Repetitions: {args.repeat}")
    print("-" * 60)
    print()
    
    try:
        for rep in range(args.repeat):
            if args.repeat > 1:
                print(f"\n[REP {rep+1}/{args.repeat}]")
            
            print(f"Sending: {args.message}")
            
            # Send each character
            for char in args.message:
                print(char, end='', flush=True)
                sender.send_character(char, timing)
            
            # Send EOT marker
            print(" [EOT]")
            sender.send_eot()
            
            # Wait for receiver to drain buffer
            if rep < args.repeat - 1:
                time.sleep(1.0)
    
    except KeyboardInterrupt:
        print("\n\n[TEST] Interrupted by user")
    
    finally:
        # Cleanup
        if sidetone:
            sidetone.close()
        protocol.close()
        
        print(f"\n[TEST] Packets sent: {protocol.sequence_number}")
        print("[TEST] Sender stopped")
    
    return 0

if __name__ == '__main__':
    exit(main())
