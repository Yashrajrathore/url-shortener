"""
Base62 Encoder/Decoder
======================
Converts numeric IDs to short alphanumeric strings.
Base62 uses [0-9, a-z, A-Z] = 62 characters.

Why Base62?
- 6 characters = 62^6 = ~56 billion unique URLs
- URL-safe (no special characters)
- Case-sensitive for more combinations

Example:
  encode(125)  -> "cb"
  decode("cb") -> 125
"""

CHARSET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
BASE = len(CHARSET)  # 62


def encode(num: int) -> str:
    """Convert integer ID to Base62 short code."""
    if num == 0:
        return CHARSET[0]

    result = []
    while num > 0:
        result.append(CHARSET[num % BASE])
        num //= BASE

    return "".join(reversed(result))


def decode(short_code: str) -> int:
    """Convert Base62 short code back to integer ID."""
    result = 0
    for char in short_code:
        result = result * BASE + CHARSET.index(char)
    return result


def generate_short_code(url: str, counter: int) -> str:
    """
    Generate a unique short code using a counter-based approach.
    Counter ensures uniqueness even for duplicate URLs.
    In production, this counter comes from a distributed ID generator
    (e.g., Twitter Snowflake, Zookeeper).
    """
    return encode(counter).zfill(6)  # Pad to 6 chars minimum
