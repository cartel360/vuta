"""Persist independent ranges in a private staging file under the job lock."""

import hashlib
import json
import os
import random
import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import delete

from app.core.config import Session, env, limit
from app.models.job import Chunk
from app.providers import media
from app.providers.media import Problem, Temporary
from app.repositories import chunks
from app.repositories.jobs import change
from app.services.ranges import BLOCK, SPAN, validator
from app.services.storage import space


class Stop(Exception):
    """Cooperative pause or cancellation."""


class Unsupported(Exception):
    """The origin requires a single, continuous transfer."""


class ChunkInterrupted(Temporary):
    """Carry the inline retry count into the worker retry budget."""

    def __init__(self, retries_used):
        super().__init__("Network interrupted.")
        self.retries_used = retries_used


def version(job, fmt, url, total):
    """Use a Google media revision only with the exact selected representation."""
    if job.media.get("platform") != "YouTube" or not fmt.get("media_id"):
        return None
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(
        ".googlevideo.com"
    ):
        return None
    fields = parse_qs(parsed.query)
    stamp = fields.get("lmt", [])
    if (
        len(stamp) != 1
        or not stamp[0].isdigit()
        or fields.get("clen") != [str(total)]
        or fields.get("itag") != [str(fmt["format_id"])]
    ):
        return None
    return stamp[0]


def identity(job, fmt, url, total, tag):
    revision = version(job, fmt, url, total)
    if not tag and not revision:
        raise Unsupported()
    # Do not persist signed URLs or send provider revision strings as If-Range.
    key = [
        job.source,
        fmt.get("media_id"),
        fmt["format_id"],
        fmt.get("vcodec"),
        fmt.get("acodec"),
        fmt.get("ext"),
        total,
        revision,
    ]
    if job.media.get("platform") == "Direct":
        key.append(url)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def read(pool, job, fmt, start, total, tag, expected, stop):
    end = min(start + SPAN, total) - 1
    with media.stream(
        fmt["url"], start, tag, fmt.get("http_headers"), end=end, pool=pool
    ) as r:
        if r.status_code != 206:
            raise Unsupported()
        if r.headers.get("content-range") != f"bytes {start}-{end}/{total}":
            raise Problem("Source range changed. Retry to restart.")
        actual = validator(r.headers)
        if expected and tag != actual:
            raise Problem("Source changed. Retry to restart.")
        fingerprint = identity(job, fmt, str(r.url), total, actual)
        if expected and expected != fingerprint:
            raise Problem("Source version changed. Retry to restart.")
        data = bytearray()
        for block in r.iter_bytes(BLOCK):
            if stop.is_set():
                raise Stop()
            if len(data) + len(block) > end - start + 1:
                raise Problem("Unexpected range length.")
            data.extend(block)
        if len(data) != end - start + 1:
            raise Temporary()
        return data, actual, fingerprint


def verified(key, track, fd, total):
    """Check local bytes only. A sparse hole or damaged chunk is scheduled again."""
    rows = chunks.records(key, track)
    saved = set()
    tag = fingerprint = None
    bad = []
    for row in rows:
        if row.total != total or (
            fingerprint and (row.identity != fingerprint or row.validator != tag)
        ):
            raise Problem("Source version changed. Retry to restart.")
        tag, fingerprint = row.validator, row.identity
        if (
            row.start < 0
            or row.start >= total
            or row.start % SPAN
            or row.length != min(SPAN, total - row.start)
            or hashlib.sha256(os.pread(fd, row.length, row.start)).hexdigest()
            != row.checksum
        ):
            bad.append(row.start)
        else:
            saved.add(row.start)
    if bad:
        with Session.begin() as db:
            db.execute(
                delete(Chunk).where(
                    Chunk.job_id == key, Chunk.track == track, Chunk.start.in_(bad)
                )
            )
    return saved, tag, fingerprint


def store(fd, key, track, start, total, data, tag, fingerprint):
    if os.pwrite(fd, data, start) != len(data):
        raise Problem("Could not write the complete chunk. Check storage.")
    os.fsync(fd)
    row = Chunk(
        job_id=key,
        track=track,
        start=start,
        length=len(data),
        total=total,
        validator=tag,
        identity=fingerprint,
        checksum=hashlib.sha256(data).hexdigest(),
    )
    with Session.begin() as db:
        db.add(row)


