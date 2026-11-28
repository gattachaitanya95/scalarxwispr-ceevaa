"""Fan-out of app events (alerts, state changes) to every connected browser."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import WebSocket

log = logging.getLogger("ceevaa.events")


class EventHub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._listeners: set[asyncio.Queue] = set()

    async def connect(self, ws: WebSocket) -> None:
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    def subscribe(self) -> asyncio.Queue:
        """In-process listeners (e.g. an open voice session that should speak alerts)."""
        queue: asyncio.Queue = asyncio.Queue()
        self._listeners.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._listeners.discard(queue)

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def publish(self, event: dict[str, Any]) -> None:
        for queue in list(self._listeners):
            queue.put_nowait(event)
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(event)
            except Exception:  # client went away mid-send
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)
