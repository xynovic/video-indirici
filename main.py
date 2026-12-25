import sys

from app import engine_update, paths, server
from app.store import Settings


def main() -> int:
    data = paths.data_dir()
    settings = Settings(data)
    if server.show_running_copy(settings["token"]):
        return 0  # already open

    engine_update.activate(data)  # before anything imports yt_dlp
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.core import Manager
    from app.window import Window

    app = QApplication(sys.argv)
    app.setApplicationName("Video İndirici")
    app.setQuitOnLastWindowClosed(False)
    manager = Manager(data, settings["parallel"])
    window = Window(manager, settings, data)
    try:
        door = server.LocalServer(settings["token"], window.from_browser, window.bridge.show.emit)
    except OSError:
        QMessageBox.warning(None, "Video İndirici", f"{server.PORT} numaralı kapı başka bir programda. Chrome eklentisi çalışmayacak, link yapıştırarak indirebilirsin.")
        door = None
    manager.start()
    if "--tray" not in sys.argv:
        window.bring_up()
    code = app.exec()
    if door:
        door.close()
    manager.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
