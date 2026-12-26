import json
import re
import tempfile
import unittest
from pathlib import Path

from helper import SlowServer, make_streams, make_video, probe, sha, wait

from app import core
from app.core import DONE, ERROR, PAUSED, RUNNING, WAITING, Manager

core.Manager.RETRY_SECONDS = 0.5


class CoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.video = make_video(Path(tempfile.mkdtemp(prefix="vi-video-")))
        cls.streams = make_streams(cls.video)

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="vi-data-"))
        self.out = Path(tempfile.mkdtemp(prefix="vi-out-"))
        self.server = SlowServer(self.video)
        self.server.files = dict(self.streams)
        self.server.files["/sayfa.html"] = b"<title>Sayfa</title><div>oynatici</div>"
        self.m = self.manager()

    def tearDown(self):
        self.m.close()
        self.server.stop()

    def manager(self, parallel=3):
        m = Manager(self.data, parallel, clean=lambda u: u)
        m.start()
        return m

    def job(self, i=0):
        return self.m.snapshot()[i]

    def running(self, percent=15):
        wait(lambda: self.job().state == RUNNING and self.job().percent > percent, what="running")

    def done(self, i=0):
        wait(lambda: self.job(i).state in (DONE, ERROR), what="done, is " + str(self.job(i)))
        self.assertEqual(self.job(i).state, DONE, self.job(i).error)

    def test_download_with_progress(self):
        self.m.add(self.server.url(), "1080", str(self.out))
        self.running()
        j = self.job()
        self.assertGreater(j.speed, 0)
        self.assertGreater(j.eta, 0)
        self.assertEqual(j.size, self.video.stat().st_size)
        self.done()
        self.assertEqual(sha(self.job().file), sha(self.video))
        self.assertEqual(Path(self.job().file).parent, self.out)
        self.assertFalse((self.data / "yarim" / j.id).exists())

    def test_mp3(self):
        self.server.speed = 20_000_000
        self.m.add(self.server.url(), "mp3", str(self.out))
        self.done()
        info = probe(self.job().file)
        self.assertTrue(self.job().file.endswith(".mp3"))
        self.assertIn("Audio: mp3", info)
        self.assertNotIn("h264", info)

    def test_pause_and_resume(self):
        j = self.m.add(self.server.url(), "720", str(self.out))
        self.running(25)
        self.m.pause(j.id)
        wait(lambda: self.job().state == PAUSED, what="paused")
        self.assertEqual(list(self.out.iterdir()), [])
        self.server.ranges.clear()
        self.m.resume(j.id)
        self.done()
        self.assertGreater(max(self.server.ranges), len(self.server.data) * 0.2, "must go on, not start again")
        self.assertNotIn(0, self.server.ranges[1:])
        self.assertEqual(sha(self.job().file), sha(self.video))

    def test_lost_connection(self):
        self.m.add(self.server.url(), "1080", str(self.out))
        self.running(25)
        port = self.server.port
        self.server.stop()
        wait(lambda: self.job().state == WAITING, what="waiting")
        self.server = SlowServer(self.video, port=port)
        self.done()
        self.assertGreater(max(self.server.ranges), len(self.server.data) * 0.2)
        self.assertEqual(sha(self.job().file), sha(self.video))

    def test_pause_while_waiting_for_internet(self):
        j = self.m.add(self.server.url(), "1080", str(self.out))
        self.running()
        self.server.stop()
        wait(lambda: self.job().state == WAITING, what="waiting")
        self.m.pause(j.id)
        wait(lambda: self.job().state == PAUSED, what="paused")

    def test_cancel_cleans_up(self):
        j = self.m.add(self.server.url(), "1080", str(self.out))
        self.running()
        self.assertTrue(any((self.data / "yarim" / j.id).iterdir()))
        self.m.cancel(j.id)
        wait(lambda: not self.m.snapshot(), what="gone")
        self.assertFalse((self.data / "yarim" / j.id).exists())
        self.assertEqual(list(self.out.iterdir()), [])

    def test_goes_on_after_program_restart(self):
        self.m.add(self.server.url(), "1080", str(self.out))
        self.running(25)
        self.m.close()
        self.server.ranges.clear()
        self.m = self.manager()
        self.done()
        self.assertGreater(max(self.server.ranges), len(self.server.data) * 0.2)
        self.assertEqual(sha(self.job().file), sha(self.video))

    def test_several_at_once_up_to_the_limit(self):
        self.m.set_parallel(2)
        for n in "abc":
            self.m.add(self.server.url(n), "1080", str(self.out))
        most = 0

        def check():
            nonlocal most
            most = max(most, sum(j.state == RUNNING for j in self.m.snapshot()))
            return all(j.state == DONE for j in self.m.snapshot())

        wait(check, 40, "all done")
        self.assertEqual(most, 2)
        self.assertEqual(len(list(self.out.iterdir())), 3)

    def test_post_with_two_videos(self):
        self.m.add(self.server.url("iki").replace(".mp4", ".html"), "720", str(self.out))
        self.done()
        files = list(self.out.iterdir())
        self.assertEqual(len(files), 2)
        self.assertEqual({sha(f) for f in files}, {sha(self.video)})
        self.assertEqual(self.job().size, 2 * self.video.stat().st_size)

    # ---------- Pages yt-dlp does not know ----------

    def at(self, path):
        return f"http://127.0.0.1:{self.server.port}{path}"

    def seconds(self, file):
        h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", probe(file)).groups()
        return int(h) * 3600 + int(m) * 60 + float(s)

    def grab(self, *media, **more):
        return self.m.add(self.at("/sayfa.html"), more.pop("quality", "1080"), str(self.out), media=[self.at(m) for m in media], **more)

    def test_stream_not_the_advertisement(self):
        self.server.speed = 20_000_000
        self.grab("/reklam/master.m3u8", "/reklam/index.m3u8", "/film/index.m3u8", "/film/master.m3u8", length=12.0, hint="Haber: \"Deneme\" / 1", agent="Deneme/1.0")
        self.done()
        j = self.job()
        self.assertAlmostEqual(self.seconds(j.file), 12, delta=0.6)
        self.assertEqual(j.title, 'Haber: "Deneme" / 1')
        self.assertTrue(j.file.endswith(".mp4"))
        self.assertIn("Video: h264", probe(j.file))
        self.assertIn("Audio: aac", probe(j.file))
        sent = self.server.headers["/film/p003.ts"]
        self.assertEqual((sent["Referer"], sent["Origin"], sent["User-Agent"]), (self.at("/"), self.at(""), "Deneme/1.0"))

    def test_newest_stream_when_the_length_is_unknown(self):
        self.server.speed = 20_000_000
        self.grab("/film/index.m3u8", "/film/master.m3u8", "/reklam/index.m3u8", "/reklam/master.m3u8")
        self.done()
        self.assertAlmostEqual(self.seconds(self.job().file), 12, delta=0.6)

    def test_stream_as_mp3(self):
        self.server.speed = 20_000_000
        self.grab("/film/master.m3u8", quality="mp3", hint="Ses")
        self.done()
        self.assertTrue(self.job().file.endswith(".mp3"))
        self.assertAlmostEqual(self.seconds(self.job().file), 12, delta=0.6)

    def test_stream_pause_and_resume(self):
        j = self.grab("/film/master.m3u8", length=12.0, hint="Film")
        self.running(20)
        self.m.pause(j.id)
        wait(lambda: self.job().state == PAUSED, what="paused")
        self.server.asked.clear()
        self.m.resume(j.id)
        self.done()
        self.assertNotIn("/film/p000.ts", self.server.asked, "must go on, not start again")
        self.assertAlmostEqual(self.seconds(self.job().file), 12, delta=0.6)

    def test_stream_lost_connection(self):
        self.grab("/film/master.m3u8", length=12.0, hint="Film")
        self.running(20)
        port, files = self.server.port, self.server.files
        self.server.stop()
        wait(lambda: self.job().state == WAITING, 40, "waiting")
        self.server = SlowServer(self.video, port=port)
        self.server.files = files
        self.done()
        self.assertNotIn("/film/p000.ts", self.server.asked)
        self.assertAlmostEqual(self.seconds(self.job().file), 12, delta=0.6)

    def test_chosen_stream_only(self):
        self.server.speed = 20_000_000
        self.grab("/reklam/index.m3u8", only=True, length=0.0)
        self.done()
        self.assertAlmostEqual(self.seconds(self.job().file), 4, delta=0.6)
        self.assertNotIn("/sayfa.html", self.server.asked)

    def test_dead_stream_falls_back_to_the_page(self):
        self.server.speed = 20_000_000
        self.m.add(self.at("/iki.html"), "720", str(self.out), media=[self.at("/yok/index.m3u8")])
        self.server.files["/yok/index.m3u8"] = b"<html>404</html>"
        self.done()
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_same_name_is_not_the_same_video(self):
        self.server.speed = 20_000_000
        for n in "ab":
            self.m.add(self.at(f"/{n}/video.mp4"), "1080", str(self.out))
        wait(lambda: all(j.state == DONE for j in self.m.snapshot()), what="both")
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_page_without_a_video(self):
        self.m.add(self.at("/sayfa.html"), "1080", str(self.out))
        wait(lambda: self.job().state == ERROR, what="error")
        self.assertIn("bulunamadı", self.job().error)

    def test_other_files_are_refused(self):
        self.server.files["/program.exe"] = b"MZ" + bytes(2000)
        self.m.add(self.at("/program.exe"), "1080", str(self.out))
        wait(lambda: self.job().state in (ERROR, DONE), what="end")
        self.assertEqual(self.job().state, ERROR)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_page_with_very_many_videos(self):
        self.server.files["/cok.html"] = b"<title>cok</title>" + b"".join(b"<video src='/v%d.mp4'></video>" % n for n in range(30))
        self.m.add(self.at("/cok.html"), "1080", str(self.out))
        wait(lambda: self.job().state in (ERROR, DONE), what="end")
        self.assertIn("çok fazla", self.job().error)

    def test_live_stream_is_refused(self):
        self.server.files["/canli/index.m3u8"] = self.streams["/film/index.m3u8"].replace(b"#EXT-X-ENDLIST", b"")
        self.grab("/canli/index.m3u8")
        wait(lambda: self.job().state in (ERROR, DONE), what="end")
        self.assertIn("Canlı", self.job().error)

    def test_cookies_are_sent_but_never_written_down(self):
        cookie = {"name": "oturum", "value": "cok-gizli", "domain": "127.0.0.1", "path": "/", "secure": False}
        other = {"name": "baska", "value": "cok-gizli-2", "domain": ".example.com", "path": "/", "secure": True}
        self.grab("/film/master.m3u8", length=12.0, cookies=[cookie, other])
        self.running(5)
        self.assertEqual(self.server.headers["/film/index.m3u8"].get("Cookie"), "oturum=cok-gizli")
        self.m.close()
        for f in self.data.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"cok-gizli", f.read_bytes(), str(f))

    def test_list_of_the_first_version(self):
        self.m.close()
        old = {"url": self.at("/deneme.mp4"), "quality": "720", "folder": str(self.out), "id": "abc", "title": "Eski", "state": "paused", "percent": 5.0, "size": 9, "error": "", "file": ""}
        (self.data / "liste.json").write_text(json.dumps([old]), "utf-8")
        self.m = self.manager()
        self.assertEqual((self.job().title, self.job().state, self.job().media), ("Eski", PAUSED, []))

    def test_order_of_places(self):
        yt, page, m = "https://www.youtube.com/watch?v=jNQXAC9IVRw", "https://haber.example/yazi", "https://cdn.example/a.m3u8"
        plan = lambda **k: Manager._plan(core.Job(quality="720", folder="", **k))
        self.assertEqual(plan(url=page, media=[m]), [(True, [m]), (False, [page])])
        self.assertEqual(plan(url=page, frame=yt, media=[m]), [(False, [yt]), (True, [m]), (False, [page])])
        self.assertEqual(plan(url=yt, media=[m], only=True), [(True, [m])])

    def test_same_link_twice_is_one_job(self):
        a = self.m.add(self.server.url(), "1080", str(self.out))
        b = self.m.add(self.server.url(), "1080", str(self.out))
        self.assertEqual(a.id, b.id)


if __name__ == "__main__":
    unittest.main()
