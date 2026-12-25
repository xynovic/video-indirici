"""The download list: runs yt-dlp in the background, with pause, resume, cancel and waiting for the internet."""

import re
import shutil
import socket
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp
from yt_dlp.networking.exceptions import HTTPError, TransportError
from yt_dlp.utils import DownloadCancelled

from . import links, paths
from .store import read_json, write_json

QUALITIES = {"1080": "1080p", "720": "720p", "mp3": "MP3"}

QUEUED, STARTING, RUNNING, MERGING = "queued", "starting", "running", "merging"
WAITING, PAUSED, DONE, ERROR = "waiting", "paused", "done", "error"
ACTIVE = {QUEUED, STARTING, RUNNING, MERGING, WAITING}


class _Stop(DownloadCancelled):
    """Raised inside yt-dlp when the user pauses or cancels."""


@dataclass
class Job:
    url: str
    quality: str
    folder: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    title: str = ""
    state: str = QUEUED
    percent: float = 0.0
    size: int = 0
    error: str = ""
    file: str = ""
    # Not saved:
    speed: float = 0.0
    eta: float | None = None
    want: str = ""  # "", "pause" or "cancel"

    SAVED = ("url", "quality", "folder", "id", "title", "state", "percent", "size", "error", "file")


class _Quiet:
    """Takes yt-dlp's messages; the last error is shown to the user."""

    def debug(self, msg): ...
    def info(self, msg): ...
    def warning(self, msg): ...
    def error(self, msg): ...


class Progress:
    """Adds up the separate picture and sound downloads of one video."""

    def __init__(self, expected: int):
        self.expected = expected  # total bytes according to the site, 0 = unknown
        self.parts: dict[str, tuple[int, int]] = {}

    def update(self, name: str, done: int, total: int) -> tuple[float, int, int]:
        self.parts[name] = (done, max(total, done))
        got = sum(p[0] for p in self.parts.values())
        whole = max(self.expected, sum(p[1] for p in self.parts.values()))
        return (100.0 * got / whole if whole else 0.0), got, whole


