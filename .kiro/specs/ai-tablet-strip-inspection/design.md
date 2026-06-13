# Design Document — AI Tablet Strip Inspection

## Overview

The AI Tablet Strip Inspection System is a serverless, event-driven pipeline that connects an ESP32-CAM hardware device to a cloud-hosted YOLOv11 object detection model, and surfaces results through a browser-based dashboard. The design prioritises simplicity (no persistent servers), low cost (AWS Free Tier), and a clear separation of concerns across four distinct layers: hardware firmware, API gateway, Lambda business logic, and frontend UI.

### High-Level Data Flow

```mermaid
sequenceDiagram
    participant CAM as ESP32-CAM
    participant APIGW as API Gateway<br/>(POST /inspect)
    participant LFN as Lambda Function
    participant RBF as Roboflow API<br/>(YOLOv11)
    participant DASH as Web Dashboard

    CAM->>APIGW: POST /inspect { "image": "<base64>" }
    DASH->>APIGW: POST /inspect { "image": "<base64>" }
    APIGW->>LFN: Invoke (proxy integration)
    LFN->>LFN: Decode & validate base64 image
    LFN->>RBF: POST base64 image (model: ai-tablet-strip-inspection-g5vgi/1)
    RBF-->>LFN: Inference_Result (JSON)
    LFN->>LFN: Apply classification rules → Inspection_Result
    LFN-->>APIGW: HTTP 200 JSON (status, defect_type, confidence, detections, annotated_image_url)
    APIGW-->>CAM: HTTP 200 JSON
    APIGW-->>DASH: HTTP 200 JSON
```

### Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Runtime | Python 3.12 | Rich HTTP/image libraries; fast cold start for I/O-bound work |
| HTTP client | `urllib3` / `requests` | Available in Lambda without extra layers |
| API Gateway type | HTTP API (v2) | Lower cost, built-in CORS, simpler payload handling than REST API |
| Image transport | Base64 JSON body | Works over HTTP API; no S3 presign round-trip needed for ≤6 MB |
| Frontend framework | None (vanilla JS) | Avoids build pipeline; deployable as static files from S3 or local |
| Annotation display | Client-side canvas | Roboflow returns annotated_image_url; bounding boxes drawn on `<canvas>` using detections array |

---

## Architecture

### Component Diagram

```mermaid
graph TD
    subgraph Hardware
        CAM[ESP32-CAM<br/>OV2640 Camera<br/>WiFiHTTPClient]
    end

    subgraph AWS Cloud
        APIGW[API Gateway HTTP API<br/>POST /inspect<br/>Max 6 MB payload<br/>CORS enabled<br/>30 s timeout]
        LFN[Lambda Function<br/>Python 3.12<br/>256 MB RAM<br/>25 s exec limit]
        CW[CloudWatch Logs]
        ENV[Environment Variables<br/>ROBOFLOW_API_KEY<br/>ROBOFLOW_MODEL_ID<br/>ROBOFLOW_API_URL]
    end

    subgraph External
        RBF[Roboflow Hosted API<br/>detect.roboflow.com<br/>YOLOv11 Small<br/>ai-tablet-strip-inspection-g5vgi/1]
    end

    subgraph Frontend
        DASH[Web Dashboard<br/>HTML/CSS/JS<br/>Static files]
    end

    CAM -->|HTTPS POST JSON| APIGW
    DASH -->|HTTPS POST JSON| APIGW
    APIGW -->|Proxy Integration| LFN
    LFN -->|HTTPS POST base64| RBF
    LFN -->|Structured logs| CW
    LFN --- ENV
```

### Deployment Model

All AWS resources are deployed to a single region (e.g. `ap-southeast-1`). The Lambda function is deployed as a ZIP package. The dashboard is served as static files (local filesystem or S3 + CloudFront). No VPC, no RDS, no persistent queues — consistent with the AWS Free Tier constraint.

---

## Components and Interfaces

### 1. ESP32-CAM Firmware (Arduino/C++)

**Responsibilities:**
- Initialise OV2640 camera at ≥640×480 QVGA
- Connect to WiFi using stored SSID/password; retry up to 3 times with 5-second delay
- Capture JPEG on button press or 30-second timer
- Base64-encode the JPEG in memory
- POST to API Gateway as `{"image": "<base64>"}` with `Content-Type: application/json`
- Parse JSON response; illuminate green (Pass), red (Fail), or yellow (error) LED
- Log HTTP status codes and errors to serial (115200 baud)

