"""
handler.py — AWS Lambda entry point for the AI Tablet Strip Inspection System.

Receives API Gateway HTTP API (payload format version 2.0) proxy events,
validates the incoming image, calls the Roboflow inference API, classifies
detections, and returns a structured Inspection_Result JSON response.

CHANGES IN THIS VERSION:
  - Added step-by-step structured logging at every stage of the pipeline so
    every failure is visible in AWS CloudWatch without needing to reproduce it.
  - Added explicit validation and logging of all three environment variables
    (ROBOFLOW_API_KEY, ROBOFLOW_MODEL_ID, ROBOFLOW_API_URL) before the
    Roboflow call, so a missing/empty env var is caught and reported clearly
    instead of producing a silent empty-prediction result.
  - Added inspection of the raw Roboflow response dict: logs the full set of
    top-level keys and the prediction count so we can tell immediately whether
    Roboflow returned predictions under an unexpected key name.
  - Added a guard for Roboflow error responses that arrive with HTTP 200 but
    contain an "error" key instead of "predictions" — these are now surfaced
    as a 502 with the Roboflow error message rather than silently classified
    as Unknown.
  - Logs the final classification result before returning to the dashboard.
  - RoboflowAPIError handler now logs the response body that was captured by
    the updated roboflow_client.py.
"""

import json
import logging
import os

from classifier import classify_detections
from image_validator import ValidationError, validate_image
from roboflow_client import RoboflowAPIError, RoboflowTimeoutError, infer