class Manager:
    RETRY_SECONDS = 4
    MAX_RETRIES = 6

    def __init__(self, data_dir: Path, parallel: int = 3, clean=links.clean, extra_options: dict | None = None):
        self._file = data_dir / "liste.json"
        self._parts = data_dir / "yarim"  # unfinished pieces, one folder for each job
        self._clean = clean
        self._extra = extra_options or {}
        self._lock = threading.RLock()
        self._threads: dict[str, threading.Thread] = {}
        self._closing = threading.Event()
        self.parallel = parallel
        self._jobs: dict[str, Job] = {}
        for d in read_json(self._file, []):
            try:
                job = Job(**{k: d[k] for k in Job.SAVED})
            except (KeyError, TypeError):
                continue
            if job.state in ACTIVE:
                job.state = QUEUED  # goes on where it stopped when the program was closed
            self._jobs[job.id] = job
        self._drop_orphans()

    # ---------- For the window and the extension ----------

    def start(self):
        self._pump()

    def add(self, url: str, quality: str, folder: str) -> Job:
        url = self._clean(url)
        if quality not in QUALITIES:
            raise links.BadLink("Bilinmeyen kalite.")
        with self._lock:
            for job in self._jobs.values():
                if (job.url, job.quality, job.folder) == (url, quality, folder) and job.state in ACTIVE | {PAUSED}:
                    return job  # clicked twice
            job = Job(url=url, quality=quality, folder=folder)
            self._jobs[job.id] = job
            self._save()
        self._pump()
        return job

    def snapshot(self) -> list[Job]:
        with self._lock:
            return [Job(**asdict(j)) for j in self._jobs.values()]

    def pause(self, job_id: str):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.state not in ACTIVE:
                return
            if job_id in self._threads:
                job.want = "pause"
            else:
                job.state = PAUSED
            self._save()

    def resume(self, job_id: str):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job.want = ""
            if job.state in (PAUSED, ERROR):
                job.state, job.error = QUEUED, ""
            self._save()
        self._pump()

    def cancel(self, job_id: str):
        """Stops a job, takes it off the list and deletes its unfinished pieces. Finished files stay."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job.want = "cancel"
            if job_id not in self._threads:
                self._remove(job)

    def set_parallel(self, n: int):
        self.parallel = n
        self._pump()

    def close(self, timeout: float = 8):
        """Stops everything; the list goes on at the next start."""
        self._closing.set()
        end = time.monotonic() + timeout
        for t in list(self._threads.values()):
            t.join(max(0, end - time.monotonic()))
        self._save()

    # ---------- Inside ----------

    def _save(self):
        with self._lock:
            write_json(self._file, [{k: getattr(j, k) for k in Job.SAVED} for j in self._jobs.values()])

    def _part_dir(self, job: Job) -> Path:
        return self._parts / job.id

    def _drop_orphans(self):
        if self._parts.is_dir():
            for d in self._parts.iterdir():
                if d.name not in self._jobs:
                    shutil.rmtree(d, ignore_errors=True)

    def _remove(self, job: Job):
        self._jobs.pop(job.id, None)
        shutil.rmtree(self._part_dir(job), ignore_errors=True)
        self._save()

    def _pump(self):
        with self._lock:
            if self._closing.is_set():
                return
            for job in self._jobs.values():
                if len(self._threads) >= self.parallel:
                    break
                if job.state == QUEUED and job.id not in self._threads:
                    job.state = STARTING
                    t = threading.Thread(target=self._run, args=(job,), daemon=True, name="job-" + job.id)
                    self._threads[job.id] = t
                    t.start()

    def _check(self, job: Job):
        if job.want or self._closing.is_set():
            raise _Stop("stopped")

    def _run(self, job: Job):
        retries = 0
        try:
            while True:
                try:
                    self._check(job)
                    before = job.percent
                    self._download(job)
                    job.state, job.percent = DONE, 100.0
                    shutil.rmtree(self._part_dir(job), ignore_errors=True)
                    break
                except _Stop:
                    raise
                except Exception as ex:
                    if not _is_network(ex):
                        job.state, job.error = ERROR, explain(ex)
                        break
                    if self._online(job.url):
                        # The internet works, so it is the site; do not try for ever.
                        retries = 0 if job.percent > before + 1 else retries + 1
                        if retries > self.MAX_RETRIES:
                            job.state, job.error = ERROR, explain(ex)
                            break
                    job.state = WAITING
                    self._pause_for(job, self.RETRY_SECONDS)
                    while not self._online(job.url):
                        self._pause_for(job, self.RETRY_SECONDS)
                    job.state = STARTING
        except _Stop:
            with self._lock:  # not between a click on pause and one on resume
                job.state = PAUSED if job.want == "pause" else QUEUED
                job.want = "cancel" if job.want == "cancel" else ""
        finally:
            with self._lock:
                job.speed, job.eta = 0.0, None
                self._threads.pop(job.id, None)
                if job.want == "cancel":
                    self._remove(job)
                else:
                    job.want = ""
                    self._save()
            self._pump()

    def _pause_for(self, job: Job, seconds: float):
        job.speed, job.eta = 0.0, None
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check(job)
            time.sleep(0.1)

    @staticmethod
    def _online(url: str) -> bool:
        parts = urlsplit(url)
        try:
            socket.create_connection((parts.hostname, parts.port or 443), 5).close()
            return True
        except OSError:
            return False

    def _options(self, job: Job) -> dict:
        label = QUALITIES[job.quality]
        o = {
            "quiet": True, "no_warnings": True, "noprogress": True, "logger": _Quiet(),
            "noplaylist": True, "windowsfilenames": True, "continuedl": True, "overwrites": False,
            "socket_timeout": 15, "retries": 2, "fragment_retries": 2, "extractor_retries": 1,
            "skip_unavailable_fragments": False,  # a missing piece must be an error, not a hole in the video
            "ffmpeg_location": paths.ffmpeg(),
            "js_runtimes": {"deno": {}, "node": {}},  # YouTube needs one of them
            "paths": {"home": job.folder, "temp": str(self._part_dir(job))},
            "outtmpl": {"default": f"%(title).120B ({label}) [%(id)s].%(ext)s"},
            "color": "no_color",
        }
        if job.quality == "mp3":
            o["format"] = "ba/b"
            o["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        else:
            o["format"] = "bv*+ba/b"
            # The best picture up to the wanted size, in the formats every player knows
            o["format_sort"] = [f"res:{job.quality}", "fps", "vcodec:h264", "acodec:aac"]
            o["merge_output_format"] = "mp4"
        o.update(self._extra)
        return o

    def _download(self, job: Job):
        job.state = STARTING
        options = self._options(job)
        progress = Progress(0)

        def on_progress(d):
            self._check(job)
            if d["status"] == "finished":
                size = d.get("total_bytes") or d.get("downloaded_bytes") or 0
                job.percent, _, job.size = progress.update(d["filename"], size, size)
                return
            if d["status"] != "downloading":
                return
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            job.percent, got, job.size = progress.update(d["filename"], d.get("downloaded_bytes") or 0, int(total))
            job.speed = d.get("speed") or 0.0
            job.eta = (job.size - got) / job.speed if job.speed and job.size else d.get("eta")
            job.state = RUNNING

        def on_postprocess(d):
            if d["status"] == "started" and d["postprocessor"] != "MoveFiles":
                self._check(job)
                job.state, job.speed, job.eta = MERGING, 0.0, None

        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.add_progress_hook(on_progress)
            ydl.add_postprocessor_hook(on_postprocess)
            info = ydl.extract_info(job.url, download=False)
            self._check(job)
            videos = [v for v in (info.get("entries") or [info]) if v]  # a post on X may hold several videos
            if not videos:
                raise yt_dlp.utils.DownloadError("No video could be found")
            if any(v.get("is_live") for v in videos):
                raise yt_dlp.utils.DownloadError("live event is running")
            job.title = videos[0].get("title") or job.url
            progress.expected = sum(_expected_size(v) for v in videos)
            self._save()
            files = []
            for v in videos:
                result = ydl.process_ie_result(v, download=True)
                self._check(job)
                files += [f["filepath"] for f in result.get("requested_downloads") or [] if f.get("filepath")]
        if not files or not Path(files[0]).exists():
            raise yt_dlp.utils.DownloadError("The file was not written")
        job.file = files[0]
        job.size = sum(Path(f).stat().st_size for f in files if Path(f).exists())


def _expected_size(info: dict) -> int:
    formats = info.get("requested_formats") or [info]
    sizes = [f.get("filesize") or f.get("filesize_approx") or 0 for f in formats]
    return int(sum(sizes)) if all(sizes) else 0


def _causes(ex: BaseException):
    seen = set()
    todo = [ex]
    while todo:
        e = todo.pop()
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        yield e
        info = getattr(e, "exc_info", None)
        todo += [e.__cause__, e.__context__, getattr(e, "cause", None), info[1] if isinstance(info, tuple) and len(info) > 1 else None]


def _is_network(ex: BaseException) -> bool:
    """True for a lost connection and other trouble that may pass by itself."""
    causes = list(_causes(ex))
    statuses = [e.status for e in causes if isinstance(e, HTTPError)]
    text = str(ex)
    # While fetching the video itself yt-dlp gives only a text, and Windows writes part of it in its own language.
    statuses += [int(s) for s in re.findall(r"HTTP Error (\d{3})", text)]
    if statuses:
        if any(s >= 500 or s == 429 for s in statuses):
            return True
        # YouTube's addresses for the data run out; asking for new ones helps.
        return 403 in statuses and bool(re.search(r"video data|Got error|fragment", text, re.I))
    if any(isinstance(e, (TransportError, ConnectionError, TimeoutError, socket.gaierror)) for e in causes):
        return True
    return bool(re.search(r"Got error: .*Giving up|WinError 100\d\d|WinError 1100\d|timed out|getaddrinfo|bytes read, \d+ more expected"
                          r"|Failed to (establish|resolve)|Connection (reset|aborted)", text, re.I | re.S))


MESSAGES = [
    (r"not a bot|confirm you.re not", "YouTube şu an doğrulama istiyor. Biraz bekleyip tekrar dene."),
    (r"confirm your age|age.restricted|NSFW|inappropriate", "Bu video yaş sınırlı, giriş yapmadan indirilemiyor."),
    (r"private video|is private|protected", "Bu video gizli."),
    (r"members.only|join this channel|premium|purchase|rent", "Bu video sadece üyelere ya da ücretli."),
    (r"live event|is live|premieres in|will begin", "Canlı yayın indirilemez, yayın bitince dene."),
    (r"DRM", "Bu video kopya korumalı, indirilemez."),
    (r"no video could be found|there.s no video", "Bu gönderide video yok."),
    (r"not available in your country|geo", "Bu video bulunduğun ülkede açık değil."),
    (r"unavailable|removed|does not exist|not found|404|suspended", "Video bulunamadı ya da silinmiş."),
    (r"No space left|\[Errno 28\]", "Diskte yer kalmadı."),
    (r"Permission denied|\[Errno 13\]|Access is denied", "Bu klasöre yazılamıyor, başka klasör seç."),
    (r"HTTP Error 401|Unauthorized", "Site bu videoyu giriş yapmadan vermedi. Biraz sonra tekrar dene."),
    (r"log ?in|sign in|authenticat|cookies", "Bu video giriş yapmadan açılmıyor."),
]


def explain(ex: BaseException) -> str:
    text = re.sub(r"^(ERROR: )?(\[[^\]]+\] )?", "", str(ex)).strip()
    for pattern, message in MESSAGES:
        if re.search(pattern, text, re.I):
            return message
    if _is_network(ex):
        return "Site cevap vermiyor. Biraz sonra devam ettir."
    return "İndirilemedi. Ayarlar'dan indirme motorunu güncellemeyi dene. (" + text.split("\n")[0][:160] + ")"
