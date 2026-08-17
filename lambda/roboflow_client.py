"""
roboflow_client.py — Roboflow hosted-inference REST client.

HOW ROBOFLOW EXPECTS THE IMAGE (confirmed in official docs):
  POST /<model_id>?api_key=<key>
  Content-Type: application/x-www-form-urlencoded

  <raw base64 string as the entire POST body>

  The base64 string is written directly as the body bytes — NOT as a named
  form field (NOT "image=<value>"). Using a dict in requests would cause
  URL-encoding of '+' and '/' characters, corrupting the base64 and
  producing HTTP 400 "Malformed base64 input image" from Roboflow.
"""

import logging

import requests

logger = logging.getLogger(__name__)


class RoboflowTimeoutError(Exception):
    """Raised when the Roboflow API times out or is unreachable."""


class RoboflowAPIError(Exception):
    """Raised when the Roboflow API returns a non-2xx HTTP status code."""

    def __init__(self, status_code: int, body: str = "") -> None:
        self.status_code = status_code
        self.body = body
        super().__init__(f"Roboflow API returned HTTP {status_code}: {body[:200]}")


def infer(image_b64: str, api_key: str, model_id: str, api_url: str) -> dict:
    """
    POST a base64-encoded image to the Roboflow hosted inference API.

    The image is sent as the named form field ``image`` so Roboflow can
    locate it in the request body.

    Args:
        image_b64: Raw base64-encoded image string (no data-URI prefix).
        api_key:   Roboflow API key — passed as the ``api_key`` query param.
        model_id:  Model path, e.g. ``ai-tablet-strip-inspection-g5vgi/1``.
        api_url:   Base URL of the Roboflow inference server,
                   e.g. ``https://serverless.roboflow.com``.

    Returns:
        Parsed JSON response from Roboflow as a dict.

    Raises:
        RoboflowTimeoutError: Network-level failure (timeout, DNS, refused).
        RoboflowAPIError:     Server responded with a non-2xx HTTP status.
    """
    url = f"{api_url.rstrip('/')}/{model_id}"
    # confidence=10  — lower Roboflow's default 40% threshold so low-confidence
    #                  detections are not silently filtered out before reaching
    #                  our classifier. The classifier applies its own logic.
    # overlap=30     — standard NMS overlap threshold (Roboflow default).
    params = {"api_key": api_key, "confidence": 10, "overlap": 30}

    # Log what we are about to send (never log the full image, just its length)
    logger.info(
        "Roboflow request | url=%s | model=%s | image_b64_len=%d chars",
        url, model_id, len(image_b64),
    )

    # Roboflow requires the raw base64 string as the POST body with
    # Content-Type: application/x-www-form-urlencoded.
    #
    # IMPORTANT: do NOT pass data as a dict (data={"image": image_b64}).
    # When requests encodes a dict as a form body it URL-encodes the value,
    # which turns every '+' into '%2B' and '/' into '%2F' in the base64
    # string. Roboflow cannot decode the corrupted string and returns HTTP 400
    # "Malformed base64 input image".
    #
    # The correct approach (confirmed in official Roboflow docs for all
    # languages) is to write the raw base64 bytes directly as the body and
    # set Content-Type manually so Roboflow knows the body is the image data.
    try:
        response = requests.post(
            url,
            params=params,
            data=image_b64.encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=10,
        )
    except requests.Timeout:
        logger.error("Roboflow request timed out | url=%s", url)
        raise RoboflowTimeoutError("Roboflow API request timed out") from None
    except requests.ConnectionError as exc:
        logger.error("Roboflow connection error | url=%s | %s", url, exc)
        raise RoboflowTimeoutError(
            "Roboflow API is unreachable (connection error)"
        ) from exc
    except requests.exceptions.RequestException as exc:
        logger.error("Roboflow request failed | url=%s | %s", url, exc)
        raise RoboflowTimeoutError(
            "Roboflow API request failed (network error)"
        ) from exc

    # Log the raw HTTP status and full response body for CloudWatch inspection
    logger.info(
        "Roboflow response | status=%d | body=%s",
        response.status_code,
        response.text[:1000],   # cap at 1 000 chars to avoid huge log lines
    )

    if not response.ok:
        raise RoboflowAPIError(response.status_code, response.text)

    try:
        result = response.json()
    except ValueError as exc:
        logger.error("Roboflow response is not valid JSON: %s", response.text[:500])
        raise RoboflowAPIError(response.status_code, response.text) from exc

    return result
