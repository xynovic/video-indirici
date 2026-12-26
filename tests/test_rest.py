import json
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import helper  # noqa: F401
from yt_dlp.networking.exceptions import HTTPError, TransportError
from yt_dlp.networking.common import Response
from yt_dlp.utils import DownloadError

from app import autostart, core, links, server
from app.store import Settings


class Links(unittest.TestCase):
    def test_good(self):
        yt = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
        for u in (yt, "youtu.be/jNQXAC9IVRw?si=x", "https://m.youtube.com/watch?t=5&v=jNQXAC9IVRw&list=PL1", "https://www.youtube.com/shorts/jNQXAC9IVRw", " " + yt + " "):
            self.assertEqual(links.clean(u), yt)
        for u in ("https://twitter.com/user_1/status/123/video/1", "x.com/user_1/status/123?s=20"):
            self.assertEqual(links.clean(u), "https://x.com/user_1/status/123")
        self.assertEqual(links.clean("https://x.com/i/web/status/123"), "https://x.com/i/status/123")
        self.assertEqual(links.clean("https://www.youtube-nocookie.com/embed/jNQXAC9IVRw?rel=0"), yt)

    def test_every_other_site(self):
        for u in ("https://vimeo.com/76979871", "https://www.tiktok.com/@a/video/123?x=1&y=ç", "https://www.example.co.uk:8443/a/#t=5", "http://8.8.8.8/a.mp4", "https://haber.укр/x"):
            self.assertEqual(links.clean(u), u)
        self.assertEqual(links.clean(" vimeo.com/1 "), "https://vimeo.com/1")
        self.assertEqual(links.clean("https://example.com/a#__youtubedl_smuggle=%7B%22to_generic%22%3A1%7D"), "https://example.com/a")

    def test_not_this_computer_or_the_home_network(self):
        for u in ("http://localhost/a", "http://127.0.0.1:48163/show", "http://192.168.1.1/", "http://10.0.0.1/a.mp4", "http://[::1]/", "http://169.254.169.254/", "http://2130706433/", "http://0x7f.1/",
                  "http://127.1/", "http://nas.local/a", "http://a.localhost/", "http://localhost./", "http://[::ffff:127.0.0.1]/", "http://fritz.box.local/"):
            with self.assertRaises(links.BadLink, msg=u):
                links.clean(u)

    def test_details_from_the_page_are_checked(self):
        good = links.details({"media": ["https://cdn.example.com/a.m3u8", "http://192.168.1.1/a", "file:///c:/x", 5, "https://cdn.example.com/a.m3u8"], "frame": "https://player.example.com/1",
                              "title": "  A\nB\x00 ", "agent": "X\r\nEvil: 1", "length": 12, "cookies": [{"name": "a", "value": "b\r\nc", "domain": "x.y", "path": "/"}, {"name": "a", "value": "b", "domain": "x.y", "path": "/"}, 7]})
        self.assertEqual(good["media"], ["https://cdn.example.com/a.m3u8"])
        self.assertEqual((good["frame"], good["hint"], good["agent"], good["length"], len(good["cookies"])), ("https://player.example.com/1", "AB", "XEvil: 1", 12.0, 1))
        for odd in ({}, {"media": "x", "frame": 5, "title": [], "agent": None, "length": "9", "cookies": {}, "only": 1}, {"length": float("nan"), "media": [None]}, {"length": True, "only": True}):
            d = links.details(odd)
            self.assertEqual((d["media"], d["frame"], d["hint"], d["length"], d["cookies"], d["only"]), ([], "", "", 0.0, [], False))

    def test_bad(self):
        for u in ("", "merhaba", "https://www.youtube.com/@kanal", "https://www.youtube.com/playlist?list=PL1", "https://x.com/user",
                  "file:///c:/windows/win.ini", "http://127.0.0.1/", "javascript:alert(1)", "http://[bad"):
            with self.assertRaises(links.BadLink, msg=u):
                links.clean(u)


