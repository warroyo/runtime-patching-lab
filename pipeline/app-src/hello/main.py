import http.server
import platform
import sys

MSG = f"hello on Python {platform.python_version()} ({sys.executable})\n"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(MSG.encode())

    def log_message(self, *args):
        pass


print(MSG, end="", flush=True)
http.server.HTTPServer(("", 8080), Handler).serve_forever()
