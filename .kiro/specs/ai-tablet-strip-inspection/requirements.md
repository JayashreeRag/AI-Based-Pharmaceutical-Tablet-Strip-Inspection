# Requirements Document

## Introduction

The AI Tablet Strip Inspection System is a serverless computer vision solution that automatically
inspects pharmaceutical tablet strips for defects. Images are captured by an ESP32-CAM device and
transmitted over WiFi to an AWS API Gateway endpoint. AWS Lambda processes the image by calling the
Roboflow YOLOv11 object detection model (ai-tablet-strip-inspection-g5vgi/1), which identifies
missing tablets, defective tablets, and normal strips. Inspection results — including pass/fail
status, defect type, and confidence score — are displayed on a web dashboard. The system supports
both real-time ESP32-CAM capture and manual image upload via the dashboard.

---

## Glossary

- **ESP32-CAM**: Hardware microcontroller with integrated camera that captures tablet strip images and transmits them to the API Gateway.
- **API_Gateway**: AWS API Gateway endpoint that receives image payloads and routes them to the Lambda function.
- **Lambda_Function**: AWS Lambda serverless function that orchestrates image processing and calls the Roboflow API.
- **Roboflow_API**: External Roboflow inference API hosting the YOLOv11 object detection model (model ID: ai-tablet-strip-inspection-g5vgi/1).
- **Inference_Result**: The JSON response from the Roboflow API containing detected object classes, bounding boxes, and confidence scores.
- **Dashboard**: Web-based user interface (HTML/CSS/JavaScript) that allows image upload and displays inspection results and history.
- **Inspection_Result**: The aggregated pass/fail determination, defect type, and confidence score derived from an Inference_Result.
- **Pass**: Inspection outcome where no Missing or Defect class objects are detected in the image.
- **Fail**: Inspection outcome where at least one Missing or Defect class object is detected in the image.
- **Defect_Class**: One of the four YOLOv11 model output classes: `Missing`, `Defect`, `Normal`, or `Background`.
- **Inspection_Record**: A persisted entry in the inspection history containing the image reference, Inspection_Result, timestamp, and confidence score.

---

## Requirements

### Requirement 1: Image Capture and Transmission (ESP32-CAM)

**User Story:** As a quality control operator, I want the ESP32-CAM to automatically capture tablet
strip images and send them to the cloud, so that inspections can run without manual computer
interaction.

#### Acceptance Criteria

1. WHEN the ESP32-CAM is powered on and connected to a configured WiFi network, THE ESP32-CAM SHALL
   establish a connection to the API_Gateway endpoint before attempting image transmission.
2. WHEN triggered by a hardware button press, THE ESP32-CAM SHALL capture a JPEG image immediately;
   WHEN triggered by a timed interval (default 30 seconds), THE ESP32-CAM SHALL capture a JPEG image
   at the configured interval. In both cases THE ESP32-CAM SHALL capture at a resolution of at least
   640×480 pixels.
3. WHEN an image has been captured, THE ESP32-CAM SHALL encode the image as Base64 and transmit it
   to the API_Gateway via an HTTP POST request with Content-Type `application/json`.
4. WHEN the API_Gateway returns an HTTP 2xx response, THE ESP32-CAM SHALL illuminate the green LED
   for a `Pass` Inspection_Result and the red LED for a `Fail` Inspection_Result.
5. WHEN the API_Gateway does not return an HTTP response within 30 seconds, THE ESP32-CAM SHALL
   enter an error state and illuminate the error LED.
6. IF the WiFi connection is lost during transmission, THEN THE ESP32-CAM SHALL retry the
   connection up to 3 times with a 5-second delay between attempts before entering an error state
   and illuminating the error LED.
7. IF the API_Gateway returns an HTTP status code outside the 2xx range, THEN THE ESP32-CAM SHALL
   log the HTTP status code to serial output and illuminate the error LED.

---

### Requirement 2: API Gateway Endpoint

**User Story:** As a system integrator, I want a single API Gateway endpoint that accepts image
payloads from both the ESP32-CAM and the Dashboard, so that all clients use a consistent
integration point.

#### Acceptance Criteria

1. THE API_Gateway SHALL expose an HTTP POST endpoint at `/inspect` that accepts a JSON body
   containing a field named `image` whose value is a Base64-encoded image string.
2. WHEN a request is received at `/inspect` and the Lambda_Function returns a response, THE
   API_Gateway SHALL return that response to the caller with an HTTP 200 status code within
   30 seconds.
3. IF the request body is missing the `image` field, THEN THE API_Gateway SHALL return an HTTP
   400 response with a JSON body containing an `error` field that names the missing field.
4. THE API_Gateway SHALL enforce a maximum request payload size of 6 MB; IF a request payload
   exceeds 6 MB, THEN THE API_Gateway SHALL return an HTTP 413 response.
5. WHERE CORS is enabled, THE API_Gateway SHALL include an `Access-Control-Allow-Origin` response
   header whose value matches the Dashboard's deployed origin domain.
