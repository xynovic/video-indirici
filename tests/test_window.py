"""Drives the real window without showing it. Saves pictures of it to the folder in VI_SHOTS, if set."""

import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from helper import SlowServer, make_video
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from app import core, links, paths, window
from app.store import Settings

qt = QApplication([])


def pump(check, seconds=25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qt.processEvents()
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


def shot(widget, name):
    folder = os.environ.get("VI_SHOTS")
    if folder:
        qt.processEvents()
        widget.grab().save(str(Path(folder) / (name + ".png")))


class WindowTest(unittest.TestCase):
    def test_everything(self):
        data, out = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        server = SlowServer(make_video(Path(tempfile.mkdtemp())), speed=700_000)
        settings = Settings(data)
        settings["folder"] = str(out)
        clean = lambda u: u if "127.0.0.1" in u else links.clean(u)
        manager = core.Manager(data, 3, clean=clean)
        w = window.Window(manager, settings, data)
        manager.start()
        w.show()
        shot(w, "bos")

        w.link.setText("https://www.youtube.com/@kanal")
        w.start.click()
        self.assertTrue(w.message.isVisible())
        self.assertIn("YouTube", w.message.text())
        self.assertEqual(w.rows, {})

        QGuiApplication.clipboard().setText("  " + server.url("bir") + "\n")
        w.on_paste()
        w.start.click()
        self.assertFalse(w.message.isVisible())
        self.assertEqual(w.link.text(), "")
        w.quality.setCurrentIndex(2)
        self.assertEqual(settings["quality"], "mp3")
        w.link.setText(server.url("iki"))
        w.start.click()
        self.assertEqual(len(w.rows), 2)
        one, two = w.rows.values()
        pump(lambda: one.job.state == core.RUNNING and one.job.percent > 10)
        self.assertRegex(one.status.text(), r"%\d+ .*MB .*/sn .*kaldı")
        self.assertIn("2 sürüyor", w.heading.text())
        one.go.click()
        pump(lambda: one.job.state == core.PAUSED)
        self.assertEqual(one.go.text(), "Devam Et")
        shot(w, "liste")
        value = one.bar.value()
        self.assertGreater(value, 0)
        one.go.click()
        two.stop.click()
        pump(lambda: len(w.rows) == 1)
        server.speed = 20_000_000
        pump(lambda: one.job.state == core.DONE)
        self.assertEqual((one.go.text(), one.stop.text()), ("Klasörde Göster", "Listeden Kaldır"))
        self.assertTrue(Path(one.job.file).exists())

        # The browser's way in; a wrong link must be refused with a message
        self.assertIn("MP3", w.from_browser({"url": server.url("uc"), "quality": ""}))
        with self.assertRaises(links.BadLink):
            w.from_browser({"url": "http://192.168.1.1/a.mp4", "quality": "720"})
        w.from_browser({"url": server.url("hata") + "x/yok", "quality": "720", "title": "Sayfa"})
        pump(lambda: len(w.rows) == 3)

        w.paint_with(window.DARK)
        shot(w, "koyu")
        s = window.SettingsWindow(w)
        s.show()
        s.on_copy()
        self.assertEqual(QGuiApplication.clipboard().text(), settings["token"])
        s.count.setCurrentText("5")
        self.assertEqual((settings["parallel"], manager.parallel), (5, 5))
        shot(s, "ayarlar")
        s.close()

        w.on_clear()
        self.assertNotIn(one.job.id, w.rows)
        folder = window.export_extension(data)
        self.assertEqual({f.name for f in folder.iterdir()}, {f.name for f in paths.bundled("eklenti").iterdir()})
        w.quitting = True
        w.close()
        manager.close()
        server.stop()

    def test_words(self):
        self.assertEqual(window.human_time(3700), "1 sa 1 dk")
        self.assertEqual(window.human_time(75), "1 dk 15 sn")
        self.assertEqual(window.human_size(1536 * 1024 * 1024), "1,5 GB")


if __name__ == "__main__":
    unittest.main()
