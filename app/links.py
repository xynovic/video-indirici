"""Recognises the supported links and brings them to one standard form."""

import re
from urllib.parse import parse_qs, urlsplit

YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
X = {"x.com", "www.x.com", "mobile.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}


class BadLink(ValueError):
    pass


def clean(url: str) -> str:
    """Returns the standard link of one video, or raises BadLink with a message for the user."""
    url = (url or "").strip()
    if not url:
        raise BadLink("Önce bir link yapıştır.")
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise BadLink("Bu bir link değil.") from None
    if parts.scheme not in ("http", "https"):
        raise BadLink("Bu bir link değil.")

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

    raise BadLink("Şimdilik sadece YouTube ve Twitter/X linkleri destekleniyor.")
