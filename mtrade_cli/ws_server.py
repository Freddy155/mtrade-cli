"""WebSocket quote stream."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import Any

from .formatting import APP_NAME
from .price_client import Quote
from .quotes import quote_to_dict, snapshot_payload

logger = logging.getLogger(__name__)


class WsQuoteServer:
    def __init__(
        self,
        quotes: dict[str, Quote],
        names: dict[str, str],
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> None:
        self._quotes = quotes
        self._names = names
        self.host = host
        self.port = port
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._clients: set[Any] = set()
        self._running = False

    @property
    def address(self) -> str:
        return f"ws://{self.host}:{self.port}"

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="mtrade-cli-ws", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)

    def publish(self, quote: Quote) -> None:
        if not self._loop or not self._running or not self._clients:
            return
        message = json.dumps({"type": "quote", "app": APP_NAME, "data": quote_to_dict(quote, self._names)})
        asyncio.run_coroutine_threadsafe(self._broadcast(message), self._loop)

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve())

    async def _serve(self) -> None:
        import websockets

        async with websockets.serve(self._handler, self.host, self.port):
            while self._running:
                await asyncio.sleep(0.25)

    async def _handler(self, websocket) -> None:
        self._clients.add(websocket)
        try:
            await websocket.send(json.dumps(snapshot_payload(self._quotes, self._names)))
            async for message in websocket:
                await self._handle_message(websocket, message)
        finally:
            self._clients.discard(websocket)

    async def _handle_message(self, websocket, message: str) -> None:
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            await websocket.send(json.dumps({"type": "error", "message": "invalid json"}))
            return

        action = data.get("action")
        if action == "snapshot":
            await websocket.send(json.dumps(snapshot_payload(self._quotes, self._names)))
        elif action == "ping":
            await websocket.send(json.dumps({"type": "pong"}))

    async def _broadcast(self, message: str) -> None:
        stale: list[Any] = []
        for client in list(self._clients):
            try:
                await client.send(message)
            except (OSError, ConnectionError, RuntimeError):
                logger.debug("dropping websocket client", exc_info=True)
                stale.append(client)
        for client in stale:
            self._clients.discard(client)
