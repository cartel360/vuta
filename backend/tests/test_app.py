import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.main import app, base
from app.core.config import Session, engine, root
from app.models.job import Base, Job
from app.providers.media import Problem, Temporary, detect, provider, public
from app.repositories.jobs import change
from app.workers import jobs

url = "https://media.example/fixture.mp4"
media = {
    "title": "Sample",
    "ext": "mp4",
    "platform": "Direct",
    "convert": False,
    "size": None,
}


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(jobs.run, "delay", lambda key: None)
    monkeypatch.setattr(jobs.run, "apply_async", lambda **kwargs: None)
    monkeypatch.setattr(
        jobs.inspect_media, "delay", lambda key: jobs.inspect_media(key)
    )
    monkeypatch.setattr(provider, "inspect", lambda url: [(media, {})])
    monkeypatch.setattr(provider, "resolve", lambda j: {"url": url})


def client():
    return TestClient(app, headers={"X-Vuta": "1"})


def create(c):
    t = c.post("/api/v1/media/inspect", json={"url": url, "authorized": True})
    assert t.status_code == 202, t.text
    r = c.post(base, json={"ticket": t.json()["ticket"], "choice": 0})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.parametrize(
    "link",
    [
        "file:///etc",
        "http://media.example",
        "https://youtube.com.evil.test",
        "https://x.com@127.0.0.1",
        "https://media.example:80",
        "https://x.com\\@evil.com",
    ],
)
def test_bad(link):
    with pytest.raises(Problem):
        detect(link)


@pytest.mark.parametrize(
    "ip",
    [
        "::1",
        "127.0.0.1",
        "169.254.169.254",
        "10.0.0.1",
        "::ffff:10.0.0.1",
        "192.0.2.8",
        "224.0.0.1",
    ],
)
def test_private(ip):
    with pytest.raises(Problem):
        public(ip)


def test_platforms():
    assert [
        detect("https://" + d)
        for d in ("x.com", "youtu.be", "www.tiktok.com", "media.example")
    ] == ["X", "YouTube", "TikTok", "Direct"]


def test_sessions():
    a, b = client(), client()
    key = create(a)
    path = base + "/" + key
    assert b.get(base).json() == []
    assert (
        b.get(path).status_code
        == b.delete(path).status_code
        == b.get(path + "/file").status_code
        == 404
    )
    assert b.post(path + "/cancel").status_code == 404
    assert TestClient(app).post(path + "/cancel").status_code == 403
    for action, state in [
        ("pause", "PAUSED"),
        ("pause", "PAUSED"),
        ("resume", "QUEUED"),
        ("cancel", "CANCELLED"),
        ("resume", "CANCELLED"),
    ]:
        assert a.post(path + "/" + action).json()["status"] == state


def test_ranges():
    c = client()
    key = create(c)
    (root / (key + ".media")).write_bytes(b"abcdef")
    change(key, ["QUEUED"], "READY", size=6, done=6)
    path = base + "/" + key + "/file"
    r = c.get(path)
    assert "Sample%20-%20Vuta.mp4" in r.headers["content-disposition"]
    assert r.headers["accept-ranges"] == "bytes"
    part = c.get(path, headers={"Range": "bytes=2-", "If-Range": r.headers["etag"]})
    assert (
        part.status_code == 206
        and part.content == b"cdef"
        and part.headers["content-range"] == "bytes 2-5/6"
    )
    assert c.get(path, headers={"Range": "bytes=6-"}).status_code == 416
    assert (
        c.get(path, headers={"Range": "bytes=2-", "If-Range": '"stale"'}).content
        == b"abcdef"
    )


def test_recovery_and_cleanup():
    key = create(client())
    with ThreadPoolExecutor(4) as pool:
        assert (
            sum(pool.map(lambda _: change(key, ["QUEUED"], "DOWNLOADING"), range(4)))
            == 1
        )
    jobs.maintain()
    with Session() as db:
        assert db.get(Job, key).status == "QUEUED"
    change(key, ["QUEUED"], "PAUSED", updated=time.time() - 90000)
    path = root / (key + ".part")
    path.write_bytes(b"abc")
    with jobs.lock(key):
        jobs.maintain()
    assert path.exists()
    jobs.maintain()
    assert not path.exists()


