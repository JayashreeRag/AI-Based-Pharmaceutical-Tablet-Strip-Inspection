# Implementation Plan: AI Tablet Strip Inspection

## Overview

Implement a serverless computer-vision pipeline across four layers — ESP32-CAM firmware, AWS Lambda
(Python 3.12), AWS HTTP API Gateway v2, and a vanilla-JS web dashboard — using the Roboflow
YOLOv11 model for tablet strip defect detection. Tasks are ordered from foundational pure-logic
modules outward to I/O, infrastructure, and UI, with property-based and unit tests placed
immediately after the code they exercise.

---

## Tasks

- [~] 1. Set up project structure and testing framework
  - Create directory layout: `lambda/`, `dashboard/`, `tests/unit/`, `tests/property/`, `tests/integration/`
  - Add `lambda/requirements.txt` with pinned dependencies (`requests==2.32.3`, `Pillow==10.4.0`)
  - Add `tests/requirements-test.txt` with `pytest`, `hypothesis`, `pytest-mock`
  - Create `tests/conftest.py` that applies `settings(max_examples=100)` globally via `@settings` profile
  - Create empty `__init__.py` files so pytest discovers all test packages
  - _Requirements: 3.7, 8.6_

- [x] 2. Implement the defect classifier module
  - [x] 2.1 Implement `lambda/classifier.py`
    - Define `KNOWN_CLASSES = {"Missing", "Defect", "Normal", "Background"}`
    - Implement `classify_detections(predictions: list[dict]) -> dict` as a pure function with no I/O
    - Apply classification priority: Missing → Fail/Missing Tablet, Defect → Fail/Defective Tablet, else → Pass/None
    - Set `confidence` to `max()` of the relevant failing-class detections; `0.0` for Pass with no detections
    - Remap unknown class names to `"Background"` for classification while preserving original class in returned detections
    - _Requirements: 3.2, 3.3, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

  - [ ]* 2.2 Write unit tests for `classifier.py`
    - `test_missing_wins_over_defect` — both Missing and Defect present → Missing Tablet
    - `test_defect_only` — only Defect → Defective Tablet
    - `test_normal_only` — only Normal → Pass
    - `test_background_only` — only Background → Pass
    - `test_empty_detections` — no detections → Pass, confidence 0.0
    - `test_unknown_class_treated_as_background` — unknown class alone → Pass, original class preserved in detections
    - `test_confidence_is_max_of_failing_class` — multiple Missing with different scores → max score
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

  - [ ]* 2.3 Write property test — Property 1: Missing takes precedence over Defect
    - **Property 1: Missing takes precedence over Defect**
    - Generate detections with ≥1 Missing + any number of Defect/Normal/Background detections
    - Assert status is always `"Fail"` and `defect_type` is always `"Missing Tablet"`
    - **Validates: Requirements 4.1, 4.4**

  - [ ]* 2.4 Write property test — Property 2: Defect-only produces Fail
    - **Property 2: Defect-only produces Fail with correct type**
    - Generate detections with ≥1 Defect and zero Missing detections
    - Assert status is `"Fail"` and `defect_type` is `"Defective Tablet"`
    - **Validates: Requirements 4.2**

  - [ ]* 2.5 Write property test — Property 3: All-safe detections produce Pass
    - **Property 3: All-safe detections produce Pass**
    - Generate detections drawn exclusively from Normal, Background, or arbitrary unknown strings
    - Assert status is `"Pass"` and `defect_type` is `"None"`
    - **Validates: Requirements 3.2, 4.3, 4.6**

  - [ ]* 2.6 Write property test — Property 4: Empty detections produce Pass with zero confidence
    - **Property 4: Empty detections produce Pass with zero confidence**
    - Use an empty list as input
    - Assert status is `"Pass"`, `defect_type` is `"None"`, and `confidence` equals `0.0`
    - **Validates: Requirements 3.3, 4.3**

  - [ ]* 2.7 Write property test — Property 5: Confidence reflects highest failing-class score
    - **Property 5: Confidence reflects highest failing-class score**
    - Generate Fail-inducing detections with randomly varied confidence values
    - Assert the returned `confidence` equals `max(confidence)` among detections of the class that determined `defect_type`
    - **Validates: Requirements 3.3**

  - [ ]* 2.8 Write property test — Property 6: Unknown classes treated as Background
    - **Property 6: Unknown classes are treated as Background**
    - Generate detections whose class strings are not in `{"Missing","Defect","Normal","Background"}`
    - Assert classification result is `"Pass"` (treated as Background) and original class string is preserved in `detections`
    - **Validates: Requirements 4.6**

