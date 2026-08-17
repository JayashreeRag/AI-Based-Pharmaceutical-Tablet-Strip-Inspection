/**
 * AI-Based Pharmaceutical Tablet Strip Inspection and Defect Detection — Dashboard Application
 * Requirements covered: 5.1–5.8, 6.1–6.5, 7.1–7.7, 8.3–8.4
 */

'use strict';

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const API_URL = 'https://dqgs5qr1hi.execute-api.us-east-1.amazonaws.com/inspect';

// Stats counters
let statsPass    = 0;
let statsFail    = 0;
let statsUnknown = 0;
let statsTotal   = 0;

function updateStats(status) {
  statsTotal++;
  if (status === 'Pass')      statsPass++;
  else if (status === 'Fail') statsFail++;
  else                        statsUnknown++;

  const p = document.getElementById('stat-pass');
  const f = document.getElementById('stat-fail');
  const u = document.getElementById('stat-unknown');
  const t = document.getElementById('stat-total');
  if (p) p.textContent = statsPass;
  if (f) f.textContent = statsFail;
  if (u) u.textContent = statsUnknown;
  if (t) t.textContent = statsTotal;
}

const MAX_FILE_SIZE_BYTES = 6 * 1024 * 1024; // 6 MB (Req 5.1, 5.4)
const ACCEPTED_MIME_TYPES = ['image/jpeg', 'image/png'];
const MAX_HISTORY = 50; // Req 7.6

// Bounding-box drawing colours per class
const CLASS_COLOURS = {
  Missing:    '#ef4444', // red
  Defect:     '#f97316', // orange
  Normal:     '#22c55e', // green
  Background: '#6b7280', // grey
  _default:   '#8b5cf6', // purple for unknown classes
};

// ---------------------------------------------------------------------------
// ESP32-CAM Stream Manager
// ---------------------------------------------------------------------------

