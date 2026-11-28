#!/usr/bin/env python3
"""
Test UDP Sender - Using modular protocol structure
"""

import sys
import os
import time
import argparse

# Add parent directory to path for module imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.udp import CWProtocolUDP
from audio.sidetone import SidetoneGenerator
from utils.morse import wpm_to_timing
from utils.senders import UDPSender

def main():
    parser = argparse.ArgumentParser(description='Test UDP CW Sender (modular)')
    parser.add_argument('host', help='Receiver hostname/IP')
    parser.add_argument('wpm', type=int, help='Words per minute (15-30)')
    parser.add_argument('message', nargs='?', default='CQ CQ TEST', help='Message to send')
    parser.add_argument('--port', type=int, default=7355, help='UDP port (default: 7355)')
    parser.add_argument('--no-sidetone', action='store_true', help='Disable sidetone')
    parser.add_argument('--repeat', type=int, default=1, help='Number of repetitions')
    args = parser.parse_args()
    
    # Validate WPM
    if not 5 <= args.wpm <= 60:
        print("Error: WPM must be between 5 and 60")
        return 1
    
    # Calculate timing
    timing = wpm_to_timing(args.wpm)
    
    # Create protocol handler
    protocol = CWProtocolUDP(host=args.host, port=args.port)
    protocol.connect()
    
    # Create sidetone (if enabled)
    sidetone = None
    if not args.no_sidetone:
        try:
            sidetone = SidetoneGenerator(frequency=600)  # 600 Hz for TX
            print("[AUDIO] Sidetone enabled at 600 Hz")
        except Exception as e:
            print(f"[AUDIO] Warning: Could not initialize audio: {e}")
            print("[AUDIO] Continuing without sidetone")
    
    # Create sender
    sender = UDPSender(protocol, sidetone)
    
    print(f"\n[TEST] UDP Sender")
    print("[TEST] Using MODULAR protocol structure")
    print(f"[TEST] Target: {args.host}:{args.port}")
    print(f"[TEST] Speed: {args.wpm} WPM")
    print(f"[TEST] Timing: dit={timing['dit']}ms, dah={timing['dah']}ms")
    print(f"[TEST] Message: '{args.message}'")
    print(f"[TEST] Repetitions: {args.repeat}")
    print("-" * 60)
    
    try:
        for rep in range(args.repeat):
            if args.repeat > 1:
                print(f"\n[{rep+1}/{args.repeat}] Sending: {args.message}")
            else:
                print(f"\nSending: {args.message}")
            
            # Send message
            for char in args.message:
                print(char, end='', flush=True)
                sender.send_character(char, timing)
            
            # Send EOT
            sender.send_eot()
            print(" [EOT]")
            
            # Wait between repetitions
            if rep < args.repeat - 1:
                time.sleep(2.0)
    
    except KeyboardInterrupt:
        print("\n\n[TEST] Interrupted")
    
    finally:
        # Cleanup
        if sidetone:
            sidetone.close()
        protocol.close()
        print("[TEST] Sender stopped")
    
    return 0

if __name__ == '__main__':
    exit(main())