- [x] 3. Checkpoint — classifier tests
  - Ensure all classifier unit tests and property tests pass. Ask the user if any questions arise.

- [x] 4. Implement the image validator module
  - [x] 4.1 Implement `lambda/image_validator.py`
    - Implement `validate_image(image_b64: str) -> bytes` that raises a `ValidationError` on failure
    - Decode base64 string; raise `ValidationError("Invalid Base64 encoding")` on `binascii.Error`
    - Check magic bytes: JPEG `FF D8 FF`, PNG `89 50 4E 47`; raise `ValidationError("Unsupported image format; expected JPEG or PNG")` for anything else
    - Check decoded size ≤ 5 MB (5 × 1024 × 1024 bytes); raise `ValidationError("Image exceeds 5 MB size limit")` if exceeded
    - Export `ValidationError` from this module so `handler.py` can import it
    - _Requirements: 3.6, 3.8_

  - [ ]* 4.2 Write unit tests for `image_validator.py`
    - `test_valid_jpeg` — JPEG magic bytes accepted, raw bytes returned
    - `test_valid_png` — PNG magic bytes accepted, raw bytes returned
    - `test_invalid_format` — GIF magic bytes → `ValidationError`
    - `test_oversized_image` — decoded bytes > 5 MB → `ValidationError`
    - `test_invalid_base64` — non-base64 string → `ValidationError`
    - _Requirements: 3.6, 3.8_

  - [ ]* 4.3 Write property test — Property 8: Image validation rejects non-JPEG/PNG data
    - **Property 8: Image validation rejects non-JPEG/PNG data**
    - Generate arbitrary byte sequences that do not start with JPEG or PNG magic bytes; base64-encode them
    - Assert `validate_image()` raises `ValidationError` and the Roboflow client is never called
    - **Validates: Requirements 3.8**

  - [ ]* 4.4 Write property test — Property 9: Oversized images rejected before Roboflow call
    - **Property 9: Oversized images are rejected before Roboflow call**
    - Generate valid JPEG/PNG byte sequences whose length exceeds 5 × 1024 × 1024 bytes; base64-encode them
    - Assert `validate_image()` raises `ValidationError` with the 5 MB message and the Roboflow client is never called
    - **Validates: Requirements 3.6**

  - [ ]* 4.5 Write property test — Property 10: Valid Base64 round-trip preserves image bytes
    - **Property 10: Valid Base64 round-trip preserves image bytes**
    - Generate arbitrary JPEG or PNG byte sequences (with correct magic bytes)
    - Assert that `base64.b64decode(base64.b64encode(image_bytes)) == image_bytes`
    - **Validates: Requirements 1.3, 3.1**

- [x] 5. Checkpoint — validator tests
  - Ensure all image validator unit tests and property tests pass. Ask the user if any questions arise.

- [x] 6. Implement the Roboflow client module
  - [x] 6.1 Implement `lambda/roboflow_client.py`
    - Define `RoboflowTimeoutError` and `RoboflowAPIError(status_code: int)` exception classes
    - Implement `infer(image_b64: str, api_key: str, model_id: str, api_url: str) -> dict`
    - POST to `{api_url}/{model_id}?api_key={api_key}` with `Content-Type: application/x-www-form-urlencoded`, body = raw base64 bytes, `timeout=10`
    - Catch `requests.Timeout` → raise `RoboflowTimeoutError`
    - Catch `requests.ConnectionError` / `requests.exceptions.RequestException` for network failures → raise `RoboflowTimeoutError` (maps to "Inference service unavailable")
    - On non-2xx HTTP status → raise `RoboflowAPIError(response.status_code)`
    - Return `response.json()` on success
    - _Requirements: 3.1, 3.5, 8.2_

  - [ ]* 6.2 Write unit tests for `roboflow_client.py`
    - `test_successful_infer` — mock `requests.post` returning 200 with JSON → dict returned
    - `test_timeout_raises_error` — mock `requests.post` raising `Timeout` → `RoboflowTimeoutError`
    - `test_connection_error_raises_timeout_error` — mock `requests.post` raising `ConnectionError` → `RoboflowTimeoutError`
    - `test_http_5xx_raises_api_error` — mock returning 503 → `RoboflowAPIError(503)`
    - _Requirements: 3.5, 8.2_

