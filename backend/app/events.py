"""Live updates for the screens, sent as Server-Sent Events on GET /api/events."""
import asyncio
import json
from collections.abc import AsyncIterator


class EventHub:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def publish(self, type_: str, payload) -> None:
        for q in list(self._subscribers):
            if q.qsize() < 1000:
                q.put_nowait({"type": type_, "payload": payload})

    def publish_threadsafe(self, type_: str, payload) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.publish, type_, payload)

    async def stream(self, only: set[str] | None = None) -> AsyncIterator[str]:
        """Every event; with `only`, just those types and with no payload (a signed-in user's stream)."""
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.add(q)
        try:
            yield ": connected\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=20)
                    if only is not None:
                        if event["type"] not in only:
                            continue
                        event = {"type": event["type"], "payload": {}}
                    yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            self._subscribers.discard(q)


hub = EventHub()
