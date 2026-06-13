"""
Roboflow inference client.

Provides a thin wrapper around the Roboflow hosted inference REST API.
All network errors are mapped to typed exceptions so callers can handle
them without inspecting raw requests exceptions.
"""

import requests


class RoboflowTimeoutError(Exception):
    """Raised when the Roboflow API times out or is unreachable."""


class RoboflowAPIError(Exception):
    """Raised when the Roboflow API returns a non-2xx HTTP status code."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"Roboflow API returned HTTP {status_code}")


def infer(image_b64: str, api_key: str, model_id: str, api_url: str) -> dict:
    """
    POST a base64-encoded image to the Roboflow hosted inference API.

    Args:
        image_b64: Raw base64-encoded image string (no data-URI prefix).
        api_key:   Roboflow API key passed as a query parameter.
        model_id:  Model path, e.g. ``ai-tablet-strip-inspection-g5vgi/1``.
        api_url:   Base URL of the Roboflow inference server,
                   e.g. ``https://serverless.roboflow.com``.

    Returns:
        Parsed JSON response from Roboflow as a dict.

    Raises:
        RoboflowTimeoutError: The request timed out (10 s), a connection was
            refused, DNS resolution failed, or any other network-level failure
            occurred.  Maps to "Inference service unavailable" in the Lambda
            handler.
        RoboflowAPIError: The server responded with a non-2xx HTTP status code.
            The ``status_code`` attribute carries the numeric code.
    """
    url = f"{api_url.rstrip('/')}/{model_id}"
    params = {"api_key": api_key}
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    try:
        response = requests.post(
            url,
            params=params,
            data=image_b64.encode("utf-8"),
            headers=headers,
            timeout=10,
        )
    except requests.Timeout:
        raise RoboflowTimeoutError("Roboflow API request timed out") from None
    except requests.ConnectionError as exc:
        raise RoboflowTimeoutError(
            "Roboflow API is unreachable (connection error)"
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise RoboflowTimeoutError(
            "Roboflow API request failed (network error)"
        ) from exc

    if not response.ok:
        raise RoboflowAPIError(response.status_code)

    return response.json()
