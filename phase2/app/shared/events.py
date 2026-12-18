"""Event bus (Observer pattern).

A module PUBLISHES an event ("payment.completed") without knowing who listens.
Other modules SUBSCRIBE a handler. Today the listeners are Notifications and
Reconciliation; tomorrow a new module can subscribe without changing Payments.

Two implementations with the same interface:
- InMemoryEventBus: handlers run right away, inside the API process (tests, local run).
- RedisEventBus:    the event is pushed to a Redis list; the worker process pops it and
                    runs the handlers. This is the event-driven step of Phase 2.
"""

import json
import logging
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Callable

log = logging.getLogger("paylink.events")

Handler = Callable[[dict], None]


class EventBus(ABC):
    def __init__(self) -> None:
        self.handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, name: str, handler: Handler) -> None:
        self.handlers[name].append(handler)

    def dispatch(self, name: str, payload: dict) -> None:
        """Run every handler. A failing handler is logged and never breaks the publisher."""
        for handler in self.handlers.get(name, []):
            try:
                handler(payload)
            except Exception:
                log.exception("handler %s failed for event %s", handler.__name__, name)

    @abstractmethod
    def publish(self, name: str, payload: dict) -> None: ...


class InMemoryEventBus(EventBus):
    def publish(self, name: str, payload: dict) -> None:
        self.dispatch(name, payload)


class RedisEventBus(EventBus):
    QUEUE = "paylink:events"

    def __init__(self, url: str) -> None:
        super().__init__()
        import redis

        self.redis = redis.Redis.from_url(url)

    def publish(self, name: str, payload: dict) -> None:
        self.redis.lpush(self.QUEUE, json.dumps({"name": name, "payload": payload}))

    def consume_once(self, timeout: int = 1) -> bool:
        """Worker side: wait up to `timeout` seconds for one event and handle it."""
        item = self.redis.brpop([self.QUEUE], timeout=timeout)
        if item is None:
            return False
        message = json.loads(item[1])
        self.dispatch(message["name"], message["payload"])
        return True


_bus: EventBus = InMemoryEventBus()


def get_bus() -> EventBus:
    return _bus


def set_bus(bus: EventBus) -> None:
    global _bus
    _bus = bus


def publish(name: str, payload: dict) -> None:
    """Publish after the database commit. If the bus is down we log it; the payment itself is safe."""
    try:
        _bus.publish(name, payload)
    except Exception:
        log.exception("could not publish event %s", name)