class Door(unittest.TestCase):
    def setUp(self):
        self.got, self.shown = [], []

        def download(data):
            self.got.append((links.clean(data.get("url")), data.get("quality")))
            return "Eklendi"

        self.s = server.LocalServer("gizli", download, lambda: self.shown.append(1), port=0)

    def tearDown(self):
        self.s.close()

    def call(self, path="/download", body=b'{"url":"https://youtu.be/jNQXAC9IVRw","quality":"720"}', method="POST", **headers):
        h = {"X-Token": "gizli", **{k.replace("_", "-"): v for k, v in headers.items()}}
        r = urllib.request.Request(f"http://127.0.0.1:{self.s.port}{path}", body if method == "POST" else None, h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5) as a:
                return a.status, json.loads(a.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_download(self):
        self.assertEqual(self.call(Origin="chrome-extension://abc")[0], 200)
        self.assertEqual(self.got, [("https://www.youtube.com/watch?v=jNQXAC9IVRw", "720")])

    def test_ping(self):
        self.assertEqual(self.call("/ping", method="GET"), (200, {"app": "video-indirici"}))

    def test_refusals(self):
        self.assertEqual(self.call(X_Token="yanlis")[0], 401)
        self.assertEqual(self.call(X_Token="")[0], 401)
        self.assertEqual(self.call("/ping", method="GET", X_Token="yanlis")[0], 401)
        self.assertEqual(self.call(Origin="https://www.youtube.com")[0], 403)
        self.assertEqual(self.call(Host="evil.com")[0], 403)
        self.assertEqual(self.call(body=b"x")[0], 400)
        self.assertEqual(self.call(body=b"[]")[0], 400)
        self.assertEqual(self.call(body=b" " * (server.MAX_BODY + 1))[0], 413)
        self.assertEqual(self.call("/other")[0], 404)
        status, answer = self.call(body=b'{"url":"https://www.youtube.com/@kanal"}')
        self.assertEqual(status, 400)
        self.assertIn("YouTube", answer["message"])
        self.assertEqual(self.got, [])

    def test_only_this_computer(self):
        self.assertEqual(self.s._http.server_address[0], "127.0.0.1")
        others = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)} - {"127.0.0.1"}
        for ip in others:
            with self.assertRaises(OSError, msg=ip):
                socket.create_connection((ip, self.s.port), 1).close()

    def test_second_copy(self):
        self.assertTrue(server.show_running_copy("gizli", self.s.port))
        self.assertEqual(self.shown, [1])
        self.assertFalse(server.show_running_copy("yanlis", self.s.port))
        with self.assertRaises(OSError):
            server.LocalServer("x", None, None, port=self.s.port)


class Rest(unittest.TestCase):
    def test_settings_are_kept(self):
        d = Path(tempfile.mkdtemp())
        s = Settings(d)
        s["quality"] = "mp3"
        again = Settings(d)
        self.assertEqual((again["quality"], again["token"]), ("mp3", s["token"]))
        (d / "ayarlar.json").write_text("{broken")
        self.assertEqual(Settings(d)["quality"], "1080")

    def test_autostart(self):
        name = "VideoIndiriciTest"
        self.addCleanup(autostart.set_on, False, name)
        self.assertFalse(autostart.is_on(name))
        autostart.set_on(True, name)
        self.assertTrue(autostart.is_on(name))
        autostart.set_on(False, name)
        autostart.set_on(False, name)
        self.assertFalse(autostart.is_on(name))

    def test_errors(self):
        def wrapped(cause):
            return DownloadError("ERROR: [x] 1: failed", (type(cause), cause, None))

        def http(status):
            return HTTPError(Response(__import__("io").BytesIO(), "https://x", {}, status))

        self.assertTrue(core._is_network(wrapped(TransportError("timed out"))))
        self.assertTrue(core._is_network(wrapped(http(503))))
        self.assertFalse(core._is_network(wrapped(http(403))))
        self.assertFalse(core._is_network(DownloadError("ERROR: Video unavailable")))
        self.assertTrue(core._is_network(DownloadError("ERROR: [download] Got error: HTTPConnection(host='x'): Failed to establish a new connection: [WinError 10061] Es konnte keine. Giving up after 2 retries")))
        self.assertTrue(core._is_network(DownloadError("ERROR: unable to download video data: HTTP Error 403: Forbidden")))
        self.assertFalse(core._is_network(DownloadError("ERROR: [youtube] abc: Unable to download API page: HTTP Error 404: Not Found")))
        self.assertIn("silinmiş", core.explain(DownloadError("ERROR: [youtube] abc: Video unavailable. This video has been removed")))
        self.assertIn("gizli", core.explain(DownloadError("ERROR: [youtube] abc: Private video. Sign in if you've been granted access")))
        for text, word in (("ERROR: [generic] Unsupported URL: https://geo.example/rent-premium", "bulunamadı"), ("ERROR: [x] 1: Failed to parse the current different thing", "İndirilemedi"),
                           ("ERROR: [x] 1: This video is DRM protected", "kopya korumalı"), ("ERROR: [x] 1: This video is not available from your location", "ülkede"), ("ERROR: [vimeo] 1: The web client only works when logged-in. Use --cookies, --username and --password", "giriş"), ("ERROR: [x] 1: This video is only for registered users. Use --cookies", "giriş")):
            self.assertIn(word, core.explain(DownloadError(text)), text)
        self.assertIn("doğrulama", core.explain(DownloadError("ERROR: [youtube] abc: Sign in to confirm you’re not a bot")))

    def test_two_part_progress(self):
        p = core.Progress(1000)
        self.assertEqual(p.update("v", 400, 800)[0], 40)
        self.assertEqual(p.update("v", 800, 800)[0], 80)
        self.assertEqual(p.update("a", 200, 200)[0], 100)


if __name__ == "__main__":
    unittest.main()
