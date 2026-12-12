"""Drive the client against an ephemeral loopback server in the trial namespace."""

import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from src.endpoint import response


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, body = response(self.path)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
    Thread(target=server.serve_forever, daemon=True).start()
    os.environ["ORIGIN"] = f"http://127.0.0.1:{server.server_port}"
    sys.exit(subprocess.call(["node", sys.argv[1]]))
