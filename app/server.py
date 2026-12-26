"""The door for the Chrome extension: only this computer, only with the right code."""

import hmac
import json
import os
import socket
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = int(os.environ.get("VIDEO_INDIRICI_PORT", 48163))  # another one only for tests
MAX_BODY = 1024 * 1024  # the extension may send long addresses and cookies


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows it would let a second program take the same port

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class LocalServer:
    """on_download(data) gets what the extension sent and returns the text for the user or raises ValueError; on_show() opens the window."""

    def __init__(self, token: str, on_download, on_show, port: int = PORT):
        outer = self
        self.token = token

        class Handler(BaseHTTPRequestHandler):
            timeout = 5
            server_version = "VideoIndirici"
            sys_version = ""

            def log_message(self, *args): ...

            def _answer(self, status: int, **data):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _allowed(self) -> bool:
                # A web page must not get in: not by another name for this computer, not from its own address.
                if self.headers.get("Host") != f"{HOST}:{outer.port}":
                    self._answer(403, error="host")
                    return False
                origin = self.headers.get("Origin")
                if origin and not origin.startswith("chrome-extension://"):
                    self._answer(403, error="origin")
                    return False
                if not hmac.compare_digest((self.headers.get("X-Token") or "").encode(), outer.token.encode()):
                    self._answer(401, error="token")
                    return False
                return True

            def do_GET(self):
                if self._allowed():
                    self._answer(*((200,) if self.path == "/ping" else (404,)), app="video-indirici")

            def do_POST(self):
                if not self._allowed():
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if not 0 <= length <= MAX_BODY:
                        self.rfile.read(max(0, min(length, 4 * MAX_BODY)))  # or the sender would only see a broken connection
                        return self._answer(413, error="size")
                    data = json.loads(self.rfile.read(length) or b"{}")
                    if not isinstance(data, dict):
                        raise ValueError
                except ValueError:
                    return self._answer(400, error="json")
                if self.path == "/show":
                    on_show()
                    return self._answer(200, message="ok")
                if self.path != "/download":
                    return self._answer(404, error="path")
                try:
                    message = on_download(data)
                except ValueError as ex:
                    return self._answer(400, error="link", message=str(ex))
                self._answer(200, message=message)

        self._http = _Server((HOST, port), Handler)
        self.port = self._http.server_address[1]
        threading.Thread(target=self._http.serve_forever, daemon=True, name="server").start()

    def close(self):
        self._http.shutdown()
        self._http.server_close()


def show_running_copy(token: str, port: int = PORT) -> bool:
    """Asks a copy of the program that is already open to show its window."""
    request = urllib.request.Request(f"http://{HOST}:{port}/show", b"{}", {"X-Token": token}, method="POST")
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3) as r:
            return r.status == 200
    except OSError:
        return False
