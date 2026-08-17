"""Unit tests for image_validator.py."""

import base64
import sys
import os

import pytest

# Add the lambda/ directory to sys.path so we can import image_validator
# directly (avoiding the reserved keyword conflict with 'lambda').
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from image_validator import ValidationError, validate_image  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# Minimal valid JPEG: magic bytes + some filler
_JPEG_HEADER = b"\xff\xd8\xff" + b"\x00" * 10
# Minimal valid PNG: magic bytes + some filler
_PNG_HEADER = b"\x89\x50\x4e\x47" + b"\x00" * 10


# ---------------------------------------------------------------------------
# Requirement 3.8 — format check
# ---------------------------------------------------------------------------

def test_valid_jpeg_accepted():
    """JPEG magic bytes should be accepted and the raw bytes returned."""
    result = validate_image(_make_b64(_JPEG_HEADER))
    assert result == _JPEG_HEADER


def test_valid_png_accepted():
    """PNG magic bytes should be accepted and the raw bytes returned."""
    result = validate_image(_make_b64(_PNG_HEADER))
    assert result == _PNG_HEADER


def test_invalid_format_gif_raises():
    """GIF magic bytes should raise ValidationError about unsupported format."""
    gif_data = b"GIF89a" + b"\x00" * 10
    with pytest.raises(ValidationError, match="Unsupported image format"):
        validate_image(_make_b64(gif_data))


def test_invalid_format_random_bytes_raises():
    """Arbitrary bytes that are not JPEG/PNG should raise ValidationError."""
    with pytest.raises(ValidationError, match="Unsupported image format"):
        validate_image(_make_b64(b"\x00\x01\x02\x03"))


# ---------------------------------------------------------------------------
# Requirement 3.6 — size check
# ---------------------------------------------------------------------------

def test_oversized_image_raises():
    """Decoded bytes > 5 MB should raise ValidationError about size."""
    # Build oversized JPEG: JPEG magic + filler exceeding 5 MB
    oversized = b"\xff\xd8\xff" + b"\x00" * (5 * 1024 * 1024)
    with pytest.raises(ValidationError, match="5 MB"):
        validate_image(_make_b64(oversized))


def test_exactly_5mb_accepted():
    """Decoded bytes equal to exactly 5 MB should NOT raise."""
    # JPEG magic + filler to land exactly on the 5 MB boundary
    data = b"\xff\xd8\xff" + b"\x00" * (5 * 1024 * 1024 - 3)
    result = validate_image(_make_b64(data))
    assert len(result) == 5 * 1024 * 1024


# ---------------------------------------------------------------------------
# Base64 decoding
# ---------------------------------------------------------------------------

def test_invalid_base64_raises():
    """A string that is not valid Base64 should raise ValidationError."""
    with pytest.raises(ValidationError, match="Invalid Base64 encoding"):
        validate_image("not-valid-base64!!!")


def test_empty_string_raises():
    """An empty string should fail format check (no magic bytes)."""
    with pytest.raises(ValidationError):
        validate_image("")
