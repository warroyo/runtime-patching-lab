import http.server
import platform
import sys

MSG = f"app v1 on Python {platform.python_version()} ({sys.executable})\n"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(MSG.encode())


print(MSG, end="", flush=True)
http.server.HTTPServer(("", 8080), Handler).serve_forever()
