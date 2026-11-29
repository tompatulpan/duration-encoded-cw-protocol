#!/usr/bin/env python3
"""
Base Sender Classes - Common functionality for CW senders

This module provides base classes and helper functions for CW sender implementations,
reducing code duplication across different protocol variants.
"""

import time
from .morse import MORSE_CODE, wpm_to_timing


class BaseSender:
    """Base class for CW senders with common character sending logic.
    
    This class provides a shared implementation of the send_character method
    that can be used by all sender variants. Subclasses need to implement
    the protocol-specific send_packet method.
    
    Attributes:
        protocol: The protocol handler instance
        sidetone: Optional sidetone generator
        debug: Enable debug output (default: False)
    """
    
    def __init__(self, protocol, sidetone=None, debug=False):
        """
        Initialize the base sender.
        
        Args:
            protocol: Protocol handler instance with send_packet method
            sidetone: Optional SidetoneGenerator instance
            debug: Enable debug output
        """
        self.protocol = protocol
        self.sidetone = sidetone
        self.debug = debug
        self.first_character = True  # Track if this is the first character
        self.after_space = False  # Track if previous character was a space
    
    def send_packet(self, key_down, duration_ms):
        """Send a CW packet via the protocol.
        
        This method must be implemented by subclasses for protocol-specific
        packet sending.
        
        Args:
            key_down: Key state (True=down, False=up)
            duration_ms: Duration in milliseconds
        """
        raise NotImplementedError("Subclasses must implement send_packet")
    
    def send_character(self, char, timing, debug_override=None):
        """Send a single character as CW.
        
        Converts the character to Morse code and sends the appropriate
        key-down and key-up events with correct timing.
        
        Args:
            char: Character to send
            timing: Dictionary with timing values from wpm_to_timing()
            debug_override: Override debug setting for this character
        """
        debug = debug_override if debug_override is not None else self.debug
        
        if char == ' ':
            # Word space. The previous character already waited a letter space,
            # so only the remainder of the 7-dit word gap is due here. Sleeping
            # a full word space would make the gap 10 dits and disagree with
            # the duration the next element reports.
            time.sleep(max(0, timing['word_space'] - timing['letter_space']) / 1000.0)
            self.first_character = False
            self.after_space = True
            return
        
        pattern = MORSE_CODE.get(char.upper())
        if not pattern:
            return  # Skip unknown characters
        
        for i, symbol in enumerate(pattern):
            # Determine duration
            if symbol == '.':
                duration = timing['dit']
            else:  # '-'
                duration = timing['dah']
            
            # Send key DOWN event with PREVIOUS state duration (UP/spacing)
            # For first element of first character: prev=0
            # For first element after a space: prev=word_space
            # For first element of subsequent characters: prev=letter_space
            # For other elements: prev=element_space
            if self.first_character and i == 0:
                prev_duration = 0
            elif self.after_space and i == 0:
                prev_duration = timing['word_space']
                self.after_space = False
            elif i == 0:
                prev_duration = timing['letter_space']
            else:
                prev_duration = timing['element_space']
            
            # Allow subclass to add protocol-specific behavior before sending
            self.before_send_packet(True, prev_duration)
            
            self.send_packet(True, prev_duration)
            
            if self.sidetone:
                self.sidetone.set_key(True)
            
            if debug:
                self.log_send(True, prev_duration)
            
            time.sleep(duration / 1000.0)
            
            # Send key UP event with PREVIOUS state duration (element)
            
            # Allow subclass to add protocol-specific behavior before sending
            self.before_send_packet(False, duration)
            
            self.send_packet(False, duration)
            
            if self.sidetone:
                self.sidetone.set_key(False)
            
            if debug:
                self.log_send(False, duration)
            
            # Wait element space (unless last element)
            if i < len(pattern) - 1:
                time.sleep(timing['element_space'] / 1000.0)
        
        # Letter space (wait after character)
        time.sleep(timing['letter_space'] / 1000.0)
        
        # Mark that we've sent at least one character
        self.first_character = False
        self.after_space = False
    
    def before_send_packet(self, key_down, duration_ms):
        """Hook for protocol-specific behavior before sending a packet.
        
        Override this method in subclasses to add protocol-specific
        behavior (e.g., timestamp tracking for UDP-TS).
        
        Args:
            key_down: Key state
            duration_ms: Duration in milliseconds
        """
        pass
    
    def log_send(self, key_down, duration_ms):
        """Log a packet send event.
        
        Override this method in subclasses to customize debug output.
        
        Args:
            key_down: Key state
            duration_ms: Duration in milliseconds
        """
        state = "DOWN" if key_down else "UP"
        print(f"[SEND] {state} {duration_ms}ms")
    
    def send_message(self, message, wpm, repeat=1):
        """Send a complete message.
        
        Args:
            message: Text message to send
            wpm: Words per minute
            repeat: Number of times to repeat the message
        """
        timing = wpm_to_timing(wpm)
        
        for _ in range(repeat):
            # Reset for new message
            self.first_character = True
            self.after_space = False
            
            for char in message:
                print(char, end='', flush=True)
                self.send_character(char, timing)
            
            # Send EOT (subclass should implement)
            self.send_eot()
            print(" [EOT]")
            
            # Wait between repetitions
            if _ < repeat - 1:
                time.sleep(2.0)
    
    def send_eot(self):
        """Send End-of-Transmission marker.
        
        Override this method in subclasses to send protocol-specific EOT.
        """
        pass