6. IF the Lambda_Function does not return a response within 29 seconds, THEN THE API_Gateway SHALL
   return an HTTP 504 response with a JSON body containing an `error` field stating "Request timed
   out".

---

### Requirement 3: Lambda Image Processing

**User Story:** As a system architect, I want the Lambda function to receive an image, call the
Roboflow inference API, and return a structured Inspection_Result, so that the logic is centralised
and independently testable.

#### Acceptance Criteria

1. WHEN the Lambda_Function is invoked with a valid Base64-encoded image payload, THE Lambda_Function
   SHALL decode the image and forward it to the Roboflow_API using the model ID
   `ai-tablet-strip-inspection-g5vgi/1`.
2. WHEN the Roboflow_API returns a successful Inference_Result, THE Lambda_Function SHALL evaluate
   each detected object's Defect_Class and produce an Inspection_Result according to the following
   rules:
   - IF any detected object has class `Missing`, THEN the status SHALL be `Fail` with defect type
     `Missing Tablet`.
   - IF any detected object has class `Defect` (and no `Missing` class is present), THEN the status
     SHALL be `Fail` with defect type `Defective Tablet`.
   - IF no objects are detected or all detected objects have class `Normal` or `Background`, THEN
     the status SHALL be `Pass`.
3. WHEN producing the Inspection_Result, THE Lambda_Function SHALL include the highest confidence
   score among all `Missing` or `Defect` class detections as the `confidence` value; IF the
   Inspection_Result is `Pass` with no detections, THEN the `confidence` value SHALL be `0`.
4. WHEN the Lambda_Function produces an Inspection_Result, THE Lambda_Function SHALL return an HTTP
   200 response with a JSON body containing at minimum the fields: `status`, `defect_type`,
   `confidence`, `detections`, and `annotated_image_url`, where `annotated_image_url` is sourced
   directly from the Roboflow_API inference response.
5. IF the Roboflow_API returns an HTTP error status or fails to respond within 10 seconds, THEN THE
   Lambda_Function SHALL return an HTTP 502 response with a JSON body containing an `error` field
   that identifies the upstream failure reason (e.g., "Roboflow API returned 5xx" or
   "Roboflow API connection timeout").
6. IF the decoded image exceeds 5 MB in size, THEN THE Lambda_Function SHALL return an HTTP 400
   response with a JSON body containing an `error` field stating the 5 MB image size limit.
7. THE Lambda_Function SHALL retrieve the Roboflow API key from an AWS environment variable and
   SHALL NOT hardcode credentials in source code.
8. IF the request payload is missing the `image` field, contains a value that is not valid Base64,
   or contains Base64 data that does not decode to a recognisable image format (JPEG or PNG), THEN
   THE Lambda_Function SHALL return an HTTP 400 response with a JSON body containing an `error`
   field describing the specific validation failure.

---

### Requirement 4: Defect Classification Logic

**User Story:** As a quality control manager, I want the system to apply deterministic
pass/fail rules based on detected defect classes, so that inspection outcomes are consistent and
auditable.

#### Acceptance Criteria

1. IF one or more detections in the Inference_Result carry the class `Missing`, THEN THE
   Lambda_Function SHALL classify the inspection as `Fail` with defect type `Missing Tablet`,
   regardless of confidence score.
2. IF one or more detections carry the class `Defect` and no detections carry the class `Missing`,
   THEN THE Lambda_Function SHALL classify the inspection as `Fail` with defect type
   `Defective Tablet`.
3. IF the Inference_Result contains zero detections, or all detections carry only the class
   `Normal`, `Background`, or both, THEN THE Lambda_Function SHALL classify the inspection as
   `Pass` with defect type `None`.
4. WHEN both `Missing` and `Defect` classes are present simultaneously in a single Inference_Result,
   THE Lambda_Function SHALL set the `defect_type` field in the Inspection_Result to
   `Missing Tablet`, as `Missing` takes precedence over `Defect`.
5. THE Lambda_Function SHALL include all individual detection objects in the `detections` field of
   the Inspection_Result, where each detection object SHALL contain at minimum: `class` (string),
   `confidence` (float 0–1), `x` (bounding box centre x, float), `y` (bounding box centre y,
   float), `width` (float), and `height` (float).
6. IF the Inference_Result contains a detection whose class is not one of `Missing`, `Defect`,
   `Normal`, or `Background`, THEN THE Lambda_Function SHALL treat that detection as `Background`
   for classification purposes and include it in the `detections` field with its original class
   value preserved.

---

### Requirement 5: Web Dashboard — Image Submission

**User Story:** As a quality control operator, I want to upload a tablet strip image through the
web dashboard, so that I can perform on-demand inspections without the ESP32-CAM hardware.

#### Acceptance Criteria

1. THE Dashboard SHALL provide a file upload control that accepts JPEG and PNG image files up to
   6 MB in size.
2. WHEN the operator selects an image file and submits it, THE Dashboard SHALL encode the image as
   Base64 and send an HTTP POST request to the API_Gateway `/inspect` endpoint.
