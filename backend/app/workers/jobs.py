import json
import random
import re
import subprocess
import time

import httpx
from sqlalchemy import delete, select

from app.core.config import Session, cache, env, limit, queue, root
from app.models.job import Job
from app.providers.media import Problem, Temporary, length, provider, stream
from app.repositories import chunks
from app.repositories.jobs import active, change
from app.services.chunks import ChunkInterrupted, Stop, transfer
from app.services.downloader import download
from app.services.ranges import blocks, validator
from app.services.storage import lock, space


@queue.task(time_limit=60)
def inspect_media(ticket):
    key = "inspect:" + ticket
    raw = cache.get(key)
    if not raw:
        return
    data = json.loads(raw)
    try:
        data["options"] = [m for m, _ in provider.inspect(data["url"])]
    except Problem as e:
        data["error"] = str(e)
    except Exception:
        data["error"] = "Inspection interrupted. Check your connection and try again."
    cache.setex(key, 600, json.dumps(data))


def retrieve(j, path, f=None, completed=0, remaining=0):
    if f is None:
        f = provider.resolve(j)
    if transfer(j, path, f, completed, remaining):
        return
    paired = bool(j.media.get("audio_id"))
    expected = f.get("filesize") if paired else j.size
    offset = path.stat().st_size if path.exists() else 0
    replay = bool(offset and not j.validator)
    with stream(
        f["url"],
        0 if replay else offset,
        j.validator if offset else None,
        f.get("http_headers"),
    ) as r:
        tag = validator(r.headers)
        size = length(r)
        if offset and r.status_code == 200:
            if j.validator and tag and tag != j.validator:
                raise Problem("Source changed. Retry to restart.")
            replay = True
        if offset and not replay:
            match = re.fullmatch(
                r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("content-range", "")
            )
            if (
                not match
                or int(match[1]) != offset
                or int(match[2]) != int(match[3]) - 1
                or tag != j.validator
                or (expected and expected != int(match[3]))
            ):
                raise Problem("Source changed. Retry to restart.")
            size = int(match[3])
        if paired and expected and size and expected != size:
            raise Problem("Track size changed. Inspect the link again.")
        if limit and size and completed + size + (remaining or 0) > limit:
            raise Problem("File too large.")
        if size and not space(max(0, size - offset) + (remaining or 0)):
            raise Problem("Not enough temporary storage for this download.")
        done = offset
        start = last = time.monotonic()
        last_disk = start
        checked = 0
        if replay and size and offset > size:
            raise Problem("Source is shorter than the saved part. Retry to restart.")

        def checkpoint():
            if not change(
                j.id,
                ["DOWNLOADING"],
                "DOWNLOADING",
                done=completed + done,
                size=completed + size + remaining
                if size and remaining is not None
                else None,
                validator=None if replay and checked < offset else tag,
                error=f"Verifying saved bytes · {checked * 100 / offset:.1f}%"
                if replay and checked < offset
                else None,
                speed=(done - offset + checked) / max(0.01, time.monotonic() - start),
            ):
                raise Stop()

        checkpoint()
        if not offset:
            path.unlink(missing_ok=True)

        def hook(event):
            nonlocal done, last, last_disk
            done = event["downloaded_bytes"]
            if limit and completed + done + (remaining or 0) > limit:
                raise Problem("File too large.")
            if time.monotonic() - last > 0.4 and event["status"] != "finished":
                if time.monotonic() - last_disk >= 3:
                    if not space():
                        raise Problem("Temporary storage full. Free space and retry.")
                    last_disk = time.monotonic()
                checkpoint()
                last = time.monotonic()

        if j.attempts:
            r.extensions.pop("vuta_client", None)
        reads = blocks(r, 0 if replay else offset, size, tag)
        if replay:
            # Without an If-Range validator never splice unverified bytes.
            # Compare the full saved prefix in one fresh response, then append.
            from contextlib import closing

            rate = int(env("RATE_BYTES", "0"))
            with closing(reads), path.open("r+b") as out:
                for block in reads:
                    n = min(len(block), offset - checked)
                    if n and out.read(n) != block[:n]:
                        raise Problem(
                            "Saved bytes differ from the source. Retry to restart."
                        )
                    checked += n
                    if size and out.tell() + len(block) - n > size:
                        raise Problem(
                            "Source exceeded its declared size. Retry to restart."
                        )
                    if n < len(block):
                        out.write(block[n:])
                    if rate:
                        time.sleep(
                            max(0, (out.tell() / rate) - (time.monotonic() - start))
                        )
                    hook(
                        {
                            "downloaded_bytes": max(offset, out.tell()),
                            "status": "downloading",
                        }
                    )
                    if size and out.tell() == size:
                        break
                if checked < offset:
                    raise Temporary()
        else:
            download(r, path, offset, hook, reads)
        checkpoint()
        if (
            not done
            or (size and done != size)
            or (paired and expected and done != expected)
        ):
            raise Temporary()