**Key Libraries:** `WiFi.h`, `HTTPClient.h`, `esp_camera.h`, `base64.h`

**Firmware State Machine:**

```mermaid
stateDiagram-v2
    [*] --> WiFiConnect
    WiFiConnect --> Idle: Connected
    WiFiConnect --> WiFiRetry: Failed
    WiFiRetry --> WiFiConnect: Attempt < 3
    WiFiRetry --> ErrorState: Attempt >= 3
    Idle --> Capture: Button / Timer
    Capture --> Encode: Image captured
    Encode --> Transmit: Encoded
    Transmit --> ShowPass: HTTP 2xx + Pass
    Transmit --> ShowFail: HTTP 2xx + Fail
    Transmit --> ErrorState: HTTP non-2xx / Timeout
    ShowPass --> Idle
    ShowFail --> Idle
    ErrorState --> Idle: Reset / retry
```

**HTTP payload constraint:** Base64 encoding of a 640×480 JPEG at typical quality produces ~80–120 KB of base64 text, well within the 6 MB API Gateway limit.

---

### 2. API Gateway (AWS HTTP API v2)

**Responsibilities:**
- Expose single route: `POST /inspect`
- Enforce 6 MB payload limit (native HTTP API limit)
- Forward request to Lambda via proxy integration
- Return Lambda response verbatim to caller
- Return HTTP 504 if Lambda does not respond within 29 seconds
- Inject `Access-Control-Allow-Origin` response header matching the dashboard origin

**CORS Configuration:**
```
AllowOrigins: ["https://<dashboard-domain>"]
AllowMethods: ["POST", "OPTIONS"]
AllowHeaders: ["Content-Type"]
MaxAge: 300
```

**Route:** `POST /inspect` → Lambda proxy integration (payload format version 2.0)

---

### 3. Lambda Function (Python 3.12)

**Responsibilities:**
- Receive API Gateway proxy event
- Validate and decode the base64 image
- Forward to Roboflow hosted inference API
- Apply defect classification rules
- Return structured `Inspection_Result` JSON
- Handle all exceptions; log to CloudWatch; never expose internals to caller

**Module Structure:**
```
lambda/
├── handler.py          # Lambda entry point (lambda_handler)
├── image_validator.py  # Base64 decode, size check, JPEG/PNG magic-byte check
├── roboflow_client.py  # HTTP call to Roboflow, 10 s timeout, error mapping
├── classifier.py       # Defect classification rules (pure function, no I/O)
└── requirements.txt    # requests==2.32.3, Pillow==10.4.0 (for format check)
```

**`lambda_handler` Flow:**

```mermaid
flowchart TD
    A[API GW Event] --> B{Has 'image' field?}
    B -- No --> C[Return 400: missing field]
    B -- Yes --> D{Valid Base64?}
    D -- No --> E[Return 400: invalid base64]
    D -- Yes --> F{Valid JPEG or PNG?}
    F -- No --> G[Return 400: unrecognized format]
    F -- Yes --> H{Decoded size > 5 MB?}
    H -- Yes --> I[Return 400: image too large]
    H -- No --> J[POST to Roboflow API]
    J --> K{Roboflow OK?}
    K -- Timeout/Network --> L[Return 502: inference service unavailable]
    K -- HTTP error --> M[Return 502: Roboflow API returned Nxx]
    K -- Yes --> N[classify_detections]
    N --> O[Build Inspection_Result JSON]
    O --> P[Return 200 JSON]
```

**Environment Variables:**
| Variable | Description |
|---|---|
| `ROBOFLOW_API_KEY` | Roboflow API key (injected by AWS Secrets Manager or directly as env var) |
| `ROBOFLOW_MODEL_ID` | `ai-tablet-strip-inspection-g5vgi/1` |
| `ROBOFLOW_API_URL` | `https://detect.roboflow.com` |

---

### 4. Roboflow Client (`roboflow_client.py`)

**Interface:**
```python
def infer(image_b64: str, api_key: str, model_id: str, api_url: str) -> dict:
    """
    POST base64 image to Roboflow hosted inference API.
    Returns raw Roboflow JSON response dict.
    Raises RoboflowTimeoutError on timeout, RoboflowAPIError on non-2xx.
    Timeout: 10 seconds.
    """
```