# Root logger is already configured by the Lambda runtime; just get a child.
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def lambda_handler(event: dict, context) -> dict:
    """
    AWS Lambda entry point.

    Args:
        event:   API Gateway HTTP API v2 proxy event dict.
        context: Lambda context object (unused but required by the interface).

    Returns:
        API Gateway proxy response dict with statusCode, headers, and body.
    """

    # ── Step 1: parse request body ─────────────────────────────────────────
    body_raw = event.get("body", "") or ""
    try:
        body = json.loads(body_raw)
    except (json.JSONDecodeError, ValueError):
        body = {}

    logger.info("Step 1 | body parsed | keys=%s", list(body.keys()))

    # ── Step 2: check for required 'image' field ───────────────────────────
    if "image" not in body:
        logger.error("Step 2 | MISSING 'image' field in request body")
        return _response(400, {"error": "Missing required field: image"})

    image_b64: str = body["image"]

    # Guard against empty string or clearly wrong type
    if not isinstance(image_b64, str) or len(image_b64) < 100:
        logger.error(
            "Step 2 | 'image' field is empty or too short | len=%d",
            len(image_b64) if isinstance(image_b64, str) else -1,
        )
        return _response(400, {"error": "Field 'image' is empty or not a valid base64 string"})

    logger.info("Step 2 | image field present | base64_len=%d chars", len(image_b64))

    # ── Step 3: validate image (magic bytes, format, size) ─────────────────
    try:
        image_bytes = validate_image(image_b64)
        logger.info("Step 3 | image valid | decoded_size=%d bytes", len(image_bytes))
    except ValidationError as exc:
        logger.error("Step 3 | image validation FAILED | reason=%s", exc)
        return _response(400, {"error": str(exc)})

    # ── Step 4: validate environment variables ─────────────────────────────
    api_key  = os.environ.get("ROBOFLOW_API_KEY",  "").strip()
    model_id = os.environ.get("ROBOFLOW_MODEL_ID", "").strip()
    api_url  = os.environ.get("ROBOFLOW_API_URL",  "").strip()

    # Log presence/absence without exposing the actual key value
    logger.info(
        "Step 4 | env vars | ROBOFLOW_API_KEY=%s | ROBOFLOW_MODEL_ID=%s | ROBOFLOW_API_URL=%s",
        "SET" if api_key  else "MISSING",
        model_id          if model_id else "MISSING",
        api_url           if api_url  else "MISSING",
    )

    # Fail fast with an informative error if any env var is absent
    missing_vars = []
    if not api_key:
        missing_vars.append("ROBOFLOW_API_KEY")
    if not model_id:
        missing_vars.append("ROBOFLOW_MODEL_ID")
    if not api_url:
        missing_vars.append("ROBOFLOW_API_URL")

    if missing_vars:
        msg = f"Lambda misconfigured — missing environment variables: {', '.join(missing_vars)}"
        logger.error("Step 4 | %s", msg)
        return _response(500, {"error": msg})

    # ── Step 5: call Roboflow inference ────────────────────────────────────
    try:
        logger.info(
            "Step 5 | calling Roboflow | model=%s | url=%s",
            model_id, api_url,
        )
        roboflow_result = infer(
            image_b64=image_b64,
            api_key=api_key,
            model_id=model_id,
            api_url=api_url,
        )
    except RoboflowTimeoutError as exc:
        logger.error("Step 5 | Roboflow TIMEOUT | %s", exc)
        return _response(502, {"error": "Inference service timed out. Please try again."})
    except RoboflowAPIError as exc:
        logger.error(
            "Step 5 | Roboflow API ERROR | status=%d | body=%s",
            exc.status_code, exc.body[:500],
        )
        return _response(502, {
            "error": f"Roboflow inference failed (HTTP {exc.status_code}). "
                     f"Check model ID and API key.",
        })

    # ── Step 6: inspect Roboflow response shape ────────────────────────────
    # Log every top-level key so we can diagnose unexpected response shapes
    # (e.g. {"error": "..."} with HTTP 200, or "outputs" instead of "predictions").
    logger.info(
        "Step 6 | Roboflow response keys=%s",
        list(roboflow_result.keys()) if isinstance(roboflow_result, dict) else type(roboflow_result).__name__,
    )

    # Some Roboflow error conditions return HTTP 200 with an "error" key
    if isinstance(roboflow_result, dict) and "error" in roboflow_result:
        roboflow_error_msg = roboflow_result["error"]
        logger.error(
            "Step 6 | Roboflow returned HTTP 200 but contains 'error' key: %s",
            roboflow_error_msg,
        )
        return _response(502, {
            "error": f"Roboflow inference error: {roboflow_error_msg}",
        })

    # Extract predictions — handle both "predictions" and edge-case key names
    if not isinstance(roboflow_result, dict):
        logger.error(
            "Step 6 | Roboflow response is not a dict | type=%s",
            type(roboflow_result).__name__,
        )
        return _response(502, {"error": "Unexpected response format from Roboflow."})

    predictions = roboflow_result.get("predictions", [])

    if not isinstance(predictions, list):
        logger.error(
            "Step 6 | 'predictions' is not a list | type=%s | value=%s",
            type(predictions).__name__, str(predictions)[:200],
        )
        predictions = []

    logger.info(
        "Step 6 | predictions extracted | count=%d | classes=%s",
        len(predictions),
        [p.get("class", "?") for p in predictions],
    )

    # If the response arrived but predictions is empty, log the whole response
    # so it appears in CloudWatch for diagnosis (capped to avoid huge entries).
    if len(predictions) == 0:
        logger.warning(
            "Step 6 | empty predictions | full_response=%s",
            json.dumps(roboflow_result)[:2000],
        )

    # ── Step 7: classify detections ────────────────────────────────────────
    logger.info("Step 7 | classifying %d prediction(s)", len(predictions))
    classification = classify_detections(predictions)

    logger.info(
        "Step 7 | classification result | status=%s | defect_types=%s | confidence=%.4f",
        classification["status"],
        classification["defect_types"],
        classification["confidence"],
    )

    # ── Step 8: build and return Inspection_Result ─────────────────────────
    annotated_image_url = roboflow_result.get("visualization", "")

    result = {
        "status":       classification["status"],
        "defect_types": classification["defect_types"],
        "confidence":   classification["confidence"],
        "detections":   classification["detections"],
        "annotated_image_url": annotated_image_url,
    }

    logger.info(
        "Step 8 | returning result | status=%s | detections=%d",
        result["status"], len(result["detections"]),
    )
    return _response(200, result)


def _response(status_code: int, body: dict) -> dict:
    """
    Build an API Gateway HTTP API v2 proxy response dict.

    Args:
        status_code: HTTP status code to return.
        body:        Response body as a Python dict (will be JSON-serialised).

    Returns:
        Dict conforming to the API Gateway HTTP API v2 proxy response format.
    """
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
