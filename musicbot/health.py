"""``GET /health`` for the container: 200 while connected to Discord, 503 otherwise."""

from __future__ import annotations

import math

import discord
from aiohttp import web


class HealthServer:
    def __init__(self, client: discord.Client, port: int) -> None:
        self._client = client
        self._port = port
        self._runner: web.AppRunner | None = None

    def healthy(self) -> bool:
        return (
            self._client.is_ready()
            and not self._client.is_closed()
            and math.isfinite(self._client.latency)
        )

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/health", self._handle)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, host="0.0.0.0", port=self._port).start()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _handle(self, _: web.Request) -> web.Response:
        if self.healthy():
            return web.json_response({"status": "ok"})
        return web.json_response({"status": "disconnected"}, status=503)
