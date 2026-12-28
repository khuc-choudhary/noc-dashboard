"""A tiny website to switch off on purpose, for showing an outage.

Add it on the Services page as a website: http://127.0.0.1:9000
"""
from http.server import BaseHTTPRequestHandler, HTTPServer


class Hello(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Demo server is up")


print("Demo server running on http://127.0.0.1:9000 - press Ctrl+C to take it down")
try:
    HTTPServer(("127.0.0.1", 9000), Hello).serve_forever()
except KeyboardInterrupt:
    print("Demo server stopped")