def partial_size(key):
    return chunks.stored(key) + sum(
        p.stat().st_size
        for p in (root / (key + suffix) for suffix in (".part", ".video", ".audio"))
        if p.exists()
    )


def retrieve_pair(j, path):
    video = path.with_suffix(".video")
    audio = path.with_suffix(".audio")
    if video.exists() and audio.exists():
        return
    track = provider.resolve(j)
    sound = track["sound"]
    if not video.exists():
        if not (
            path.exists()
            and path.stat().st_size == track.get("filesize")
            and j.done == path.stat().st_size
        ):
            retrieve(j, path, track, remaining=sound.get("filesize"))
        path.replace(video)
    if not (
        path.exists()
        and path.stat().st_size == sound.get("filesize")
        and j.done == partial_size(j.id)
    ):
        retrieve(j, path, sound, completed=video.stat().st_size)
    path.replace(audio)


def process(j, path, result):
    paired = bool(j.media.get("audio_id"))
    if paired:
        path = path.with_suffix(".video")
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov,matroska,webm,mp3",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        timeout=20,
    )
    if probe.returncode:
        raise Problem("Invalid or unsupported media file.")
    if probe.stdout.strip() not in (b"", b"N/A") and float(probe.stdout) > int(
        env("MAX_SECONDS", "7200")
    ):
        raise Problem("Duration exceeds server limit.")
    if not paired and not j.media["convert"]:
        path.replace(result)
        return

    def local_input(source):
        return [
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov,matroska,webm,mp3",
            "-i",
            str(source),
        ]

    args = ["ffmpeg", "-nostdin", "-y", "-loglevel", "quiet", *local_input(path)]
    if paired:
        args.extend(
            [
                *local_input(path.with_suffix(".audio")),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c",
                "copy",
            ]
        )
    else:
        args.append("-vn")
    if limit:
        args.extend(["-fs", str(limit)])
    if paired and not space(partial_size(j.id)):
        raise Problem("Not enough temporary storage for the merged video.")
    args.extend(["-f", j.media["ext"] if paired else "mp3", str(result)])
    with subprocess.Popen(args) as p:
        deadline = time.monotonic() + 600
        try:
            while p.poll() is None:
                if not space():
                    raise Problem("Temporary storage full during processing.")
                if time.monotonic() > deadline:
                    raise Problem("Media processing timed out.")
                if not change(j.id, ["PROCESSING"], "PROCESSING"):
                    raise Stop()
                time.sleep(0.5)
            if p.returncode or (limit and result.stat().st_size >= limit):
                raise Problem("Media processing failed or exceeded the file limit.")
        finally:
            if p.poll() is None:
                p.kill()


