"""
Unit tests for classifier.py — defect classification logic.

Covers requirements: 3.2, 3.3, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6
"""

import pytest
from classifier import classify_detections, KNOWN_CLASSES


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _det(cls: str, confidence: float = 0.9) -> dict:
    """Build a minimal detection dict."""
    return {
        "class": cls,
        "confidence": confidence,
        "x": 100.0,
        "y": 100.0,
        "width": 50.0,
        "height": 50.0,
    }


# ---------------------------------------------------------------------------
# KNOWN_CLASSES constant
# ---------------------------------------------------------------------------

def test_known_classes_contains_expected_values():
    assert KNOWN_CLASSES == {"Missing", "Defect", "Normal", "Background"}


# ---------------------------------------------------------------------------
# Missing takes precedence over Defect (Req 4.1, 4.4)
# ---------------------------------------------------------------------------

def test_missing_only_returns_fail_missing_tablet():
    result = classify_detections([_det("Missing", 0.95)])
    assert result["status"] == "Fail"
    assert result["defect_type"] == "Missing Tablet"


def test_missing_wins_over_defect():
    """Both Missing and Defect present → Missing Tablet takes precedence (Req 4.4)."""
    result = classify_detections([_det("Missing", 0.80), _det("Defect", 0.99)])
    assert result["status"] == "Fail"
    assert result["defect_type"] == "Missing Tablet"


def test_missing_wins_over_defect_confidence_is_max_missing():
    """Confidence is max of Missing detections, not Defect (Req 3.3, 4.1)."""
    result = classify_detections([_det("Missing", 0.70), _det("Defect", 0.99)])
    assert result["confidence"] == pytest.approx(0.70)


def test_multiple_missing_confidence_is_max():
    result = classify_detections([_det("Missing", 0.60), _det("Missing", 0.95)])
    assert result["confidence"] == pytest.approx(0.95)


# ---------------------------------------------------------------------------
# Defect-only → Fail / Defective Tablet (Req 4.2)
# ---------------------------------------------------------------------------

def test_defect_only_returns_fail_defective_tablet():
    result = classify_detections([_det("Defect", 0.88)])
    assert result["status"] == "Fail"
    assert result["defect_type"] == "Defective Tablet"


def test_defect_only_confidence_is_max():
    result = classify_detections([_det("Defect", 0.55), _det("Defect", 0.92)])
    assert result["confidence"] == pytest.approx(0.92)


# ---------------------------------------------------------------------------
# Normal and Background → Pass (Req 4.3)
# ---------------------------------------------------------------------------

def test_normal_only_returns_pass():
    result = classify_detections([_det("Normal")])
    assert result["status"] == "Pass"
    assert result["defect_type"] == "None"


def test_background_only_returns_pass():
    result = classify_detections([_det("Background")])
    assert result["status"] == "Pass"
    assert result["defect_type"] == "None"


def test_mixed_normal_and_background_returns_pass():
    result = classify_detections([_det("Normal"), _det("Background")])
    assert result["status"] == "Pass"
    assert result["defect_type"] == "None"


# ---------------------------------------------------------------------------
# Empty detections → Pass, confidence 0.0 (Req 3.3, 4.3)
# ---------------------------------------------------------------------------

def test_empty_detections_returns_pass():
    result = classify_detections([])
    assert result["status"] == "Pass"
    assert result["defect_type"] == "None"
    assert result["confidence"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Unknown class treated as Background (Req 4.6)
# ---------------------------------------------------------------------------

def test_unknown_class_treated_as_background_gives_pass():
    result = classify_detections([_det("UnknownXYZ", 0.77)])
    assert result["status"] == "Pass"
    assert result["defect_type"] == "None"


def test_unknown_class_original_class_preserved_in_detections():
    """Original class value must be preserved in returned detections (Req 4.6)."""
    det = _det("WeirdClass", 0.5)
    result = classify_detections([det])
    assert result["detections"][0]["class"] == "WeirdClass"


def test_unknown_class_alongside_normal_gives_pass():
    result = classify_detections([_det("UnknownXYZ"), _det("Normal")])
    assert result["status"] == "Pass"


# ---------------------------------------------------------------------------
# All detections forwarded in output (Req 4.5)
# ---------------------------------------------------------------------------

def test_all_detections_forwarded():
    dets = [_det("Missing"), _det("Defect"), _det("Normal")]
    result = classify_detections(dets)
    assert len(result["detections"]) == 3


def test_detection_fields_preserved():
    det = {"class": "Missing", "confidence": 0.91, "x": 10.0, "y": 20.0, "width": 30.0, "height": 40.0}
    result = classify_detections([det])
    out = result["detections"][0]
    assert out["class"] == "Missing"
    assert out["confidence"] == pytest.approx(0.91)
    assert out["x"] == pytest.approx(10.0)
    assert out["y"] == pytest.approx(20.0)
    assert out["width"] == pytest.approx(30.0)
    assert out["height"] == pytest.approx(40.0)


def test_pass_confidence_is_zero_with_only_normal():
    """Pass with detections still returns confidence 0.0 (no failing class)."""
    result = classify_detections([_det("Normal", 0.99)])
    assert result["confidence"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Input list is not mutated
# ---------------------------------------------------------------------------

def test_input_list_not_mutated():
    original = [_det("Missing"), _det("Normal")]
    original_copy = [d.copy() for d in original]
    classify_detections(original)
    assert original == original_copy