const ESP32Stream = {
  _ip: '',
  _streaming: false,
  _connectTimeoutId: null,
  _pollId: null,

  /**
   * Start the live MJPEG stream inside the preview area.
   *
   * DETECTION STRATEGY
   * ------------------
   * Chrome never fires the 'load' event for a multipart/x-mixed-replace
   * (MJPEG) stream because the response never ends. Likewise, naturalWidth
   * stays 0 for the lifetime of the connection — the browser renders each
   * JPEG boundary into the <img> visually, but never updates the property.
   *
   * The only reliable cross-browser approach is a parallel fetch() probe:
   *   1. Set <img src> immediately so the stream starts rendering.
   *   2. Open a fetch() against the same proxy URL with a short timeout.
   *   3. If the proxy responds with HTTP 2xx → stream is live → Connected.
   *   4. If fetch throws or returns a non-2xx status → Offline.
   *
   * The fetch() probe resolves as soon as the server sends back its response
   * headers — it does NOT wait for the body to finish (the body never does).
   * We abort it immediately after reading the status so we don't consume
   * bandwidth on a second streaming connection.
   */
  start(ip) {
    this._ip = ip.trim();
    const streamUrl = `http://localhost:8888/stream?ip=${encodeURIComponent(this._ip)}`;

    const streamWrapper  = document.getElementById('live-stream-wrapper');
    const streamImg      = document.getElementById('live-stream-img');
    const placeholder    = document.getElementById('camera-placeholder');
    const previewWrapper = document.getElementById('image-preview-wrapper');
    const offlineEl      = document.getElementById('camera-offline');

    // Reset UI to "connecting" state
    offlineEl.classList.add('hidden');
    previewWrapper.classList.add('hidden');
    placeholder.style.display = 'none';
    streamWrapper.classList.remove('hidden');
    setEsp32Status('connecting', '🟡 Connecting…');

    // Disable Run Inspection until a frame is captured
    const submitBtn = document.getElementById('submit-btn');
    if (submitBtn) submitBtn.disabled = true;

    // Clear any previous poll or timeout
    clearTimeout(this._connectTimeoutId);
    clearInterval(this._pollId);
    this._streaming = false;

    // Replace the <img> node to cancel any previous stream request cleanly
    const freshImg = streamImg.cloneNode(false);
    streamImg.parentNode.replaceChild(freshImg, streamImg);
    freshImg.className = 'live-stream-img';
    freshImg.alt = 'ESP32-CAM live stream';

    // crossOrigin must be set BEFORE src so the browser performs a CORS
    // request and records the image as a CORS-clean resource. Without this,
    // drawImage() on a canvas taints it and toDataURL() throws a SecurityError.
    freshImg.crossOrigin = 'anonymous';

    // Point the <img> at the proxy stream URL — this starts the visual feed
    freshImg.src = streamUrl;

    // Parallel fetch() probe — resolves on response headers, not body end.
    // AbortController lets us kill the download immediately after we read
    // the HTTP status so we don't keep a second full stream connection open.
    const abortCtrl = new AbortController();
    const PROBE_TIMEOUT_MS = 8000;

    // Hard timeout in case fetch hangs
    this._connectTimeoutId = setTimeout(() => {
      abortCtrl.abort();
      if (!this._streaming) {
        this._onOffline();
      }
    }, PROBE_TIMEOUT_MS);

    fetch(streamUrl, { signal: abortCtrl.signal })
      .then((resp) => {
        // Abort the download portion immediately — we only needed the status
        abortCtrl.abort();
        clearTimeout(this._connectTimeoutId);

        if (resp.ok && !this._streaming) {
          this._streaming = true;
          setEsp32Status('connected', '🟢 Camera Connected');
        } else if (!resp.ok) {
          this._onOffline();
        }
      })
      .catch((err) => {
        clearTimeout(this._connectTimeoutId);
        // AbortError is expected — we triggered it ourselves after a 2xx
        if (err.name === 'AbortError' && this._streaming) return;
        // Any other error means the proxy or camera is unreachable
        if (!this._streaming) {
          this._onOffline();
        }
      });
  },

  /**
   * Stop the stream (clear src to stop bandwidth usage).
   */
  stop() {
    clearTimeout(this._connectTimeoutId);
    clearInterval(this._pollId);
    const streamImg = document.getElementById('live-stream-img');
    if (streamImg) {
      streamImg.src = '';
    }
    this._streaming = false;
  },

  /**
   * Resume the stream after inspection.
   */
  resume() {
    if (this._ip) {
      this.start(this._ip);
    }
  },

  /**
   * Capture the current frame by drawing the live <img> onto the hidden
   * #capture-canvas and exporting it as a JPEG data URL.
   *
   * No fetch(), blob(), or arrayBuffer() is used here.
   * The stream is served through the local proxy (localhost:8888), so the
   * <img> is treated as same-origin by the browser — the canvas is never
   * tainted and toDataURL() works without a security error.
   *
   * Returns { dataUrl, base64 }.
   */
  captureFrame() {
    if (!this._streaming) {
      throw new Error('No live stream active. Click Connect first.');
    }

    const streamImg = document.getElementById('live-stream-img');
    if (!streamImg || !streamImg.src) {
      throw new Error('Stream image element not found.');
    }

    const canvas = document.getElementById('capture-canvas');
    const w = streamImg.naturalWidth  || streamImg.width  || 640;
    const h = streamImg.naturalHeight || streamImg.height || 480;

    canvas.width  = w;
    canvas.height = h;

    const ctx = canvas.getContext('2d');
    ctx.drawImage(streamImg, 0, 0, w, h);

    const dataUrl = canvas.toDataURL('image/jpeg', 0.92);
    const base64  = dataUrl.split(',')[1];

    if (!base64 || base64.length < 100) {
      throw new Error('Captured frame is empty. The stream may not have rendered a frame yet.');
    }

    return { dataUrl, base64 };
  },

  _onOffline() {
    this._streaming = false;
    clearTimeout(this._connectTimeoutId);
    const streamImg     = document.getElementById('live-stream-img');
    const streamWrapper = document.getElementById('live-stream-wrapper');
    const offlineEl     = document.getElementById('camera-offline');
    // Clear src so the broken image stops making requests
    if (streamImg) streamImg.src = '';
    if (streamWrapper) streamWrapper.classList.add('hidden');
    if (offlineEl) offlineEl.classList.remove('hidden');
    setEsp32Status('disconnected', '🔴 Camera Offline');
    document.getElementById('browse-btn').disabled = false;
  },

  isStreaming() { return this._streaming; },
  getIP()       { return this._ip; },
};

function setEsp32Status(state, text) {
  const statusEl = document.getElementById('esp32-status');
  const textEl = document.getElementById('esp32-status-text');
  if (!statusEl || !textEl) return;
  statusEl.className = `esp32-status esp32-status--${state}`;
  textEl.textContent = text;
}

