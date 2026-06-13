"""
classifier.py — Defect classification logic for the AI Tablet Strip Inspection System.

Pure function module: no I/O, no side effects.
"""

KNOWN_CLASSES = {"Missing", "Defect", "Normal", "Background"}


def classify_detections(predictions: list[dict]) -> dict:
    """
    Apply deterministic defect classification rules to a list of Roboflow predictions.

    Classification priority (highest → lowest):
      1. Any detection with class "Missing"  → Fail / Missing Tablet
      2. Any detection with class "Defect"   → Fail / Defective Tablet
      3. Otherwise (Normal, Background, unknown, or empty) → Pass / None

    Unknown class names (not in KNOWN_CLASSES) are treated as "Background" for
    classification purposes; their original class value is preserved in the returned
    detections list.

    Args:
        predictions: List of prediction dicts from the Roboflow inference response.
                     Each dict must contain at least: class, confidence, x, y, width, height.

    Returns:
        A dict with keys:
          - "status":      "Pass" | "Fail"
          - "defect_type": "None" | "Missing Tablet" | "Defective Tablet"
          - "confidence":  float — max confidence of the determining failing class, or 0.0 for Pass
          - "detections":  list of detection dicts with original class values preserved
    """
    # Normalise detections: map unknown classes to "Background" for classification,
    # but keep the original class string in the output detection objects.
    normalised: list[tuple[str, dict]] = []
    for pred in predictions:
        effective_class = pred["class"] if pred["class"] in KNOWN_CLASSES else "Background"
        normalised.append((effective_class, pred))

    # Apply classification priority
    missing_confidences = [
        pred["confidence"]
        for effective_class, pred in normalised
        if effective_class == "Missing"
    ]

    defect_confidences = [
        pred["confidence"]
        for effective_class, pred in normalised
        if effective_class == "Defect"
    ]

    if missing_confidences:
        return {
            "status": "Fail",
            "defect_type": "Missing Tablet",
            "confidence": max(missing_confidences),
            "detections": list(predictions),
        }
    elif defect_confidences:
        return {
            "status": "Fail",
            "defect_type": "Defective Tablet",
            "confidence": max(defect_confidences),
            "detections": list(predictions),
        }
    else:
        return {
            "status": "Pass",
            "defect_type": "None",
            "confidence": 0.0,
            "detections": list(predictions),
        }
