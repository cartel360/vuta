import contextlib
import ipaddress
import re
import socket
import threading
from email.message import Message
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import httpx
from yt_dlp import YoutubeDL

from app.core.config import env, limit

domains = {
    "YouTube": ("youtube.com", "youtu.be"),
    "TikTok": ("tiktok.com",),
    "X": ("twitter.com", "x.com"),
}


def configured_sources():
    def names(setting):
        for value in env(setting, "").split(","):
            name = value.strip(" \r\n\t\u200b\ufeff").lower()
            if name:
                yield name

    enabled = set(names("PLATFORMS"))
    return {
        "enabled": [name for name in domains if name.lower() in enabled],
        "direct": list(names("DIRECT_HOSTS")),
    }


class Problem(ValueError):
    pass


class Temporary(Exception):
    pass


def host(url):
    try:
        p = urlsplit(url)
        if (
            p.scheme == "https"
            and p.hostname
            and p.netloc.lower() in (p.hostname, p.hostname + ":443")
            and re.fullmatch(r"[a-z0-9.-]+", p.hostname)
            and not re.search(r"[\\\s\x00-\x1f]", url)
        ):
            return p.hostname
    except ValueError:
        pass
    raise Problem("Use a public HTTPS link without credentials or a custom port.")


def detect(url):
    name = host(url)
    for platform, sites in domains.items():
        if any(name == site or name.endswith("." + site) for site in sites):
            if platform in configured_sources()["enabled"]:
                return platform
            raise Problem("This platform is disabled by the operator.")
    if name in configured_sources()["direct"]:
        return "Direct"
    raise Problem("Unsupported source. Use a link from an approved host.")


def public(address):
    ip = ipaddress.ip_address(address)
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or (
            ip.version == 6
            and (
                ip.ipv4_mapped
                or ip.sixtofour
                or ip.teredo
                or ip in ipaddress.ip_network("64:ff9b::/96")
            )
        )
    ):
        raise Problem("Private or reserved destination blocked.")


@contextlib.contextmanager
def guarded():
    # Only in isolated, single-task prefork children. Filter actual connection results.
    if env("EGRESS_PROXY"):
        yield
        return
    resolve = socket.getaddrinfo

    def checked(name, port, *args, **kw):
        rows = resolve(name, port, *args, **kw)
        for row in rows:
            public(row[4][0])
        return rows

    socket.getaddrinfo = checked
    try:
        yield
    finally:
        socket.getaddrinfo = resolve


class ExpiredURL(Exception):
    """Re-inspect the same public source once after a temporary link expires."""


_connect = threading.Lock()


def http_client():
    return httpx.Client(
        timeout=httpx.Timeout(45, connect=12),
        trust_env=False,
        proxy=env("EGRESS_PROXY"),
    )