function getEsp32IP() {
  return (document.getElementById('esp32-ip')?.value || '').trim();
}

const FileValidator = {
  /**
   * Validate a File object.
   * @param {File} file
   * @returns {string|null} Error message string, or null if valid.
   */
  validate(file) {
    if (!file) {
      return 'No file selected.';
    }

    // Req 5.6: empty file
    if (file.size === 0) {
      return 'The selected file is empty. Please choose a non-empty image file.';
    }

    // Req 5.5: MIME type check
    if (!ACCEPTED_MIME_TYPES.includes(file.type)) {
      return 'Invalid file type. Please select a JPEG or PNG image.';
    }

    // Req 5.4: size check
    if (file.size > MAX_FILE_SIZE_BYTES) {
      return 'File is too large. The maximum allowed size is 6 MB.';
    }

    return null; // valid
  },
};

// ---------------------------------------------------------------------------
// ImageEncoder (Req 5.2)
// ---------------------------------------------------------------------------

const ImageEncoder = {
  /**
   * Read a File and return its raw base64 content (without the data-URL prefix).
   * @param {File} file
   * @returns {Promise<string>} Raw base64 string
   */
  encode(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();

      reader.onload = (event) => {
        const dataUrl = event.target.result;
        // Strip "data:<mime>;base64," prefix to get raw base64
        const base64 = dataUrl.split(',')[1];
        if (!base64) {
          reject(new Error('Failed to encode image: no base64 data produced.'));
          return;
        }
        resolve(base64);
      };

      reader.onerror = () => {
        reject(new Error('Failed to read the selected file.'));
      };

      reader.readAsDataURL(file);
    });
  },
};

// ---------------------------------------------------------------------------
// ApiClient (Req 5.2, 5.8, 8.3, 8.4)
// ---------------------------------------------------------------------------

const ApiClient = {
  /**
   * POST a base64 image string to the inspect endpoint.
   * @param {string} imageB64 Raw base64 image data
   * @returns {Promise<object>} Parsed JSON response body
   * @throws {Error} Enriched error with .message from response.error or fallback
   */
  async post(imageB64) {
    const response = await fetch(API_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ image: imageB64 }),
    });

    let body;
    try {
      body = await response.json();
    } catch (_) {
      body = null;
    }

    if (!response.ok) {
      // Req 8.3: use response.error if present; Req 8.4: fallback message
      const message =
        (body && typeof body.error === 'string' && body.error)
          ? body.error
          : 'An unexpected error occurred. Please try again.';
      const err = new Error(message);
      err.status = response.status;
      throw err;
    }

    return body;
  },
};

// ---------------------------------------------------------------------------
// ResultRenderer (Req 6.1–6.4)
// ---------------------------------------------------------------------------

