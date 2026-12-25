import asyncio
import socket
from unittest.mock import AsyncMock, Mock

import pytest

from app.utils.proxy import connect


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"])
def test_gateway_rejects_mixed_dns(monkeypatch, address):
    async def check():
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader()
        reader.feed_data(b"CONNECT approved.example:443 HTTP/1.1\r\n\r\n")
        writer = Mock()
        resolved = [
            (socket.AF_INET, 1, 6, "", ("1.1.1.1", 443)),
            (socket.AF_INET, 1, 6, "", (address, 443)),
        ]
        monkeypatch.setattr(loop, "getaddrinfo", AsyncMock(return_value=resolved))
        outgoing = AsyncMock()
        monkeypatch.setattr(asyncio, "open_connection", outgoing)
        await connect(reader, writer)
        outgoing.assert_not_awaited()
        writer.close.assert_called_once()

    asyncio.run(check())


def test_gateway_connects_to_checked_address(monkeypatch):
    async def check():
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader()
        reader.feed_data(b"CONNECT approved.example:443 HTTP/1.1\r\n\r\n")
        reader.feed_eof()
        writer = Mock()
        resolved = [(socket.AF_INET, 1, 6, "", ("1.1.1.1", 443))]
        lookup = AsyncMock(return_value=resolved)
        monkeypatch.setattr(loop, "getaddrinfo", lookup)
        peer = asyncio.StreamReader()
        peer.feed_eof()
        outgoing = AsyncMock(return_value=(peer, Mock()))
        monkeypatch.setattr(asyncio, "open_connection", outgoing)
        await connect(reader, writer)
        lookup.assert_awaited_once()
        outgoing.assert_awaited_once_with("1.1.1.1", 443)
        writer.write.assert_called_once()

    asyncio.run(check())
