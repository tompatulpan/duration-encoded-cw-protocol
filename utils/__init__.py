"""
Utils Module - Shared utilities for DECW Protocol

This module provides shared functionality used across multiple modules.

Submodules:
- morse: Morse code encoding/decoding and timing utilities
"""

from .morse import MORSE_CODE, wpm_to_timing, text_to_elements

__all__ = ['MORSE_CODE', 'wpm_to_timing', 'text_to_elements']
