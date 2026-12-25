import tempfile
import unittest
from pathlib import Path

from helper import SlowServer, make_video, probe, sha, wait

from app import core
from app.core import DONE, ERROR, PAUSED, RUNNING, WAITING, Manager

core.Manager.RETRY_SECONDS = 0.5


class CoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.video = make_video(Path(tempfile.mkdtemp(prefix="vi-video-")))

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="vi-data-"))
        self.out = Path(tempfile.mkdtemp(prefix="vi-out-"))
        self.server = SlowServer(self.video)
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

    def test_same_link_twice_is_one_job(self):
        a = self.m.add(self.server.url(), "1080", str(self.out))
        b = self.m.add(self.server.url(), "1080", str(self.out))
        self.assertEqual(a.id, b.id)


if __name__ == "__main__":
    unittest.main()
