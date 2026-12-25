"""Small JSON files that are never left half-written."""

import json
import os
import secrets
import threading
from pathlib import Path

_lock = threading.Lock()


def write_json(path: Path, data) -> None:
    with _lock:
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Settings:
    DEFAULTS = {"folder": "", "quality": "1080", "parallel": 3, "tray_hint_shown": False}

    def __init__(self, data_dir: Path):
        self._path = data_dir / "ayarlar.json"
        saved = read_json(self._path, {})
        if not isinstance(saved, dict):
            saved = {}
        self._values = {**self.DEFAULTS, **saved}
        if not self._values.get("folder"):
            self._values["folder"] = str(Path.home() / "Downloads")
        if not self._values.get("token"):
            self._values["token"] = secrets.token_urlsafe(24)
        self._save()

    def __getitem__(self, key):
        return self._values[key]

    def __setitem__(self, key, value):
        if self._values.get(key) != value:
            self._values[key] = value
            self._save()

    def _save(self):
        write_json(self._path, self._values)