- [ ] 7. Implement the Lambda handler
  - [-] 7.1 Implement `lambda/handler.py`
    - Implement `lambda_handler(event, context)` as the AWS Lambda entry point
    - Extract the JSON body from the API Gateway proxy event (payload format version 2.0); return 400 `{"error": "Missing required field: image"}` if `image` key absent
    - Call `validate_image(image_b64)` from `image_validator`; return 400 with `ValidationError` message on failure
    - Call `roboflow_client.infer()` with env vars `ROBOFLOW_API_KEY`, `ROBOFLOW_MODEL_ID`, `ROBOFLOW_API_URL`
    - On `RoboflowTimeoutError` → return 502 `{"error": "Inference service unavailable"}`
    - On `RoboflowAPIError` → return 502 `{"error": "Roboflow API returned {status_code}"}`
    - Call `classify_detections(predictions)` from `classifier`
    - Build and return 200 JSON with `status`, `defect_type`, `confidence`, `detections`, `annotated_image_url` (from Roboflow `visualization` field)
    - Wrap entire body in `try/except Exception` → log full traceback via `logger.exception()`; return 500 `{"error": "Internal server error"}`
    - Implement `_response(status_code: int, body: dict) -> dict` helper that returns proper API Gateway proxy response dict with `Content-Type: application/json` header
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 8.1, 8.5_

  - [ ]* 7.2 Write unit tests for `handler.py`
    - `test_missing_image_field` — event without `image` → 400 with missing-field error
    - `test_invalid_base64_image` — event with non-base64 value → 400
    - `test_valid_image_pass_result` — mock validator + client + classifier → 200 Pass JSON
    - `test_valid_image_fail_result` — mock classifier returning Fail → 200 Fail JSON with detections
    - `test_roboflow_timeout` — `RoboflowTimeoutError` raised → 502
    - `test_roboflow_api_error` — `RoboflowAPIError(503)` raised → 502 with status code in message
    - `test_unhandled_exception_returns_500` — patch classifier to raise `RuntimeError` → 500, error message does not contain traceback
    - _Requirements: 3.1, 3.4, 3.5, 3.8, 8.1_

  - [ ]* 7.3 Write property test — Property 7: All detections are forwarded to caller
    - **Property 7: All detections are forwarded to caller**
    - Generate Roboflow response dicts with N predictions (each having `class`, `confidence`, `x`, `y`, `width`, `height`)
    - Call handler logic end-to-end with mocked validator and Roboflow client
    - Assert output `detections` array has exactly N items, each containing all six required fields
    - **Validates: Requirements 3.4, 4.5**

- [~] 8. Checkpoint — Lambda unit and property tests
  - Ensure all Lambda unit tests and property tests pass. Ask the user if any questions arise.

- [ ] 9. Configure AWS infrastructure
  - [~] 9.1 Create Lambda deployment package and function definition
    - Write a `deploy/package.sh` (or `Makefile` target) that installs `lambda/requirements.txt` into a staging directory and zips it with the Lambda source files
    - Define the Lambda function with runtime `python3.12`, handler `handler.lambda_handler`, memory 256 MB, timeout 25 s
    - Declare environment variables `ROBOFLOW_API_KEY`, `ROBOFLOW_MODEL_ID=ai-tablet-strip-inspection-g5vgi/1`, `ROBOFLOW_API_URL=https://detect.roboflow.com`
    - _Requirements: 3.7, 8.5, 8.6_

  - [~] 9.2 Create API Gateway HTTP API v2 definition
    - Define an HTTP API with a single route `POST /inspect` backed by Lambda proxy integration (payload format version 2.0)
    - Set integration timeout to 29 s so that API Gateway returns 504 if Lambda exceeds this window
    - Enable 6 MB payload limit (default HTTP API limit)
    - Configure CORS: `AllowOrigins` matching dashboard origin, `AllowMethods: ["POST","OPTIONS"]`, `AllowHeaders: ["Content-Type"]`, `MaxAge: 300`
    - _Requirements: 2.1, 2.2, 2.4, 2.5, 2.6_