def transfer(job, path, fmt, completed, remaining):
    """Return False only when the legacy streaming path can start safely."""
    track = (
        "main" if not job.media.get("audio_id") else ("audio" if completed else "video")
    )
    staging = chunks.spool(job.id, track)
    total = fmt.get("filesize") or (
        job.size if track == "main" and not job.media["convert"] else None
    )
    if path.exists():
        # Crash after atomic promotion but before deleting the checkpoint rows.
        if chunks.records(job.id, track):
            chunks.clear(job.id, track)
        return False
    if not total or total < SPAN or not fmt.get("format_id"):
        if staging.exists():
            raise Problem("Track metadata changed. Retry to restart.")
        return False
    full = completed + total + remaining if remaining is not None else None
    if limit and completed + total + (remaining or 0) > limit:
        raise Problem("File too large.")
    with staging.open("r+b" if staging.exists() else "w+b") as file:
        fd = file.fileno()
        saved, tag, fingerprint = verified(job.id, track, fd, total)
        done = sum(min(SPAN, total - n) for n in saved)
        missing = total - done
        if not space(missing + (remaining or 0)):
            raise Problem("Not enough temporary storage for this download.")
        todo = deque(n for n in range(0, total, SPAN) if n not in saved)
        base = done
        began = time.monotonic()
        rate = int(env("RATE_BYTES", "0"))
        cap = (
            1
            if rate or env("PARALLEL_RANGES", "1") != "1"
            else max(1, min(6, int(env("CHUNK_CONNECTIONS", "3"))))
        )
        window = 1
        successes = 0
        retries = {}
        refreshed = False

        def checkpoint():
            if not change(
                job.id,
                ["DOWNLOADING"],
                "DOWNLOADING",
                done=completed + done,
                size=full,
                validator=tag,
                speed=(done - base) / max(0.01, time.monotonic() - began),
                error=None,
            ):
                raise Stop()

        def pause_for(seconds):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                time.sleep(min(0.4, max(0, until - time.monotonic())))
                checkpoint()

        checkpoint()
        while todo:
            stop = threading.Event()
            expired = False
            pending = {}
            with (
                media.http_client() as client,
                ThreadPoolExecutor(max_workers=cap) as executor,
            ):
                try:
                    while todo or pending:
                        while todo and len(pending) < window:
                            n = todo.popleft()
                            pending[
                                executor.submit(
                                    read,
                                    client,
                                    job,
                                    fmt,
                                    n,
                                    total,
                                    tag,
                                    fingerprint,
                                    stop,
                                )
                            ] = n
                        finished, _ = wait(
                            pending, timeout=0.4, return_when=FIRST_COMPLETED
                        )
                        if not finished:
                            checkpoint()
                        for future in finished:
                            n = pending.pop(future)
                            try:
                                data, tag, fingerprint = future.result()
                            except Unsupported:
                                if saved or done:
                                    raise Problem(
                                        "Cannot validate saved chunks. Retry to restart."
                                    ) from None
                                staging.unlink(missing_ok=True)
                                return False
                            except media.ExpiredURL:
                                if refreshed or job.media["platform"] == "Direct":
                                    raise Problem(
                                        "Source access expired or is restricted. Inspect the link again."
                                    ) from None
                                todo.appendleft(n)
                                todo.extendleft(pending.values())
                                expired = True
                                break
                            except Temporary, httpx.TransportError:
                                count = retries.get(n, 0)
                                # Reserve retries for a fresh connection and provider URL.
                                if count or job.attempts or job.retries < 2:
                                    raise ChunkInterrupted(count) from None
                                retries[n] = count + 1
                                window = max(1, window // 2)
                                successes = 0
                                todo.appendleft(n)
                                pause_for(2**count + random.random())
                                continue
                            if not space(len(data)):
                                raise Problem(
                                    "Temporary storage full. Free space and resume."
                                )
                            store(fd, job.id, track, n, total, data, tag, fingerprint)
                            done += len(data)
                            successes += 1
                            if successes >= window:
                                window = min(window + 1, cap)
                                successes = 0
                            checkpoint()
                            if rate:
                                pause_for(
                                    (done - base) / rate - (time.monotonic() - began)
                                )
                        if expired:
                            break
                finally:
                    stop.set()
            if expired:
                fresh = media.provider.resolve(job)
                fmt = fresh["sound"] if track == "audio" else fresh
                if fmt.get("filesize") != total:
                    raise Problem("Source size changed. Retry to restart.")
                refreshed = True
                window = 1
        if done != total:
            raise Temporary()
        file.truncate(total)
        os.fsync(fd)
    staging.replace(path)
    chunks.clear(job.id, track)
    return True
