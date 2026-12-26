import fcntl
import shutil
from contextlib import contextmanager, suppress

from app.core.config import env, root


@contextmanager
def lock(key, shared=False):
    with (root / (key + ".lock")).open("a") as file:
        try:
            fcntl.flock(
                file, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB
            )
        except BlockingIOError:
            yield False
            return
        yield True


def space(required=0):
    used = 0
    for path in root.iterdir():
        with suppress(FileNotFoundError):
            info = path.stat()
            used += info.st_blocks * 512 if ".chunks-" in path.name else info.st_size
    return shutil.disk_usage(
        root
    ).free > required + 100_000_000 and used + required < int(
        env("MAX_STORAGE", "20000000000")
    )