- [ ] 10. Implement the web dashboard
  - [~] 10.1 Create `dashboard/index.html`
    - Layout: header, file-upload control (accept `image/jpeg,image/png`), submit button, loading spinner, results panel (status badge, defect type, confidence, canvas), error panel, history sidebar
    - Wire up `<canvas id="inspection-canvas">` and `<div id="error-panel">` with appropriate ARIA roles and labels
    - Include `<script src="app.js">` and `<link rel="stylesheet" href="style.css">`
    - _Requirements: 5.1, 5.3, 6.1, 6.2, 6.3, 6.4, 6.5, 7.7_

  - [~] 10.2 Create `dashboard/style.css`
    - Style status badge: green background for Pass, red for Fail
    - Position `#error-panel` at top of viewport so it is visible without scrolling
    - Style scrollable history list, empty-state message, thumbnail images, loading spinner, and disabled submit state
    - _Requirements: 6.1, 8.3_

  - [~] 10.3 Implement `FileValidator` in `dashboard/app.js`
    - `validate(file)` checks MIME type (`image/jpeg` or `image/png`), size ≤ 6 MB, and size > 0; returns `null` on success or an error string on failure
    - Wires to the file input `change` event to show/hide inline error before submission
    - _Requirements: 5.1, 5.4, 5.5, 5.6_

  - [~] 10.4 Implement `ImageEncoder` in `dashboard/app.js`
    - `encode(file) -> Promise<string>` wraps `FileReader.readAsDataURL`, strips the `data:...;base64,` prefix, and returns the raw base64 string
    - _Requirements: 5.2_

  - [~] 10.5 Implement `ApiClient` in `dashboard/app.js`
    - `post(imageB64) -> Promise<object>` sends `fetch('POST', '/inspect', {image: imageB64})`
    - On non-2xx response, extracts `response.error` if parseable; otherwise sets fallback message `"An unexpected error occurred. Please try again."`
    - Returns resolved value on 2xx or throws an enriched Error with `.message` set to the extracted error string
    - _Requirements: 5.2, 5.8, 8.3, 8.4_

  - [~] 10.6 Implement `ResultRenderer` in `dashboard/app.js`
    - `render(result, imageDataUrl)` sets status badge text/colour, displays `defect_type` when status is Fail, formats `confidence` as percentage to one decimal place
    - Draws bounding boxes on `<canvas>` scaled to the displayed image dimensions, labelling each box with `class` and `confidence`
    - _Requirements: 6.1, 6.2, 6.3, 6.4_

  - [~] 10.7 Implement `HistoryManager` in `dashboard/app.js`
    - Maintains an in-memory array (max 50); `add(record)` prepends and discards the oldest when limit is exceeded
    - `render()` writes the history list to the DOM, most-recent first; shows empty-state message when array is empty
    - `select(id)` retrieves the record and calls `ResultRenderer.render()` only when no in-flight request is active
    - Clears on page reload (no `localStorage`)
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_

  - [~] 10.8 Implement `ErrorPanel` in `dashboard/app.js`
    - `show(message)` sets `#error-panel` content and makes it visible; `hide()` clears and hides it
    - Falls back to `"An unexpected error occurred. Please try again."` when message is empty
    - _Requirements: 8.3, 8.4_

  - [~] 10.9 Wire main submit flow in `dashboard/app.js`
    - On submit: call `FileValidator.validate()` → if error, call `ErrorPanel.show()` and abort
    - Disable submit button and show loading spinner
    - Call `ImageEncoder.encode()` → `ApiClient.post()` → on success call `ResultRenderer.render()` and `HistoryManager.add()`; on error call `ErrorPanel.show()`
    - Re-enable submit button and hide spinner in `finally` block
    - _Requirements: 5.2, 5.3, 5.7, 5.8_

- [~] 11. Checkpoint — dashboard smoke test
  - Open `dashboard/index.html` in a browser and verify: file upload, loading state, Pass/Fail rendering, bounding-box canvas overlay, error panel visibility, and history list behavior. Ask the user if any questions arise.

