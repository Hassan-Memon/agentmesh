"""ReconnectingBus: start in-process, switch to the broker once it connects."""

import asyncio

from agentmesh_bus import EventBus, InMemoryBus, ReconnectingBus


class FlakyBroker(InMemoryBus):
    """An in-memory bus whose connect() fails the first `failures` times."""

    attempts = 0

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures

    async def connect(self) -> None:
        FlakyBroker.attempts += 1
        if FlakyBroker.attempts <= self.failures:
            raise ConnectionRefusedError("broker not up yet")
        await super().connect()


async def test_connects_immediately_when_broker_is_up() -> None:
    broker = InMemoryBus()
    bus = ReconnectingBus(lambda: broker)
    await bus.connect()
    assert bus.connected
    async with broker.subscribe("run.#") as sub:
        await bus.publish("run.a.done", {"x": 1})
        assert (await sub.get(timeout=1)).payload == {"x": 1}
    await bus.close()


async def test_retries_in_background_and_then_delivers_to_the_broker() -> None:
    FlakyBroker.attempts = 0
    broker = FlakyBroker(failures=2)
    bus: EventBus = ReconnectingBus(lambda: broker, initial_delay=0.01, max_delay=0.02)
    await bus.connect()  # must not raise even though the broker refuses
    assert not bus.connected
    await bus.publish("run.a.node_started", {"early": True})  # goes in-process, no error

    assert await bus.wait_connected(timeout=2)
    assert FlakyBroker.attempts == 3
    async with broker.subscribe("run.#") as sub:
        await bus.publish("run.a.done", {"late": True})
        assert (await sub.get(timeout=1)).payload == {"late": True}
    await bus.close()


async def test_close_stops_the_retry_loop() -> None:
    FlakyBroker.attempts = 0
    bus = ReconnectingBus(lambda: FlakyBroker(failures=10_000), initial_delay=0.01, max_delay=0.01)
    await bus.connect()
    await asyncio.sleep(0.05)
    await bus.close()
    n = FlakyBroker.attempts
    await asyncio.sleep(0.05)
    assert FlakyBroker.attempts == n
