"""A bus that starts in-process and switches to the real broker as soon as it is reachable.

Why: Compose orders startup only on `up` (depends_on: service_healthy). After a Docker
Desktop restart, or `docker compose restart`, the runtime can start a few seconds before
RabbitMQ accepts connections. A single connect attempt then fails, and before this class the
runtime fell back to an in-process bus for the rest of its life. The gateway, still connected
to RabbitMQ, waited for events that were never published, so the dashboard never updated.

ReconnectingBus publishes to an in-process fallback until the broker connects, retrying in the
background with capped backoff, then delegates every publish to the broker. Events published
while disconnected stay in-process (the bus is observability, not the source of truth: the
gRPC stream and the gateway's event log still carry them).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Any

from .base import EventBus, Subscription
from .memory import InMemoryBus

log = logging.getLogger(__name__)


class ReconnectingBus(EventBus):
    def __init__(
        self,
        factory: Callable[[], EventBus],
        *,
        label: str = "broker",
        initial_delay: float = 1.0,
        max_delay: float = 15.0,
    ) -> None:
        self._factory = factory
        self._label = label
        self._initial_delay = initial_delay
        self._max_delay = max_delay
        self._fallback = InMemoryBus()
        self._live: EventBus | None = None
        self._task: asyncio.Task[None] | None = None
        self._connected = asyncio.Event()

    @property
    def connected(self) -> bool:
        return self._live is not None

    async def connect(self) -> None:
        """Try once now; on failure keep retrying in the background. Never raises."""
        await self._fallback.connect()
        if await self._attempt():
            return
        self._task = asyncio.create_task(self._retry_forever(), name="bus-reconnect")

    async def wait_connected(self, timeout: float | None = None) -> bool:
        try:
            await asyncio.wait_for(self._connected.wait(), timeout)
            return True
        except TimeoutError:
            return False

    async def _attempt(self) -> bool:
        bus = self._factory()
        try:
            await bus.connect()
        except Exception as exc:  # noqa: BLE001 - any connect failure means "not yet"
            log.warning("%s unreachable (%s); publishing in-process until it is", self._label, exc)
            with contextlib.suppress(Exception):
                await bus.close()
            return False
        self._live = bus
        self._connected.set()
        log.info("%s connected; events now go to the broker", self._label)
        return True

    async def _retry_forever(self) -> None:
        delay = self._initial_delay
        while self._live is None:
            await asyncio.sleep(delay)
            if await self._attempt():
                return
            delay = min(delay * 2, self._max_delay)

    async def publish(
        self, routing_key: str, payload: dict[str, Any], headers: dict[str, str] | None = None
    ) -> None:
        target = self._live or self._fallback
        await target.publish(routing_key, payload, headers)

    def subscribe(self, pattern: str, *, queue_name: str | None = None) -> Subscription:
        # Subscriptions are bound to whichever bus is live when they are made; the runtime only
        # publishes, so this exists for tests and completeness.
        return (self._live or self._fallback).subscribe(pattern, queue_name=queue_name)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        if self._live is not None:
            await self._live.close()
        await self._fallback.close()
