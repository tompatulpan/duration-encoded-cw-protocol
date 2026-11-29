"""
Utils Module - Shared utilities for DECW Protocol

This module provides shared functionality used across multiple modules.

Submodules:
- morse: Morse code encoding/decoding and timing utilities
- senders: Base sender classes for CW protocol variants
- decoder: Morse code decoding utilities
"""

from .morse import MORSE_CODE, wpm_to_timing, text_to_elements
from .senders import (
    BaseSender,
    UDPSender,
    UDPTSSender,
    TCPTSSender,
    create_sender
)
from .decoder import SimpleMorseDecoder, decode_events_to_text

__all__ = [
    'MORSE_CODE',
    'wpm_to_timing',
    'text_to_elements',
    'BaseSender',
    'UDPSender',
    'UDPTSSender',
    'TCPTSSender',
    'create_sender',
    'SimpleMorseDecoder',
    'decode_events_to_text'
]
