"""Checks links and brings those of well-known sites to one standard form."""

import ipaddress
import re
from urllib.parse import parse_qs, urlsplit, urlunsplit

YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"}
X = {"x.com", "www.x.com", "mobile.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
MAX_LINK = 6000
MAX_MEDIA = 12


class BadLink(ValueError):
    pass


def web(url) -> str:
    """Any link to a page on the internet; not to this computer or the home network."""
    url = url.strip() if isinstance(url, str) else ""
    if not url:
        raise BadLink("Önce bir link yapıştır.")
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        parts.port  # raises ValueError for nonsense
    except ValueError:
        raise BadLink("Bu bir link değil.") from None
    if parts.scheme.lower() not in ("http", "https") or len(url) > MAX_LINK or re.search(r"[\s\x00-\x1f\x7f]", url):
        raise BadLink("Bu bir link değil.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # Other spellings of an IP address (2130706433, 0x7f.1) have a last part that starts with a digit; real names never do.
        if "." not in host or not re.match(r"[^\W\d]", host.rsplit(".", 1)[1]):
            raise BadLink("Bu bir link değil.") from None
        if host.endswith((".localhost", ".local", ".lan", ".internal", ".home.arpa", ".fritz.box")):
            raise BadLink("Bu adres internette değil.") from None
    else:
        if not address.is_global:
            raise BadLink("Bu adres internette değil.")
    # yt-dlp reads orders for itself from this part of a link; a web page must not be able to give any.
    fragment = "" if "__youtubedl_smuggle" in parts.fragment else parts.fragment
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path, parts.query, fragment))


def clean(url) -> str:
    """Returns the link of a page or video, or raises BadLink with a message for the user."""
    url = web(url)
    parts = urlsplit(url)
    host = parts.hostname.lower().rstrip(".")

    if host == "youtu.be" or host in YOUTUBE:
        if host == "youtu.be":
            video = parts.path.strip("/").split("/")[0]
        elif parts.path.rstrip("/") == "/watch":
            video = parse_qs(parts.query).get("v", [""])[0]
        else:
            m = re.match(r"/(?:shorts|live|embed)/([^/]+)", parts.path)
            video = m.group(1) if m else ""
        if not re.fullmatch(r"[\w-]{11}", video, re.ASCII):
            raise BadLink("Bu link tek bir YouTube videosu değil. Videoyu açıp onun linkini kopyala.")
        return f"https://www.youtube.com/watch?v={video}"

    if host in X:
        m = re.match(r"/(?:i/(?:web/)?|(\w{1,20})/)status/(\d{1,25})", parts.path, re.ASCII)
        if not m:
            raise BadLink("Bu link tek bir gönderi değil. Videolu gönderiyi açıp onun linkini kopyala.")
        return f"https://x.com/{m.group(1) or 'i'}/status/{m.group(2)}"

    return url


def _text(value, limit: int) -> str:
    return "".join(c for c in value if c.isprintable())[:limit].strip() if isinstance(value, str) else ""


def details(data: dict) -> dict:
    """What the extension saw on the page besides its link. Everything here comes from the web, so nothing is trusted."""
    media = []
    for m in data.get("media") if isinstance(data.get("media"), list) else []:
        try:
            m = web(m)
        except BadLink:
            continue
        if m not in media:
            media.append(m)
    try:
        frame = clean(data["frame"]) if data.get("frame") else ""
    except BadLink:
        frame = ""
    length = data.get("length")
    cookies = []
    for c in data.get("cookies") if isinstance(data.get("cookies"), list) else []:
        if isinstance(c, dict) and all(isinstance(c.get(k), str) and c[k].isprintable() for k in ("name", "value", "domain", "path")) and c["domain"].strip("."):
            cookies.append({"name": c["name"], "value": c["value"], "domain": c["domain"], "path": c["path"], "secure": c.get("secure") is not False})
    return {
        "frame": frame,
        "media": media[:MAX_MEDIA],
        "hint": _text(data.get("title"), 200),
        "agent": _text(data.get("agent"), 400),
        "length": float(length) if isinstance(length, (int, float)) and not isinstance(length, bool) and 0 < length < 1e6 else 0.0,
        "cookies": cookies[:300],
        "only": data.get("only") is True and bool(media),
    }
