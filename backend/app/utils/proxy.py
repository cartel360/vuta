"""CONNECT-only gateway for workers on an internal Docker network."""

import asyncio
import os
import socket

from app.providers.media import host, public


class Bandwidth:
    """Pace aggregate incoming bytes across tunnels in this gateway process."""

    def __init__(self, rate):
        self.rate = rate
        self.next_slot = 0.0

    async def wait(self, size):
        if self.rate <= 0:
            return
        now = asyncio.get_running_loop().time()
        start = max(now, self.next_slot)
        self.next_slot = start + size / self.rate
        await asyncio.sleep(start - now)


incoming = Bandwidth(int(os.getenv("GLOBAL_RATE_BYTES", "0")))


async def pipe(src, dst, throttle=False):
    while block := await src.read(65536):
        if throttle:
            await incoming.wait(len(block))
        dst.write(block)
        await dst.drain()


async def connect(reader, writer):
    remote = None
    try:
        async with asyncio.timeout(3600):
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            method, address, _ = request.split(b"\r\n")[0].decode("ascii").split()
            if method != "CONNECT" or not address.endswith(":443"):
                return
            name = host("https://" + address)
            results = await asyncio.get_running_loop().getaddrinfo(
                name, 443, type=socket.SOCK_STREAM
            )
            for row in results:
                public(row[4][0])
            # Connect only to numeric addresses from the response checked above.
            for row in results:
                try:
                    upstream, remote = await asyncio.wait_for(
                        asyncio.open_connection(row[4][0], 443), 10
                    )
                    break
                except OSError:
                    continue
            else:
                return
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            tasks = [
                asyncio.create_task(pipe(reader, remote)),
                asyncio.create_task(pipe(upstream, writer, True)),
            ]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    except Exception:
        pass
    finally:
        writer.close()
        if remote:
            remote.close()


async def main():
    async with await asyncio.start_server(
        connect, "0.0.0.0", 8888, limit=8192
    ) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