**Roboflow API call (HTTP POST):**
```
POST https://detect.roboflow.com/{model_id}?api_key={api_key}
Content-Type: application/x-www-form-urlencoded

Body: <raw base64-encoded image bytes>
```

The Roboflow hosted inference API returns a JSON structure containing a `predictions` array where each element has `class`, `confidence`, `x`, `y`, `width`, `height` fields, plus a `visualization` URL used as `annotated_image_url`.

---

### 5. Classifier (`classifier.py`)

**Interface:**
```python
def classify_detections(predictions: list[dict]) -> dict:
    """
    Pure function. Applies defect classification rules.
    Returns: {
        "status": "Pass" | "Fail",
        "defect_type": "None" | "Missing Tablet" | "Defective Tablet",
        "confidence": float
    }
    """
```

**Classification Logic (deterministic priority):**
```
KNOWN_CLASSES = {"Missing", "Defect", "Normal", "Background"}

for each detection:
    if class not in KNOWN_CLASSES → treat as "Background"

if any detection.class == "Missing":
    → Fail, Missing Tablet, max(confidence of Missing detections)
elif any detection.class == "Defect":
    → Fail, Defective Tablet, max(confidence of Defect detections)
else:  # Normal, Background, or empty
    → Pass, None, 0.0
```

---

### 6. Web Dashboard (HTML/CSS/JS)

**Responsibilities:**
- Accept JPEG/PNG file upload ≤6 MB
- Validate file type and size client-side before submission
- Show loading indicator; disable submit during in-flight request
- POST base64-encoded image to `/inspect`
- Render pass/fail status (green/red), defect type, confidence percentage
- Draw bounding boxes on `<canvas>` using detections coordinates
- Append each result to session history (max 50 records, FIFO)
- Display error messages in a dedicated viewport-visible panel
- Show empty-state message in history when no records exist

**File Structure:**
```
dashboard/
├── index.html
├── style.css
└── app.js
```

**Key JavaScript Modules (within `app.js`):**
```
FileValidator      — client-side file type/size/empty checks
ImageEncoder       — FileReader → base64 string
ApiClient          — fetch() POST to /inspect, handles non-2xx
ResultRenderer     — renders status, defect_type, confidence, canvas bounding boxes
HistoryManager     — session array (max 50), prepend/render/select records
ErrorPanel         — shows error.error field or fallback message
```

---

## Data Models

### Request Payload (API Gateway → Lambda)

```json
{
  "image": "<base64-encoded-jpeg-or-png-string>"
}
```

### Roboflow Inference Response (internal, not exposed to clients)

```json
{
  "predictions": [
    {
      "x": 320.5,
      "y": 240.0,
      "width": 80.0,
      "height": 60.0,
      "confidence": 0.978,
      "class": "Missing",
      "class_id": 1
    }
  ],
  "image": { "width": 640, "height": 480 },
  "visualization": "https://storage.roboflow.com/..."
}
```

### Inspection_Result (Lambda → API Gateway → Clients)

```json
{
  "status": "Fail",
  "defect_type": "Missing Tablet",
  "confidence": 0.978,
  "detections": [
    {
      "class": "Missing",
      "confidence": 0.978,
      "x": 320.5,
      "y": 240.0,
      "width": 80.0,
      "height": 60.0
    }
  ],
  "annotated_image_url": "https://storage.roboflow.com/..."
}
```

### Inspection_Record (Dashboard session storage)

```typescript
{
  id: string,                  // UUID v4 generated client-side
  timestamp: string,           // ISO 8601 UTC
  thumbnailDataUrl: string,    // data:image/jpeg;base64,...
  status: "Pass" | "Fail",
  defect_type: "None" | "Missing Tablet" | "Defective Tablet",
  confidence: number,          // 0.0–1.0
  detections: Detection[],     // full detections array for re-render
  annotated_image_url: string
}
```

### Error Response (all error codes)