const ResultRenderer = {
  /**
   * Render the inspection result into the results panel.
   * @param {object} result  Inspection_Result from the API
   * @param {string} imageDataUrl  data:image/…;base64,… URL of uploaded image
   */
  render(result, imageDataUrl) {
    const panel = document.getElementById('results-panel');
    const statusBadge = document.getElementById('status-badge');
    const defectTypeEl = document.getElementById('defect-type');
    const confidenceEl = document.getElementById('confidence-value');
    const canvas = document.getElementById('result-canvas');

    // Req 6.1: PASS / FAIL / UNKNOWN badge with colour
    const isPass    = result.status === 'Pass';
    const isUnknown = result.status === 'Unknown';
    statusBadge.textContent = result.status;
    statusBadge.className = 'status-badge ' + (
      isPass    ? 'status-badge--pass' :
      isUnknown ? 'status-badge--unknown' :
                  'status-badge--fail'
    );

    // Set inspection time
    const timeEl = document.getElementById('inspection-time');
    if (timeEl) timeEl.textContent = new Date().toLocaleTimeString();

    // Req 6.2: defect types — render every issue as a bullet list
    const defectRow = document.getElementById('defect-row');
    // Support both new defect_types[] and legacy defect_type string (backwards compat)
    const rawTypes = Array.isArray(result.defect_types)
      ? result.defect_types
      : (result.defect_type && result.defect_type !== 'None' ? [result.defect_type] : []);
    const activeTypes = rawTypes.filter(Boolean);

    if (!isPass && activeTypes.length > 0) {
      // Render as bullet list; single item shows without a bullet wrapper
      if (activeTypes.length === 1) {
        defectTypeEl.textContent = activeTypes[0];
      } else {
        defectTypeEl.innerHTML = activeTypes
          .map(t => `<span class="defect-bullet">• ${t}</span>`)
          .join('');
      }
      defectRow.classList.remove('hidden');
    } else {
      defectTypeEl.textContent = '';
      defectRow.classList.add('hidden');
    }

    // Detection count shown in "Detections" field
    const detCount = (result.detections || []).length;
    if (confidenceEl) confidenceEl.textContent = detCount > 0 ? `${detCount} object${detCount !== 1 ? 's' : ''} detected` : 'No detections';

    // Confidence bar
    const bar = document.getElementById('confidence-bar');
    const pctLabel = document.getElementById('confidence-pct');
    const confNum = (typeof result.confidence === 'number') ? result.confidence * 100 : 0;
    const confPct = confNum.toFixed(1) + '%';
    bar.style.width = confNum + '%';
    bar.className = 'confidence-bar-fill ' + (isPass ? 'confidence-bar-fill--pass' : 'confidence-bar-fill--fail');
    pctLabel.textContent = confPct;

    // Req 6.4: draw image + bounding boxes on canvas
    this._drawCanvas(canvas, imageDataUrl, result.detections || []);

    panel.classList.remove('hidden');
  },

  /**
   * Draw the image on the canvas and overlay bounding boxes.
   * @param {HTMLCanvasElement} canvas
   * @param {string} imageDataUrl
   * @param {Array} detections
   */
  _drawCanvas(canvas, imageDataUrl, detections) {
    const img = new Image();
    img.onload = () => {
      canvas.width  = img.naturalWidth;
      canvas.height = img.naturalHeight;
      const ctx = canvas.getContext('2d');

      // Draw source image
      ctx.drawImage(img, 0, 0);

      if (!detections || detections.length === 0) return;

      // Draw each detection bounding box
      detections.forEach((det) => {
        const colour = CLASS_COLOURS[det.class] || CLASS_COLOURS._default;
        const x = det.x - det.width  / 2;
        const y = det.y - det.height / 2;

        // Box
        ctx.strokeStyle = colour;
        ctx.lineWidth   = Math.max(2, Math.round(img.naturalWidth / 300));
        ctx.strokeRect(x, y, det.width, det.height);

        // Label background + text
        const confLabel = (det.confidence * 100).toFixed(1) + '%';
        const label = `${det.class} ${confLabel}`;
        const fontSize = Math.max(12, Math.round(img.naturalWidth / 50));
        ctx.font = `bold ${fontSize}px "Segoe UI", sans-serif`;

        const textMetrics = ctx.measureText(label);
        const padH = 4;
        const padV = 3;
        const labelW = textMetrics.width + padH * 2;
        const labelH = fontSize + padV * 2;
        const labelY = y > labelH ? y - labelH : y; // keep inside canvas if near top

        ctx.fillStyle = colour;
        ctx.fillRect(x, labelY, labelW, labelH);

        ctx.fillStyle = '#ffffff';
        ctx.fillText(label, x + padH, labelY + fontSize);
      });
    };
    img.src = imageDataUrl;
  },
};

// ---------------------------------------------------------------------------
// HistoryManager (Req 7.1–7.7)
// ---------------------------------------------------------------------------

