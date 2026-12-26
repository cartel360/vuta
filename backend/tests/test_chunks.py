import hashlib
import threading
import time
from collections import Counter
from contextlib import contextmanager

import httpx
import pytest

from app.core.config import Session, engine, root
from app.models.job import Base, Job
from app.providers import media
from app.providers.media import Problem, Temporary
from app.repositories import chunks
from app.repositories.jobs import change
from app.services import chunks as engine_chunks
from app.services.chunks import Stop, transfer
from app.workers import jobs

SPAN = 64 * 1024
URL = "https://cdn.example/sample.mp4"


@pytest.fixture
def sample(monkeypatch):
    Base.metadata.create_all(engine)
    monkeypatch.setattr(engine_chunks, "SPAN", SPAN)
    monkeypatch.setenv("RATE_BYTES", "0")
    monkeypatch.setenv("PARALLEL_RANGES", "1")
    monkeypatch.setenv("CHUNK_CONNECTIONS", "3")
    data = bytes(range(256)) * ((SPAN // 256) * 8) + b"last-range"
    fmt = {
        "format_id": "18",
        "filesize": len(data),
        "url": URL,
        "ext": "mp4",
        "media_id": "fixture",
    }
    with Session.begin() as db:
        job = Job(
            owner="local",
            status="DOWNLOADING",
            source=URL,
            media={"convert": False, "platform": "Direct", "ext": fmt["ext"]},
            size=len(data),
            retries=1,
        )
        db.add(job)
    return job, root / (job.id + ".part"), fmt, data


def upstream(monkeypatch, content, callback=None, etag='"v1"', ranged=True):
    calls = []

    @contextmanager
    def mock(url, offset, tag, headers, *, end, pool):
        calls.append((url, offset, end))
        if callback:
            callback(url, offset, end)
        h = {"content-range": f"bytes {offset}-{end}/{len(content)}"}
        if etag:
            h["etag"] = etag
        yield httpx.Response(
            206 if ranged else 200,
            headers=h,
            content=content[offset : end + 1],
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(media, "stream", mock)
    return calls


def test_99_percent_and_local_corruption(sample, monkeypatch):
    j, path, f, data = sample
    j.retries = 0

    def fail_last(url, start, end):
        if end == len(data) - 1:
            raise Temporary()

    monkeypatch.setenv("CHUNK_CONNECTIONS", "1")
    upstream(monkeypatch, data, fail_last)
    with pytest.raises(Temporary):
        transfer(j, path, f, 0, 0)
    assert chunks.stored(j.id) == 8 * SPAN
    assert jobs.partial_size(j.id) == 8 * SPAN
    assert not path.exists()
    with Session() as db:
        resumed = db.get(Job, j.id)
        assert resumed.public()["progress"] > 99
    calls = upstream(monkeypatch, data)
    assert transfer(resumed, path, f, 0, 0)
    assert calls == [(URL, 8 * SPAN, len(data) - 1)]
    assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(data).digest()
    assert not chunks.records(j.id, "main")


def test_corrupted_chunk_only(sample, monkeypatch):
    j, path, f, data = sample
    j.retries = 0
    monkeypatch.setenv("CHUNK_CONNECTIONS", "1")

    def fail(url, start, end):
        if end == len(data) - 1:
            raise Temporary()

    upstream(monkeypatch, data, fail)
    with pytest.raises(Temporary):
        transfer(j, path, f, 0, 0)
    with chunks.spool(j.id, "main").open("r+b") as out:
        out.seek(2 * SPAN + 101)
        out.write(b"corrupt")
    calls = upstream(monkeypatch, data)
    assert transfer(j, path, f, 0, 0)
    assert [n for _, n, _ in calls] == [2 * SPAN, 8 * SPAN]
    assert path.read_bytes() == data


def test_single_chunk_retries_and_parallelism(sample, monkeypatch):
    j, path, f, data = sample
    j.retries = 2
    seen = Counter()
    active = peak = 0
    lock = threading.Lock()

    def flaky(url, start, end):
        nonlocal active, peak
        with lock:
            seen[start] += 1
            if start == SPAN and seen[start] == 1:
                raise httpx.ReadTimeout("fixture")
            active += 1
            peak = max(peak, active)
        time.sleep(0.02)
        with lock:
            active -= 1

    upstream(monkeypatch, data, flaky)
    assert transfer(j, path, f, 0, 0)
    assert 2 <= peak <= 3
    assert seen[SPAN] == 2 and sum(seen.values()) == 10
    assert path.read_bytes() == data


@pytest.mark.parametrize("changed", [False, True])
def test_refresh_with_version_and_no_etag(sample, monkeypatch, changed):
    j, path, f, data = sample
    j.media["platform"] = "YouTube"
    prefix = f"https://s.googlevideo.com/videoplayback?clen={len(data)}&itag=18"
    f["url"] = prefix + "&lmt=123&sig=old"
    fresh = {**f, "url": prefix + ("&lmt=456" if changed else "&lmt=123") + "&sig=new"}
    monkeypatch.setenv("CHUNK_CONNECTIONS", "1")
    monkeypatch.setattr(media.provider, "resolve", lambda _: fresh)

    def expire(url, start, end):
        if start == SPAN and url.endswith("old"):
            raise media.ExpiredURL()

    calls = upstream(monkeypatch, data, expire, etag=None)
    if changed:
        with pytest.raises(Problem, match="version changed"):
            transfer(j, path, f, 0, 0)
        assert chunks.stored(j.id) == SPAN
        assert not path.exists()
    else:
        assert transfer(j, path, f, 0, 0)
        assert path.read_bytes() == data
    assert calls[2] == (fresh["url"], SPAN, 2 * SPAN - 1)
    assert sum(start == 0 for _, start, _ in calls) == 1


def test_pause_and_cleanup(sample, monkeypatch):
    j, path, f, data = sample

    def pause(url, start, end):
        if start == 0:
            change(j.id, ["DOWNLOADING"], "PAUSING")

    upstream(monkeypatch, data, pause)
    with pytest.raises(Stop):
        transfer(j, path, f, 0, 0)
    assert chunks.stored(j.id) == SPAN
    change(j.id, ["PAUSING"], "CANCELLED")
    jobs.maintain()
    assert not chunks.stored(j.id) and not chunks.spool(j.id, "main").exists()


@pytest.mark.parametrize("ranged", [True, False])
def test_unvalidated_source_falls_back(sample, monkeypatch, ranged):
    j, path, f, data = sample
    upstream(monkeypatch, data, etag=None, ranged=ranged)
    assert not transfer(j, path, f, 0, 0)
    assert not chunks.records(j.id, "main")
    assert not chunks.spool(j.id, "main").exists()


def test_http_ranges_reject_changed_validator(sample, monkeypatch):
    job, path, fmt, data = sample
    monkeypatch.setenv("CHUNK_CONNECTIONS", "1")

    def respond(request):
        start = 0 if "if-range" not in request.headers else SPAN
        if start:
            assert request.headers["if-range"] == '"first"'
        end = start + SPAN - 1
        assert request.headers["range"] == f"bytes={start}-{end}"
        return httpx.Response(
            206,
            headers={
                "Content-Range": f"bytes {start}-{end}/{len(data)}",
                "ETag": '"second"' if start else '"first"',
            },
            content=data[start : end + 1],
        )

    monkeypatch.setattr(
        media,
        "http_client",
        lambda: httpx.Client(transport=httpx.MockTransport(respond)),
    )
    with pytest.raises(Problem, match="Source changed"):
        transfer(job, path, fmt, 0, 0)
    assert chunks.stored(job.id) == SPAN
    assert not path.exists()


def test_worker_auto_resumes_last_chunk(sample, monkeypatch):
    j, path, fmt, data = sample
    change(j.id, ["DOWNLOADING"], "QUEUED", owner="worker-" + j.id)
    monkeypatch.setenv("CHUNK_CONNECTIONS", "1")
    monkeypatch.setattr(media.provider, "resolve", lambda _: fmt)
    monkeypatch.setattr(jobs, "process", lambda _, src, dest: src.replace(dest))
    scheduled = []
    monkeypatch.setattr(jobs.run, "apply_async", lambda **kw: scheduled.append(kw))

    def interrupt(url, start, end):
        if end == len(data) - 1:
            raise Temporary()

    upstream(monkeypatch, data, interrupt)
    jobs.run(j.id)
    assert scheduled[0]["args"] == [j.id]
    assert scheduled[0]["countdown"] >= 2
    assert chunks.stored(j.id) == 8 * SPAN
    calls = upstream(monkeypatch, data)
    assert change(j.id, ["QUEUED"], "QUEUED", due=0)
    jobs.run(*scheduled[0]["args"])
    assert calls == [(URL, 8 * SPAN, len(data) - 1)]
    assert path.with_suffix(".media").read_bytes() == data