```json
{
  "error": "<human-readable description of the failure>"
}
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Missing takes precedence over Defect

*For any* set of detections that contains at least one `Missing`-class detection, the classifier SHALL return status `Fail` with `defect_type` equal to `"Missing Tablet"`, regardless of how many `Defect`-class detections are also present, and regardless of their relative confidence scores.

**Validates: Requirements 4.1, 4.4**

---

### Property 2: Defect-only produces Fail with correct type

*For any* non-empty set of detections that contains at least one `Defect`-class detection and zero `Missing`-class detections, the classifier SHALL return status `Fail` with `defect_type` equal to `"Defective Tablet"`.

**Validates: Requirements 4.2**

---

### Property 3: All-safe detections produce Pass

*For any* set of detections where every detection belongs to the class `Normal`, `Background`, or an unknown class (treated as Background), the classifier SHALL return status `Pass` with `defect_type` equal to `"None"`.

**Validates: Requirements 3.2, 4.3, 4.6**

---

### Property 4: Empty detections produce Pass with zero confidence

*For any* empty detections list (zero detections), the classifier SHALL return status `Pass`, `defect_type` `"None"`, and `confidence` equal to `0.0`.

**Validates: Requirements 3.3, 4.3**

---

### Property 5: Confidence reflects highest failing-class score

*For any* set of detections that results in a `Fail` outcome, the `confidence` value returned SHALL equal the maximum confidence value among all detections of the class that determined the `defect_type` (`Missing` or `Defect`), never any other class.

**Validates: Requirements 3.3**

---

### Property 6: Unknown classes are treated as Background

*For any* detection whose class string is not one of `"Missing"`, `"Defect"`, `"Normal"`, or `"Background"`, the classifier SHALL treat it as `"Background"` for classification purposes, but SHALL preserve the original class string in the returned `detections` array.

**Validates: Requirements 4.6**

---

### Property 7: All detections are forwarded to caller

*For any* Roboflow inference response containing N predictions, the Inspection_Result returned by the Lambda function SHALL contain exactly N entries in the `detections` array, each with `class`, `confidence`, `x`, `y`, `width`, and `height` fields.

**Validates: Requirements 3.4, 4.5**

---

### Property 8: Image validation rejects non-JPEG/PNG data

*For any* byte sequence that is not a valid JPEG (magic bytes `FF D8 FF`) or PNG (`89 50 4E 47`), the Lambda function SHALL return an HTTP 400 response with a non-empty `error` field, and SHALL NOT call the Roboflow API.

**Validates: Requirements 3.8**

---

### Property 9: Oversized images are rejected before Roboflow call

*For any* base64 payload that decodes to a byte sequence larger than 5 MB, the Lambda function SHALL return HTTP 400 with a non-empty `error` field describing the 5 MB limit, and SHALL NOT call the Roboflow API.

**Validates: Requirements 3.6**

---

### Property 10: Valid Base64 round-trip preserves image bytes

*For any* JPEG or PNG image, base64-encoding and then base64-decoding the image SHALL produce a byte sequence that is identical to the original image bytes.

**Validates: Requirements 1.3, 3.1**

---

## Error Handling

### Error Taxonomy

| HTTP Code | Source | Trigger | Response Body |
|---|---|---|---|
| 400 | Lambda | Missing `image` field | `{"error": "Missing required field: image"}` |
| 400 | Lambda | Invalid Base64 | `{"error": "Invalid Base64 encoding"}` |
| 400 | Lambda | Non-JPEG/PNG bytes | `{"error": "Unsupported image format; expected JPEG or PNG"}` |
| 400 | Lambda | Decoded image > 5 MB | `{"error": "Image exceeds 5 MB size limit"}` |
| 413 | API Gateway | Request payload > 6 MB | Native API Gateway 413 |
| 502 | Lambda | Roboflow HTTP error | `{"error": "Roboflow API returned <N>xx"}` |
| 502 | Lambda | Roboflow timeout/DNS | `{"error": "Inference service unavailable"}` |
| 500 | Lambda | Unhandled exception | `{"error": "Internal server error"}` (stack trace to CloudWatch only) |
| 504 | API Gateway | Lambda > 29 s | `{"error": "Request timed out"}` |

### Lambda Error Handling Pattern

```python
def lambda_handler(event, context):
    try:
        # ... main logic ...
    except ValidationError as e:
        return _response(400, {"error": str(e)})
    except RoboflowTimeoutError:
        return _response(502, {"error": "Inference service unavailable"})
    except RoboflowAPIError as e:
        return _response(502, {"error": f"Roboflow API returned {e.status_code}"})
    except Exception as e:
        logger.exception("Unhandled exception")   # full trace → CloudWatch
        return _response(500, {"error": "Internal server error"})
