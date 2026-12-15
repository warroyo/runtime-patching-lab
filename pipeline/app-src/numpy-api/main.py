import http.server
import platform

import numpy
import requests

# numpy's compiled core is a .so loaded from the app volume, not the runtime.
MSG = (
    f"numpy-api on Python {platform.python_version()}: "
    f"numpy {numpy.__version__} ({numpy._core._multiarray_umath.__file__}), "
    f"requests {requests.__version__}\n"
)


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
