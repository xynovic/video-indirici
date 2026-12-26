"""A slow local web server with a real test video, so pausing and lost connections can be tried for real."""

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("VIDEO_INDIRICI_DATA", tempfile.mkdtemp(prefix="vi-test-"))
from app import paths  # noqa: E402


def make_video(folder: Path) -> Path:
    out = folder / "deneme.mp4"
    subprocess.run([paths.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-f", "lavfi", "-i", "sine=440",
                    "-t", "12", "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "3M", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], check=True)
    return out


def make_streams(video: Path) -> dict[str, bytes]:
    """The test video as a stream in pieces, with an advertisement of 4 seconds next to it."""
    files = {}
    for name, seconds in (("film", 12), ("reklam", 4)):
        folder = Path(tempfile.mkdtemp(prefix="vi-hls-"))
        subprocess.run([paths.ffmpeg(), "-y", "-loglevel", "error", "-i", str(video), "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "3M", "-g", "25",
                        "-c:a", "aac", "-hls_time", "1", "-hls_list_size", "0", "-hls_segment_filename", str(folder / "p%03d.ts"), str(folder / "index.m3u8")], check=True)
        for f in folder.iterdir():
            files[f"/{name}/{f.name}"] = f.read_bytes()
        files[f"/{name}/master.m3u8"] = (b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=640x360,CODECS=\"avc1.42c01e,mp4a.40.2\"\nindex.m3u8\n"
                                         b"#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=640x360,CODECS=\"avc1.42c01e,mp4a.40.2\"\nindex.m3u8\n")
    return files


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def probe(path) -> str:
    return subprocess.run([paths.ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr


class SlowServer:
    def __init__(self, video: Path, speed: int = 1_500_000, port: int = 0):
        self.data, self.speed, self.ranges, self.sockets, self.cut = video.read_bytes(), speed, [], set(), False
        self.files, self.headers, self.asked = {}, {}, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): ...

            def do_HEAD(self):
                self.go(False)

            def do_GET(self):
                self.go(True)

            def go(self, body):
                path = self.path.split("?")[0]
                outer.asked.append(path)
                outer.headers[path] = dict(self.headers)
                if path in outer.files:
                    data = outer.files[path]
                    self.send_response(200)
                    kind = {"m3u8": "application/vnd.apple.mpegurl", "html": "text/html", "ts": "video/mp2t"}.get(path.rsplit(".")[-1], "application/octet-stream")
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    if body:
                        if path.endswith(".ts"):
                            time.sleep(len(data) / outer.speed)
                        self.wfile.write(data)
                    return None
                if self.path.endswith(".html"):  # a post with two videos
                    page = b"<title>iki video</title><video src='/x1.mp4'></video><video src='/x2.mp4'></video>"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(page)))
                    self.end_headers()
                    return self.wfile.write(page) if body else None
                m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
                start = int(m[1]) if m else 0
                end = int(m[2]) if m and m[2] else len(outer.data) - 1
                end = min(end, len(outer.data) - 1)
                if body:
                    outer.ranges.append(start)
                self.send_response(206 if m else 200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", '"1"')
                self.send_header("Content-Length", str(end - start + 1))
                if m:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(outer.data)}")
                self.end_headers()
                if not body:
                    return
                pos, step = start, max(4096, outer.speed // 20)
                while pos <= end and not outer.cut:
                    self.wfile.write(outer.data[pos:min(end + 1, pos + step)])
                    pos += step
                    time.sleep(0.05)
                if outer.cut:
                    self.connection.close()

        class S(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

            def handle_error(self, *a): ...

        self.http = S(("127.0.0.1", port), H)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, args=(0.05,), daemon=True).start()

    def url(self, name="deneme"):
        return f"http://127.0.0.1:{self.port}/{name}.mp4"

    def stop(self):
        self.cut = True
        self.http.shutdown()
        self.http.server_close()


def wait(check, seconds=25, what="condition"):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.03)
    raise AssertionError("timed out: " + what)