def test_retry(monkeypatch):
    key = create(client())

    def fail(j):
        raise Temporary()

    monkeypatch.setattr(provider, "resolve", fail)
    jobs.run(key)
    with Session() as db:
        j = db.get(Job, key)
        assert j.status == "QUEUED" and j.attempts == 1 and j.due > time.time()


def test_resumed_checksum(monkeypatch):
    c = client()
    key = create(c)
    path = root / (str(uuid4()) + ".mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=64x64:d=1",
            "-c:v",
            "mpeg4",
            str(path),
        ],
        check=True,
    )
    data = path.read_bytes()
    partial = root / (key + ".part")
    partial.write_bytes(data[:37])
    change(key, ["QUEUED"], "DOWNLOADING", done=37, size=len(data), validator='"abc"')
    jobs.maintain()

    @contextmanager
    def response(url, offset, tag, headers):
        assert offset == 37 and tag == '"abc"'
        yield httpx.Response(
            206,
            request=httpx.Request("GET", url),
            content=data[offset:],
            headers={
                "etag": tag,
                "content-range": f"bytes 37-{len(data) - 1}/{len(data)}",
            },
        )

    monkeypatch.setattr(jobs, "stream", response)
    jobs.run(key)
    assert c.get(base + "/" + key).json()["status"] == "READY"
    assert (
        sha256(c.get(base + "/" + key + "/file").content).digest()
        == sha256(data).digest()
    )


def test_fresh_direct(monkeypatch):
    from app.providers.media import Provider

    p = Provider()
    monkeypatch.setattr(provider, "resolve", p.resolve)
    monkeypatch.setattr(provider, "inspect", p.inspect)
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=64x64:d=1",
            "-c:v",
            "mpeg4",
            "-movflags",
            "frag_keyframe+empty_moov",
            "-f",
            "mp4",
            "pipe:1",
        ]
    )

    original = httpx.Client.send

    def send(self, request, **kwargs):
        if request.url.host != "media.example":
            return original(self, request, **kwargs)
        return httpx.Response(
            200,
            request=request,
            content=data,
            headers={"content-type": "video/mp4", "etag": '"video"'},
        )

    monkeypatch.setattr(httpx.Client, "send", send)
    c = client()
    key = create(c)
    jobs.run(key)
    assert c.get(base + "/" + key).json()["status"] == "READY"
    assert c.get(base + "/" + key + "/file").content == data


def test_changed_validator(monkeypatch):
    key = create(client())
    part = root / (key + ".part")
    part.write_bytes(b"abc")
    change(key, ["QUEUED"], "QUEUED", validator='"old"', done=3, size=10)

    @contextmanager
    def changed(*args):
        yield httpx.Response(
            206, headers={"content-range": "bytes 3-9/10", "etag": '"new"'}
        )

    monkeypatch.setattr(jobs, "stream", changed)
    jobs.run(key)
    with Session() as db:
        assert db.get(Job, key).status == "FAILED"
    assert part.read_bytes() == b"abc"


