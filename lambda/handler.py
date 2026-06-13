"""
handler.py — AWS Lambda entry point for the AI Tablet Strip Inspection System.

Receives API Gateway HTTP API (payload format version 2.0) proxy events,
validates the incoming image, calls the Roboflow inference API, classifies
detections, and returns a structured Inspection_Result JSON response.
"""

import json
import logging
import os

from classifier import classify_detections
from image_validator import ValidationError, validate_image
from roboflow_client import RoboflowAPIError, RoboflowTimeoutError, infer

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def lambda_handler(event: dict, context) -> dict:
    """
    AWS Lambda entry point.

    Args:
        event:   API Gateway HTTP API v2 proxy event dict.
        context: Lambda context object (unused, but required by the interface).

    Returns:
        API Gateway proxy response dict with statusCode, headers, and body.
    """
    try:
        # --- 1. Parse request body ---
        body_raw = event.get("body", "") or ""
        try:
            body = json.loads(body_raw)
        except (json.JSONDecodeError, ValueError):
            body = {}

        # --- 2. Check for required 'image' field ---
        if "image" not in body:
            return _response(400, {"error": "Missing required field: image"})

        image_b64: str = body["image"]

        # --- 3. Validate image (base64, format, size) ---
        validate_image(image_b64)

        # --- 4. Call Roboflow inference API ---
        api_key = os.environ.get("ROBOFLOW_API_KEY", "")
        model_id = os.environ.get("ROBOFLOW_MODEL_ID", "")
        api_url = os.environ.get("ROBOFLOW_API_URL", "")

        roboflow_result = infer(
            image_b64=image_b64,
            api_key=api_key,
            model_id=model_id,
            api_url=api_url,
        )

        # --- 5. Classify detections ---
        predictions = roboflow_result.get("predictions", [])
        classification = classify_detections(predictions)

        # --- 6. Build and return Inspection_Result ---
        annotated_image_url = roboflow_result.get("visualization", "")

        result = {
            "status": classification["status"],
            "defect_type": classification["defect_type"],
            "confidence": classification["confidence"],
            "detections": classification["detections"],
            "annotated_image_url": annotated_image_url,
        }
        return _response(200, result)

    except ValidationError as exc:
        return _response(400, {"error": str(exc)})
    except RoboflowTimeoutError:
        return _response(502, {"error": "Inference service unavailable"})
    except RoboflowAPIError as exc:
        return _response(502, {"error": f"Roboflow API returned {exc.status_code}"})
    except Exception:
        logger.exception("Unhandled exception in lambda_handler")
        return _response(500, {"error": "Internal server error"})


def _response(status_code: int, body: dict) -> dict:
    """
    Build an API Gateway proxy response dict.

    Args:
        status_code: HTTP status code to return.
        body:        Response body as a Python dict (will be JSON-serialised).

    Returns:
        Dict conforming to the API Gateway HTTP API v2 proxy response format.
    """
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
        },
        "body": json.dumps(body),
    }
