"""Bounded, ordered range reads for large files with a stable HTTP validator."""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from itertools import islice

from app.core.config import env
from app.providers.media import Problem, Temporary, guarded

BLOCK = 65536
SPAN = 2 * 1024 * 1024
# The local DNS guard is process-wide. Serialize connection establishment,
# leaving response body reads concurrent inside each prefork process.
_connect = threading.Lock()


def validator(headers):
    tag = headers.get("etag")
    if tag:
        return tag if re.fullmatch(r'"[^"\r\n]*"', tag) else None
    # RFC 9110: only use Last-Modified as a strong validator when old enough.
    try:
        modified = headers["last-modified"]
        age = parsedate_to_datetime(headers["date"]) - parsedate_to_datetime(modified)
        if age.total_seconds() >= 60:
            return modified
    except KeyError, TypeError, ValueError, OverflowError:
        pass
    return None


def blocks(response, offset, total, tag):
    client = response.extensions.get("vuta_client")
    original = response.iter_bytes(BLOCK)
    if (
        not client
        or not tag
        or not total
        or total - offset < SPAN * 2
        or response.headers.get("accept-ranges", "").lower() != "bytes"
        or int(env("RATE_BYTES", "0"))
        or env("PARALLEL_RANGES", "1") != "1"
    ):
        # Do not hold the final short block waiting for another full block.
        yield from response.iter_bytes()
        return

    stop = threading.Event()

    def fetch(start):
        end = min(total, start + SPAN) - 1
        headers = {
            name: value
            for name, value in response.request.headers.items()
            if name.lower() in ("user-agent", "referer", "origin")
        }
        headers.update(
            {
                "Accept-Encoding": "identity",
                "Range": f"bytes={start}-{end}",
                "If-Range": tag,
            }
        )
        req = client.build_request("GET", response.url, headers=headers)
        with _connect, guarded():
            part = client.send(req, stream=True)
        try:
            if part.status_code == 429:
                raise Temporary()
            if part.status_code != 206:
                return None
            if (
                part.headers.get("content-range") != f"bytes {start}-{end}/{total}"
                or validator(part.headers) != tag
                or part.headers.get("content-encoding", "identity") != "identity"
            ):
                raise Problem("Source changed. Retry to restart.")
            data = bytearray()
            for block in part.iter_bytes(BLOCK):
                if stop.is_set():
                    return None
                if len(data) + len(block) > end - start + 1:
                    raise Problem("Invalid range response.")
                data.extend(block)
            if len(data) != end - start + 1:
                raise Temporary()
            return data
        finally:
            part.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            # Keep the original connection until the server proves range support.
            start = offset + SPAN
            next_part = pool.submit(fetch, start)
            for _ in range(SPAN // BLOCK):
                block = next(original, None)
                if not block or len(block) != BLOCK:
                    raise Temporary()
                yield block
            data = next_part.result()
            if data is None:
                yield from original
                return
            response.close()
            rest = iter(range(start + SPAN, total, SPAN))
            pending = [pool.submit(fetch, n) for n in islice(rest, 2)]
            while True:
                for i in range(0, len(data), BLOCK):
                    yield bytes(data[i : i + BLOCK])
                if not pending:
                    break
                data = pending.pop(0).result()
                if data is None:
                    raise Temporary()
                n = next(rest, None)
                if n is not None:
                    pending.append(pool.submit(fetch, n))
        finally:
            stop.set()
