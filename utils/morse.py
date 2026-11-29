#!/usr/bin/env python3
"""
Morse Code Utilities - Shared definitions and functions for CW encoding

This module provides shared Morse code encoding utilities used by the sender applications.
"""

# Morse code dictionary (ITU standard)
MORSE_CODE = {
    'A': '.-',    'B': '-...',  'C': '-.-.',  'D': '-..',   'E': '.',
    'F': '..-.',  'G': '--.',   'H': '....',  'I': '..',    'J': '.---',
    'K': '-.-',   'L': '.-..',  'M': '--',    'N': '-.',    'O': '---',
    'P': '.--.',  'Q': '--.-',  'R': '.-.',   'S': '...',   'T': '-',
    'U': '..-',   'V': '...-',  'W': '.--',   'X': '-..-',  'Y': '-.--',
    'Z': '--..',
    '0': '-----', '1': '.----', '2': '..---', '3': '...--', '4': '....-',
    '5': '.....', '6': '-....', '7': '--...', '8': '---..', '9': '----.',
    '/': '-..-.',  # Slash (used for word separation in some contexts)
    '?': '..--..', # Question mark
    '.': '.-.-.-', # Period
    ',': '--..--', # Comma
}


def wpm_to_timing(wpm: int) -> dict:
    """Convert WPM to timing values in milliseconds (PARIS standard).
    
    PARIS standard defines:
    - Dit duration = 1200 / WPM milliseconds
    - Dah duration = 3 × dit
    - Element space = 1 × dit
    - Letter space = 3 × dit
    - Word space = 7 × dit
    
    Args:
        wpm: Words per minute (typically 5-60)
        
    Returns:
        Dictionary with timing values in milliseconds:
        - dit: Duration of a dit
        - dah: Duration of a dah (3× dit)
        - element_space: Space between elements in a character (1× dit)
        - letter_space: Space between characters (3× dit)
        - word_space: Space between words (7× dit)
    """
    if not 5 <= wpm <= 60:
        raise ValueError("WPM must be between 5 and 60")
    
    dit_ms = 1200 // wpm
    return {
        'dit': dit_ms,
        'dah': dit_ms * 3,
        'element_space': dit_ms,
        'letter_space': dit_ms * 3,
        'word_space': dit_ms * 7
    }