const HistoryManager = {
  /** @type {Array<object>} */
  _records: [],

  /**
   * Prepend a new record to history, trimming oldest if > MAX_HISTORY.
   * @param {object} record  Inspection_Record shape
   */
  add(record) {
    this._records.unshift(record); // Req 7.2: most-recent-first
    if (this._records.length > MAX_HISTORY) {
      this._records = this._records.slice(0, MAX_HISTORY); // Req 7.6
    }
    this.render();
  },

  /**
   * Re-render the history sidebar list from current _records.
   */
  render() {
    const list  = document.getElementById('history-list');
    const empty = document.getElementById('history-empty');
    const countEl = document.getElementById('history-count');

    list.innerHTML = '';
    if (countEl) countEl.textContent = this._records.length;

    if (this._records.length === 0) {
      // Req 7.7: empty state
      empty.classList.remove('hidden');
      return;
    }

    empty.classList.add('hidden');

    this._records.forEach((record) => {
      const li = document.createElement('li');
      li.className = 'history-item';
      li.setAttribute('tabindex', '0');
      li.setAttribute('role', 'button');
      li.setAttribute('aria-label',
        `${record.status} inspection at ${new Date(record.timestamp).toLocaleTimeString()}`);
      li.dataset.id = record.id;

      const isPass    = record.status === 'Pass';
      const isUnknown = record.status === 'Unknown';
      const badgeClass = isPass ? 'pass' : isUnknown ? 'unknown' : 'fail';
      const timeStr = new Date(record.timestamp).toLocaleTimeString([], {
        hour: '2-digit', minute: '2-digit', second: '2-digit',
      });
      const confStr = (record.confidence * 100).toFixed(1) + '%';

      li.innerHTML = `
        <img
          class="history-item__thumb"
          src="${record.thumbnailDataUrl}"
          alt="${record.status} inspection thumbnail"
          loading="lazy"
        />
        <div class="history-item__info">
          <span class="history-item__badge history-item__badge--${isPass ? 'pass' : 'fail'}">
            ${record.status}
          </span>
          <span class="history-item__meta">${timeStr} &middot; ${confStr}</span>
          ${(!isPass && record.defect_types && record.defect_types.length > 0)
            ? `<span class="history-item__meta">${record.defect_types.join(' • ')}</span>`
            : ''}
        </div>
      `;

      // Req 7.3: select record to re-display when no request in progress
      const clickHandler = () => this.select(record.id);
      li.addEventListener('click', clickHandler);
      li.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          clickHandler();
        }
      });

      list.appendChild(li);
    });
  },

  /**
   * Re-display an historical result when no inspection is in progress.
   * @param {string} id
   */
  select(id) {
    // Req 7.3: only when no request in progress
    if (AppState.isLoading) return;

    const record = this._records.find((r) => r.id === id);
    if (!record) return;

    // Highlight active item
    document.querySelectorAll('.history-item').forEach((el) => {
      el.classList.toggle('active', el.dataset.id === id);
    });

    ResultRenderer.render(
      {
        status:       record.status,
        defect_types: record.defect_types,
        confidence:   record.confidence,
        detections:   record.detections,
      },
      record.thumbnailDataUrl,
    );

    ErrorPanel.hide();
  },
};

// ---------------------------------------------------------------------------
// ErrorPanel (Req 8.3, 8.4)
// ---------------------------------------------------------------------------

const ErrorPanel = {
  /**
   * Display an error message in the fixed top panel.
   * @param {string} message
   */
  show(message) {
    const panel = document.getElementById('error-panel');
    const msgEl = document.getElementById('error-message');
    msgEl.textContent = message;
    panel.classList.remove('hidden');
  },

  /** Hide the error panel. */
  hide() {
    const panel = document.getElementById('error-panel');
    panel.classList.add('hidden');
  },
};

// ---------------------------------------------------------------------------
// Application State
// ---------------------------------------------------------------------------

