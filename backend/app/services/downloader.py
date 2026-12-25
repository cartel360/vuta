"""Run yt-dlp continuation over an already validated HTTP response."""

from yt_dlp import YoutubeDL
from yt_dlp.downloader.http import HttpFD

from app.core.config import env, limit
from app.providers.media import Problem, Quiet


def download(response, path, offset, progress):
    blocks = response.iter_bytes(65536)

    class Body:
        headers = response.headers

        def read(self, _):
            return next(blocks, b"")

        def close(self):
            pass

    class Checked(YoutubeDL):
        def urlopen(self, request):
            expected = f"bytes={offset}-" if offset else None
            if request.headers.get("Range") != expected:
                raise Problem("Partial file changed. Retry from start.")
            return Body()

    class Partial(HttpFD):
        def temp_name(self, filename):
            return str(path)

        def undo_temp_name(self, filename):
            return str(path)

    settings = {
        "quiet": True,
        "noprogress": True,
        "logger": Quiet(),
        "continuedl": True,
        "retries": 0,
        **({"max_filesize": limit} if limit else {}),
        "ratelimit": int(env("RATE_BYTES", "0")) or None,
        "buffersize": 65536,
        "noresizebuffer": True,
        "updatetime": False,
    }
    with Checked(settings, auto_init=False) as dl:
        fd = Partial(dl, settings)
        fd.add_progress_hook(progress)
        target = path
        if not fd.real_download(
            str(target),
            {"url": str(response.url), "id": path.stem, "title": "media", "ext": "mp4"},
        ):
            raise Problem("Retrieval failed.")