def test_dns_rebinding(monkeypatch):
    import socket

    from app.providers.media import guarded

    def answer(*args):
        return [(2, 1, 6, "", ("127.0.0.1", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", answer)
    with guarded(), pytest.raises(Problem):
        socket.getaddrinfo("media.example", 443)


def test_active_pause(monkeypatch):
    c = client()
    key = create(c)

    class Blocks(httpx.SyncByteStream):
        def __iter__(self):
            yield b"a" * 65536
            assert c.post(base + "/" + key + "/pause").json()["status"] == "PAUSING"
            time.sleep(0.45)
            yield b"b" * 65536
            raise AssertionError("worker did not stop")

    @contextmanager
    def response(*args):
        yield httpx.Response(
            200,
            request=httpx.Request("GET", url),
            stream=Blocks(),
            headers={"etag": '"stable"', "content-length": "200000"},
        )

    monkeypatch.setattr(jobs, "stream", response)
    jobs.run(key)
    row = c.get(base + "/" + key).json()
    assert row["status"] == "PAUSED"
    assert row["downloaded_bytes"] == (root / (key + ".part")).stat().st_size == 131072
    assert c.post(base + "/" + key + "/resume").json()["status"] == "QUEUED"


def test_worker_transport():
    import json

    from celery.contrib.testing.worker import start_worker

    from app.core.config import cache, queue

    ticket = str(uuid4())
    name = "inspect:" + ticket
    cache.setex(name, 30, json.dumps({"url": url}))
    with start_worker(queue, pool="solo", perform_ping_check=False):
        jobs.inspect_media.apply_async(args=[ticket])
        for _ in range(50):
            if "options" in json.loads(cache.get(name)):
                break
            time.sleep(0.1)
        assert json.loads(cache.get(name))["options"][0]["title"] == "Sample"


def test_ws_snapshot():
    c = client()
    key = create(c)
    create(client())
    with c.websocket_connect(
        "/api/v1/ws/downloads", headers={"origin": "http://localhost:5173"}
    ) as ws:
        assert [row["id"] for row in ws.receive_json()] == [key]


def test_permitted_formats(monkeypatch):
    from app.providers.media import Provider, sources

    info = {
        "title": "Approved",
        "duration": 60,
        "formats": [
            {"format_id": "hd", "ext": "mp4", "height": 720, "url": url},
            {"format_id": "music", "ext": "m4a", "vcodec": "none", "url": url},
            {"format_id": "blocked", "ext": "mp4", "has_drm": True, "url": url},
            {"format_id": "silent", "ext": "mp4", "acodec": "none", "url": url},
        ],
    }
    monkeypatch.setattr(sources["YouTube"], "metadata", lambda url: info)
    choices = Provider().inspect("https://youtu.be/example")
    assert [(m["ext"], m["height"], m["size"]) for m, f in choices] == [
        ("mp4", 720, None),
        ("m4a", None, None),
        ("mp3", None, None),
    ]
    info["availability"] = "private"
    with pytest.raises(Problem):
        Provider().inspect("https://youtu.be/example")


def test_audio_processing():
    source = root / "input.part"
    output = root / "output.media"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            "1",
            "-f",
            "mp4",
            str(source),
        ],
        check=True,
    )
    with Session.begin() as db:
        j = Job(owner="test", source=url, media={"convert": True}, status="PROCESSING")
        db.add(j)
    jobs.process(j, source, output)
    assert output.read_bytes().startswith(b"ID3")


def test_pasted_source_settings(monkeypatch):
    monkeypatch.setenv("PLATFORMS", "\u200bYouTube, tiktok, x ")
    assert client().get("/api/v1/platforms").json()["enabled"] == [
        "YouTube",
        "TikTok",
        "X",
    ]
    assert detect("https://www.youtube.com/watch?v=sample") == "YouTube"


@pytest.mark.parametrize(
    "url",
    [
        "https://youtu.be/gcjWsX34ds0?list=RDgcjWsX34ds0",
        "https://www.youtube.com/watch?list=example&v=gcjWsX34ds0&index=2",
        "https://m.youtube.com/shorts/gcjWsX34ds0?si=abc",
        "https://music.youtube.com/watch?v=gcjWsX34ds0&list=example",
    ],
)
def test_youtube_single_video(monkeypatch, url):
    from yt_dlp.extractor.youtube import YoutubeIE

    from app.providers.media import YoutubeDL, sources

    def inspect(self, link, download):
        assert link == "https://www.youtube.com/watch?v=gcjWsX34ds0"
        assert YoutubeIE.suitable(link)
        assert not download
        return {"id": "gcjWsX34ds0"}

    monkeypatch.setattr(YoutubeDL, "extract_info", inspect)
    assert sources["YouTube"].metadata(url)["id"] == "gcjWsX34ds0"


@pytest.mark.parametrize(
    "url",
    [
        "https://youtube.com/playlist?list=RDgcjWsX34ds0",
        "https://youtube.com/watch?v=gcjWsX34ds0&v=abcdefghijk",
        "https://youtu.be/short",
        "https://youtube.com.evil.example/watch?v=gcjWsX34ds0",
    ],
)
def test_youtube_rejects_ambiguous_links(url):
    from app.providers.media import youtube_video_url

    with pytest.raises(Problem):
        youtube_video_url(url)


@pytest.mark.parametrize(
    "container,audio_ext,vcodec,acodec",
    [("mp4", "m4a", "mpeg4", "aac"), ("webm", "webm", "libvpx-vp9", "libopus")],
)
def test_paired_video(monkeypatch, tmp_path, container, audio_ext, vcodec, acodec):
    from app.providers.media import Provider, sources
    from app.repositories.jobs import control

    video = tmp_path / ("source." + container)
    audio = tmp_path / ("sound." + audio_ext)
    for lavfi, codec, path in [
        ("color=black:s=64x64:d=1", vcodec, video),
        ("anullsrc=r=48000:cl=mono", acodec, audio),
    ]:
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                lavfi,
                "-t",
                "1",
                "-c",
                codec,
                str(path),
            ],
            check=True,
        )
    media_url = "https://youtu.be/gcjWsX34ds0"
    streams = [
        {
            "format_id": "video",
            "height": 64,
            "vcodec": vcodec,
            "acodec": "none",
            "ext": container,
            "url": url,
            "filesize": video.stat().st_size,
        },
        {
            "format_id": "audio",
            "vcodec": "none",
            "acodec": acodec,
            "ext": audio_ext,
            "url": url + "a",
            "filesize": audio.stat().st_size,
        },
    ]
    monkeypatch.setattr(
        sources["YouTube"],
        "metadata",
        lambda _: {"title": "Sample", "formats": streams},
    )
    p = Provider()
    option, track = p.inspect(media_url)[0]
    assert option["audio_id"] == "audio" and option["height"] == 64
    assert option["size"] == video.stat().st_size + audio.stat().st_size
    with Session.begin() as db:
        j = Job(source=media_url, owner="test", media=option)
        db.add(j)
    monkeypatch.setattr(provider, "resolve", p.resolve)
    seen = []

    @contextmanager
    def response(link, *args):
        seen.append(link)
        if len(seen) == 2:
            change(j.id, ["DOWNLOADING"], "PAUSING")
        yield httpx.Response(
            200,
            request=httpx.Request("GET", link),
            content=(video if link == url else audio).read_bytes(),
        )

    monkeypatch.setattr(jobs, "stream", response)
    jobs.run(j.id)
    with Session() as db:
        paused = db.get(Job, j.id)
        assert paused.status == "PAUSED"
        assert paused.done == video.stat().st_size
        control(paused, "resume")
    jobs.run(j.id)
    assert seen == [url, url + "a", url + "a"]
    with Session() as db:
        assert db.get(Job, j.id).status == "READY"
    result = root / (j.id + ".media")
    types = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(result),
        ],
        text=True,
    )
    assert set(types.split()) == {"video", "audio"}
    assert jobs.partial_size(j.id) == 0