```

### Dashboard Error Handling

The dashboard uses a two-tier error strategy:
1. **Client-side validation** (file type, size, empty) fires before any network request, showing an inline message.
2. **API error panel** renders after a failed fetch: extracts `response.error` if present, otherwise displays the fallback message `"An unexpected error occurred. Please try again."` The panel is positioned at the top of the viewport and does not replace any previously displayed inspection result.

---

## Testing Strategy

### Unit Tests (Python — pytest)

Target module: `classifier.py` (pure function, no I/O)

| Test | Description |
|---|---|
| `test_missing_wins_over_defect` | Detections with both Missing and Defect → Missing Tablet |
| `test_defect_only` | Detections with only Defect → Defective Tablet |
| `test_normal_only` | Detections with only Normal → Pass |
| `test_background_only` | Detections with only Background → Pass |
| `test_empty_detections` | No detections → Pass, confidence 0.0 |
| `test_unknown_class_treated_as_background` | Unknown class alone → Pass, original class preserved |
| `test_confidence_is_max_of_failing_class` | Multiple Missing with different scores → max score returned |

Target module: `image_validator.py`

| Test | Description |
|---|---|
| `test_valid_jpeg` | JPEG magic bytes accepted |
| `test_valid_png` | PNG magic bytes accepted |
| `test_invalid_format` | GIF magic bytes → ValidationError |
| `test_oversized_image` | Decoded bytes > 5 MB → ValidationError |
| `test_invalid_base64` | Non-base64 string → ValidationError |

### Property-Based Tests (Python — Hypothesis)

Each property test runs a minimum of 100 iterations via Hypothesis `@given` strategy.

**Feature tag format:** `# Feature: ai-tablet-strip-inspection, Property N: <property text>`

| Property | Test Description |
|---|---|
| Property 1 | Generate detections with ≥1 Missing + any number of Defect/Normal → always Missing Tablet |
| Property 2 | Generate detections with ≥1 Defect + no Missing → always Defective Tablet |
| Property 3 | Generate detections from {Normal, Background, unknown strings} only → always Pass |
| Property 4 | Empty list → Pass, None, 0.0 |
| Property 5 | Generate Fail-causing detections with varied confidence scores → returned confidence equals max of failing class |
| Property 6 | Generate detections with unknown class strings → treated as Background, original class in output |
| Property 7 | Generate N predictions → output detections has exactly N items with all required fields |
| Property 8 | Generate random byte sequences that are not JPEG/PNG → Lambda returns 400 |
| Property 9 | Generate images > 5 MB → Lambda returns 400 before Roboflow call |
| Property 10 | Generate arbitrary JPEG/PNG bytes → base64 encode/decode round-trip is identity |

### Integration Tests

End-to-end tests against a deployed (or locally mocked) Lambda + API Gateway:

| Test | Description |
|---|---|
| `test_e2e_pass_image` | POST a known-good strip image → HTTP 200 with status Pass |
| `test_e2e_fail_missing` | POST a strip image with known missing tablet → HTTP 200 with status Fail, Missing Tablet |
| `test_e2e_oversized` | POST a payload > 6 MB → HTTP 413 |
| `test_e2e_no_image_field` | POST `{}` → HTTP 400 |
| `test_e2e_roboflow_mock_timeout` | Stub Roboflow to timeout → HTTP 502 |

### Dashboard Tests (Manual / Browser)

Manual acceptance tests based on Requirement 5, 6, 7, 8. Automated via Playwright if a CI runner is available:

- File upload ≤6 MB JPEG/PNG → request sent, result rendered
- File > 6 MB → client-side error, no request
- Non-JPEG/PNG → client-side error, no request
- Zero-byte file → client-side error, no request
- History panel shows ≤50 records, oldest discarded
- Re-selecting a history record re-displays result
- Error response from API → error panel visible without scrolling

### Property-Based Testing Library

**Library:** [Hypothesis](https://hypothesis.readthedocs.io/) (Python)

```
pip install hypothesis pytest
```

Minimum run count: `settings(max_examples=100)` applied globally via `conftest.py`.
