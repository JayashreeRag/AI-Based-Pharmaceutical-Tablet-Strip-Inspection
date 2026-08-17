"""
Simple HTTP proxy server for ESP32-CAM stream.
Forwards requests to the ESP32-CAM and adds CORS headers.
Run: python proxy.py
Then access dashboard at http://localhost:8080
Stream:  http://localhost:8888/stream?ip=10.x.x.x
Capture: http://localhost:8888/capture?ip=10.x.x.x
"""

import http.server
import urllib.request
import urllib.error
import urllib.parse

PROXY_PORT = 8888
DEFAULT_ESP32_IP = "10.154.204.50"

class ProxyHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        path   = parsed.path.lstrip('/')

        # Accept ?ip= param so the dashboard can pass the IP dynamically
        esp32_ip = params.get('ip', [DEFAULT_ESP32_IP])[0]

        if path == 'stream':
            target = f'http://{esp32_ip}:81/stream'
        elif path == 'capture':
            target = f'http://{esp32_ip}/capture'
        else:
            self.send_response(404)
            self.end_headers()
            return

        try:
            req = urllib.request.Request(target)
            with urllib.request.urlopen(req, timeout=30) as resp:
                self.send_response(200)
                content_type = resp.headers.get('Content-Type', 'image/jpeg')
                self.send_header('Content-Type', content_type)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Vary', 'Origin')
                self.send_header('Cache-Control', 'no-cache')
                self.end_headers()

                # Stream data in chunks
                while True:
                    chunk = resp.read(4096)
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError):
                        break

        except Exception as e:
            self.send_response(502)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Vary', 'Origin')
            self.end_headers()
            self.wfile.write(f'Proxy error: {e}'.encode())

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Vary', 'Origin')
        self.end_headers()

    def log_message(self, format, *args):
        pass  # Suppress noisy logs


if __name__ == '__main__':
    server = http.server.HTTPServer(('localhost', PROXY_PORT), ProxyHandler)
    print(f'ESP32-CAM Proxy running on http://localhost:{PROXY_PORT}')
    print(f'Stream:  http://localhost:{PROXY_PORT}/stream')
    print(f'Capture: http://localhost:{PROXY_PORT}/capture')
    print('Press Ctrl+C to stop.')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nProxy stopped.')
