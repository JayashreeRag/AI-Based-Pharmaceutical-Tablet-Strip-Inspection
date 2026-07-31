"""
classifier.py — Defect classification logic for the AI Tablet Strip Inspection System.

Pure function module: no I/O, no side effects.

CLASSIFICATION MODEL ASSUMPTION:
  The Roboflow model is a defect-detection model — it is trained to detect
  Missing and Defect tablets only. It does NOT detect Normal tablets as a
  separate class. Therefore:

    - Empty predictions  →  no defects found  →  Pass
    - Missing detected   →  Fail / Missing Tablet
    - Defect detected    →  Fail / Defective Tablet
    - Normal detected    →  Pass (if model is ever retrained with Normal class)
    - Background only    →  Pass (model saw something but no defects)

  This mirrors standard industrial defect-detection logic: the absence of
  detected defects is a passing result.
"""

KNOWN_CLASSES = {"Missing", "Defect", "Normal", "Background"}


def classify_detections(predictions: list[dict]) -> dict:
    """
    Apply deterministic defect classification rules to a list of Roboflow predictions.

    Classification priority (highest → lowest):
      1. Any Missing and/or Defect detected  → Fail
      2. Everything else (empty, Normal,
         Background, unknown classes)         → Pass

    The model only fires on defects. No predictions means no defects found,
    which is a passing result.

    Args:
        predictions: List of prediction dicts from the Roboflow inference response.
                     Each dict must contain at least: class, confidence, x, y, width, height.

    Returns:
        A dict with keys:
          - "status":       "Pass" | "Fail"
          - "defect_types": list[str] — every active issue label, [] when none
          - "confidence":   float — highest defect confidence, or 0.0 for Pass
          - "detections":   list of detection dicts with original class values preserved
    """
    # Normalise: map unknown class names to "Background" for rule evaluation
    # while keeping the original class string in the detections output.
    normalised: list[tuple[str, dict]] = []
    for pred in predictions:
        effective = pred["class"] if pred["class"] in KNOWN_CLASSES else "Background"
        normalised.append((effective, pred))

    # Collect confidences per defect class
    missing_confs = [
        pred["confidence"]
        for eff, pred in normalised
        if eff == "Missing"
    ]
    defect_confs = [
        pred["confidence"]
        for eff, pred in normalised
        if eff == "Defect"
    ]

    # --- Rule 1: one or both defect classes present → Fail ---
    if missing_confs or defect_confs:
        defect_types: list[str] = []
        if missing_confs:
            defect_types.append("Missing Tablet")
        if defect_confs:
            defect_types.append("Defective Tablet")

        all_defect_confs = missing_confs + defect_confs
        return {
            "status":       "Fail",
            "defect_types": defect_types,
            "confidence":   max(all_defect_confs),
            "detections":   list(predictions),
        }

    # --- Rule 2: no defects detected → Pass ---
    # Covers: empty predictions, Normal-only, Background-only, unknown classes.
    # The absence of detected defects means the strip passed inspection.
    normal_confs = [
        pred["confidence"]
        for eff, pred in normalised
        if eff == "Normal"
    ]
    return {
        "status":       "Pass",
        "defect_types": [],
        "confidence":   max(normal_confs) if normal_confs else 0.0,
        "detections":   list(predictions),
    }
