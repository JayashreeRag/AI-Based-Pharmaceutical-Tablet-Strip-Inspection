"""
image_validator.py — Validate and decode a base64-encoded image.

Exports:
    ValidationError  — raised on any validation failure
    validate_image   — decode and validate a base64 image string
"""

import base64
import binascii


class ValidationError(Exception):
    """Raised when the incoming image payload fails any validation check."""


# Magic-byte signatures for supported image formats
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89\x50\x4e\x47"

# 5 MB in bytes
_MAX_SIZE_BYTES = 5 * 1024 * 1024


def validate_image(image_b64: str) -> bytes:
    """Decode and validate a base64-encoded image string.

    Args:
        image_b64: Base64-encoded image data (JPEG or PNG).

    Returns:
        The raw decoded image bytes.

    Raises:
        ValidationError: If the string is not valid Base64, the decoded data
            is not a JPEG or PNG, or the decoded image exceeds 5 MB.
    """
    # 1. Decode base64
    try:
        image_bytes = base64.b64decode(image_b64, validate=True)
    except binascii.Error:
        raise ValidationError("Invalid Base64 encoding")

    # 2. Check magic bytes for JPEG or PNG
    if not (image_bytes[:3] == _JPEG_MAGIC or image_bytes[:4] == _PNG_MAGIC):
        raise ValidationError("Unsupported image format; expected JPEG or PNG")

    # 3. Check decoded size ≤ 5 MB
    if len(image_bytes) > _MAX_SIZE_BYTES:
        raise ValidationError("Image exceeds 5 MB size limit")

    return image_bytes
