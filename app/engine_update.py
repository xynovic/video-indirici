"""Newer yt-dlp without a new .exe. Sites change often, and yt-dlp follows with new versions.

The new version comes from PyPI, is checked against the checksum published there, and is used from the next start.
"""

import hashlib
import json
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

from .store import read_json, write_json

INDEX = "https://pypi.org/pypi/{}/json"


def activate(data_dir: Path) -> None:
    """Puts a downloaded version in front of the built-in one. Call before yt_dlp is imported."""
    info = read_json(data_dir / "motor" / "motor.json", {})
    files = [data_dir / "motor" / Path(n).name for n in info.get("files", [])] if isinstance(info, dict) else []
    if not files or not all(f.is_file() for f in files):
        return
    added = [str(f) for f in files]
    sys.path[:0] = added
    try:
        import yt_dlp  # noqa: F401
        from yt_dlp.version import __version__

        if _number(__version__) != _number(info.get("version", "")):
            raise ImportError("the built-in version was loaded")
    except Exception:  # a broken download must never stop the program
        for a in added:
            sys.path.remove(a)
        for name in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
            del sys.modules[name]


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version))


def _get(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("https only")
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


def _wheel(name: str, version: str | None = None) -> tuple[str, dict, dict]:
    data = json.loads(_get(INDEX.format(name if version is None else f"{name}/{version}")))
    file = next(f for f in data["urls"] if f["filename"].endswith("-py3-none-any.whl"))
    return data["info"]["version"], file, data["info"]


def update(data_dir: Path) -> str:
    """Fetches the newest yt-dlp if there is one. Returns a message for the user."""
    from yt_dlp.version import __version__ as current

    version, file, info = _wheel("yt-dlp")
    if _number(version) <= _number(current):
        return f"İndirme motoru güncel ({current})."
    wanted = [file]
    for need in info.get("requires_dist") or []:
        m = re.match(r"yt-dlp-ejs\s*==\s*([\w.]+)", need)  # the matching helper for YouTube
        if m:
            wanted.append(_wheel("yt-dlp-ejs", m.group(1))[1])
            break
    folder = data_dir / "motor"
    folder.mkdir(exist_ok=True)
    names = []
    for f in wanted:
        content = _get(f["url"])
        if hashlib.sha256(content).hexdigest() != f["digests"]["sha256"]:
            raise ValueError("İndirilen dosya bozuk çıktı.")
        target = folder / Path(f["filename"]).name
        target.write_bytes(content)
        if zipfile.ZipFile(target).testzip():
            raise ValueError("İndirilen dosya bozuk çıktı.")
        names.append(target.name)
    write_json(folder / "motor.json", {"version": version, "files": names})
    return f"Yeni motor indi ({version}). Programı kapatıp açınca kullanılacak."