def test_uncapped_large_tracks(monkeypatch):
    from app.core.config import limit
    from app.providers import media as providers

    assert limit is None
    tracks = [
        {
            "format_id": "hd",
            "vcodec": "avc1",
            "acodec": "none",
            "height": 1080,
            "ext": "mp4",
            "filesize": 2618940652,
            "url": url,
        },
        {
            "format_id": "sound",
            "vcodec": "none",
            "acodec": "aac",
            "ext": "m4a",
            "filesize": 79282889,
            "url": url,
        },
    ]
    monkeypatch.setattr(
        providers.sources["YouTube"], "metadata", lambda _: {"formats": tracks}
    )
    p = providers.Provider()
    video = p.inspect("https://youtu.be/gcjWsX34ds0")[0][0]
    assert video["height"] == 1080 and video["size"] == 2698223541
    assert (
        providers.length(httpx.Response(200, headers={"content-length": "3000000000"}))
        == 3000000000
    )
    with Session.begin() as db:
        j = Job(
            owner="test", source=url, media=video, size=video["size"], done=2200000000
        )
        db.add(j)
    with Session() as db:
        assert db.get(Job, j.id).done == 2200000000
    monkeypatch.setattr(providers, "limit", 500_000_000)
    assert all(m["audio"] for m, _ in p.inspect("https://youtu.be/gcjWsX34ds0"))


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Trip.M4A", "Trip - Vuta.mp3"),
        ("Trip - Vuta.mp3", "Trip - Vuta.mp3"),
        ("Nairobi / 夜", "Nairobi _ 夜 - Vuta.mp3"),
        ("...", "Media - Vuta.mp3"),
    ],
)
def test_export_name(title, expected):
    assert Job(media={"title": title, "ext": "mp3"}).filename == expected