const AppState = {
  isLoading: false,
  /** @type {File|null} */
  selectedFile: null,
  /** @type {string|null} base64 from ESP32 capture */
  capturedBase64: null,
  /** @type {string|null} dataUrl from ESP32 capture */
  capturedDataUrl: null,
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Generate a simple UUID v4.
 * @returns {string}
 */
function generateId() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

/**
 * Set the UI loading state.
 * @param {boolean} loading
 */
function setLoading(loading) {
  AppState.isLoading = loading;
  const submitBtn = document.getElementById('submit-btn');
  const browseBtn = document.getElementById('browse-btn');
  const loadingEl = document.getElementById('loading');

  submitBtn.disabled = loading || !AppState.selectedFile; // Req 5.3
  browseBtn.disabled = loading;

  if (loading) {
    loadingEl.classList.remove('hidden');
  } else {
    loadingEl.classList.add('hidden');
  }
}

/**
 * Apply a captured image (from ESP32 or file) to the preview.
 */
function applyCapturedImage(dataUrl, base64) {
  AppState.selectedFile = null;
  AppState.capturedBase64 = base64;
  AppState.capturedDataUrl = dataUrl;

  const previewWrapper = document.getElementById('image-preview-wrapper');
  const previewImg = document.getElementById('image-preview');
  const placeholder = document.getElementById('camera-placeholder');

  if (previewImg) previewImg.src = dataUrl;
  if (previewWrapper) previewWrapper.classList.remove('hidden');
  if (placeholder) placeholder.style.display = 'none';

  // Only enable Run Inspection when we have a real captured image
  const submitBtn = document.getElementById('submit-btn');
  if (submitBtn) submitBtn.disabled = false;
}

/**
 * Update the displayed filename, image preview, and enable/disable the submit button.
 * @param {File} file
 */
function applySelectedFile(file) {
  AppState.selectedFile = file;
  AppState.capturedBase64 = null;
  AppState.capturedDataUrl = null;

  const previewWrapper = document.getElementById('image-preview-wrapper');
  const previewImg = document.getElementById('image-preview');
  const placeholder = document.getElementById('camera-placeholder');

  if (file) {
    const reader = new FileReader();
    reader.onload = (e) => {
      if (previewImg) previewImg.src = e.target.result;
      if (previewWrapper) previewWrapper.classList.remove('hidden');
      if (placeholder) placeholder.style.display = 'none';
    };
    reader.readAsDataURL(file);
  } else {
    AppState.capturedBase64 = null;
    AppState.capturedDataUrl = null;
    if (previewWrapper) previewWrapper.classList.add('hidden');
    if (placeholder) placeholder.style.display = '';
  }
  document.getElementById('submit-btn').disabled = !file;
}

// ---------------------------------------------------------------------------
// Image encoding helper
// ---------------------------------------------------------------------------

// Consolidates encode + dataUrl retrieval into a single FileReader pass.
async function encodeFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (e) => {
      const dataUrl = e.target.result;
      const base64  = dataUrl.split(',')[1];
      if (!base64) {
        reject(new Error('Failed to encode image.'));
        return;
      }
      resolve({ dataUrl, base64 });
    };
    reader.onerror = () => reject(new Error('Failed to read the selected file.'));
    reader.readAsDataURL(file);
  });
}

// ---------------------------------------------------------------------------
// Main submit flow (Req 5.2, 5.3, 5.4–5.8)
// ---------------------------------------------------------------------------

async function handleSubmit() {
  ErrorPanel.hide();

  // Guard: must have a captured image or selected file
  if (!AppState.capturedBase64 && !AppState.selectedFile) {
    ErrorPanel.show('Please capture an image from ESP32-CAM or upload a file before running inspection.');
    return;
  }

  setLoading(true);

  try {
    let dataUrl, base64;

    // If we have a captured ESP32 image, use it
    if (AppState.capturedBase64) {
      dataUrl = AppState.capturedDataUrl;
      base64 = AppState.capturedBase64;
    } else if (AppState.selectedFile) {
      // Validate file
      const validationError = FileValidator.validate(AppState.selectedFile);
      if (validationError) {
        ErrorPanel.show(validationError);
        setLoading(false);
        return;
      }
      const encoded = await encodeFile(AppState.selectedFile);
      dataUrl = encoded.dataUrl;
      base64 = encoded.base64;
    } else {
      ErrorPanel.show('Please capture an image from ESP32-CAM or upload a file first.');
      setLoading(false);
      return;
    }

    document.getElementById('loading-text').textContent = 'Sending to AI model…';
    const result = await ApiClient.post(base64);

    ResultRenderer.render(result, dataUrl);

    const record = {
      id: generateId(),
      timestamp: new Date().toISOString(),
      thumbnailDataUrl: dataUrl,
      status: result.status,
      defect_types: Array.isArray(result.defect_types) ? result.defect_types : [],
      confidence: result.confidence,
      detections: result.detections || [],
      annotated_image_url: result.annotated_image_url || '',
    };
    HistoryManager.add(record);
    updateStats(result.status);
    setEsp32Status('connected', 'Ready');

    const firstItem = document.querySelector('.history-item');
    if (firstItem) firstItem.classList.add('active');
    ErrorPanel.hide();

    // Auto-resume live stream after inspection
    setTimeout(() => {
      if (ESP32Stream.getIP()) {
        document.getElementById('image-preview-wrapper').classList.add('hidden');
        AppState.capturedBase64 = null;
        AppState.capturedDataUrl = null;
        AppState.selectedFile = null;
        document.getElementById('submit-btn').disabled = true;
        ESP32Stream.resume();
      }
    }, 3000); // resume after 3 seconds so user can see the result

  } catch (err) {
    ErrorPanel.show(err.message || 'An unexpected error occurred. Please try again.');
  } finally {
    setLoading(false);
    document.getElementById('loading-text').textContent = 'Analysing tablet strip with AI…';
  }
}

