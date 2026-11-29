"""
Utils Module - Shared utilities for DECW Protocol

This module provides shared functionality used across multiple modules.

Submodules:
- morse: Morse code encoding/decoding and timing utilities
- senders: Base sender classes for CW protocol variants
- decoder: Morse code decoding utilities
"""

from .morse import MORSE_CODE, wpm_to_timing
from .senders import (
    BaseSender,
    UDPSender,
    UDPTSSender,
    TCPTSSender,
)
from .decoder import SimpleMorseDecoder

__all__ = [
    'MORSE_CODE',
    'wpm_to_timing',
    'BaseSender',
    'UDPSender',
    'UDPTSSender',
    'TCPTSSender',
    'SimpleMorseDecoder',
]
