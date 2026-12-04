import socket
from typing import cast

import aiohttp
import discord

from musicbot.health import HealthServer


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


class FakeClient:
    def __init__(self) -> None:
        self.ready = False
        self.latency = float("inf")

    def is_ready(self) -> bool:
        return self.ready

    def is_closed(self) -> bool:
        return False


async def test_health_reflects_gateway_state() -> None:
    client = FakeClient()
    port = free_port()
    server = HealthServer(cast(discord.Client, client), port)
    await server.start()
    try:
        async with aiohttp.ClientSession() as session:
            url = f"http://127.0.0.1:{port}/health"
            async with session.get(url) as response:
                assert response.status == 503

            client.ready, client.latency = True, 0.05
            async with session.get(url) as response:
                assert response.status == 200
                assert await response.json() == {"status": "ok"}
    finally:
        await server.stop()
