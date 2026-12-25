"""Loopback-only test application. Stub upstream media, exercise the real queue."""

import hashlib
import os
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

import httpx
import uvicorn
from celery.contrib.testing.worker import start_worker


def main():
    with tempfile.TemporaryDirectory() as directory:
        os.environ.update(
            STORAGE=directory,
            DATABASE_URL="sqlite:///" + directory + "/test.db",
            DIRECT_HOSTS="media.example",
            PLATFORMS="",
            REDIS_URL=os.getenv("TEST_REDIS", "redis://127.0.0.1:16389/14"),
            ORIGIN="http://127.0.0.1:5197",
        )
        from app.api.main import app
        from app.core.config import engine, queue
        from app.models.job import Base
        from app.providers import media
        from app.workers import jobs

        Base.metadata.create_all(engine)
        path = Path(directory) / "original.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=640x360:d=14",
                "-c:v",
                "mpeg4",
                "-q:v",
                "3",
                str(path),
            ],
            check=True,
        )
        content = path.read_bytes()
        validator = '"' + hashlib.sha256(content).hexdigest() + '"'

        class Blocks(httpx.SyncByteStream):
            def __init__(self, offset):
                self.offset = offset

            def __iter__(self):
                for start in range(self.offset, len(content), 65536):
                    time.sleep(0.09)
                    yield content[start : start + 65536]

        @contextmanager
        def sample(url, offset=0, tag=None, headers=None):
            assert url == "https://media.example/test.mp4"
            assert not offset or tag == validator
            h = {
                "content-type": "video/mp4",
                "etag": validator,
                "content-length": str(len(content) - offset),
            }
            if offset:
                h["content-range"] = f"bytes {offset}-{len(content) - 1}/{len(content)}"
            with closing(
                httpx.Response(
                    206 if offset else 200,
                    request=httpx.Request("GET", url),
                    stream=Blocks(offset),
                    headers=h,
                )
            ) as response:
                yield response

        media.stream = jobs.stream = sample

        @app.get("/api/test-checksum")
        def checksum():
            return {"sha256": validator.strip('"')}

        with start_worker(queue, pool="solo", perform_ping_check=False):
            uvicorn.run(app, host="127.0.0.1", port=8197, access_log=False)


if __name__ == "__main__":
    main()
