"""The download list: runs yt-dlp in the background, with pause, resume, cancel and waiting for the internet."""

import gc
import hashlib
import http.cookiejar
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
    # From the extension, for sites yt-dlp does not know by itself
    frame: str = ""  # the page inside the page that holds the player
    media: list = field(default_factory=list)  # streams the browser played there, the likeliest first
    hint: str = ""  # title of the page
    agent: str = ""
    length: float = 0.0  # seconds, 0 = unknown
    only: bool = False  # the user picked this very stream from the list
    # Not saved:
    cookies: list = field(default_factory=list, repr=False)  # the user's sign-in, never written to disk
    speed: float = 0.0
    eta: float | None = None
    want: str = ""  # "", "pause" or "cancel"

    SAVED = ("url", "quality", "folder", "id", "title", "state", "percent", "size", "error", "file",
             "frame", "media", "hint", "agent", "length", "only")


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
    MAX_ENTRIES = 10  # videos taken from one page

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
                job = Job(**{k: d[k] for k in Job.SAVED if k in d})  # lists of older versions have fewer entries
            except (KeyError, TypeError):
                continue
            if job.state in ACTIVE:
                job.state = QUEUED  # goes on where it stopped when the program was closed
            self._jobs[job.id] = job
        self._drop_orphans()

    # ---------- For the window and the extension ----------

    def start(self):
        self._pump()

    def add(self, url: str, quality: str, folder: str, **details) -> Job:
        url = self._clean(url)
        if quality not in QUALITIES:
            raise links.BadLink("Bilinmeyen kalite.")
        with self._lock:
            job = Job(url=url, quality=quality, folder=folder, **details)
            for old in self._jobs.values():
                if _same(old, job) and old.state in ACTIVE | {PAUSED}:
                    return old  # clicked twice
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
                    if ex := self._attempt(job):
                        raise ex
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

    def _attempt(self, job: Job) -> Exception | None:
        """One try. An error is returned only after the unfinished files are closed: the traceback keeps
        them open, and Windows would not let the next try rename them."""
        try:
            self._download(job)
            return None
        except Exception as ex:
            error = ex
        for e in list(_causes(error)):
            e.__traceback__ = None
            if isinstance(info := getattr(e, "exc_info", None), tuple) and len(info) == 3:
                e.exc_info = (*info[:2], None)
        gc.collect()
        return error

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
            socket.create_connection((parts.hostname, parts.port or (80 if parts.scheme == "http" else 443)), 5).close()
            return True
        except OSError:
            return False

    def _options(self, job: Job, streams: bool = False) -> dict:
        o = {
            "quiet": True, "no_warnings": True, "noprogress": True, "logger": _Quiet(),
            "noplaylist": True, "playlistend": self.MAX_ENTRIES + 1, "windowsfilenames": True, "continuedl": True, "overwrites": False,
            "socket_timeout": 15, "retries": 2, "fragment_retries": 2, "extractor_retries": 1,
            "concurrent_fragment_downloads": 4,  # streams come in small pieces; several at once are much faster
            "skip_unavailable_fragments": False,  # a missing piece must be an error, not a hole in the video
            "ffmpeg_location": paths.ffmpeg(),
            "js_runtimes": {"deno": {}, "node": {}},  # YouTube needs one of them
            "paths": {"home": job.folder, "temp": str(self._part_dir(job))},
            "outtmpl": {"default": _file_name(QUALITIES[job.quality])},
            "color": "no_color",
        }
        if job.quality == "mp3":
            o["format"] = "ba/b"
            o["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        else:
            o["format"] = "bv*+ba/b/bv*/ba"  # also silent videos and pages with only sound
            # The best picture up to the wanted size, in the formats every player knows
            o["format_sort"] = [f"res:{job.quality}", "fps", "vcodec:h264", "acodec:aac"]
            o["merge_output_format"] = "mp4"
        if streams:  # what the browser would send
            page = urlsplit(job.frame or job.url)
            origin = f"{page.scheme}://{page.netloc.rpartition('@')[2]}"
            o["http_headers"] = {"Referer": origin + "/", "Origin": origin} | ({"User-Agent": job.agent} if job.agent else {})
        o.update(self._extra)
        return o

    @staticmethod
    def _plan(job: Job) -> list[tuple[bool, list[str]]]:
        """Where to look for the video, the best place first: (streams?, links)."""
        if job.only:
            return [(True, job.media)]
        pages = list(dict.fromkeys(p for p in (job.frame, job.url) if p))
        known = [p for p in pages if _known_site(p)]
        plan = [(False, [p]) for p in known]
        if job.media:
            plan.append((True, job.media))
        return plan + [(False, [p]) for p in pages if p not in known]

    def _videos(self, ydl, job: Job, url: str) -> list[dict]:
        info = ydl.extract_info(url, download=False)
        videos = _flat(info)
        if not videos:
            raise yt_dlp.utils.DownloadError("No video could be found")
        if len(videos) > self.MAX_ENTRIES:
            raise yt_dlp.utils.DownloadError("too many videos on this page")
        if any(v.get("is_live") for v in videos):
            raise yt_dlp.utils.DownloadError("live event is running")
        for n, v in enumerate(videos):
            if v.get("ext") == "unknown_video":  # yt-dlp would take any file at all
                raise yt_dlp.utils.DownloadError("Unsupported URL")
            if v.get("extractor_key") in (None, "Generic", "HTML5MediaEmbed"):
                # Names like "index" or "video" would be the same for different videos, and one would be taken for the other.
                v["id"] = _short(url) + (f"-{n + 1}" if len(videos) > 1 else "")
        return videos

    def _best_stream(self, ydl, job: Job, urls: list[str]) -> list[dict]:
        """A page plays advertisements too. The stream as long as the video the user pointed at is the right one."""
        found, errors = [], []
        for url in urls:
            self._check(job)
            try:
                video = self._videos(ydl, job, url)[0]
            except Exception as ex:
                errors.append(ex)
                continue
            fits = bool(job.length and video.get("duration") and abs(video["duration"] - job.length) <= max(2, job.length * 0.02))
            wrong = bool(job.length and video.get("duration") and not fits)
            formats = video.get("formats") or []
            found.append(((fits, not wrong, len(formats) > 1), -len(found), video))
            if fits and len(formats) > 1:
                break
        if not found:
            raise next((e for e in errors if _is_network(e)), errors[0])
        video = max(found, key=lambda f: f[:2])[2]
        if job.hint:
            video["title"] = job.hint
        return [video]

    def _download(self, job: Job):
        job.state = STARTING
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

        files, errors = [], []
        for streams, urls in self._plan(job):
            with yt_dlp.YoutubeDL(self._options(job, streams)) as ydl:
                ydl.add_progress_hook(on_progress)
                ydl.add_postprocessor_hook(on_postprocess)
                for c in job.cookies:
                    ydl.cookiejar.set_cookie(_cookie(c))
                try:
                    videos = self._best_stream(ydl, job, urls) if streams else self._videos(ydl, job, urls[0])
                except Exception as ex:
                    self._check(job)
                    errors.append(ex)
                    continue
                self._check(job)
                job.title = videos[0].get("title") or job.hint or job.url
                progress.expected = sum(_expected_size(v) for v in videos)
                self._save()
                if job.quality != "mp3" and all(_only_sound(v) for v in videos):
                    ydl.params["outtmpl"]["default"] = _file_name("ses")
                if any(str(f.get("vcodec")).startswith(("vp8", "vp08", "theora")) for v in videos for f in v.get("requested_formats") or []):
                    ydl.params["merge_output_format"] = "mkv"  # an .mp4 cannot hold these
                for v in videos:
                    result = ydl.process_ie_result(v, download=True)
                    self._check(job)
                    files += [f["filepath"] for f in result.get("requested_downloads") or [] if f.get("filepath")]
            break
        else:
            raise next((e for e in errors if _is_network(e)), errors[0])
        if not files or not Path(files[0]).exists():
            raise yt_dlp.utils.DownloadError("The file was not written")
        job.file = files[0]
        job.size = sum(Path(f).stat().st_size for f in files if Path(f).exists())


def _same(a: Job, b: Job) -> bool:
    def key(j: Job):
        # Addresses of streams carry a new signature every time.
        return j.url, j.quality, j.folder, j.media[0].split("?")[0] if j.media and (j.only or not _known_site(j.url)) else ""

    return key(a) == key(b)


def _known_site(url: str) -> bool:
    """True if yt-dlp has special knowledge of this link."""
    return any(ie.suitable(url) and ie.IE_NAME != "generic" for ie in yt_dlp.extractor.gen_extractor_classes())


def _flat(info: dict | None) -> list[dict]:
    if not info:
        return []
    if "entries" not in info:
        return [info]
    return [v for e in info["entries"] or [] for v in _flat(e)]


def _file_name(label: str) -> str:
    return f"%(title).120B ({label}) [%(id).40B].%(ext)s"


def _short(url: str) -> str:
    """A short name for a link. Signatures after the question mark change, except on pages that name the video there."""
    parts = urlsplit(url)
    media = re.search(r"\.(m3u8|mpd|mp4|m4v|webm|mov|mkv|mp3|m4a|ogg|flv)$", parts.path, re.I)
    return hashlib.sha256((parts.netloc + parts.path + ("" if media else "?" + parts.query)).encode()).hexdigest()[:10]


def _only_sound(info: dict) -> bool:
    return all(f.get("vcodec") == "none" for f in info.get("requested_formats") or [info])


def _cookie(c: dict) -> http.cookiejar.Cookie:
    dot = c["domain"].startswith(".")
    return http.cookiejar.Cookie(0, c["name"], c["value"], None, False, c["domain"], dot, dot, c["path"], True, c["secure"], None, False, None, None, {})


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
    (r"too many videos on this page", "Bu sayfada çok fazla video var. İstediğin videoyu açıp onun linkini gönder."),
    (r"Unsupported URL", "Bu sayfada indirilebilir video bulunamadı. Videoyu Chrome'da başlatıp üstündeki İndir düğmesini dene."),
    (r"Cloudflare|impersonat", "Site programı içeri almadı. Videoyu Chrome'da başlatıp üstündeki İndir düğmesini dene."),
    (r"unable to obtain file audio codec", "Bu videoda ses yok."),
    (r"\bDRM\b", "Bu video kopya korumalı, indirilemez."),
    (r"password", "Bu video parola istiyor."),
    (r"not a bot|confirm you.re not", "Site şu an doğrulama istiyor. Biraz bekleyip tekrar dene."),
    (r"confirm your age|age.restricted|NSFW|inappropriate", "Bu video yaş sınırlı, giriş yapmadan indirilemiyor."),
    (r"private video|is private|protected (video|tweet|post|account)|friends.only", "Bu video gizli."),
    (r"members.only|join this channel|\bpremium\b|\bpurchase|\brent(al|ed)?\b|subscri(be|ption)", "Bu video sadece üyelere ya da ücretli."),
    (r"live event|is live|premieres in|will begin", "Canlı yayın indirilemez, yayın bitince dene."),
    (r"no video could be found|there.s no video", "Burada indirilebilir video yok."),
    (r"not available (in|from) your (country|location|region)|\bgeo.?(restrict|block)", "Bu video bulunduğun ülkede açık değil."),
    (r"unavailable|removed|does not exist|not found|\b404\b|\b410\b|suspended", "Video bulunamadı ya da silinmiş."),
    (r"No space left|\[Errno 28\]", "Diskte yer kalmadı."),
    (r"Permission denied|\[Errno 13\]|Access is denied", "Bu klasöre yazılamıyor, başka klasör seç."),
    (r"HTTP Error 40[13]|Unauthorized|Forbidden", "Site bu videoyu vermedi. Sayfayı yenileyip videoyu Chrome'daki İndir düğmesiyle yeniden gönder."),
    (r"log ?in|logged.?in|registered users|sign in|authenticat|cookies", "Bu video giriş istiyor. Eklentinin ayarlarından \"Girişimi kullan\"ı açıp videoyu Chrome'dan gönder."),
]


def explain(ex: BaseException) -> str:
    text = re.sub(r"^(ERROR: )?(\[[^\]]+\] )?", "", str(ex)).strip()
    text = re.sub(r"\bUse --.*", "", text, flags=re.S)  # advice for the command line; its words are not the reason
    text = re.sub(r"https?://\S+", "", text)  # an address may contain any word
    for pattern, message in MESSAGES:
        if re.search(pattern, text, re.I):
            return message
    if _is_network(ex):
        return "Site cevap vermiyor. Biraz sonra devam ettir."
    return "İndirilemedi. Ayarlar'dan indirme motorunu güncellemeyi dene. (" + text.split("\n")[0][:160] + ")"
