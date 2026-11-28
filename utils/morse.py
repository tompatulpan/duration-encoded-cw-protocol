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


def text_to_elements(text: str, wpm: int) -> list:
    """Convert text to a sequence of CW key events with durations.
    
    This function converts a text string to a list of (key_down, duration_ms) tuples
    that can be sent via the CW protocol. Each Morse code element (dit/dah) is
    represented as a key-down followed by a key-up event.
    
    Args:
        text: Text string to convert (case-insensitive)
        wpm: Words per minute for timing calculations
        
    Returns:
        List of (key_down, duration_ms) tuples representing CW events.
        Each tuple represents a state change with the duration of the previous state.
        
    Example:
        >>> text_to_elements("A", 25)
        [
            (True, 0),   # Key down for dit (0ms previous UP)
            (False, 48),  # Key up after 48ms dit
        ]
    """
    timing = wpm_to_timing(wpm)
    elements = []
    
    for char in text.upper():
        if char == ' ':
            # Word space - represented as extended UP state
            # Note: In the protocol, this is sent as part of the character timing
            # For now, we represent it as a long UP duration
            elements.append((False, timing['word_space']))
            continue
        
        pattern = MORSE_CODE.get(char)
        if not pattern:
            continue  # Skip unknown characters
        
        for i, symbol in enumerate(pattern):
            # Determine element duration
            if symbol == '.':
                duration = timing['dit']
            else:  # '-'
                duration = timing['dah']
            
            # Key DOWN event
            # Previous state duration: 0 for first element, element_space otherwise
            prev_duration = 0 if i == 0 else timing['element_space']
            elements.append((True, prev_duration))
            
            # Key UP event
            # Duration is the element we just sent
            elements.append((False, duration))
            
            # Element space (unless last element in character)
            if i < len(pattern) - 1:
                # Element space is part of the next element's previous duration
                # So we don't add a separate event here
                pass
        
        # Letter space after character (except last character)
        # This is handled by the caller or as part of the next character
    
    return elements
