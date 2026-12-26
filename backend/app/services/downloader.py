"""Run yt-dlp continuation over an already validated HTTP response."""

from contextlib import closing

from yt_dlp import YoutubeDL
from yt_dlp.downloader.http import HttpFD

from app.core.config import env, limit
from app.providers.media import Problem, Quiet


def download(response, path, offset, progress, blocks):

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
        def sanitize_open(self, *args, **kwargs):
            stream, name = super().sanitize_open(*args, **kwargs)
            self.output = stream
            return stream, name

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

    with closing(blocks), Checked(settings, auto_init=False) as dl:
        fd = Partial(dl, settings)
        fd.add_progress_hook(progress)
        try:
            if not fd.real_download(
                str(path),
                {
                    "url": str(response.url),
                    "id": path.stem,
                    "title": "media",
                    "ext": "mp4",
                },
            ):
                raise Problem("Retrieval failed.")
        finally:
            # Close and flush immediately if a hook or transport stops the loop.
            if getattr(fd, "output", None) is not None:
                fd.output.close()