- [ ] 12. Implement ESP32-CAM firmware
  - [~] 12.1 Create `firmware/tablet_inspection/tablet_inspection.ino`
    - Include `WiFi.h`, `HTTPClient.h`, `esp_camera.h`, `base64.h`
    - Declare constants: `WIFI_SSID`, `WIFI_PASSWORD`, `API_ENDPOINT`, `WIFI_MAX_RETRIES=3`, `WIFI_RETRY_DELAY_MS=5000`, `CAPTURE_INTERVAL_MS=30000`
    - Implement `connectWiFi()` with up to 3 retry attempts, 5 s delay between attempts; set LED yellow on error state
    - _Requirements: 1.1, 1.6_

  - [~] 12.2 Implement camera capture and base64 encoding in firmware
    - Call `esp_camera_init()` with QVGA (640×480) or higher frame size
    - Implement `captureImage() -> camera_fb_t*` triggered by button press (`digitalRead`) or 30 s timer
    - Base64-encode the JPEG frame buffer using `base64.h` encode function
    - Free the frame buffer immediately after encoding to reclaim PSRAM
    - _Requirements: 1.2, 1.3_

  - [~] 12.3 Implement HTTP transmission and LED feedback in firmware
    - Implement `sendImage(String b64)` using `HTTPClient`; set `Content-Type: application/json`; POST `{"image":"<b64>"}`
    - Parse JSON response to extract `status` field; illuminate green LED for `"Pass"`, red LED for `"Fail"`
    - On HTTP status outside 2xx: log status code to Serial (115200 baud) and illuminate yellow LED
    - On timeout (> 30 s): enter error state and illuminate yellow LED
    - _Requirements: 1.3, 1.4, 1.5, 1.7_

- [ ] 13. Implement integration tests
  - [~] 13.1 Create `tests/integration/test_lambda_integration.py`
    - `test_e2e_pass_image` — POST a known-good strip image (or minimal valid JPEG fixture) → assert HTTP 200 and `status == "Pass"`
    - `test_e2e_fail_missing` — POST a strip image fixture annotated with a Missing class → assert HTTP 200, `status == "Fail"`, `defect_type == "Missing Tablet"`
    - `test_e2e_no_image_field` — POST `{}` to the Lambda handler directly → assert 400 with `error` field
    - `test_e2e_roboflow_mock_timeout` — patch `roboflow_client.infer` to raise `RoboflowTimeoutError` → assert 502 with `"Inference service unavailable"`
    - Use `pytest-mock` / `unittest.mock.patch` so tests run without a live AWS deployment
    - _Requirements: 2.3, 3.1, 3.5, 8.2_

  - [ ]* 13.2 Write integration test for oversized payload
    - `test_e2e_oversized` — construct a base64-encoded byte sequence > 5 MB with valid JPEG magic bytes and POST it → assert 400 with `"5 MB"` in error message
    - _Requirements: 3.6_

- [~] 14. Final checkpoint — full test suite
  - Run `pytest tests/` and confirm all unit, property, and integration tests pass with zero failures. Ask the user if any questions arise.

---

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Checkpoints (tasks 3, 5, 8, 11, 14) ensure incremental validation at each layer boundary
- Property tests (Properties 1–10) use Hypothesis with `max_examples=100` via `conftest.py`
- The firmware (task 12) can be developed in parallel with cloud tasks (6–9) as it has no code dependencies on them
- Integration tests (task 13) are written to run locally via mocks; replace mocks with live env vars for deployment smoke testing
- Roboflow `visualization` field is used directly as `annotated_image_url` — no server-side rendering required
- The dashboard draws bounding boxes client-side on `<canvas>` using the `detections` array coordinates

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["2.1", "4.1"] },
    { "id": 2, "tasks": ["2.2", "2.3", "2.4", "2.5", "2.6", "2.7", "2.8", "4.2", "4.3", "4.4", "4.5"] },
    { "id": 3, "tasks": ["6.1"] },
    { "id": 4, "tasks": ["6.2", "7.1"] },
    { "id": 5, "tasks": ["7.2", "7.3", "9.1", "12.1"] },
    { "id": 6, "tasks": ["9.2", "10.1", "10.2", "10.3", "10.4", "10.5", "10.6", "10.7", "10.8", "12.2"] },
    { "id": 7, "tasks": ["10.9", "12.3"] },
    { "id": 8, "tasks": ["13.1", "13.2"] }
  ]
}
```
