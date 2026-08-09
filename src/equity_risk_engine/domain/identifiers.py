"""Canonical business-identifier and descriptive-ticker validation."""

import unicodedata


def normalize_identifier(value: object) -> str:
    """Normalize one case-sensitive identifier to NFC and reject unsafe text."""

    if not isinstance(value, str):
        raise ValueError("identifier must be a string")

    normalized = unicodedata.normalize("NFC", value)
    if not normalized:
        raise ValueError("identifier must be non-empty")
    if normalized[0].isspace() or normalized[-1].isspace():
        raise ValueError("identifier must not contain surrounding whitespace")
    if any(unicodedata.category(character) == "Cc" for character in normalized):
        raise ValueError("identifier must not contain control characters")
    try:
        normalized.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("identifier must contain valid Unicode") from exc
    return normalized


def canonical_ticker(value: object) -> str:
    """Return validated descriptive ticker metadata in canonical uppercase form."""

    normalized = normalize_identifier(value)
    return unicodedata.normalize("NFC", normalized.upper())