@queue.task
def run(key):
    with lock(key) as acquired:
        if not acquired:
            return
        with Session() as db:
            j = db.get(Job, key)
            if not j or j.status != "QUEUED" or j.due > time.time():
                return
        with lock(j.owner) as available:
            if not available:
                return
            with Session() as db:
                running = db.scalars(
                    select(Job).where(Job.owner == j.owner, Job.status.in_(active))
                ).all()
                if len(running) >= min([j.slots] + [x.slots for x in running]):
                    return
            if not change(key, ["QUEUED"], "DOWNLOADING", error=None):
                return
        path = root / (key + ".part")
        result = root / (key + ".media")
        paired = bool(j.media.get("audio_id"))
        processing = paired or j.media["convert"]
        try:
            if not processing and result.exists() and not path.exists():
                result.replace(path)
            if not space():
                raise Problem("Storage full. Try later.")
            if paired:
                retrieve_pair(j, path)
            elif not (j.size and path.exists() and path.stat().st_size == j.size):
                retrieve(j, path)
            if not change(key, ["DOWNLOADING"], "PROCESSING"):
                raise Stop()
            process(j, path, result)
            size = result.stat().st_size
            if not change(
                key, ["PROCESSING"], "READY", size=size, done=size, validator=None
            ):
                if processing:
                    result.unlink()
                else:
                    result.replace(path)
            elif processing:
                for suffix in (".part", ".video", ".audio"):
                    path.with_suffix(suffix).unlink(missing_ok=True)
            chunks.clear(key)
        except Stop:
            pass
        except (Temporary, httpx.TransportError) as exc:
            attempts = j.attempts + (
                exc.retries_used if isinstance(exc, ChunkInterrupted) else 0
            )
            if attempts < j.retries:
                delay = 2 ** (attempts + 1) + random.random()
                scheduled = change(
                    key,
                    active[:2],
                    "QUEUED",
                    attempts=attempts + 1,
                    done=partial_size(key),
                    due=time.time() + delay,
                    error=f"Network interrupted. Auto-resume scheduled ({attempts + 1}/{j.retries}).",
                )
                if scheduled:
                    run.apply_async(args=[key], countdown=delay + 0.1)
            else:
                change(
                    key,
                    active[:2],
                    "FAILED",
                    error="Network interrupted. Resume to continue.",
                    done=partial_size(key),
                )
        except Problem as e:
            change(key, active[:2], "FAILED", error=str(e))
        except Exception:
            change(
                key,
                active[:2],
                "FAILED",
                error="Media processing failed. Inspect the link again.",
            )
        finally:
            change(key, ["PAUSING"], "PAUSED", done=partial_size(key))


@queue.task(name="maintain")
def maintain():
    with Session() as db:
        jobs = db.scalars(select(Job)).all()
    for j in jobs:
        with lock(j.id) as ok:
            if not ok:
                continue
            age = time.time() - j.updated
            if j.status in active:
                j.done = partial_size(j.id)
                change(
                    j.id,
                    [j.status],
                    "PAUSED" if j.status == "PAUSING" else "QUEUED",
                    done=j.done,
                )
            elif j.status == "QUEUED" and j.due <= time.time():
                run.delay(j.id)
            elif j.status in ("READY", "PAUSED", "FAILED", "CANCELLED", "EXPIRED"):
                hours = {"READY": 24, "PAUSED": 24, "FAILED": 12}.get(j.status, 0)
                if age >= 3600 * int(env(j.status + "_HOURS", str(hours))):
                    if j.status not in ("EXPIRED", "CANCELLED") and not change(
                        j.id, [j.status], "EXPIRED", done=0
                    ):
                        continue
                    chunks.clear(j.id)
                    for suffix in (".part", ".media", ".video", ".audio"):
                        (root / (j.id + suffix)).unlink(missing_ok=True)
                    if age > 86400 * int(env("HISTORY_DAYS", "30")):
                        with Session.begin() as db:
                            db.execute(
                                delete(Job).where(
                                    Job.id == j.id,
                                    Job.status.in_(["EXPIRED", "CANCELLED"]),
                                )
                            )