// ---------------------------------------------------------------------------
// DOM Event Wiring
// ---------------------------------------------------------------------------

document.addEventListener('DOMContentLoaded', () => {
  const fileInput   = document.getElementById('file-input');
  const browseBtn   = document.getElementById('browse-btn');
  const connectBtn  = document.getElementById('connect-btn');
  const submitBtn   = document.getElementById('submit-btn');
  const errorClose  = document.getElementById('error-close');
  const clearBtn    = document.getElementById('clear-image-btn');
  const manualLink  = document.getElementById('manual-upload-link');
  const placeholder = document.getElementById('camera-placeholder');
  const ipInput     = document.getElementById('esp32-ip');

  // Pre-fill IP from localStorage
  const savedIP = localStorage.getItem('esp32_ip');
  if (savedIP) ipInput.value = savedIP;

  // Save IP on blur
  ipInput.addEventListener('blur', () => {
    if (ipInput.value.trim()) localStorage.setItem('esp32_ip', ipInput.value.trim());
  });

  // CONNECT button — start live stream
  connectBtn.addEventListener('click', () => {
    const ip = ipInput.value.trim();
    if (!ip) {
      ErrorPanel.show('Please enter the ESP32-CAM IP address.');
      ipInput.focus();
      return;
    }
    localStorage.setItem('esp32_ip', ip);
    ErrorPanel.hide();
    ESP32Stream.start(ip);
  });

  // CAPTURE button — grab current frame from live stream via canvas
  browseBtn.addEventListener('click', () => {
    if (!ESP32Stream.isStreaming()) {
      const ip = ipInput.value.trim();
      if (!ip) {
        ErrorPanel.show('No camera connected. Enter the ESP32-CAM IP and click Connect first.');
        return;
      }
      // Try connecting first
      ESP32Stream.start(ip);
      ErrorPanel.show('Camera not connected yet. Click Connect first.');
      return;
    }

    browseBtn.disabled = true;
    browseBtn.innerHTML = `<span class="loading__pulse"></span> Capturing…`;
    setEsp32Status('capturing', 'Capturing frame…');
    ErrorPanel.hide();

    try {
      const { dataUrl, base64 } = ESP32Stream.captureFrame();

      // Stop stream and hide the live stream container, then show captured frame
      ESP32Stream.stop();
      document.getElementById('live-stream-wrapper').classList.add('hidden');
      applyCapturedImage(dataUrl, base64);
      setEsp32Status('connected', '📸 Frame captured');

    } catch (err) {
      setEsp32Status('disconnected', '🔴 Capture failed');
      ErrorPanel.show(`Capture failed: ${err.message}`);
    } finally {
      browseBtn.disabled = false;
      browseBtn.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="13" r="4" stroke="currentColor" stroke-width="2"/></svg> 📷 Capture Image`;
    }
  });

  // BACK TO LIVE button — discard capture, resume stream
  if (clearBtn) {
    clearBtn.addEventListener('click', () => {
      AppState.capturedBase64 = null;
      AppState.capturedDataUrl = null;
      AppState.selectedFile = null;
      document.getElementById('submit-btn').disabled = true;
      document.getElementById('image-preview-wrapper').classList.add('hidden');
      document.getElementById('live-stream-wrapper').classList.remove('hidden');
      ErrorPanel.hide();
      ESP32Stream.resume();
    });
  }

  // Manual upload fallback
  if (manualLink) manualLink.addEventListener('click', () => fileInput.click());
  if (placeholder) placeholder.addEventListener('click', () => fileInput.click());

  fileInput.addEventListener('change', () => {
    const file = fileInput.files[0] || null;
    if (file) {
      ESP32Stream.stop();
      applySelectedFile(file);
    }
    fileInput.value = '';
  });

  // Drag & drop
  document.body.addEventListener('dragover', (e) => e.preventDefault());
  document.body.addEventListener('drop', (e) => {
    e.preventDefault();
    const file = e.dataTransfer.files[0] || null;
    if (file) {
      ESP32Stream.stop();
      applySelectedFile(file);
    }
  });

  submitBtn.addEventListener('click', handleSubmit);
  errorClose.addEventListener('click', () => ErrorPanel.hide());

  HistoryManager.render();
});