@contextlib.contextmanager
def stream(url, offset=0, tag=None, headers=None, *, end=None, pool=None):
    h = {
        k: v
        for k, v in (headers or {}).items()
        if k.lower() in ("user-agent", "referer", "origin")
    }
    h["Accept-Encoding"] = "identity"
    if offset or end is not None:
        h["Range"] = f"bytes={offset}-{end if end is not None else ''}"
        if tag:
            h["If-Range"] = tag
    with contextlib.nullcontext(pool) if pool is not None else http_client() as client:
        for _ in range(5):
            host(url)
            with _connect, guarded():
                r = client.send(
                    client.build_request("GET", url, headers=h), stream=True
                )
            with contextlib.closing(r):
                if r.is_redirect:
                    url = urljoin(url, r.headers["location"])
                    continue
                if end is not None and r.status_code in (403, 410):
                    raise ExpiredURL()
                if r.status_code >= 500 or r.status_code in (408, 429):
                    raise Temporary()
                if (
                    r.status_code
                    not in ((200, 206) if offset or end is not None else (200,))
                    or r.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise Problem(
                        "Cannot resume safely. Retry to restart."
                        if offset
                        else "Media unavailable or restricted. Check permissions."
                    )
                r.extensions["vuta_client"] = client
                yield r
                return
    raise Problem("Too many redirects.")


def length(r):
    n = int(r.headers["content-length"]) if "content-length" in r.headers else None
    if limit and n and n > limit:
        raise Problem("File exceeds server size limit.")
    return n


class Quiet:
    def debug(self, *args, **kw):
        pass

    warning = error = debug


class DirectSource:
    def metadata(self, url):
        with stream(url) as r:
            ext = {
                "video/mp4": "mp4",
                "video/webm": "webm",
                "audio/mp4": "m4a",
                "audio/x-m4a": "m4a",
                "audio/mpeg": "mp3",
                "audio/webm": "webm",
            }.get(r.headers.get("content-type", "").split(";")[0])
            if not ext:
                raise Problem("Expected a direct MP4, WebM, M4A or MP3 media link.")
            disposition = Message()
            disposition["Content-Disposition"] = r.headers.get(
                "content-disposition", ""
            )
            name = (disposition.get_filename() or "").replace("\\", "/").split("/")[-1]
            return {
                "title": name or unquote(urlsplit(url).path.split("/")[-1]) or "Media",
                "formats": [
                    {
                        "format_id": "direct",
                        "url": url,
                        "ext": ext,
                        "filesize": length(r),
                        "vcodec": "none"
                        if r.headers["content-type"].startswith("audio")
                        else "unknown",
                    }
                ],
            }


def youtube_video_url(url: str) -> str:
    """Select only the requested video, even when shared from a playlist or Mix."""
    name = host(url)
    parts = urlsplit(url)
    path = parts.path.strip("/").split("/")
    if name in ("youtu.be", "www.youtu.be") and len(path) == 1:
        video = path[0]
    elif name == "youtube.com" or name.endswith(".youtube.com"):
        if path == ["watch"]:
            ids = parse_qs(parts.query).get("v", [])
            video = ids[0] if len(ids) == 1 else ""
        elif len(path) == 2 and path[0] in ("shorts", "live", "embed", "v"):
            video = path[1]
        else:
            video = ""
    else:
        video = ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        raise Problem(
            "Paste a single YouTube video link. Playlists and channel links are unsupported."
        )
    return f"https://www.youtube.com/watch?v={video}"


class PlatformSource:
    def __init__(self, extractor):
        self.extractor = extractor

    def metadata(self, url):
        if self.extractor == "youtube":
            url = youtube_video_url(url)
        try:
            with (
                guarded(),
                YoutubeDL(
                    {
                        "logger": Quiet(),
                        "proxy": env("EGRESS_PROXY", ""),
                        "quiet": True,
                        "noplaylist": True,
                        "playlistend": 1,
                        "socket_timeout": 12,
                        "retries": 0,
                        "extractor_retries": 0,
                        "allowed_extractors": [self.extractor],
                        "cachedir": False,
                    }
                ) as dl,
            ):
                return dl.extract_info(url, download=False)
        except Exception:
            raise Problem(
                "Cannot inspect this public link. Check availability and platform permissions."
            ) from None


sources = {
    "Direct": DirectSource(),
    "YouTube": PlatformSource("youtube"),
    "TikTok": PlatformSource("tiktok"),
    "X": PlatformSource("twitter"),
}


class Provider:
    def inspect(self, url):
        platform = detect(url)
        info = sources[platform].metadata(url)
        if (
            not info
            or info.get("has_drm")
            or info.get("_type") in ("playlist", "multi_video")
            or info.get("is_live")
            or info.get("availability")
            not in (
                None,
                "public",
                "unlisted",
            )
        ):
            raise Problem("Restricted or live media is unsupported.")
        duration = info.get("duration")
        if duration and duration > int(env("MAX_SECONDS", "7200")):
            raise Problem("Media exceeds the duration limit.")
        thumb = info.get("thumbnail") or ""
        common = {
            "platform": platform,
            "title": str(info.get("title") or "Media")[:300],
            "creator": info.get("uploader"),
            "duration": duration,
            "thumbnail": thumb
            if thumb.startswith("https://") and "?" not in thumb
            else None,
        }
        choices = []
        tracks = []
        audio_tracks = []
        for f in info.get("formats") or []:
            f = {**f, "media_id": info.get("id")}
            if (
                f.get("has_drm")
                or f.get("ext") not in ("mp4", "webm", "mp3", "m4a")
                or f.get("protocol", "https") != "https"
                or not f.get("url", "").startswith("https://")
                or (limit and (f.get("filesize") or 0) > limit)
            ):
                continue
            if f.get("acodec") == "none":
                if (
                    platform == "YouTube"
                    and f.get("height")
                    and f.get("vcodec") not in (None, "none")
                ):
                    tracks.append(f)
                continue
            audio = f.get("vcodec") == "none"
            if audio:
                audio_tracks.append(f)
            option = dict(
                **common,
                format_id=f["format_id"],
                ext=f["ext"],
                height=f.get("height"),
                audio=audio,
                size=f.get("filesize"),
                convert=False,
            )
            choices.append((option, f))
            if audio and f["ext"] != "mp3":
                choices.append((dict(option, convert=True, ext="mp3", size=None), f))
        # One compatible pair per container/resolution. Prefer H.264 for MP4 playback.
        paired = {}
        for video in tracks:
            container = video["ext"]
            audio_ext = {"mp4": "m4a", "webm": "webm"}.get(container)
            if not audio_ext:
                continue
            for sound in audio_tracks:
                if sound["ext"] != audio_ext:
                    continue
                vsize, asize = video.get("filesize"), sound.get("filesize")
                total = vsize + asize if vsize and asize else None
                if limit and total and total > limit:
                    continue
                key = (container, video["height"])
                score = (
                    video["vcodec"].startswith("avc"),
                    sound.get("language_preference") or 0,
                    sound.get("abr") or 0,
                    video.get("tbr") or 0,
                )
                if key in paired and paired[key][0] >= score:
                    continue
                option = dict(
                    **common,
                    format_id=video["format_id"],
                    audio_id=sound["format_id"],
                    height=video["height"],
                    ext=container,
                    audio=False,
                    convert=False,
                    size=total,
                )
                paired[key] = (score, option, {**video, "sound": sound})
        choices.extend((m, f) for _, m, f in paired.values())
        choices.sort(key=lambda pair: (pair[0]["audio"], -(pair[0]["height"] or 0)))
        if not choices:
            raise Problem("No permitted progressive formats within server limits.")
        return choices[:200]

    def resolve(self, job):
        for m, f in self.inspect(job.source):
            if all(
                m.get(k) == job.media.get(k)
                for k in ("format_id", "height", "ext", "convert", "audio_id")
            ):
                return f
        raise Problem("Format no longer available. Inspect again.")


provider = Provider()