3. WHILE the inspection request is in progress, THE Dashboard SHALL display a visible loading
   indicator and disable the submit control; WHEN the inspection request completes (success or
   error), THE Dashboard SHALL re-enable the submit control.
4. IF the selected file exceeds 6 MB, THEN THE Dashboard SHALL display an error message stating
   the 6 MB file size limit before sending any request.
5. IF the selected file is not a JPEG or PNG, THEN THE Dashboard SHALL display an error message
   stating the accepted file types (JPEG and PNG) before sending any request.
6. IF the selected file has a size of zero bytes, THEN THE Dashboard SHALL display an error message
   stating that the file is empty before sending any request.
7. WHEN the inspection request completes successfully, THE Dashboard SHALL display the
   Inspection_Result and clear the loading indicator.
8. WHEN the API_Gateway or network returns an error response, THE Dashboard SHALL display the error
   message from the response body and re-enable the submit control.

---

### Requirement 6: Web Dashboard — Results Display

**User Story:** As a quality control operator, I want to see a clear pass/fail result with
defect details and a confidence score after each inspection, so that I can make immediate
disposition decisions.

#### Acceptance Criteria

1. WHEN an Inspection_Result is received, THE Dashboard SHALL display the `status` field
   prominently using the colour green for `Pass` and red for `Fail`.
2. WHEN the Inspection_Result status is `Fail`, THE Dashboard SHALL display the `defect_type`
   field (e.g., "Missing Tablet" or "Defective Tablet") adjacent to the status indicator.
3. WHEN an Inspection_Result is received, THE Dashboard SHALL display the `confidence` value as a
   percentage rounded to one decimal place (e.g., "97.8%").
4. WHEN an Inspection_Result is received, THE Dashboard SHALL display the submitted image with
   bounding boxes overlaid on each detected object, using the bounding box coordinates from the
   `detections` field, with each box labelled with its `class` and `confidence` value.
5. IF the API_Gateway or Lambda_Function returns an error response, THEN THE Dashboard SHALL
   display a user-readable error message and a retry button without clearing the previously
   displayed result.

---

### Requirement 7: Inspection History

**User Story:** As a quality control manager, I want the dashboard to maintain a history of past
inspections in the current session, so that I can review trends and re-examine previous results.

#### Acceptance Criteria

1. WHEN an Inspection_Result is received and displayed, THE Dashboard SHALL append an
   Inspection_Record to the session inspection history containing: thumbnail image, status,
   defect_type, confidence (numeric value 0–100), and an ISO 8601 timestamp.
2. THE Dashboard SHALL display the inspection history as a scrollable list ordered from most
   recent to oldest.
3. WHEN the operator selects an Inspection_Record from the history list and no inspection request
   is currently in progress, THE Dashboard SHALL re-display that record's image and
   Inspection_Result in the main results area.
4. THE Dashboard SHALL retain the inspection history for the duration of the browser session.
5. WHEN the page is reloaded, THE Dashboard SHALL clear the inspection history.
6. WHERE the inspection history contains more than 50 Inspection_Records, THE Dashboard SHALL
   discard the oldest record at the time a new Inspection_Record is appended, retaining at most
   50 records at any point.
7. WHEN the inspection history contains no records, THE Dashboard SHALL display an empty-state
   message (e.g., "No inspections yet") in the history panel.

---

### Requirement 8: System Reliability and Error Handling

**User Story:** As a system operator, I want the system to handle failures gracefully and
communicate errors clearly, so that operators are never left with an ambiguous system state.

#### Acceptance Criteria

1. WHEN the Lambda_Function encounters an unhandled exception, THE Lambda_Function SHALL catch
   the exception, log the stack trace to AWS CloudWatch, and return an HTTP 500 response with a
   JSON body containing an `error` field whose value is a non-empty message that does not expose
   internal stack trace details or system internals to the caller.
2. IF the Roboflow_API is unreachable due to a network-level failure (timeout, connection refused,
   or DNS resolution failure) within 10 seconds, THEN THE Lambda_Function SHALL return an HTTP 502
   response with an `error` field stating "Inference service unavailable".
3. WHEN the Dashboard receives a non-2xx HTTP response from the API_Gateway and the response body
   contains an `error` field, THE Dashboard SHALL display the `error` field value in a dedicated
   error panel that is visible within the main viewport without scrolling.
4. WHEN the Dashboard receives a non-2xx HTTP response from the API_Gateway and the response body
   does not contain an `error` field or is unparseable, THE Dashboard SHALL display a fallback
   error message (e.g., "An unexpected error occurred. Please try again.") in the dedicated error
   panel.
5. THE Lambda_Function SHALL complete execution within 25 seconds to remain within the 30-second
   API_Gateway integration timeout, allowing 5 seconds of buffer for network overhead.
6. THE Lambda_Function SHALL be deployed with a memory allocation of at least 256 MB to support
   Base64 image decoding and HTTP operations within the execution time limit.
