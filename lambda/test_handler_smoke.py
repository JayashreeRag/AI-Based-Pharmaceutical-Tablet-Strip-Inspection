"""Smoke tests for handler.py — run directly, not via pytest."""
import base64
import json
import os
import sys

# Ensure lambda directory is on path
sys.path.insert(0, os.path.dirname(__file__))

os.environ.setdefault("ROBOFLOW_API_KEY", "test")
os.environ.setdefault("ROBOFLOW_MODEL_ID", "test/1")
os.environ.setdefault("ROBOFLOW_API_URL", "https://example.com")

from roboflow_client import RoboflowAPIError, RoboflowTimeoutError
import handler

# --- Helpers ---
jpeg_bytes = b"\xff\xd8\xff" + b"\x00" * 100
jpeg_b64 = base64.b64encode(jpeg_bytes).decode()
good_event = {"body": json.dumps({"image": jpeg_b64})}


def _load(resp):
    return json.loads(resp["body"])


# Test 1: Happy path — Pass with no detections
handler.infer = lambda *a, **kw: {
    "predictions": [],
    "visualization": "https://example.com/img.jpg",
}
resp = handler.lambda_handler(good_event, None)
assert resp["statusCode"] == 200, resp
body = _load(resp)
assert body["status"] == "Pass"
assert body["defect_type"] == "None"
assert body["confidence"] == 0.0
assert body["detections"] == []
assert body["annotated_image_url"] == "https://example.com/img.jpg"
assert resp["headers"]["Content-Type"] == "application/json"
print("Test 1 (happy path Pass): PASSED")

# Test 2: Missing image field
resp2 = handler.lambda_handler({"body": json.dumps({})}, None)
assert resp2["statusCode"] == 400
assert _load(resp2)["error"] == "Missing required field: image"
print("Test 2 (missing image field): PASSED")

# Test 3: Invalid base64
resp3 = handler.lambda_handler({"body": json.dumps({"image": "!!!not-base64!!!"})}, None)
assert resp3["statusCode"] == 400
print("Test 3 (invalid base64 -> 400): PASSED")

# Test 4: RoboflowTimeoutError -> 502
def _raise_timeout(*a, **kw):
    raise RoboflowTimeoutError("timeout")

handler.infer = _raise_timeout
resp4 = handler.lambda_handler(good_event, None)
assert resp4["statusCode"] == 502
assert _load(resp4)["error"] == "Inference service unavailable"
print("Test 4 (RoboflowTimeoutError -> 502): PASSED")

# Test 5: RoboflowAPIError -> 502
def _raise_api_error(*a, **kw):
    raise RoboflowAPIError(503)

handler.infer = _raise_api_error
resp5 = handler.lambda_handler(good_event, None)
assert resp5["statusCode"] == 502
assert _load(resp5)["error"] == "Roboflow API returned 503"
print("Test 5 (RoboflowAPIError 503 -> 502): PASSED")

# Test 6: Unhandled exception -> 500
def _raise_crash(*a, **kw):
    raise RuntimeError("unexpected!")

handler.infer = _raise_crash
resp6 = handler.lambda_handler(good_event, None)
assert resp6["statusCode"] == 500
assert _load(resp6)["error"] == "Internal server error"
print("Test 6 (unhandled exception -> 500): PASSED")

# Test 7: Fail with Missing Tablet
handler.infer = lambda *a, **kw: {
    "predictions": [
        {
            "class": "Missing",
            "confidence": 0.92,
            "x": 100,
            "y": 100,
            "width": 50,
            "height": 50,
        }
    ],
    "visualization": "https://example.com/ann.jpg",
}
resp7 = handler.lambda_handler(good_event, None)
assert resp7["statusCode"] == 200
body7 = _load(resp7)
assert body7["status"] == "Fail"
assert body7["defect_type"] == "Missing Tablet"
assert body7["confidence"] == 0.92
assert len(body7["detections"]) == 1
print("Test 7 (Fail with Missing Tablet): PASSED")

# Test 8: _response helper
r = handler._response(201, {"key": "val"})
assert r["statusCode"] == 201
assert r["headers"]["Content-Type"] == "application/json"
assert json.loads(r["body"]) == {"key": "val"}
print("Test 8 (_response helper): PASSED")

# Test 9: No body field in event
resp9 = handler.lambda_handler({}, None)
assert resp9["statusCode"] == 400
assert _load(resp9)["error"] == "Missing required field: image"
print("Test 9 (no body in event): PASSED")

# Test 10: annotated_image_url from visualization field
handler.infer = lambda *a, **kw: {
    "predictions": [],
    "visualization": "https://storage.roboflow.com/annotated.jpg",
}
resp10 = handler.lambda_handler(good_event, None)
assert _load(resp10)["annotated_image_url"] == "https://storage.roboflow.com/annotated.jpg"
print("Test 10 (annotated_image_url sourced from visualization): PASSED")

print()
print("All 10 smoke tests PASSED")