class UDPBaseSender(BaseSender):
    """Base sender for UDP protocol variants."""
    
    def __init__(self, protocol, sidetone=None, debug=False):
        super().__init__(protocol, sidetone, debug)


class UDPSender(BaseSender):
    """Sender for basic UDP protocol (duration-based)."""
    
    def send_packet(self, key_down, duration_ms):
        """Send packet via UDP protocol."""
        self.protocol.send_packet(key_down, duration_ms)
    
    def send_eot(self):
        """Send EOT via UDP protocol."""
        self.protocol.send_eot()


class UDPTSSender(BaseSender):
    """Sender for UDP with timestamps protocol.
    
    This sender tracks transmission start time and calculates timestamps
    for each packet.
    """
    
    def __init__(self, protocol, dest_addr, sidetone=None, debug=False):
        super().__init__(protocol, sidetone, debug)
        self.dest_addr = dest_addr
        self.transmission_start = None
    
    def before_send_packet(self, key_down, duration_ms):
        """Track transmission start time."""
        if self.protocol.transmission_start is None:
            self.transmission_start = time.time()
    
    def send_packet(self, key_down, duration_ms):
        """Send packet via UDP-TS protocol."""
        self.protocol.send_packet(key_down, duration_ms, self.dest_addr)
    
    def send_eot(self):
        """Send EOT via UDP-TS protocol."""
        self.protocol.send_eot_packet(self.dest_addr)
    
    def log_send(self, key_down, duration_ms):
        """Log with timestamp."""
        if self.protocol.transmission_start is not None:
            timestamp_ms = int((time.time() - self.protocol.transmission_start) * 1000)
            state = "DOWN" if key_down else "UP"
            print(f"[SEND] {state} {duration_ms}ms (ts={timestamp_ms}ms)")
        else:
            super().log_send(key_down, duration_ms)


class TCPTSSender(BaseSender):
    """Sender for TCP with timestamps protocol."""
    
    def send_packet(self, key_down, duration_ms):
        """Send packet via TCP-TS protocol."""
        self.protocol.send_packet(key_down, duration_ms)
    
    def send_eot(self):
        """Send EOT via TCP-TS protocol."""
        self.protocol.send_eot()


def create_sender(protocol_type, protocol, dest_addr=None, sidetone=None, debug=False):
    """Factory function to create appropriate sender based on protocol type.
    
    Args:
        protocol_type: 'udp', 'udp_ts', or 'tcp_ts'
        protocol: Protocol handler instance
        dest_addr: Destination address (required for udp_ts)
        sidetone: Optional sidetone generator
        debug: Enable debug output
        
    Returns:
        Appropriate sender instance
    """
    if protocol_type == 'udp':
        return UDPSender(protocol, sidetone, debug)
    elif protocol_type == 'udp_ts':
        if dest_addr is None:
            raise ValueError("dest_addr required for UDP-TS protocol")
        return UDPTSSender(protocol, dest_addr, sidetone, debug)
    elif protocol_type == 'tcp_ts':
        return TCPTSSender(protocol, sidetone, debug)
    else:
        raise ValueError(f"Unknown protocol type: {protocol_type}")
