"""Where things live: files shipped with the program, and the user's own data."""

import os
import sys
from pathlib import Path


def bundled(name: str) -> Path:
    """A file that ships with the program (inside the .exe, or next to the source)."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / name
    return Path(__file__).resolve().parent.parent / name


def data_dir() -> Path:
    base = os.environ.get("VIDEO_INDIRICI_DATA")
    path = Path(base) if base else Path(os.environ["LOCALAPPDATA"]) / "VideoIndirici"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ffmpeg() -> str:
    exe = bundled("ffmpeg.exe")
    if exe.exists():
        return str(exe)
    import imageio_ffmpeg  # running from source

    return imageio_ffmpeg.get_ffmpeg_exe()
